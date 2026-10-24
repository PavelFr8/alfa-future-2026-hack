import csv
import hashlib
import json
import shutil
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.companies.domain import is_large_business
from apps.companies.models import Company
from apps.datasets.context import get_company_context
from apps.datasets.importing import FEATURE_FILES, RAW_FILES, import_snapshot
from apps.datasets.models import DatasetState, PersonLink, RawCompany, RegistryEntry, Snapshot
from apps.payments.models import CompanyStats, GroupStats, PaymentObservation

pytestmark = pytest.mark.django_db


def write_csv(path, records, delimiter=","):
    fields = list(dict.fromkeys(k for r in records for k in r))
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(records)


def seal(folder):
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in RAW_FILES}
    (folder / "audit_summary.json").write_text(
        json.dumps({name + "_file": {"sha256": sha} for name, sha in hashes.items()})
    )
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                name: {"sha256": hashlib.sha256((folder / name).read_bytes()).hexdigest()}
                for name in (*FEATURE_FILES, "audit_summary.json")
            }
        )
    )


@pytest.fixture
def bundle(tmp_path):
    profiles = [
        {
            "SYNTHETIC_U": "U_1",
            "GROUP_ID": "g1",
            "REVENUE_COMPANY": "1000",
            "MAINOKVED_CODE": "46.90",
            "FTS_FLAG": "0",
            "FTS_COUNTRY_NAME": "КИТАЙ",
            "CL_PRODUCT_LOA_MARK": "1",
        },
        {
            "SYNTHETIC_U": "U_2",
            "GROUP_ID": "g1",
            "REVENUE_COMPANY": "16000000000",
            "MAINOKVED_CODE": "49.41",
        },
        {
            "SYNTHETIC_U": "U_3",
            "GROUP_ID": "g2",
            "REVENUE_COMPANY": "200",
            "MAINOKVED_CODE": "41.20",
        },
        {
            "SYNTHETIC_U": "U_4",
            "GROUP_ID": "g4",
            "REVENUE_COMPANY": "500",
            "MAINOKVED_CODE": "62.01",
        },
        {
            "SYNTHETIC_U": "U_428697",
            "GROUP_ID": "g2",
            "REVENUE_COMPANY": "100",
            "MAINOKVED_CODE": "01",
        },
        {
            "SYNTHETIC_U": "U_428697",
            "GROUP_ID": "g3",
            "REVENUE_COMPANY": "500",
            "MAINOKVED_CODE": "02",
        },
    ]
    write_csv(tmp_path / RAW_FILES[0], profiles, ";")
    transfers = [
        ("U_1", "U_2", 100, 2),
        ("U_1", "U_9", 300, 3),
        ("U_428697", "U_1", 50, 1),
        ("U_428697", "U_1", 50, 1),
        ("U_2", "U_2", 900, 10),
        ("U_3", "U_1", 200, 2),
        ("U_9", "U_1", 100, 1),
    ]
    write_csv(
        tmp_path / RAW_FILES[1],
        [
            dict(zip(("PAYER", "BENEFICIARY", "PAY_AMT", "PAY_CNT"), t, strict=True))
            for t in transfers
        ],
        ";",
    )
    write_csv(
        tmp_path / RAW_FILES[2],
        [
            {"SYNTHETIC_F": "F_1", "SYNTHETIC_U": "U_1", "CITY_NAME": "A", "RC_NAME": "X"},
            {"SYNTHETIC_F": "F_1", "SYNTHETIC_U": "U_99", "CITY_NAME": "B", "RC_NAME": "Y"},
        ],
        ";",
    )
    common = {
        "currency": "RUB",
        "revenue_year": "2025",
        "payment_period_start": "2026-01-01",
        "payment_period_end": "",
    }
    groups = []
    for gid, count, known, revenue, status in [
        ("g1", 2, 1, 16000000000, "confirmed_large"),
        ("g2", 1, 1, 200, "unknown_missing_data"),
        ("g3", 0, 0, "", "unknown_missing_data"),
        ("g4", 1, 1, 500, "below_threshold_on_provided_members"),
    ]:
        groups.append(
            {
                **common,
                "GROUP_ID": gid,
                "member_count_observed": count,
                "revenue_known_members": known,
                "member_revenue_sum_known_2025": revenue,
                "large_group_status": status,
                "internal_amount_once": 100 if gid == "g1" else 0,
                "in_intragroup_amount": 100 if gid == "g1" else 0,
                "out_intragroup_amount": 100 if gid == "g1" else 0,
                "in_between_known_groups_amount": 200 if gid == "g1" else 0,
                "out_between_known_groups_amount": 200 if gid == "g2" else 0,
            }
        )
    for group in groups:
        group.update(
            {
                "revenue_missing_members": group["member_count_observed"]
                - group["revenue_known_members"],
                "revenue_coverage_known_members": (
                    str(Decimal(group["revenue_known_members"]) / group["member_count_observed"])
                    if group["member_count_observed"]
                    else ""
                ),
                "self_payment_amount": 900 if group["GROUP_ID"] == "g1" else 0,
                "contains_technical_profile": group["GROUP_ID"] in {"g2", "g3"},
            }
        )
    write_csv(tmp_path / "group_features.csv", groups)
    features = []
    for cid, gid, rev, okved in [
        ("U_1", "g1", "", "46.90"),
        ("U_2", "g1", 16000000000, "49.41"),
        ("U_3", "g2", 200, "41.20"),
        ("U_4", "g4", 500, "62.01"),
    ]:
        row = {
            **common,
            "SYNTHETIC_U": cid,
            "group_id": gid,
            "revenue_2025_amount": rev,
            "okved_raw": okved,
            "group_large_group_status": next(
                g["large_group_status"] for g in groups if g["GROUP_ID"] == gid
            ),
        }
        for side in ("in", "out"):
            if cid == "U_1":
                total, count, known, intra, between, unknown, technical = (
                    (400, 5, 200, 0, 200, 200, 100)
                    if side == "in"
                    else (400, 5, 100, 100, 0, 300, 0)
                )
            elif cid == "U_2" and side == "in":
                total, count, known, intra, between, unknown, technical = 100, 2, 100, 100, 0, 0, 0
            elif cid == "U_3" and side == "out":
                total, count, known, intra, between, unknown, technical = 200, 2, 200, 0, 200, 0, 0
            else:
                total, count, known, intra, between, unknown, technical = (0,) * 7
            usable = bool(total and not technical)
            row.update(
                {
                    side + "_total": total,
                    side + "_payment_count": count,
                    side + "_known_amount": known,
                    side + "_intragroup_amount": intra,
                    side + "_between_known_groups_amount": between,
                    side + "_unclassified_group_amount": unknown,
                    side + "_ambiguous_counterparty_amount": technical,
                    side + "_profile_coverage": str(Decimal(known) / total) if total else "",
                    side + "_concentration_usable": str(usable),
                    side + "_top1_share": "0.75"
                    if usable and cid == "U_1"
                    else "1"
                    if usable
                    else "",
                    side + "_top3_share": "1" if usable else "",
                    side + "_hhi": "0.625" if usable and cid == "U_1" else "1" if usable else "",
                }
            )
        row["self_payment_amount"] = 900 if cid == "U_2" else 0
        row["self_payment_count"] = 10 if cid == "U_2" else 0
        from apps.datasets.context import PAYMENT_FIELDS

        for field in PAYMENT_FIELDS:
            row.setdefault(field, "")
        incoming = sum(
            amount for payer, payee, amount, _ in transfers if payee == cid and payer != payee
        )
        outgoing = sum(
            amount for payer, payee, amount, _ in transfers if payer == cid and payer != payee
        )
        row.update(
            {
                "in_counterparties": len(
                    {payer for payer, payee, _, _ in transfers if payee == cid and payer != payee}
                ),
                "out_counterparties": len(
                    {payee for payer, payee, _, _ in transfers if payer == cid and payer != payee}
                ),
                "self_payment_amount": sum(
                    amount for payer, payee, amount, _ in transfers if payer == payee == cid
                ),
                "observed_activity": bool(incoming or outgoing),
                "observed_net_flow": incoming - outgoing,
                "linked_people_count": int(cid == "U_1"),
                "shared_people_count": int(cid == "U_1"),
            }
        )
        features.append(row)
    write_csv(tmp_path / "company_features.csv", features)
    for side, exposure in [
        (
            "in",
            [
                ("U_1", "41", 200, "0.5"),
                ("U_1", "__UNPROFILED__", 200, "0.5"),
                ("U_2", "46", 100, "1"),
            ],
        ),
        (
            "out",
            [
                ("U_1", "49", 100, "0.25"),
                ("U_1", "__UNPROFILED__", 300, "0.75"),
                ("U_3", "46", 200, "1"),
            ],
        ),
    ]:
        write_csv(
            tmp_path / f"company_sector_exposure_{side}.csv",
            [
                {
                    "company_id": c,
                    "counterparty_okved2": sector,
                    "direction": side,
                    "observed_amount": amount,
                    "share_of_observed_amount": share,
                }
                for c, sector, amount, share in exposure
            ],
        )
    seal(tmp_path)
    return tmp_path


