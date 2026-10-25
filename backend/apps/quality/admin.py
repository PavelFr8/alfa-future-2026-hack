from django.contrib import admin

from .models import ExpertReview

# На главной админки — вход в мониторинг качества.
admin.site.index_template = "quality/admin_index.html"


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
