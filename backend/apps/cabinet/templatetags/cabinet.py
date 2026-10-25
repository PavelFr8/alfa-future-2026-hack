from django import template
from django.conf import settings

from apps.accounts.models import BankLogin, ClientAccount
from apps.quality.models import ExpertReview
from apps.summaries.models import Feedback, Summary

register = template.Library()


@register.simple_tag
def cabinet_overview() -> dict:
    """Цифры на главной кабинета: каждая — один подсчёт строк."""
    return {
        "summaries": Summary.objects.filter(result__isnull=False).count(),
        "clients": ClientAccount.objects.count(),
        "feedback": Feedback.objects.count(),
        "expert_reviews": ExpertReview.objects.count(),
        "bank_logins": BankLogin.objects.count(),
        "demo_bank_url": settings.PUBLIC_URL + "/sso/demo-bank/",
    }
