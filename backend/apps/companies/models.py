from django.db import models

from .domain import CounterpartyRole, is_large_business


class Company(models.Model):
    """Юрлицо из df_Uid_data_hack.csv. Имена полей CSV — в verbose_name."""

    id = models.CharField("SYNTHETIC_U", primary_key=True, max_length=32)
    org_type = models.CharField("ORG_TYPE", max_length=32, blank=True)
    ownership = models.CharField("OKFS_NAME", max_length=255, blank=True)
    age_years = models.CharField("COMPANY_AGE_YEARS_GRADATION", max_length=16, blank=True)
    eco_stage = models.CharField("ECO_MARK_LABEL", max_length=64, blank=True)
    okved_code = models.CharField("MAINOKVED_CODE", max_length=16, db_index=True)
    okved_name = models.TextField("MAINOKVED_NAME", blank=True)
    key_owner_mark = models.BooleanField("NEGATIVEMARK", null=True, default=None)
    workers_fns = models.CharField("AMOUNT_WORKERS_FNS_GRADATION", max_length=32, blank=True)
    workers_spark = models.CharField("AMOUNT_WORKERS_SPARK_GRADATION", max_length=32, blank=True)
    client_type = models.CharField("CL_TYPE", max_length=32, blank=True)
    has_rko = models.BooleanField("CL_PRODUCT_RKO_MARK", null=True, default=None)
    has_guarantee = models.BooleanField("CL_PRODUCT_GAR_MARK", null=True, default=None)
    has_credit = models.BooleanField("CL_PRODUCT_LOA_MARK", null=True, default=None)
    has_leasing = models.BooleanField("CL_PRODUCT_LEA_MARK", null=True, default=None)
    has_deposit = models.BooleanField("CL_PRODUCT_DEP_MARK", null=True, default=None)
    has_salary_project = models.BooleanField("CL_PRODUCT_ZPP_MARK", null=True, default=None)
    has_foreign_trade = models.BooleanField("FTS_FLAG", null=True, default=None)
    trade_countries = models.JSONField("FTS_COUNTRY_NAME", default=list, blank=True)
    has_factoring = models.BooleanField("FACTORING_MARK", null=True, default=None)
    revenue = models.BigIntegerField("REVENUE_COMPANY", null=True, blank=True, db_index=True)
    revenue_raw = models.BigIntegerField(null=True, blank=True)
    group_id = models.CharField("GROUP_ID", max_length=64, blank=True, db_index=True)
    city = models.CharField("CITY", max_length=128, blank=True)
    region = models.CharField("REGION", max_length=128, blank=True, db_index=True)

    class Meta:
        ordering = [models.F("revenue").desc(nulls_last=True), "id"]
        verbose_name = "компания"
        verbose_name_plural = "компании"

    def __str__(self) -> str:
        return f"{self.id} — {self.okved_name}"

    @property
    def is_large(self) -> bool:
        return is_large_business(self.revenue)


class Counterparty(models.Model):
    """Крупный получатель или плательщик компании по данным df_Uid_payment_hack.csv."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="counterparties")
    counterparty_id = models.CharField(max_length=32)
    role = models.CharField(max_length=16, choices=[(role, role) for role in CounterpartyRole])
    amount = models.BigIntegerField()
    payments = models.PositiveIntegerField(default=0)
    # Копия ОКВЭД контрагента, если он есть в выгрузке компаний.
    okved_code = models.CharField(max_length=16, blank=True)
    okved_name = models.TextField(blank=True)

    class Meta:
        ordering = ["company", "role", "-amount"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "counterparty_id", "role"], name="unique_counterparty_role"
            )
        ]
        verbose_name = "контрагент"
        verbose_name_plural = "контрагенты"

    def __str__(self) -> str:
        return f"{self.company_id} → {self.counterparty_id} ({self.role})"
