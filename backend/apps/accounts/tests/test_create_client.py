import re
from io import StringIO

import pytest
from django.contrib.auth import authenticate
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import ClientAccount, Role
from apps.companies.services import get_profile

pytestmark = pytest.mark.django_db


def create_client(*args: str) -> str:
    out = StringIO()
    call_command("create_client", *args, stdout=out)
    return out.getvalue()


def test_any_company_from_the_dataset_gets_a_client_with_a_one_time_password(sample_companies):
    output = create_client(
        "drinks-cfo", "--company", "U_1", "--role", "cfo", "--name", "Анна Белова"
    )

    account = ClientAccount.objects.get(user__username="drinks-cfo")
    password = re.search(r"Пароль \(показывается один раз\): (\S+)", output).group(1)
    assert account.company_id == "U_1"
    assert account.role == Role.CFO
    assert not account.is_demo
    assert account.user.get_full_name() == "Анна Белова"
    assert authenticate(username="drinks-cfo", password=password) is not None


def test_company_title_defaults_to_its_line_of_business(sample_companies):
    create_client("drinks", "--company", "U_1", "--role", "ceo")

    account = ClientAccount.objects.get(user__username="drinks")
    assert account.company_title == get_profile("U_1").okved_name


def test_unknown_company_is_refused(sample_companies):
    with pytest.raises(CommandError, match="U_404"):
        create_client("ghost", "--company", "U_404", "--role", "ceo")


def test_staff_login_is_never_turned_into_a_client(sample_companies, django_user_model):
    django_user_model.objects.create_superuser(username="admin", password="x" * 12)

    with pytest.raises(CommandError, match="сотрудник"):
        create_client("admin", "--company", "U_1", "--role", "ceo")

    assert authenticate(username="admin", password="x" * 12) is not None
    assert not ClientAccount.objects.exists()
