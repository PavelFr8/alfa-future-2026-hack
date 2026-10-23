from django.db import models


class Snapshot(models.Model):
    """Неизменяемый проверенный срез; fingerprint включает все исходники и версию расчёта."""

    id = models.CharField(primary_key=True, max_length=64)
    feature_version = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    ready = models.BooleanField(default=False)
    currency = models.CharField(max_length=3, default="RUB")
    revenue_year = models.PositiveIntegerField(default=2025)
    payment_period_start = models.DateField(default="2026-01-01")
    payment_period_end = models.DateField(null=True)
    profile_as_of = models.DateField(null=True)
    checks = models.JSONField(default=dict)


class DatasetState(models.Model):
    """Одна строка — атомарный указатель на активную версию."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    active = models.ForeignKey(Snapshot, null=True, on_delete=models.PROTECT)


class SourceFile(models.Model):
    snapshot = models.ForeignKey(Snapshot, on_delete=models.CASCADE, related_name="files")
    name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    row_count = models.BigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["snapshot", "name"], name="source_name")]


class RegistryEntry(models.Model):
    snapshot = models.ForeignKey(Snapshot, on_delete=models.CASCADE)
    external_id = models.CharField(max_length=32)
    status = models.CharField(
        max_length=16,
        choices=[
            ("profiled", "Профиль известен"),
            ("unprofiled", "Нет профиля"),
            ("technical", "Технический ID"),
        ],
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["snapshot", "external_id"], name="registry_snapshot_id")
        ]


class RawCompany(models.Model):
    source = models.ForeignKey(SourceFile, on_delete=models.CASCADE)
    row_no = models.PositiveIntegerField()
    external_id = models.CharField(max_length=32, db_index=True)
    values = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "row_no"], name="raw_company_row")]


class PersonLink(models.Model):
    """География относится к наблюдению связи; владение не предполагается."""

    source = models.ForeignKey(SourceFile, on_delete=models.CASCADE)
    row_no = models.PositiveIntegerField()
    person_id = models.CharField(max_length=32, db_index=True)
    company_id = models.CharField(max_length=32, db_index=True)
    values = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "row_no"], name="person_link_row")]
