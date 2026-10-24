"""Atomic report bundles with content hashes and a portable ZIP archive."""

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def usage_summary(report):
    """Account for every completed provider request, including repairs and publication."""
    stages = [
        {
            "role": item["role"],
            **item.get("usage", {}),
            "validation_errors": item.get("validation_errors", []),
        }
        for item in report.get("trace", [])
    ]
    return {
        "company_id": report["company_id"],
        "run_id": report["run_id"],
        "calls": len(stages),
        "unknown_usage_calls": sum(
            item.get("usage_unknown", False) or "total_tokens" not in item.get("usage", {})
            for item in report.get("trace", [])
        ),
        "total_tokens_known": all(
            not item.get("usage_unknown", False) and "total_tokens" in item.get("usage", {})
            for item in report.get("trace", [])
        ),
        **{
            key: sum(item.get(key, 0) for item in stages)
            for key in ("prompt_tokens", "completion_tokens", "total_tokens")
        },
        "publication_tokens": sum(
            item.get("total_tokens", 0)
            for item in stages
            if item["role"] in {"report_writer", "report_checker"}
        ),
        "stages": stages,
        "this_publication": report.get("publication"),
    }


def save_bundle(report: dict, root: Path) -> dict:
    """Publish a new immutable directory; partial writes never appear as complete runs.

    The caller supplies an output root, never model text. Company/run identifiers
    are restricted before becoming filenames. Existing runs are not overwritten.
    """
    company_id = report["company_id"]
    run_id = report["run_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", company_id):
        raise ValueError("Недопустимый ID компании для сохранения отчёта.")
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("Недопустимый идентификатор запуска.")
    if not report.get("final_report", {}).get("ready"):
        raise ValueError("Итоговый документ не подготовлен.")
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{company_id}_{run_id}"
    if destination.exists():
        raise FileExistsError(f"Отчёт уже существует: {destination}")
    staging = Path(tempfile.mkdtemp(prefix=".report-", dir=root))
    names = [
        "analysis.json",
        "final_report.md",
        "final_report.html",
        "fact_check.json",
        "sources.json",
        "usage.json",
        "trace.json",
        "manifest.json",
        "report_bundle.zip",
    ]
    result = {
        "directory": str(destination),
        "files": {name: str(destination / name) for name in names},
    }
    data = {**report, "artifacts": result}
    try:
        payloads = {
            "analysis.json": data,
            "fact_check.json": report["fact_check"],
            "sources.json": report.get("sources", []) + report.get("bank_sources", []),
            "usage.json": usage_summary(report),
            "trace.json": report.get("trace", []),
        }
        for name, value in payloads.items():
            (staging / name).write_text(
                json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        (staging / "final_report.md").write_text(
            report["final_report"]["markdown"], encoding="utf-8"
        )
        (staging / "final_report.html").write_text(report["final_report"]["html"], encoding="utf-8")
        manifest = {"run_id": run_id, "company_id": company_id, "files": {}}
        for path in sorted(staging.iterdir()):
            content = path.read_bytes()
            manifest["files"][path.name] = {
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content),
            }
        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        with ZipFile(staging / "report_bundle.zip", "w", ZIP_DEFLATED) as archive:
            for path in sorted(staging.iterdir()):
                if path.name != "report_bundle.zip":
                    archive.write(path, arcname=path.name)
        staging.rename(destination)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return result
