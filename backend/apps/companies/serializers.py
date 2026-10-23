from rest_framework import serializers

from .models import Company, Counterparty


class CompanySerializer(serializers.ModelSerializer):
    is_large = serializers.BooleanField(read_only=True)
    is_large_company = serializers.SerializerMethodField()

    def get_is_large_company(self, obj) -> bool | None:
        return obj.is_large if obj.revenue is not None else None

    is_large_group = serializers.SerializerMethodField()

    def get_is_large_group(self, obj) -> bool | None:
        status = getattr(obj, "group_status", "unknown_missing_data")
        if status == "confirmed_large":
            return True
        if status == "below_threshold_on_provided_members":
            return False
        return None

    group_status = serializers.CharField(read_only=True, default="unknown_missing_data")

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
            "is_large_company",
            "is_large_group",
            "group_status",
            "client_type",
            "has_foreign_trade",
            "trade_countries",
            "group_id",
        ]


class ProductsSerializer(serializers.Serializer):
    rko = serializers.BooleanField(allow_null=True, source="has_rko")
    guarantee = serializers.BooleanField(allow_null=True, source="has_guarantee")
    credit = serializers.BooleanField(allow_null=True, source="has_credit")
    leasing = serializers.BooleanField(allow_null=True, source="has_leasing")
    deposit = serializers.BooleanField(allow_null=True, source="has_deposit")
    salary_project = serializers.BooleanField(allow_null=True, source="has_salary_project")
    factoring = serializers.BooleanField(allow_null=True, source="has_factoring")


class CounterpartySerializer(serializers.ModelSerializer):
    class Meta:
        model = Counterparty
        fields = ["counterparty_id", "role", "amount", "payments", "okved_code", "okved_name"]


class CompanyDetailSerializer(CompanySerializer):
    products = ProductsSerializer(source="*", read_only=True)
    counterparties = serializers.SerializerMethodField()

    def get_counterparties(self, obj) -> list[dict]:
        from apps.datasets.context import active_snapshot
        from apps.payments.services import snapshot_counterparties

        snapshot = active_snapshot()
        links = snapshot_counterparties(obj.pk, snapshot) if snapshot else obj.counterparties.all()
        return CounterpartySerializer(links, many=True).data

    class Meta(CompanySerializer.Meta):
        fields = [
            *CompanySerializer.Meta.fields,
            "revenue_raw",
            "ownership",
            "age_years",
            "eco_stage",
            "workers_fns",
            "workers_spark",
            "key_owner_mark",
            "products",
            "counterparties",
        ]


class CompanyContextSerializer(serializers.Serializer):
    id = serializers.CharField()
    group_id = serializers.CharField(allow_blank=True)
    snapshot_id = serializers.CharField(allow_null=True)
    is_large_company = serializers.BooleanField(allow_null=True)
    is_large_group = serializers.BooleanField(allow_null=True)
    group_status = serializers.CharField()
    okved_code = serializers.CharField(allow_blank=True)
    okved_name = serializers.CharField(allow_blank=True)
    region = serializers.CharField(allow_blank=True)
    revenue = serializers.IntegerField(allow_null=True)
    workers = serializers.CharField(allow_blank=True)
    has_credit = serializers.BooleanField(allow_null=True)
    has_leasing = serializers.BooleanField(allow_null=True)
    has_factoring = serializers.BooleanField(allow_null=True)
    has_deposit = serializers.BooleanField(allow_null=True)
    has_salary_project = serializers.BooleanField(allow_null=True)
    has_foreign_trade = serializers.BooleanField(allow_null=True)
    trade_countries = serializers.ListField(child=serializers.CharField())
    counterparties = serializers.JSONField()
    counterparty_limit_per_direction = serializers.IntegerField()
    data_quality = serializers.JSONField()
    provenance = serializers.JSONField()
    payment_stats = serializers.JSONField(required=False)
    payment_activity_status = serializers.CharField(required=False)
    group_stats = serializers.JSONField(required=False)
    period = serializers.JSONField(required=False)
    unavailable_fields = serializers.DictField(child=serializers.CharField())
    sector_exposure = serializers.JSONField()
    company_evidence = serializers.JSONField()
    limitations = serializers.ListField(child=serializers.CharField())
