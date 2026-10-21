from django.urls import path

from .api.views import (
    ArticleDetailView,
    CompanyTopicsView,
    NewsSearchView,
    ParserStatusView,
    TopicListView,
    WarmupView,
)

urlpatterns = [
    path("search/", NewsSearchView.as_view(), name="news-search"),
    path("articles/<str:article_id>/", ArticleDetailView.as_view(), name="news-article"),
    path("topics/", TopicListView.as_view(), name="news-topics"),
    path(
        "companies/<str:company_id>/topics/",
        CompanyTopicsView.as_view(),
        name="news-company-topics",
    ),
    path("warmup/", WarmupView.as_view(), name="news-warmup"),
    path("status/", ParserStatusView.as_view(), name="news-status"),
]
