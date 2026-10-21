from django.contrib import admin

from .models import Company, Counterparty


class CounterpartyInline(admin.TabularInline):
    model = Counterparty
    extra = 0


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ["id", "okved_code", "okved_name", "region", "revenue", "client_type"]
    list_filter = ["client_type", "has_foreign_trade", "has_credit"]
    search_fields = ["id", "okved_code", "okved_name"]
    inlines = [CounterpartyInline]
