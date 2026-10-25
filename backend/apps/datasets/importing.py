"""Атомарный импорт аудированного набора. Исходники и витрины сверяются до активации."""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from itertools import islice
from pathlib import Path

from django.db import connection, models, transaction

from apps.companies.importer import parse_companies, without_ambiguous_ids
from apps.companies.models import Company, Counterparty
from apps.payments.models import CompanyStats, GroupStats, PaymentObservation, SectorExposure

from .models import DatasetState, PersonLink, RawCompany, RegistryEntry, Snapshot, SourceFile

FEATURE_VERSION = "audit-v1"
RAW_FILES = ("df_Uid_data_hack.csv", "df_Uid_payment_hack.csv", "df_Fid_Uid_link_hack.csv")
FEATURE_FILES = (
    "company_features.csv",
    "group_features.csv",
    "company_sector_exposure_in.csv",
    "company_sector_exposure_out.csv",
)
TECHNICAL_ID = "U_428697"
LIMIT = 15_000_000_000


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def rows(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter=delimiter)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"Некорректный заголовок {path.name}")
        for number, row in enumerate(reader, 1):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Некорректная строка {number} в {path.name}")
            yield number, row


def batches(model, objects):
    if connection.vendor == "postgresql":
        fields = [
            f
            for f in model._meta.concrete_fields
            if not isinstance(f, (models.AutoField, models.BigAutoField))
        ]
        quote = connection.ops.quote_name
        columns = ", ".join(quote(f.column) for f in fields)
        with connection.cursor() as cursor:
            with cursor.copy(
                f"COPY {quote(model._meta.db_table)} ({columns}) FROM STDIN"
            ) as writer:
                for obj in objects:
                    values = []
                    for field in fields:
                        value = getattr(obj, field.attname)
                        if isinstance(field, models.JSONField):
                            value = json.dumps(value, ensure_ascii=False)
                        values.append(value)
                    writer.write_row(values)
        return
    iterator = iter(objects)
    while batch := list(islice(iterator, 1000)):
        model.objects.bulk_create(batch, batch_size=1000)


def number(value):
    if value is None or value == "":
        return None
    try:
        result = Decimal(value)
        if not result.is_finite():
            raise ValueError("Число не является конечным")
        return result
    except InvalidOperation:
        raise ValueError("Некорректное число в витрине") from None


def positive_integer(value):
    result = number(value)
    if result is None or result <= 0 or result != result.to_integral_value():
        raise ValueError("Сумма и PAY_CNT должны быть положительными целыми")
    if result >= Decimal(10) ** 22:
        raise ValueError("Сумма вне диапазона NUMERIC(24,2)")
    return int(result)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nullable(row):
    return {key: (value if value != "" else None) for key, value in row.items()}


