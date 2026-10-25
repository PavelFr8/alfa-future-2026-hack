"""Страницы входа из интернет-банка: приём подписанной ссылки и демо-банк стенда."""

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import login
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from . import bank_sso
from .models import ClientAccount

logger = logging.getLogger(__name__)
MODULE_URL = "/app/"
DEMO_BANK = "демо-банк стенда"


def entry_url(token: str) -> str:
    """Адрес, по которому банк открывает модуль. PUBLIC_URL — если модуль на другом адресе."""
    return f"{settings.PUBLIC_URL}{reverse('sso:bank')}?{urlencode({'token': token})}"


@never_cache
@require_http_methods(["GET"])
def bank_entry(request):
    if not bank_sso.is_enabled():
        raise Http404("Вход из банка не настроен.")
    try:
        account = bank_sso.enter(bank_sso.read_link(request.GET.get("token", "")))
    except bank_sso.InvalidLink as error:
        return render(request, "accounts/bank_link_error.html", {"reason": str(error)}, status=403)
    login(request, account.user, backend="django.contrib.auth.backends.ModelBackend")
    logger.info(
        "Вход из банка: %s, компания %s, роль %s",
        account.user.get_username(),
        account.company_id,
        account.role,
    )
    return redirect(MODULE_URL)


@never_cache
@require_http_methods(["GET", "POST"])
def demo_bank(request):
    """Имитация интернет-банка: в настоящем банке клиент уже вошёл, и выбирать не нужно."""
    if not (settings.BANK_DEMO_ENABLED and bank_sso.is_enabled()):
        # Без демо-банка кнопка «Анализ бизнеса» на лендинге ведёт к обычному входу.
        return redirect(MODULE_URL)
    clients = ClientAccount.objects.filter(is_demo=True).select_related("user")
    if request.method == "POST":
        account = get_object_or_404(clients, user__username=request.POST.get("client", ""))
        return redirect(entry_url(bank_sso.sign_link(account, issued_by=DEMO_BANK)))
    return render(
        request,
        "accounts/demo_bank.html",
        {
            "clients": clients.order_by("company_title"),
            "minutes": int(bank_sso.LINK_LIFETIME.total_seconds() // 60),
        },
    )
