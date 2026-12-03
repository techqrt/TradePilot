from django.apps import AppConfig


class ResearchConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "tradepilot_apps.research"

    def ready(self) -> None:
        from tradepilot_apps.research.agents.apollo import register_apollo
        from tradepilot_apps.research.agents.business_model import register_business_model
        from tradepilot_apps.research.agents.company import register_company
        from tradepilot_apps.research.agents.identity import register_identity
        from tradepilot_apps.research.agents.competition import register_competition
        from tradepilot_apps.research.agents.news_events import register_news_events
        from tradepilot_apps.research.agents.people import register_people
        from tradepilot_apps.research.agents.product import register_product
        from tradepilot_apps.research.agents.retail_channel import register_retail_channel
        from tradepilot_apps.research.agents.sourcing import register_sourcing
        from tradepilot_apps.research.agents.tanshu_fit import register_tanshu_fit
        from tradepilot_apps.research.agents.trade_fairs import register_trade_fairs

        register_identity()
        register_company()
        register_business_model()
        register_product()
        register_retail_channel()
        register_sourcing()
        register_people()
        register_trade_fairs()
        register_news_events()
        register_competition()
        register_tanshu_fit()
        register_apollo()
