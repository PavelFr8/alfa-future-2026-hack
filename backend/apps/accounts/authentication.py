"""Вход по краткоживущему токену — для приложения банка, WebView и встраивания в iframe.

Хост банка получает токен для своего пользователя и передаёт его модулю. Модуль шлёт его
в заголовке Authorization: Bearer, cookie при этом не нужны.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import authentication, exceptions

SALT = "accounts.access-token"


def token_lifetime() -> timedelta:
    return timedelta(minutes=settings.ACCOUNTS["TOKEN_TTL_MINUTES"])


def issue_token(user) -> str:
    return signing.dumps({"user": user.pk}, salt=SALT)


class BearerTokenAuthentication(authentication.BaseAuthentication):
    keyword = "Bearer"

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).decode(errors="replace")
        keyword, _, token = header.partition(" ")
        if keyword != self.keyword or not token:
            return None
        try:
            payload = signing.loads(token, salt=SALT, max_age=token_lifetime())
        except signing.SignatureExpired:
            raise exceptions.AuthenticationFailed("Срок действия токена истёк.") from None
        except signing.BadSignature:
            raise exceptions.AuthenticationFailed("Неверный токен.") from None
        user = get_user_model().objects.filter(pk=payload.get("user"), is_active=True).first()
        if user is None:
            raise exceptions.AuthenticationFailed("Пользователь не найден.")
        return user, token

    def authenticate_header(self, request) -> str:
        # Благодаря заголовку DRF отвечает неавторизованным 401, а не 403: фронт по 401
        # понимает, что нужно показать вход.
        return self.keyword


class BearerTokenScheme(OpenApiAuthenticationExtension):
    """Описание входа по токену для Swagger."""

    target_class = BearerTokenAuthentication
    name = "bearerAuth"

    def get_security_definition(self, auto_schema) -> dict:
        return {
            "type": "http",
            "scheme": "bearer",
            "description": "Токен из POST /api/v1/auth/token/, живёт час.",
        }
