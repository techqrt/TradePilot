from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.accounts.controllers.auth import AuthViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("login/", AuthViewController.login, name="auth-login"),
    path("refresh/", AuthViewController.refresh, name="auth-refresh"),
    path("logout/", AuthViewController.logout, name="auth-logout"),
    path("me/", AuthViewController.me, name="auth-me"),
]
