from rest_framework import serializers

from .models import Company, Counterparty


class CompanySerializer(serializers.ModelSerializer):
    is_large = serializers.BooleanField(read_only=True)

    class Meta:
        model = Company
        fields = [
            "id",
            "okved_code",
            "okved_name",
            "region",
            "city",
            "revenue",
            "is_large",
            "client_type",
            "has_foreign_trade",
            "trade_countries",
            "group_id",
        ]


class ProductsSerializer(serializers.Serializer):
    rko = serializers.BooleanField(source="has_rko")
    guarantee = serializers.BooleanField(source="has_guarantee")
    credit = serializers.BooleanField(source="has_credit")
    leasing = serializers.BooleanField(source="has_leasing")
    deposit = serializers.BooleanField(source="has_deposit")
    salary_project = serializers.BooleanField(source="has_salary_project")
    factoring = serializers.BooleanField(source="has_factoring")


class CounterpartySerializer(serializers.ModelSerializer):
    class Meta:
        model = Counterparty
        fields = ["counterparty_id", "role", "amount", "payments", "okved_code", "okved_name"]


class CompanyDetailSerializer(CompanySerializer):
    products = ProductsSerializer(source="*", read_only=True)
    counterparties = CounterpartySerializer(many=True, read_only=True)

    class Meta(CompanySerializer.Meta):
        fields = [
            *CompanySerializer.Meta.fields,
            "ownership",
            "age_years",
            "eco_stage",
            "workers_fns",
            "workers_spark",
            "key_owner_mark",
            "products",
            "counterparties",
        ]
