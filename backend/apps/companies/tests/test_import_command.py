import shutil
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.companies.importer import COMPANIES_FILE, PAYMENTS_FILE
from apps.companies.models import Company, Counterparty

FIXTURES = Path(__file__).parent / "fixtures"

pytestmark = pytest.mark.django_db


@pytest.fixture
def data_dir(tmp_path):
    shutil.copy(FIXTURES / "companies_sample.csv", tmp_path / COMPANIES_FILE)
    shutil.copy(FIXTURES / "payments_sample.csv", tmp_path / PAYMENTS_FILE)
    return tmp_path


def import_companies(**options) -> str:
    output = StringIO()
    call_command("import_companies", stdout=output, stderr=output, **options)
    return output.getvalue()


def test_import_loads_companies_and_their_largest_counterparties(data_dir):
    import_companies(data_dir=data_dir, top_counterparties=3)

    assert Company.objects.count() == 5
    company = Company.objects.get(pk="U_1")
    assert company.trade_countries == ["ГРУЗИЯ", "АЗЕРБАЙДЖАН"]
    assert company.revenue == 44_400_000_000
    suppliers = company.counterparties.filter(role="supplier")
    assert list(suppliers.values_list("counterparty_id", "okved_code")) == [
        ("U_4", "49.41.2"),
        ("U_999", ""),
        ("U_2", "41.20"),
    ]


def test_second_import_replaces_previous_data(data_dir):
    import_companies(data_dir=data_dir)
    Company.objects.filter(pk="U_1").update(region="Изменено вручную")

    import_companies(data_dir=data_dir)

    assert Company.objects.count() == 5
    assert Company.objects.get(pk="U_1").region == "Москва"


def test_if_empty_keeps_already_imported_companies(data_dir):
    import_companies(data_dir=data_dir)
    Company.objects.filter(pk="U_1").update(region="Изменено вручную")

    output = import_companies(data_dir=data_dir, if_empty=True)

    assert Company.objects.get(pk="U_1").region == "Изменено вручную"
    assert "уже загружены" in output


def test_missing_files_skip_import_without_error(tmp_path):
    output = import_companies(data_dir=tmp_path)

    assert Company.objects.count() == 0
    assert Counterparty.objects.count() == 0
    assert "импорт пропущен" in output


def test_import_without_payments_still_loads_companies(data_dir):
    (data_dir / PAYMENTS_FILE).unlink()

    import_companies(data_dir=data_dir)

    assert Company.objects.count() == 5
    assert Counterparty.objects.count() == 0


def test_ambiguous_company_ids_are_skipped_and_reported(data_dir):
    with (data_dir / COMPANIES_FILE).open("a", encoding="utf-8") as file:
        file.write("U_3;КОММ_ОРГ;;;;93.19;Деятельность в области спорта;;;;;;;;;;;;;;;;;\n")

    output = import_companies(data_dir=data_dir)

    assert Company.objects.count() == 4
    assert not Company.objects.filter(pk="U_3").exists()
    assert "U_3" in output