def test_full_import_preserves_raw_and_reconciles(bundle):
    snapshot = import_snapshot(bundle, bundle)
    assert snapshot.ready and snapshot.checks["reconciled"]
    assert RegistryEntry.objects.count() == 7
    assert RegistryEntry.objects.get(external_id="U_428697").status == "technical"
    assert RawCompany.objects.filter(external_id="U_428697").count() == 2
    assert PaymentObservation.objects.count() == 7  # полностью совпавшие строки сохранены
    assert PersonLink.objects.count() == 2
    assert Company.objects.get(pk="U_1").revenue is None
    assert Company.objects.get(pk="U_1").revenue_raw == 1000
    assert not Company.objects.filter(pk="U_428697").exists()
    assert DatasetState.objects.get().active_id == snapshot.pk
    before = snapshot.pk
    assert import_snapshot(bundle, bundle).pk == before
    assert Snapshot.objects.count() == 1 and PaymentObservation.objects.count() == 7


def test_import_command_refreshes_planner_statistics(bundle):
    # Без свежей статистики база перебирает весь срез платежей вместо индекса по компании.
    with CaptureQueriesContext(connection) as queries:
        call_command(
            "import_audited_dataset", raw_dir=bundle, features_dir=bundle, stdout=StringIO()
        )
    assert any(query["sql"] == "ANALYZE" for query in queries.captured_queries)


