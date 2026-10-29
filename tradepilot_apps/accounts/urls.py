from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.accounts.controllers.auth import AuthViewController
from tradepilot_apps.accounts.controllers.user import UserViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("login/", AuthViewController.login, name="auth-login"),
    path("refresh/", AuthViewController.refresh, name="auth-refresh"),
    path("logout/", AuthViewController.logout, name="auth-logout"),
    path("me/", AuthViewController.me, name="auth-me"),
    path("register/", UserViewController.register, name="auth-register"),
    path("user/create/", UserViewController.create, name="auth-user-create"),
    path("user/update_password/", UserViewController.update_password, name="auth-user-update-password"),
]
