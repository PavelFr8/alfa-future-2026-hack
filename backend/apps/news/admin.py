from django.contrib import admin

from .models import Article, ToolCall, Topic


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ["id", "kind", "title", "fetched_at", "last_error"]
    list_filter = ["kind"]
    search_fields = ["id", "title"]


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ["title", "source_name", "published_at", "enrich_status"]
    list_filter = ["enrich_status"]
    search_fields = ["title", "source_name"]


@admin.register(ToolCall)
class ToolCallAdmin(admin.ModelAdmin):
    list_display = ["created_at", "caller", "tool", "duration_ms"]
    list_filter = ["tool", "caller"]
