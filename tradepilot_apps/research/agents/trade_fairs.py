"""The TRADE_FAIR agent: trade fairs and trade shows the company took part in, from ONE grounded search. It is the news step with other
words: a line is kept only when it starts with `Trade fair:`, names the company and is tied by Google to a cited page. A fair is
stored as a `BusinessEvent` (UNVERIFIED) with one claim on `events.recent_trade_fairs`. Nothing here judges whether a fair is a buying
trigger, and an exact day is kept only when the answer gives a real one (usually only the year is known, so the date stays empty)."""

from tradepilot_apps.common.models import AgentType
from tradepilot_apps.events.models import EventType
from tradepilot_apps.research.agents.news_events import NewsEventsHandler
from tradepilot_apps.research.providers.public_facts import PublicCompanyFacts
from tradepilot_apps.research.services.handlers import register

F_TRADE_FAIRS = "events.recent_trade_fairs"


def build_trade_fair_prompt(facts: PublicCompanyFacts) -> str:
    return (
        "Use Google Search; do not answer from memory. Search the web for trade fairs or trade shows that the company below exhibited at or attended "
        "in the last three years. Reply with ONE short line per fair in the form `Trade fair: fair name, city, year` and put an exact "
        "date at the end as YYYY-MM-DD only if you know the exact day. Every line must contain the company's name. Only list fairs "
        "you found a page for.\n\n" + facts.as_prompt_block()
    )


class TradeFairHandler(NewsEventsHandler):
    agent_type = AgentType.TRADE_FAIR
    label = "tradefair.find_events"
    prefixes = {"trade fair": EventType.TRADE_FAIR}
    field_of = {EventType.TRADE_FAIR: F_TRADE_FAIRS}
    event_fields = (F_TRADE_FAIRS,)
    judgement_fields = ()

    @staticmethod
    def prompt(facts: PublicCompanyFacts) -> str:
        return build_trade_fair_prompt(facts)


def register_trade_fairs() -> None:
    register(TradeFairHandler())
