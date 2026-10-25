from dataclasses import asdict

from rest_framework import serializers

from apps.companies.models import Company
from apps.companies.services import business_scale, industry_position
from apps.news.domain.catalog import describe_reason

from .models import ClientAccount


def describe_account(account: ClientAccount) -> dict:
    """Кто вошёл и про какую компанию будет сводка. Компании может ещё не быть в базе:
    данные кейса импортирует worker после старта."""
    company = Company.objects.filter(pk=account.company_id).first()
    position = industry_position(company) if company else None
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
            "scale": asdict(business_scale(company)) if company else None,
            "position": asdict(position) if position else None,
            "loaded": company is not None,
        },
    }


class UserSerializer(serializers.Serializer):
    login = serializers.CharField()
    name = serializers.CharField()


class RoleSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()


class BusinessScaleSerializer(serializers.Serializer):
    group_revenue = serializers.IntegerField(allow_null=True, help_text="Известная выручка группы")
    group_members = serializers.IntegerField()
    group_is_large = serializers.BooleanField(
        allow_null=True, help_text="Выручка группы выше 15 млрд ₽; null — известна не у всех"
    )
    revenue = serializers.IntegerField(allow_null=True, help_text="Собственная выручка компании")
    share_of_group = serializers.FloatField(allow_null=True)


class IndustryPositionSerializer(serializers.Serializer):
    okved_code = serializers.CharField(help_text="Уровень ОКВЭД, по которому сравнивали")
    companies = serializers.IntegerField(help_text="Компаний с известной выручкой")
    rank = serializers.IntegerField(help_text="Место по выручке, 1 — крупнейшая")
    share = serializers.FloatField(help_text="Доля в их суммарной выручке")


class ClientCompanySerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    industry = serializers.CharField()
    okved_code = serializers.CharField()
    region = serializers.CharField()
    city = serializers.CharField()
    scale = BusinessScaleSerializer(allow_null=True)
    position = IndustryPositionSerializer(
        allow_null=True, help_text="Положение среди компаний той же отрасли в данных кейса"
    )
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
