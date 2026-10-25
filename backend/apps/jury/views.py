"""Страница для жюри: критерии кейса, где каждый виден, и готовые сводки для проверки."""

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render

from apps.accounts import bank_sso
from apps.accounts.models import ClientAccount
from apps.summaries.models import Summary

from .criteria import criteria

READY_SHOWN = 8


@staff_member_required
def case_check(request):
    module = settings.PUBLIC_URL
    ready = (
        Summary.objects.filter(result__isnull=False, user__client__isnull=False)
        .select_related("user__client")
        .order_by("-created_at")[:READY_SHOWN]
    )
    return render(
        request,
        "jury/case.html",
        {
            **admin.site.each_context(request),
            "title": "Проверка решения по кейсу",
            "criteria": criteria(module),
            "module_url": module + "/app/",
            "demo_bank_url": module + "/sso/demo-bank/",
            "bank_entry_enabled": bank_sso.is_enabled(),
            "separate_hosts": bool(module),
            "demo_clients": ClientAccount.objects.filter(is_demo=True).select_related("user"),
            "ready": ready,
            "events_for_agent": settings.SUMMARY_EVENTS_FOR_AGENT,
        },
    )
