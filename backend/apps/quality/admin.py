from django.contrib import admin

from .models import ExpertReview


@admin.register(ExpertReview)
class ExpertReviewAdmin(admin.ModelAdmin):
    list_display = [
        "summary",
        "reviewer",
        "score",
        "facts_correct",
        "relevant",
        "actionable",
        "bank_view_correct",
        "updated_at",
    ]
    list_filter = ["score", "facts_correct", "relevant", "actionable"]
    search_fields = ["summary__pk", "reviewer__username", "comment"]
    raw_id_fields = ["summary", "reviewer"]
