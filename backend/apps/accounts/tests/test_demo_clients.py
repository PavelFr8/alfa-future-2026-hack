from io import StringIO

import pytest
from django.contrib.auth import authenticate
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.demo import create_demo_clients
from apps.accounts.models import ClientAccount, Role

pytestmark = pytest.mark.django_db


def test_demo_clients_cover_every_role_with_one_password():
    accounts = create_demo_clients("demo-password-2026")

    assert [account.user.username for account in accounts] == [
        "fashion",
        "pharma",
        "gold",
        "bakery",
        "machinery",
        "it",
    ]
    assert {account.role for account in accounts} == set(Role)
    assert all(account.is_demo for account in accounts)
    assert authenticate(username="gold", password="demo-password-2026") is not None


def test_creating_demo_clients_again_updates_them():
    create_demo_clients("first-password-1")
    create_demo_clients("second-password-2")

    assert ClientAccount.objects.count() == 6
    assert authenticate(username="bakery", password="second-password-2") is not None


def test_command_does_nothing_without_password(settings):
    settings.DEMO_CLIENT_PASSWORD = ""
    out = StringIO()

    call_command("create_demo_clients", stdout=out)

    assert ClientAccount.objects.count() == 0
    assert "DEMO_CLIENT_PASSWORD не задан" in out.getvalue()


def test_command_creates_clients_from_settings_password(settings):
    settings.DEMO_CLIENT_PASSWORD = "stand-password-7"
    out = StringIO()

    call_command("create_demo_clients", stdout=out)

    assert "fashion: Сеть магазинов одежды, Финансовый директор" in out.getvalue()
    assert authenticate(username="fashion", password="stand-password-7") is not None


def test_login_screen_lists_demo_clients_only_when_enabled(settings):
    create_demo_clients("demo-password-2026")
    settings.ACCOUNTS = {**settings.ACCOUNTS, "SHOW_DEMO_ACCOUNTS": False}
    hidden = APIClient().get("/api/v1/auth/demo-accounts/").json()

    settings.ACCOUNTS = {**settings.ACCOUNTS, "SHOW_DEMO_ACCOUNTS": True}
    shown = APIClient().get("/api/v1/auth/demo-accounts/").json()

    assert hidden == []
    assert shown[0] == {
        "login": "fashion",
        "name": "Анна Белова",
        "company_title": "Сеть магазинов одежды",
        "role_title": "Финансовый директор",
    }
    assert "password" not in str(shown)
