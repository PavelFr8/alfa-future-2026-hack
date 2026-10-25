"""Replay a saved company/source snapshot through the real gateway.

Uses .env without shell evaluation. Saves every role response for diagnosis, and
an ordinary report bundle for review. Never records credentials or request headers.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--model")
    parser.add_argument("--pipeline", choices=("expert", "grounded", "legacy"))
    parser.add_argument("--max-output-tokens", type=int, default=5000)
    parser.add_argument("--max-total-tokens", type=int)
    parser.add_argument("--review-effort", choices=("none", "low", "high", "max"))
    parser.add_argument("--effort", choices=("none", "low", "high", "max"))
    parser.add_argument("--no-news", action="store_true")
    parser.add_argument(
        "--strategy-only",
        action="store_true",
        help="Новый стратегический анализ по неизменяемым экспертным карточкам отчёта",
    )
    parser.add_argument("--repair-strategy", choices=("I101", "I102", "I103"))
    parser.add_argument("--issue", help="Предметное замечание к исправляемому инсайту")
    args = parser.parse_args()
    if args.repair_strategy and (not args.strategy_only or not args.issue):
        parser.error("--repair-strategy требует --strategy-only и --issue")
    if not args.name.replace("-", "").replace("_", "").isalnum():
        parser.error("Use an alphanumeric run name")
    env_file = ROOT / ".env"
    for line in env_file.read_text().splitlines() if env_file.exists() else ():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key, value.strip().strip("\"'"))
    os.environ["LLM_MAX_OUTPUT_TOKENS"] = str(args.max_output_tokens)
    if args.max_total_tokens is not None:
        os.environ["LLM_MAX_TOTAL_TOKENS"] = str(args.max_total_tokens)
    if args.review_effort:
        os.environ["LLM_REVIEW_REASONING_EFFORT"] = args.review_effort
    if args.effort:
        os.environ["LLM_REASONING_EFFORT"] = args.effort
    if args.model:
        os.environ["LLM_MODEL"] = args.model
    if args.pipeline:
        os.environ["LLM_PIPELINE"] = args.pipeline
    if args.strategy_only:
        os.environ["LLM_PIPELINE"] = "expert"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from agent.artifacts import save_bundle
    from agent.container import analysis_runner
    from agent.llm import AgentError
    from agent.tools.company_news import ResearchContext

    snapshot = json.loads(args.snapshot.read_text())
    destination = ROOT / "artifacts" / "quality" / args.name
    destination.mkdir(parents=True, exist_ok=False)

    class SnapshotTools:
        def company(self, company_id):
            return snapshot["company"]

        def collect(self, company, limit, keywords):
            sources = [] if args.no_news else snapshot["sources"][:limit]
            return ResearchContext(
                company, sources, company.get("limitations", []), snapshot.get("bank_sources", [])
            )

    started = time.monotonic()
    with analysis_runner() as runner:
        runner.tools = SnapshotTools()
        calls = []

        def record(client, label):
            complete = client.complete

            def recorded(system, payload):
                before = time.monotonic()
                response = complete(system, payload)
                elapsed = time.monotonic() - before
                calls.append(
                    {
                        "system": system,
                        "payload": payload,
                        "response": response.data,
                        "usage": response.usage,
                        "seconds": elapsed,
                        "model": client.model,
                        "reasoning_effort": getattr(client, "reasoning_effort", None),
                    }
                )
                (destination / "calls.json").write_text(
                    json.dumps(calls, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                print(f"{label} {len(calls)}: {elapsed:.1f}s {response.usage}", flush=True)
                return response

            client.complete = recorded

        record(runner.llm, "Call")
        if runner.review_llm is not runner.llm:
            record(runner.review_llm, "Review")
        if runner.strategy_llm is not runner.llm and runner.strategy_llm is not runner.review_llm:
            record(runner.strategy_llm, "Strategy")
        try:
            if args.strategy_only:
                from copy import deepcopy
                from uuid import uuid4

                from agent.reporting import check_sources

                state = deepcopy(snapshot)
                experts = state.get("expert_cards", [])
                expert_ids = {card["id"] for card in experts}
                expert_actions = [
                    action
                    for action in state["recommendations"]
                    if set(action["finding_ids"]) <= expert_ids
                ]
                validation = {
                    **snapshot,
                    "findings": experts,
                    "strategy_cards": [],
                    "recommendations": expert_actions,
                }
                if (
                    snapshot.get("analysis_mode") != "expert_cards"
                    or not check_sources(validation)["all_supported"]
                ):
                    raise AgentError(
                        "Нужен проверенный отчёт с неизменяемыми экспертными карточками."
                    )
                state.update(
                    run_id=uuid4().hex,
                    findings=experts,
                    strategy_cards=[],
                    trace=[],
                    recommendations=expert_actions,
                    limitations=list(state["company"].get("limitations", [])),
                )
                if args.repair_strategy:
                    target = next(
                        (
                            card
                            for card in snapshot.get("strategy_cards", [])
                            if card["id"] == args.repair_strategy
                        ),
                        None,
                    )
                    if target is None:
                        raise AgentError("Исправляемый инсайт отсутствует в отчёте.")
                    checks = {
                        key: {"supported": key != "inference", "reason": args.issue}
                        for key in ("evidence", "inference", "decision", "scope", "distinct")
                    }
                    state.update(
                        strategy_attempt=1,
                        approved_strategy_cards=[
                            card
                            for card in snapshot["strategy_cards"]
                            if card["id"] != args.repair_strategy
                        ],
                        strategy_previous_draft=[target["grounding"]["draft"]],
                        strategy_pending_checks={args.repair_strategy: checks},
                        strategy_feedback=[args.repair_strategy + "/inference: " + args.issue],
                        requested_strategy_ids=[args.repair_strategy],
                    )
                state.update(runner._strategist(state))
                report = runner._finish(state)["report"]
                report["origin_run_id"] = snapshot["run_id"]
                report["publication"] = {
                    "mode": "strategy_repair" if args.repair_strategy else "strategy_only",
                    "expert_model_calls": 0,
                    "repaired_strategy_id": args.repair_strategy,
                    "repair_issue": args.issue,
                }
            else:
                report = runner.run(snapshot["company"]["id"], limit=10)
        except AgentError as error:
            (destination / "error.txt").write_text(str(error))
            print(str(error), flush=True)
            return 1
        bundle = save_bundle(report, destination)
        print(
            json.dumps(
                {
                    "bundle": bundle["directory"],
                    "seconds": time.monotonic() - started,
                    "facts": len(report["facts"]),
                    "findings": len(report["findings"]),
                    "recommendations": len(report["recommendations"]),
                    "limitations": report["limitations"],
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