def test_context_keeps_unknowns_and_provenance(bundle):
    snapshot = import_snapshot(bundle, bundle)
    context = get_company_context("U_1")
    assert context["group_status"] == "confirmed_large"
    assert context["payment_stats"]["in_hhi"] is None
    assert context["payment_stats"]["out_total"] == "400"
    assert context["data_quality"]["fts_country_without_flag"]
    assert "revenue" not in context["company_evidence"]
    assert context["company_evidence"]["payment_stats.out_total"]["snapshot_id"] == snapshot.pk
    assert context["period"]["payment_period_end"] is None
    assert any(x["okved2"] == "__UNPROFILED__" for x in context["sector_exposure"])
    for cid in ("U_428697", "U_9", "U_99"):
        with pytest.raises(ValueError, match="профиль отсутствует"):
            get_company_context(cid)


def test_failed_new_version_does_not_replace_active(bundle):
    original = import_snapshot(bundle, bundle)
    with (bundle / "company_features.csv").open(encoding="utf-8") as stream:
        records = list(csv.DictReader(stream))
    records[0]["out_total"] = "999"
    write_csv(bundle / "company_features.csv", records)
    seal(bundle)
    with pytest.raises(ValueError, match="Не совпал"):
        import_snapshot(bundle, bundle)
    assert DatasetState.objects.get().active_id == original.pk
    assert Snapshot.objects.count() == 1
    assert PaymentObservation.objects.count() == 7
    assert CompanyStats.objects.get(company_id="U_1").values["out_total"] == "400"


