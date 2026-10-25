from django.urls import path

from . import bank_views

app_name = "sso"

urlpatterns = [
    path("bank/", bank_views.bank_entry, name="bank"),
    path("demo-bank/", bank_views.demo_bank, name="demo-bank"),
]
