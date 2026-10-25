import uuid

from django.contrib import admin, messages
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils.html import format_html

from apps.summaries.container import get_runner
from apps.summaries.models import Run

from . import bank_sso
from .bank_views import entry_url
from .forms import ClientCreationForm
from .models import BankLogin, ClientAccount

# Сводка — около 9 минут и 7 ₽ на шлюзе; больше шести за раз легко съедят дневной лимит ключа.
MAX_PREPARED = 6


@admin.register(ClientAccount)
class ClientAccountAdmin(admin.ModelAdmin):
    list_display = ["username", "company_title", "company_link", "role", "is_demo"]
    list_select_related = ["user"]
    list_filter = ["role", "is_demo"]
    search_fields = ["user__username", "company_title", "company_id"]
    actions = ["prepare_summaries"]

    class Media:
        css = {"all": ["accounts/admin.css"]}

    @admin.display(description="компания", ordering="company_id")
    def company_link(self, account):
        url = reverse("admin:companies_company_change", args=[account.company_id])
        return format_html('<a href="{}">{}</a>', url, account.company_id)

    @admin.display(description="логин", ordering="user__username")
    def username(self, account):
        return account.user.get_username()

    def get_action_choices(
        self, request, default_choices=None, action_location=admin.ActionLocation.CHANGE_LIST
    ):
        # Своя пустая строка: стандартная в Django 6.1 ещё не переведена на русский.
        return super().get_action_choices(
            request, default_choices or [("", "Выберите действие")], action_location
        )

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = ClientCreationForm
        return super().get_form(request, obj, **kwargs)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ["login", "password", "first_name", "last_name", *ClientCreationForm.Meta.fields]
        return ["username", "company_id", "company_title", "role", "is_demo"]

    def get_readonly_fields(self, request, obj=None):
        # Учётку для входа меняют только вместе с клиентом, а не подменяют у существующего.
        return ["username"] if obj else []

    def save_model(self, request, obj, form, change):
        if not change:
            obj.user = form.create_user()
        super().save_model(request, obj, form, change)

    def response_add(self, request, obj, post_url_continue=None):
        # Со страницы клиента его можно сразу открыть в модуле.
        response = super().response_add(request, obj, post_url_continue)
        if "_addanother" in request.POST or "_popup" in request.POST:
            return response
        return redirect("admin:accounts_clientaccount_change", obj.pk)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        extra_context = {**(extra_context or {}), "bank_entry_enabled": bank_sso.is_enabled()}
        return super().changeform_view(request, object_id, form_url, extra_context)

    def get_urls(self):
        return [
            path(
                "<int:account_id>/open/",
                self.admin_site.admin_view(self.open_module),
                name="accounts_clientaccount_open",
            ),
            *super().get_urls(),
        ]

    def open_module(self, request, account_id: int):
        """Открывает модуль глазами клиента: ссылку подписываем так же, как это делает банк."""
        account = get_object_or_404(ClientAccount.objects.select_related("user"), pk=account_id)
        back = redirect("admin:accounts_clientaccount_change", account.pk)
        if request.method != "POST" or not self.has_view_permission(request, account):
            return back
        if not bank_sso.is_enabled():
            self.message_user(
                request, "Вход из банка не настроен: задайте BANK_SSO_SECRET.", messages.ERROR
            )
            return back
        return redirect(
            entry_url(bank_sso.sign_link(account, issued_by=request.user.get_username()))
        )

    @admin.action(description="Подготовить свежую сводку", permissions=["change"])
    def prepare_summaries(self, request, queryset):
        accounts = list(queryset.select_related("user")[: MAX_PREPARED + 1])
        if len(accounts) > MAX_PREPARED:
            self.message_user(
                request,
                f"Не больше {MAX_PREPARED} клиентов за раз: каждая сводка — около 9 минут и 7 ₽.",
                messages.WARNING,
            )
            return
        busy = set(
            Run.objects.filter(
                kind=Run.Kind.SUMMARY,
                status=Run.Status.RUNNING,
                user__in=[account.user for account in accounts],
            ).values_list("user_id", flat=True)
        )
        started = [account for account in accounts if account.user_id not in busy]
        for account in started:
            get_runner().start_summary(account.user, uuid.uuid4())
        text = (
            f"Сводки готовятся: {len(started)}. Около 9 минут каждая; клиент увидит их в истории."
        )
        if busy:
            text += f" У {len(busy)} клиентов сводка уже готовится — их пропустили."
        self.message_user(request, text, messages.SUCCESS)


@admin.register(BankLogin)
class BankLoginAdmin(admin.ModelAdmin):
    list_display = ["created_at", "user", "company_id", "role", "issued_by"]
    list_filter = ["role"]
    search_fields = ["user__username", "company_id", "issued_by"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
