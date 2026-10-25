from django.contrib import admin

from .models import Feedback, Message, Run, RunEvent, Summary


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    fields = ["author", "text", "created_at"]
    readonly_fields = fields


@admin.register(Summary)
class SummaryAdmin(admin.ModelAdmin):
    list_display = ["pk", "title", "user", "company_id", "role", "created_at"]
    search_fields = ["pk", "title", "user__username", "company_id"]
    readonly_fields = ["created_at"]
    inlines = [MessageInline]


class RunEventInline(admin.TabularInline):
    model = RunEvent
    extra = 0
    fields = ["seq", "kind", "data", "created_at"]
    readonly_fields = fields


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ["summary", "message", "verdict", "reasons", "comment", "user", "updated_at"]
    list_filter = ["verdict"]
    search_fields = ["summary__pk", "user__username", "comment"]
    readonly_fields = [field.name for field in Feedback._meta.fields]


@admin.register(Run)
class RunAdmin(admin.ModelAdmin):
    list_display = ["pk", "kind", "status", "user", "summary", "created_at", "finished_at"]
    list_filter = ["kind", "status"]
    search_fields = ["pk", "user__username", "summary__pk"]
    inlines = [RunEventInline]
