from django.urls import path

from .views import CompanyContextView, CompanyDetailView, CompanyListView

urlpatterns = [
    path("", CompanyListView.as_view(), name="company-list"),
    path("<str:company_id>/context/", CompanyContextView.as_view(), name="company-context"),
    path("<str:company_id>/", CompanyDetailView.as_view(), name="company-detail"),
]