def test_modified_file_without_new_manifest_rejected(bundle):
    with (bundle / "group_features.csv").open("a", encoding="utf-8") as stream:
        stream.write("corrupted\n")
    with pytest.raises(ValueError, match="хеш"):
        import_snapshot(bundle, bundle)
    assert not Snapshot.objects.exists()


def test_group_filter_and_context_api(bundle, api_client):
    import_snapshot(bundle, bundle)
    response = api_client.get("/api/v1/companies/", {"large_only": "true"})
    assert {row["id"] for row in response.json()["results"]} == {"U_1", "U_2"}
    context = api_client.get("/api/v1/companies/U_1/context/").json()
    assert context["group_status"] == "confirmed_large"
    assert context["payment_stats"]["in_profile_coverage"] == "0.5"


def test_legacy_import_cannot_mix_snapshots(bundle):
    import_snapshot(bundle, bundle)
    with pytest.raises(CommandError, match="аудированный"):
        call_command("import_companies", data_dir=bundle)


def test_strict_individual_threshold():
    assert not is_large_business(15_000_000_000)
    assert is_large_business(15_000_000_001)


def test_group_status_examples_cover_all_three_states(bundle, api_client):
    # g1: известной выручки достаточно; g2: техническая запись мешает классификации.
    snapshot = import_snapshot(bundle, bundle)
    assert snapshot.ready
    large = api_client.get("/api/v1/companies/U_1/").json()
    unknown = api_client.get("/api/v1/companies/U_3/").json()
    assert (large["is_large_group"], large["group_status"]) == (True, "confirmed_large")
    assert (unknown["is_large_group"], unknown["group_status"]) == (None, "unknown_missing_data")
    below = api_client.get("/api/v1/companies/U_4/").json()
    assert (below["is_large_group"], below["group_status"]) == (
        False,
        "below_threshold_on_provided_members",
    )
    assert api_client.get("/api/v1/companies/", {"large_only": "true"}).json()["count"] == 2


def test_worker_automatically_loads_prepared_audit(bundle, tmp_path, settings, api_client):
    from apps.news.management.commands.news_worker import Command

    settings.DATA_DIR = tmp_path
    raw = tmp_path / "raw"
    raw.mkdir()
    features = tmp_path / "processed" / "audit-v1"
    features.mkdir(parents=True)
    for name in RAW_FILES:
        shutil.copy(bundle / name, raw / name)
    for name in (*FEATURE_FILES, "manifest.json", "audit_summary.json"):
        shutil.copy(bundle / name, features / name)
    Command()._import_data()
    assert DatasetState.objects.get().active_id is not None
    response = api_client.get("/api/v1/companies/U_1/")
    assert response.json()["is_large_group"] is True
    assert response.json()["group_status"] == "confirmed_large"
    # Повторный старт не создаёт второй снимок.
    Command()._import_data()
    assert Snapshot.objects.count() == 1


def test_snapshot_counterparties_reach_both_api_endpoints(bundle, api_client):
    import_snapshot(bundle, bundle)
    context = api_client.get("/api/v1/companies/U_1/context/").json()
    detail = api_client.get("/api/v1/companies/U_1/").json()
    links = {(x["counterparty_id"], x["role"]): x for x in detail["counterparties"]}
    assert len(links) == len(context["counterparties"]) == 5
    assert links[("U_428697", "payer")]["amount"] == 100
    assert links[("U_428697", "payer")]["payments"] == 2
    assert links[("U_428697", "payer")]["okved_code"] == ""
    assert links[("U_2", "payee")]["okved_code"] == "49.41"
    other = api_client.get("/api/v1/companies/U_2/").json()
    assert all(x["counterparty_id"] != "U_2" for x in other["counterparties"])
    assert context["is_large_group"] is True
    assert context["is_large_company"] is None


