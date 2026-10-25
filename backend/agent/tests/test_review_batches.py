from copy import deepcopy

from agent.grounding import resolve_finding
from agent.orchestrator import Orchestrator
from agent.tests.test_expert_workflow import CARD, COMPANY, Tools, review
from agent.tests.test_orchestrator import RESEARCH, FakeLLM


def review_state(count=7):
    facts = [{**deepcopy(RESEARCH["facts"][0]), "id": f"F{i}"} for i in range(1, count + 1)]
    cards = [
        resolve_finding({**deepcopy(CARD), "id": f"I{i}", "fact_ids": [f"F{i}"]}, {})
        for i in range(1, count + 1)
    ]
    return dict(
        company=deepcopy(COMPANY),
        facts=facts,
        findings=cards,
        recommendations=[],
        sources=Tools().collect(COMPANY, 20, []).sources,
        attempt=0,
        grounding_errors=[],
    )


class Reviewer(FakeLLM):
    def __init__(self):
        super().__init__([])

    def complete(self, system, payload):
        from agent.llm import Completion

        self.calls.append(payload)
        result = review([c["id"] for c in payload["findings"]])
        result["approved_fact_ids"] = [f["id"] for f in payload["facts"]]
        return Completion(result, {})


def test_large_review_is_bounded_and_retains_cross_card_context():
    llm = Reviewer()
    runner = Orchestrator(llm, Tools(), expert_pipeline=True, max_total_tokens=None)
    result = runner._grounded_review(review_state(), [])
    assert len(llm.calls) == 3
    assert all(len(p["findings"]) <= 3 for p in llm.calls)
    assert set(result["approved_finding_ids"]) == {f"I{i}" for i in range(1, 8)}
    assert set(result["approved_fact_ids"]) == {f"F{i}" for i in range(1, 8)}
    assert len(llm.calls[0]["other_candidate_cards"]) == 4
    assert len(llm.calls[0]["facts"]) == 3


def test_failed_batch_keeps_other_batches_and_can_be_retried():
    from agent.llm import CompletionError

    class OneFailure(Reviewer):
        def complete(self, system, payload):
            if payload["findings"][0]["id"] == "I4":
                raise CompletionError("Ответ не завершён")
            return super().complete(system, payload)

    runner = Orchestrator(
        OneFailure(),
        Tools(),
        expert_pipeline=True,
        partial_on_model_error=True,
        max_total_tokens=None,
    )
    trace = []
    result = runner._grounded_review(review_state(), trace)
    assert set(result["approved_finding_ids"]) == {"I1", "I2", "I3", "I7"}
    assert any("I4" in issue for issue in result["issues"])
    assert any(t.get("error") for t in trace)


def test_twenty_cards_fit_review_groups_without_dropping_a_card():
    llm = Reviewer()
    runner = Orchestrator(llm, Tools(), expert_pipeline=True, max_total_tokens=None)
    result = runner._grounded_review(review_state(20), [])
    assert len(llm.calls) == 7
    assert len(result["approved_finding_ids"]) == 20
    assert len(result["approved_fact_ids"]) == 20


def test_each_expert_card_can_repair_its_own_invalid_observation_once():
    from agent.grounding import observation_catalog
    from agent.schemas.outputs import GroundedFinding

    bad = {**deepcopy(CARD), "observations": ["C:invented"]}
    llm = FakeLLM([bad, CARD, bad, CARD])
    discarded = []
    llm.discard = lambda system, payload: discarded.append(payload)
    runner = Orchestrator(llm, Tools(), expert_pipeline=True, max_schema_repairs=1)
    payload = dict(
        company=COMPANY,
        observations=observation_catalog(COMPANY),
        facts=RESEARCH["facts"],
        event_id="I1",
    )
    trace = []
    runner._step("news_expert", GroundedFinding, payload, trace)
    runner._step("news_expert", GroundedFinding, payload, trace)
    assert len(trace) == 4
    assert len(discarded) == 2
