from django.urls import path

from .views import (
    DemoAccountsView,
    LoginView,
    LogoutView,
    MeView,
    MyTopicsView,
    SessionView,
    TokenView,
)

urlpatterns = [
    path("auth/session/", SessionView.as_view(), name="auth-session"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("auth/token/", TokenView.as_view(), name="auth-token"),
    path("auth/demo-accounts/", DemoAccountsView.as_view(), name="auth-demo-accounts"),
    path("me/", MeView.as_view(), name="me"),
    path("me/topics/", MyTopicsView.as_view(), name="me-topics"),
]
