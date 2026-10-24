"""Observed counterparties, aggregated within a pinned dataset snapshot."""

from django.db.models import Sum

from apps.companies.models import Counterparty
from apps.datasets.models import RawCompany, RegistryEntry

from .models import PaymentObservation


def snapshot_counterparties(company_id, snapshot, limit=3):
    links = []
    for own, other, role in (
        ("payer_id", "beneficiary_id", "payee"),
        ("beneficiary_id", "payer_id", "payer"),
    ):
        rows = (
            PaymentObservation.objects.filter(snapshot=snapshot, **{own: company_id})
            .exclude(**{other: company_id})
            .values(other)
            .annotate(total=Sum("amount"), payments=Sum("count"))
            .order_by("-total", other)[:limit]
        )
        for row in rows:
            links.append(
                Counterparty(
                    company_id=company_id,
                    counterparty_id=row[other],
                    role=role,
                    amount=int(row["total"]),
                    payments=row["payments"],
                )
            )
    ids = [link.counterparty_id for link in links]
    profiles = {}
    for row in RawCompany.objects.filter(
        source__snapshot=snapshot,
        external_id__in=RegistryEntry.objects.filter(
            snapshot=snapshot,
            status="profiled",
            external_id__in=ids,
        ).values("external_id"),
    ):
        profiles[row.external_id] = row.values
    from apps.companies.importer import parse_companies

    for link in links:
        raw = profiles.get(link.counterparty_id)
        if raw:
            profile = next(parse_companies([raw]))
            link.okved_code = profile.okved_code
            link.okved_name = profile.okved_name
    return links
