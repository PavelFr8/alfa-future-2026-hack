"""Сотрудник банка в админке: видит всё, заводит клиентов и оценивает сводки, но не удаляет."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import transaction

EXPERT_GROUP = "Эксперты банка"
# (приложение, модель): что сотрудник видит в админке.
VISIBLE = [
    ("accounts", "clientaccount"),
    ("accounts", "banklogin"),
    ("companies", "company"),
    ("companies", "counterparty"),
    ("news", "topic"),
    ("news", "article"),
    ("news", "toolcall"),
    ("summaries", "summary"),
    ("summaries", "message"),
    ("summaries", "run"),
    ("summaries", "runevent"),
    ("summaries", "feedback"),
    ("quality", "expertreview"),
]
# Что сотрудник заводит и правит: клиентов и свои экспертные оценки.
EDITABLE = [("accounts", "clientaccount"), ("quality", "expertreview")]


class ClientLogin(ValueError):
    """Логин уже у клиента: сотрудником его не делаем."""


def expert_permissions() -> list[Permission]:
    wanted = {(app, f"view_{model}") for app, model in VISIBLE}
    wanted |= {
        (app, f"{action}_{model}") for app, model in EDITABLE for action in ("add", "change")
    }
    permissions = Permission.objects.select_related("content_type").filter(
        content_type__app_label__in={app for app, _ in wanted},
        codename__in={codename for _, codename in wanted},
    )
    return [p for p in permissions if (p.content_type.app_label, p.codename) in wanted]


def save_expert(login: str, password: str):
    """Создаёт сотрудника в группе экспертов или обновляет ему пароль и права."""
    with transaction.atomic():
        group, _ = Group.objects.get_or_create(name=EXPERT_GROUP)
        group.permissions.set(expert_permissions())
        # Права — только из группы: новый эксперт не суперпользователь.
        user, _ = get_user_model().objects.get_or_create(username=login)
        if hasattr(user, "client"):
            raise ClientLogin(f"Логин {login} принадлежит клиенту")
        user.is_staff = True
        user.set_password(password)
        user.save()
        user.groups.add(group)
    return user
