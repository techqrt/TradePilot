from django.apps import AppConfig


class ResearchConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "tradepilot_apps.research"

    def ready(self) -> None:
        from tradepilot_apps.research.agents.business_model import register_business_model
        from tradepilot_apps.research.agents.company import register_company
        from tradepilot_apps.research.agents.identity import register_identity

        register_identity()
        register_company()
        register_business_model()
