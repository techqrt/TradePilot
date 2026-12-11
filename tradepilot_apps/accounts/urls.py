from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.accounts.controllers.auth import AuthViewController
from tradepilot_apps.accounts.controllers.password_reset import PasswordResetViewController
from tradepilot_apps.accounts.controllers.user import UserViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("login/", AuthViewController.login, name="auth-login"),
    path("refresh/", AuthViewController.refresh, name="auth-refresh"),
    path("logout/", AuthViewController.logout, name="auth-logout"),
    path("me/", AuthViewController.me, name="auth-me"),
    path("register/", UserViewController.register, name="auth-register"),
    path("password/forgot/", PasswordResetViewController.forgot, name="auth-password-forgot"),
    path("password/reset/", PasswordResetViewController.reset, name="auth-password-reset"),
    path("user/create/", UserViewController.create, name="auth-user-create"),
    path("user/get_all/", UserViewController.get_all, name="auth-user-get-all"),
    path("user/update/", UserViewController.update, name="auth-user-update"),
    path("user/reset_password/", UserViewController.reset_password, name="auth-user-reset-password"),
    path("user/update_password/", UserViewController.update_password, name="auth-user-update-password"),
]
