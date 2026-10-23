from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.news.application.search import CompanyNotFound, SearchQuery
from apps.news.container import get_parser

from .authentication import issue_token, token_lifetime
from .models import ClientAccount
from .permissions import IsClient
from .serializers import (
    AccountSerializer,
    DemoAccountSerializer,
    LoginSerializer,
    SessionSerializer,
    TokenSerializer,
    TrackedTopicSerializer,
    describe_account,
)


@method_decorator(ensure_csrf_cookie, name="get")
class SessionView(APIView):
    """Кто сейчас вошёл. Заодно ставит cookie csrftoken: без неё фронт не отправит вход."""

    permission_classes = [AllowAny]

    @extend_schema(responses={200: SessionSerializer})
    def get(self, request):
        account = getattr(request.user, "client", None)
        data = {
            "authenticated": account is not None,
            "account": describe_account(account) if account else None,
        }
        return Response(SessionSerializer(data).data)


# DRF не проверяет CSRF у анонимов, а вход делают именно они — проверяем сами.
@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    """Вход по логину и паролю. Пускает только пользователей, привязанных к компании."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    @extend_schema(request=LoginSerializer, responses={200: AccountSerializer})
    def post(self, request):
        form = LoginSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=form.validated_data["username"],
            password=form.validated_data["password"],
        )
        if user is None:
            # Одна и та же ошибка для неверного логина и пароля: не подсказываем, что есть.
            return Response(
                {"detail": "Неверный логин или пароль."}, status=status.HTTP_400_BAD_REQUEST
            )
        account = getattr(user, "client", None)
        if account is None:
            return Response(
                {"detail": "Эта учётная запись не привязана к компании."},
                status=status.HTTP_403_FORBIDDEN,
            )
        login(request, user)
        return Response(AccountSerializer(describe_account(account)).data)


class LogoutView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TokenView(APIView):
    """Краткоживущий токен для входа без cookie: приложение банка, WebView, iframe."""

    permission_classes = [IsAuthenticated, IsClient]

    @extend_schema(request=None, responses={200: TokenSerializer})
    def post(self, request):
        data = {
            "access_token": issue_token(request.user),
            "token_type": "Bearer",
            "expires_in": int(token_lifetime().total_seconds()),
        }
        return Response(TokenSerializer(data).data)


class DemoAccountsView(APIView):
    """Демо-клиенты для экрана входа. Без пароля; на стенде список можно выключить."""

    permission_classes = [AllowAny]

    @extend_schema(responses={200: DemoAccountSerializer(many=True)})
    def get(self, request):
        if not settings.ACCOUNTS["SHOW_DEMO_ACCOUNTS"]:
            return Response([])
        accounts = ClientAccount.objects.filter(is_demo=True).select_related("user").order_by("pk")
        return Response(DemoAccountSerializer(accounts, many=True).data)


class MeView(APIView):
    """Пользователь, его роль и компания, про которую готовятся сводки."""

    permission_classes = [IsAuthenticated, IsClient]

    @extend_schema(responses={200: AccountSerializer})
    def get(self, request):
        return Response(AccountSerializer(describe_account(request.user.client)).data)


class MyTopicsView(APIView):
    """Темы, которые отслеживаются для компании клиента, и почему каждая из них выбрана."""

    permission_classes = [IsAuthenticated, IsClient]

    @extend_schema(responses={200: TrackedTopicSerializer(many=True)})
    def get(self, request):
        search = get_parser().search
        try:
            matches = search.resolve_topics(SearchQuery(company_id=request.user.client.company_id))
        except CompanyNotFound:
            return Response(
                {"detail": "Данные компании ещё загружаются."}, status=status.HTTP_409_CONFLICT
            )
        return Response(TrackedTopicSerializer(search.topic_states(matches), many=True).data)
