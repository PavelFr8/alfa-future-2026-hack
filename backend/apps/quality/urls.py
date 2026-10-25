from django.urls import path

from . import views

app_name = "quality"

# Страницы — в админке: туда сотрудники банка и так входят, вход и права те же.
urlpatterns = [
    path("admin/monitoring/", views.dashboard, name="dashboard"),
    path("admin/monitoring/summaries/<str:summary_id>/", views.review, name="review"),
    path("api/v1/quality/metrics/", views.MetricsView.as_view(), name="metrics"),
]
