import uuid
from datetime import timedelta

from agent.orchestrator import Orchestrator
from agent.tests.test_expert_workflow import CARD, Tools, review, strategy
from agent.tests.test_orchestrator import RESEARCH, FakeLLM
from apps.summaries.models import Run, Summary


def expert_report(cluster_id: str, topic: str) -> dict:
    """Настоящий отчёт графа агентов на фейковой модели: один факт, разбор и стратегия."""
    llm = FakeLLM([RESEARCH, CARD, review(["I1"]), {"findings": [strategy()]}, review(["I101"])])
    report = Orchestrator(
        llm, Tools(), grounded=True, expert_pipeline=True, publish_report=True
    ).run("U_1")
    for source in report["sources"]:
        source.update(cluster_id=cluster_id, matched_by=[topic])
    return report


def summary_with_run(user, company_id, report, *, minutes=5, status=Run.Status.DONE) -> Summary:
    summary = Summary.objects.create(
        user=user,
        company_id=company_id,
        role="cfo",
        result={"expert_analysis": report, "offers": []} if report else None,
    )
    run = Run.objects.create(
        user=user, summary=summary, kind=Run.Kind.SUMMARY, request_id=uuid.uuid4(), status=status
    )
    Run.objects.filter(pk=run.pk).update(finished_at=run.created_at + timedelta(minutes=minutes))
    return summary
