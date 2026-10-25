from django.db import models


class PaymentObservation(models.Model):
    """Строка агрегированной выгрузки, включая совпадения и самопереводы."""

    source = models.ForeignKey("datasets.SourceFile", on_delete=models.CASCADE)
    snapshot = models.ForeignKey("datasets.Snapshot", on_delete=models.CASCADE)
    row_no = models.PositiveIntegerField()
    payer_id = models.CharField(max_length=32)
    beneficiary_id = models.CharField(max_length=32)
    amount = models.DecimalField(max_digits=24, decimal_places=2)
    count = models.BigIntegerField()
    values = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "row_no"], name="payment_row")]
        indexes = [
            models.Index(fields=["snapshot", "payer_id"]),
            models.Index(fields=["snapshot", "beneficiary_id"]),
        ]


class CompanyStats(models.Model):
    snapshot = models.ForeignKey("datasets.Snapshot", on_delete=models.CASCADE)
    company_id = models.CharField(max_length=32)
    group_id = models.CharField(max_length=64)
    group_status = models.CharField(max_length=48)
    # Decimal-значения хранятся строками; JSON не вносит потерь через float.
    values = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["snapshot", "company_id"], name="company_stats_snapshot"
            )
        ]
        indexes = [models.Index(fields=["snapshot", "group_status"])]


class GroupStats(models.Model):
    snapshot = models.ForeignKey("datasets.Snapshot", on_delete=models.CASCADE)
    group_id = models.CharField(max_length=64)
    status = models.CharField(max_length=48)
    values = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["snapshot", "group_id"], name="group_stats_snapshot")
        ]


class SectorExposure(models.Model):
    snapshot = models.ForeignKey("datasets.Snapshot", on_delete=models.CASCADE)
    company_id = models.CharField(max_length=32)
    direction = models.CharField(max_length=3, choices=[("in", "Входящие"), ("out", "Исходящие")])
    okved2 = models.CharField(max_length=32)
    amount = models.DecimalField(max_digits=24, decimal_places=2)
    share = models.DecimalField(max_digits=22, decimal_places=20)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["snapshot", "company_id", "direction", "okved2"], name="sector_exposure_key"
            )
        ]
