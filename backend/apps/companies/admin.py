from urllib.parse import urlencode

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Company, Counterparty


class CounterpartyInline(admin.TabularInline):
    model = Counterparty
    extra = 0


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = [
        "id",
        "okved_code",
        "okved_name",
        "region",
        "revenue",
        "client_type",
        "new_client",
    ]
    list_filter = ["client_type", "has_foreign_trade", "has_credit"]
    search_fields = ["id", "okved_code", "okved_name"]
    inlines = [CounterpartyInline]

    @admin.display(description="клиент")
    def new_client(self, company):
        # Форма клиента откроется с этой компанией: останется придумать логин и роль.
        query = urlencode({"company_id": company.id, "company_title": company.okved_name})
        url = reverse("admin:accounts_clientaccount_add")
        return format_html('<a href="{}?{}">Завести клиента</a>', url, query)