def import_snapshot(raw_dir: Path, features_dir: Path) -> Snapshot:
    paths = {name: raw_dir / name for name in RAW_FILES}
    paths.update({name: features_dir / name for name in FEATURE_FILES})
    paths.update({name: features_dir / name for name in ("manifest.json", "audit_summary.json")})
    hashes = {name: digest(path) for name, path in paths.items()}
    manifest = json.loads(paths["manifest.json"].read_text(encoding="utf-8"))
    summary = json.loads(paths["audit_summary.json"].read_text(encoding="utf-8"))
    for name in (*FEATURE_FILES, "audit_summary.json"):
        require(hashes[name] == manifest[name]["sha256"], f"Не совпал хеш {name}")
    for name in RAW_FILES:
        require(hashes[name] == summary[name + "_file"]["sha256"], f"Другой исходник: {name}")
    fingerprint = hashlib.sha256(
        json.dumps({"files": hashes, "feature_version": FEATURE_VERSION}, sort_keys=True).encode()
    ).hexdigest()

    # Missing columns are schema errors, not unknown factual values.
    from .context import GROUP_FIELDS, PAYMENT_FIELDS

    for name, required in (
        ("company_features.csv", PAYMENT_FIELDS),
        ("group_features.csv", GROUP_FIELDS),
    ):
        with paths[name].open(encoding="utf-8-sig", newline="") as stream:
            fields = next(csv.reader(stream), [])
        require(set(required) <= set(fields), f"Неполная схема витрины {name}")

    # Один mutex для импорта и переключения; API продолжает читать прежний снимок.
    with transaction.atomic():
        DatasetState.objects.get_or_create(pk=1)
        state = DatasetState.objects.select_for_update().get(pk=1)
        previous = Snapshot.objects.filter(pk=fingerprint, ready=True).first()
        if previous:
            _activate(state, previous)
            return previous
        snap = Snapshot.objects.create(pk=fingerprint, feature_version=FEATURE_VERSION)
        files = {
            name: SourceFile.objects.create(snapshot=snap, name=name, sha256=sha)
            for name, sha in hashes.items()
        }
        source_rows = list(rows(paths[RAW_FILES[0]], ";"))
        records, ambiguous = without_ambiguous_ids(parse_companies(row for _, row in source_rows))
        records = [r for r in records if r.id != TECHNICAL_ID]
        profiles = {r.id: r for r in records}
        ambiguous.add(TECHNICAL_ID)
        registry = {row["SYNTHETIC_U"] for _, row in source_rows}
        batches(
            RawCompany,
            (
                RawCompany(
                    source=files[RAW_FILES[0]],
                    row_no=no,
                    external_id=row["SYNTHETIC_U"],
                    values=row,
                )
                for no, row in source_rows
            ),
        )
        files[RAW_FILES[0]].row_count = len(source_rows)
        known_groups = {r.id: r.group_id for r in records}
        expected = defaultdict(Counter)
        sectors = defaultdict(int)
        payment_checks = Counter()

        def payments():
            for no, row in rows(paths[RAW_FILES[1]], ";"):
                payer, payee = row["PAYER"], row["BENEFICIARY"]
                require(bool(payer and payee), "Пустой участник платежа")
                amount, count = positive_integer(row["PAY_AMT"]), positive_integer(row["PAY_CNT"])
                require(count <= 2**63 - 1, "PAY_CNT вне BIGINT")
                registry.update((payer, payee))
                payment_checks["rows"] += 1
                payment_checks["amount"] += amount
                payment_checks["count"] += count
                if payer == payee:
                    payment_checks["self_amount"] += amount
                    if payer in profiles:
                        expected[payer]["self_payment_amount"] += amount
                        expected[payer]["self_payment_count"] += count
                else:
                    pg, bg = known_groups.get(payer), known_groups.get(payee)
                    kind = (
                        ("intragroup" if pg == bg else "between_known_groups")
                        if pg and bg
                        else "unclassified_group"
                    )
                    for owner, cp, side in ((payer, payee, "out"), (payee, payer, "in")):
                        if owner not in profiles:
                            continue
                        stats = expected[owner]
                        stats[side + "_total"] += amount
                        stats[side + "_payment_count"] += count
                        stats[side + "_" + kind + "_amount"] += amount
                        if cp in profiles:
                            stats[side + "_known_amount"] += amount
                        if cp in ambiguous:
                            stats[side + "_ambiguous_counterparty_amount"] += amount
                        sector = profiles[cp].okved_code[:2] if cp in profiles else "__UNPROFILED__"
                        sectors[(owner, side, sector)] += amount
                yield PaymentObservation(
                    snapshot=snap,
                    source=files[RAW_FILES[1]],
                    row_no=no,
                    payer_id=payer,
                    beneficiary_id=payee,
                    amount=amount,
                    count=count,
                    values=row,
                )

        batches(PaymentObservation, payments())
        files[RAW_FILES[1]].row_count = payment_checks["rows"]

        def people():
            for no, row in rows(paths[RAW_FILES[2]], ";"):
                registry.add(row["SYNTHETIC_U"])
                files[RAW_FILES[2]].row_count = no
                yield PersonLink(
                    source=files[RAW_FILES[2]],
                    row_no=no,
                    person_id=row["SYNTHETIC_F"],
                    company_id=row["SYNTHETIC_U"],
                    values=row,
                )

        batches(PersonLink, people())
        batches(
            RegistryEntry,
            (
                RegistryEntry(
                    snapshot=snap,
                    external_id=key,
                    status="technical"
                    if key in ambiguous
                    else "profiled"
                    if key in profiles
                    else "unprofiled",
                )
                for key in sorted(registry)
            ),
        )
        groups = {}
        group_members = Counter(r.group_id for r in records)
        group_revenue = defaultdict(int)
        group_known = Counter()
        technical_groups = Counter(
            row["GROUP_ID"] for _, row in source_rows if row["SYNTHETIC_U"] in ambiguous
        )
        for r in records:
            if r.revenue is not None:
                group_revenue[r.group_id] += r.revenue
                group_known[r.group_id] += 1
        for no, row in rows(paths["group_features.csv"]):
            key = row["GROUP_ID"]
            require(key not in groups, "Повтор группы в витрине")
            known_sum = group_revenue[key] if group_known[key] else None
            status = (
                "confirmed_large"
                if known_sum is not None and known_sum > LIMIT
                else (
                    "below_threshold_on_provided_members"
                    if group_members[key]
                    and group_known[key] == group_members[key]
                    and not technical_groups[key]
                    else "unknown_missing_data"
                )
            )
            require(
                number(row["member_revenue_sum_known_2025"]) == known_sum,
                f"Не совпала выручка группы {key}",
            )
            require(
                number(row["member_count_observed"]) == group_members[key]
                and number(row["revenue_known_members"]) == group_known[key]
                and row["large_group_status"] == status,
                "Не совпал статус/состав группы",
            )
            require(
                number(row["in_intragroup_amount"])
                == number(row["out_intragroup_amount"])
                == number(row["internal_amount_once"]),
                "Не сошёлся внутренний поток группы",
            )
            require(
                row["currency"] == "RUB"
                and row["revenue_year"] == "2025"
                and row["payment_period_start"] == "2026-01-01"
                and row["payment_period_end"] == "",
                "Другой период/валюта группы",
            )
            groups[key] = nullable(row)
            files["group_features.csv"].row_count = no
        require(set(groups) == {row["GROUP_ID"] for _, row in source_rows}, "Неполный набор групп")
        require(
            sum(number(g["in_between_known_groups_amount"]) for g in groups.values())
            == sum(number(g["out_between_known_groups_amount"]) for g in groups.values()),
            "Не сошёлся межгрупповой поток",
        )
        batches(
            GroupStats,
            (
                GroupStats(snapshot=snap, group_id=k, status=v["large_group_status"], values=v)
                for k, v in groups.items()
            ),
        )
        seen = set()

        def company_stats():
            for no, row in rows(paths["company_features.csv"]):
                key = row["SYNTHETIC_U"]
                require(
                    key in profiles and key not in seen, "Неизвестный/повторный профиль в витрине"
                )
                seen.add(key)
                record = profiles[key]
                require(
                    number(row["revenue_2025_amount"]) == record.revenue,
                    "Не совпала очищенная выручка",
                )
                require(
                    row["okved_raw"] == record.okved_code and row["group_id"] == record.group_id,
                    "Другой профиль в витрине",
                )
                for field, value in expected[key].items():
                    require(number(row[field]) == value, f"Не совпал {field} у {key}")
                for side in ("in", "out"):
                    total = expected[key][side + "_total"]
                    require(number(row[side + "_total"]) == total, "Не совпала сумма потока")
                    require(
                        number(row[side + "_payment_count"])
                        == expected[key][side + "_payment_count"],
                        "Не совпало число платежей",
                    )
                    coverage = number(row[side + "_profile_coverage"])
                    expected_coverage = (
                        Decimal(expected[key][side + "_known_amount"]) / total if total else None
                    )
                    require(
                        coverage == expected_coverage
                        if coverage is None or expected_coverage is None
                        else abs(coverage - expected_coverage) < Decimal("1e-12"),
                        "Неверное покрытие",
                    )
                    usable = (
                        total > 0 and expected[key][side + "_ambiguous_counterparty_amount"] == 0
                    )
                    require(
                        row[side + "_concentration_usable"] == str(usable),
                        "Неверная пригодность концентрации",
                    )
                    for metric in ("top1_share", "top3_share", "hhi"):
                        val = number(row[side + "_" + metric])
                        require(
                            val is None if not usable else val is not None and 0 <= val <= 1,
                            "Неверная маска/диапазон концентрации",
                        )
                require(
                    row["group_large_group_status"]
                    == groups[record.group_id]["large_group_status"],
                    "Не совпал групповой статус компании",
                )
                require(
                    row["currency"] == "RUB"
                    and row["revenue_year"] == "2025"
                    and row["payment_period_start"] == "2026-01-01"
                    and row["payment_period_end"] == "",
                    "Другой период/валюта компании",
                )
                files["company_features.csv"].row_count = no
                yield CompanyStats(
                    snapshot=snap,
                    company_id=key,
                    group_id=record.group_id,
                    group_status=row["group_large_group_status"],
                    values=nullable(row),
                )

        batches(CompanyStats, company_stats())
        require(seen == set(profiles), "В витрине отсутствуют профили")
        for side in ("in", "out"):
            name = "company_sector_exposure_" + side + ".csv"
            exposure_seen = set()

            def exposures(side=side, name=name, exposure_seen=exposure_seen):
                for no, row in rows(paths[name]):
                    key = (row["company_id"], side, row["counterparty_okved2"])
                    require(
                        key not in exposure_seen and row["direction"] == side,
                        "Повтор/неверное направление экспозиции",
                    )
                    exposure_seen.add(key)
                    amount = number(row["observed_amount"])
                    require(
                        key in sectors and amount == sectors[key], "Не совпала отраслевая сумма"
                    )
                    share = number(row["share_of_observed_amount"])
                    total = expected[key[0]][side + "_total"]
                    require(
                        share is not None and abs(share - amount / total) < Decimal("1e-12"),
                        "Не совпала отраслевая доля",
                    )
                    files[name].row_count = no
                    yield SectorExposure(
                        snapshot=snap,
                        company_id=key[0],
                        direction=side,
                        okved2=key[2],
                        amount=amount,
                        share=share,
                    )

            batches(SectorExposure, exposures())
            require(exposure_seen == {k for k in sectors if k[1] == side}, "Неполная экспозиция")
        # Защита от изменения файлов во время чтения.
        require(
            all(digest(paths[name]) == sha for name, sha in hashes.items()),
            "Исходники изменились во время загрузки",
        )
        for file in files.values():
            file.save(update_fields=["row_count"])
        snap.checks = {
            **payment_checks,
            "registry_ids": len(registry),
            "profiles": len(profiles),
            "groups": len(groups),
            "reconciled": True,
        }
        snap.ready = True
        snap.save(update_fields=["ready", "checks"])
        _activate(state, snap)
        return snap


def _activate(state, snapshot):
    """Совместимая таблица текущих профилей обновляется в той же транзакции."""
    if state.active_id == snapshot.pk:
        return
    raw = (
        RawCompany.objects.filter(source__snapshot=snapshot)
        .values_list("values", flat=True)
        .iterator(chunk_size=1000)
    )
    records, _ = without_ambiguous_ids(parse_companies(raw))
    records = [r for r in records if r.id != TECHNICAL_ID]
    companies = [
        Company(**{**asdict(r), "trade_countries": list(r.trade_countries)}) for r in records
    ]
    fields = [f.name for f in Company._meta.fields if not f.primary_key]
    Company.objects.bulk_create(
        companies, update_conflicts=True, unique_fields=["id"], update_fields=fields, batch_size=500
    )
    Company.objects.exclude(
        pk__in=CompanyStats.objects.filter(snapshot=snapshot).values("company_id")
    ).delete()
    # Предыдущий top-N не относится к новому срезу; агент читает полные экспозиции.
    Counterparty.objects.all().delete()
    state.active = snapshot
    state.save(update_fields=["active"])
