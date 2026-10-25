from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.summaries.models import Summary


class ExpertReview(models.Model):
    """Выборочная проверка сводки экспертом банка.

    Метрики из отчёта агента показывают, что выводы опираются на источники, но не то, верны
    ли они по существу. Это видит только человек, поэтому часть сводок читают эксперты.
    """

    summary = models.ForeignKey(Summary, on_delete=models.CASCADE, related_name="expert_reviews")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="expert_reviews"
    )
    facts_correct = models.BooleanField("факты и цифры совпадают с источниками")
    relevant = models.BooleanField("события важны для этой компании")
    actionable = models.BooleanField("выводы и шаги применимы в работе")
    bank_view_correct = models.BooleanField(
        "позиция банка передана верно",
        null=True,
        blank=True,
        help_text="Пусто, если позиции банка в сводке нет.",
    )
    score = models.PositiveSmallIntegerField(
        "общая оценка", validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.TextField("что исправить", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["summary", "reviewer"], name="unique_expert_review")
        ]
        verbose_name = "оценка эксперта"
        verbose_name_plural = "оценки экспертов"

    def __str__(self) -> str:
        return f"{self.summary_id}: {self.score}/5"
