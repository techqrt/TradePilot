from django.apps import AppConfig


class ResearchConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "tradepilot_apps.research"

    def ready(self) -> None:
        from tradepilot_apps.research.agents.identity import register_identity

        register_identity()
