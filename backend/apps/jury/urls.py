from django.urls import path

from . import views

app_name = "jury"

# В админке: жюри входит туда своей учёткой.
urlpatterns = [
    path("admin/case/", views.case_check, name="case"),
]
