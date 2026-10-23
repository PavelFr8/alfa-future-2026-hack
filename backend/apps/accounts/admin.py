from django.contrib import admin

from .models import ClientAccount


@admin.register(ClientAccount)
class ClientAccountAdmin(admin.ModelAdmin):
    list_display = ["user", "company_title", "company_id", "role", "is_demo"]
    list_filter = ["role", "is_demo"]
    search_fields = ["user__username", "company_title", "company_id"]
    raw_id_fields = ["user"]
