from django.conf import settings
from django.contrib import admin

from .models import ExpertReview

# На главной админки — вход в мониторинг качества.
admin.site.index_template = "quality/admin_index.html"
admin.site.site_header = "Анализ бизнеса · кабинет сотрудника банка"
admin.site.site_title = "Анализ бизнеса"
admin.site.index_title = "Сводки, клиенты и качество"
# «Открыть сайт» ведёт в модуль, даже если админка на своём поддомене.
admin.site.site_url = settings.PUBLIC_URL + "/"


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
