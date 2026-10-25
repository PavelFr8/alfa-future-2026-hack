"""Вход из интернет-банка по подписанной ссылке: клиент уже вошёл в банк, второй пароль не нужен.

Банк выпускает JWT (HS256) с общим секретом BANK_SSO_SECRET и открывает модуль по адресу
/sso/bank/?token=… Внутри — кто клиент в банке, его компания и роль. Модуль берёт их из
ссылки, а не из запроса, заводит или обновляет клиента и пускает его. Ссылка живёт пять
минут и срабатывает один раз.
"""

import secrets
from datetime import timedelta

import jwt
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.companies.services import get_profile

from .models import BankLogin, ClientAccount, Role

ISSUER = "alfa-bank"
AUDIENCE = "news-analytics"
LINK_LIFETIME = timedelta(minutes=5)
# Часы банка и модуля могут расходиться на несколько секунд.
CLOCK_SKEW_SECONDS = 30
REQUIRED_CLAIMS = ["iss", "aud", "sub", "iat", "exp", "jti", "company_id", "role"]


class InvalidLink(Exception):
    """Ссылка не пускает: подпись, срок, повтор или данные клиента не те."""


def is_enabled() -> bool:
    return bool(settings.BANK_SSO_SECRET)


def sign_link(account: ClientAccount, *, issued_by: str) -> str:
    """Подписывает ссылку за банк: так делают демо-банк стенда и кнопка в админке."""
    now = timezone.now()
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": account.user.get_username(),
        "iat": now,
        "exp": now + LINK_LIFETIME,
        "jti": secrets.token_urlsafe(16),
        "company_id": account.company_id,
        "company_title": account.company_title,
        "role": account.role,
        "name": account.user.get_full_name(),
        # RFC 8693: кто действует вместо банка.
        "act": {"sub": issued_by},
    }
    return jwt.encode(claims, settings.BANK_SSO_SECRET, algorithm="HS256")


def read_link(token: str) -> dict:
    try:
        claims = jwt.decode(
            token,
            settings.BANK_SSO_SECRET,
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=ISSUER,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError:
        raise InvalidLink("Ссылка устарела: она действует пять минут.") from None
    except jwt.PyJWTError:
        raise InvalidLink("Ссылка повреждена или подписана не банком.") from None
    # Иначе банк мог бы выдать вечную ссылку, и её утечка открывала бы вход надолго.
    if claims["exp"] - claims["iat"] > LINK_LIFETIME.total_seconds():
        raise InvalidLink("Ссылка выдана дольше чем на пять минут.")
    if claims["role"] not in Role.values:
        raise InvalidLink("В ссылке неизвестная роль клиента.")
    # Номер клиента в банке становится логином в модуле, а логин не длиннее 150 символов.
    if not 0 < len(claims["sub"]) <= 150:
        raise InvalidLink("В ссылке некорректный номер клиента.")
    return claims


def enter(claims: dict) -> ClientAccount:
    """Заводит или обновляет клиента по данным ссылки и отмечает ссылку использованной."""
    profile = get_profile(claims["company_id"])
    if profile is None:
        raise InvalidLink(f"Компании {claims['company_id']} нет в данных модуля.")
    first_name, _, last_name = claims.get("name", "").partition(" ")
    with transaction.atomic():
        user, created = get_user_model().objects.get_or_create(username=claims["sub"])
        if user.is_staff:
            raise InvalidLink("Ссылка ведёт на учётку сотрудника банка.")
        if created:
            # Клиент из банка входит только по ссылке: пароля в модуле у него нет.
            user.set_unusable_password()
            user.first_name, user.last_name = first_name, last_name
            user.save()
        # Банк знает компанию и роль лучше модуля, поэтому они обновляются при каждом входе.
        account, _ = ClientAccount.objects.update_or_create(
            user=user,
            defaults={
                "company_id": claims["company_id"],
                "company_title": claims.get("company_title") or profile.okved_name,
                "role": claims["role"],
            },
        )
        try:
            BankLogin.objects.create(
                jti=claims["jti"],
                user=user,
                company_id=claims["company_id"],
                role=claims["role"],
                issued_by=claims.get("act", {}).get("sub", ""),
            )
        except IntegrityError:
            raise InvalidLink(
                "По этой ссылке уже входили. Откройте модуль из банка заново."
            ) from None
    return account