def test_missing_metrics_are_explained_without_null_evidence_metadata(bundle):
    import_snapshot(bundle, bundle)
    context = get_company_context("U_4")
    assert context["counterparties"] == ()
    assert context["payment_stats"]["in_hhi"] is None
    assert context["unavailable_fields"]["payment_stats.in_hhi"] == "no_observed_payment_volume"
    assert context["unavailable_fields"]["period.payment_period_end"] == "source_not_provided"

    def assert_no_nulls(value):
        if isinstance(value, dict):
            for item in value.values():
                assert item is not None
                assert_no_nulls(item)

    assert_no_nulls(context["company_evidence"])
    assert context["company_evidence"]["revenue"]["unit"] == "RUB"


def test_audited_context_can_be_sent_to_llm_and_saved_as_json(bundle):
    import_snapshot(bundle, bundle)
    context = get_company_context("U_1")
    restored = json.loads(json.dumps(context, ensure_ascii=False))
    assert restored["counterparties"]
    assert all(type(link["amount"]) is int for link in restored["counterparties"])
    assert restored["company_evidence"]["payment_stats.out_total"]["value"] == "400"


def test_analysis_context_keeps_citable_counterparty_and_sector_details(bundle):
    from agent.orchestrator import model_company
    from agent.reporting import check_sources

    import_snapshot(bundle, bundle)
    context = get_company_context("U_1")
    evidence = model_company(context)["company_evidence"]
    assert (
        evidence["counterparties.0.company_id"]["value"]
        == context["counterparties"][0]["company_id"]
    )
    assert evidence["counterparties.0.amount"]["unit"] == "RUB"
    assert any(key.startswith("sector_exposure.") and key.endswith(".share") for key in evidence)
    report = {
        "company": context,
        "facts": [],
        "findings": [],
        "recommendations": [],
        "sources": [],
        "as_of": "2026-10-23",
    }
    assert check_sources(report)["all_supported"]
    context["company_evidence"]["counterparties.0.amount"]["value"] = -1
    assert not check_sources(report)["all_supported"]


def test_independent_recompute_aggregates_pairs_and_masks_technical_id(bundle):
    from apps.datasets.verification import recompute

    snapshot = import_snapshot(bundle, bundle)
    _, counts, groups, sectors = recompute(snapshot)
    assert counts["U_1"]["in_total"] == counts["U_1"]["out_total"] == 400
    assert counts["U_1"]["in_counterparties"] == 3
    assert counts["U_1"]["in_hhi"] is None
    assert counts["U_1"]["out_hhi"] == Decimal("0.625")
    assert counts["U_2"]["self_payment_amount"] == 900
    assert groups["g1"]["internal_amount_once"] == 100
    assert sectors["U_1", "in", "__UNPROFILED__"] == 200


def test_verifier_detects_corrupted_payment_stat(bundle):
    from apps.datasets.verification import recompute, verify_snapshot

    snapshot = import_snapshot(bundle, bundle)
    _, counts, groups, _ = recompute(snapshot)
    from apps.datasets.context import GROUP_FIELDS, PAYMENT_FIELDS

    for model, keys, derived, fields in (
        (CompanyStats, "company_id", counts, PAYMENT_FIELDS),
        (GroupStats, "group_id", groups, GROUP_FIELDS),
    ):
        for row in model.objects.all():
            row.values.update(
                {
                    key: str(derived[getattr(row, keys)][key])
                    if derived[getattr(row, keys)][key] is not None
                    else None
                    for key in fields
                }
            )
            row.save()
    assert verify_snapshot(snapshot)["companies"] == 4
    row = CompanyStats.objects.get(company_id="U_1")
    row.values["out_total"] = "999"
    row.save()
    with pytest.raises(ValueError, match="out_total"):
        verify_snapshot(snapshot)


def test_missing_feature_columns_are_rejected_instead_of_returned_as_null(bundle):
    with (bundle / "company_features.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row.pop("observed_activity")
    write_csv(bundle / "company_features.csv", rows)
    seal(bundle)
    with pytest.raises(ValueError, match="Неполная схема"):
        import_snapshot(bundle, bundle)
    assert not Snapshot.objects.exists()
