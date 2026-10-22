from rest_framework import serializers

from apps.companies.models import Company
from apps.news.domain.catalog import describe_reason

from .models import ClientAccount


def describe_account(account: ClientAccount) -> dict:
    """Кто вошёл и про какую компанию будет сводка. Компании может ещё не быть в базе:
    данные кейса импортирует worker после старта."""
    company = Company.objects.filter(pk=account.company_id).first()
    user = account.user
    return {
        "user": {
            "login": user.get_username(),
            "name": user.get_full_name() or user.get_username(),
        },
        "role": {"id": account.role, "title": account.get_role_display()},
        "company": {
            "id": account.company_id,
            "title": account.company_title,
            "industry": company.okved_name if company else "",
            "okved_code": company.okved_code if company else "",
            "region": company.region if company else "",
            "city": company.city if company else "",
            "is_large": company.is_large if company else False,
            "loaded": company is not None,
        },
    }


class UserSerializer(serializers.Serializer):
    login = serializers.CharField()
    name = serializers.CharField()


class RoleSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()


class ClientCompanySerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    industry = serializers.CharField()
    okved_code = serializers.CharField()
    region = serializers.CharField()
    city = serializers.CharField()
    is_large = serializers.BooleanField()
    loaded = serializers.BooleanField(help_text="Есть ли компания в загруженном датасете")


class AccountSerializer(serializers.Serializer):
    user = UserSerializer()
    role = RoleSerializer()
    company = ClientCompanySerializer()


class SessionSerializer(serializers.Serializer):
    authenticated = serializers.BooleanField()
    account = AccountSerializer(allow_null=True)


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class TokenSerializer(serializers.Serializer):
    access_token = serializers.CharField()
    token_type = serializers.CharField()
    expires_in = serializers.IntegerField(
        help_text="Через сколько секунд токен перестанет работать"
    )


class DemoAccountSerializer(serializers.Serializer):
    login = serializers.CharField(source="user.username")
    name = serializers.CharField(source="user.get_full_name")
    company_title = serializers.CharField()
    role_title = serializers.CharField(source="get_role_display")


class TrackedTopicSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    kind = serializers.CharField()
    weight = serializers.FloatField()
    reasons = serializers.SerializerMethodField()
    freshness = serializers.CharField()
    fetched_at = serializers.DateTimeField(allow_null=True)

    def get_reasons(self, state) -> list[str]:
        return [describe_reason(reason) for reason in state.matched_by]
