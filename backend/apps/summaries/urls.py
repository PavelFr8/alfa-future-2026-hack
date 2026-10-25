from django.urls import path

from .api.bank_materials import BankMaterialView
from .api.views import (
    FeedbackView,
    MessageListView,
    RunCancelView,
    RunEventsView,
    SummaryDetailView,
    SummaryListView,
)

urlpatterns = [
    path("bank-materials/<str:source_id>/", BankMaterialView.as_view(), name="bank-material"),
    path("summaries/", SummaryListView.as_view(), name="summaries"),
    path("summaries/<str:summary_id>/", SummaryDetailView.as_view(), name="summary-detail"),
    path(
        "summaries/<str:summary_id>/messages/",
        MessageListView.as_view(),
        name="summary-messages",
    ),
    path(
        "summaries/<str:summary_id>/feedback/",
        FeedbackView.as_view(),
        name="summary-feedback",
    ),
    path("runs/<str:run_id>/events/", RunEventsView.as_view(), name="run-events"),
    path("runs/<str:run_id>/cancel/", RunCancelView.as_view(), name="run-cancel"),
]
