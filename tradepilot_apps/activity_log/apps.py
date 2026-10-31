from django.apps import AppConfig


class ActivityLogConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "tradepilot_apps.activity_log"

    def ready(self) -> None:
        from tradepilot_apps.activity_log import signals

        signals.register_all()
