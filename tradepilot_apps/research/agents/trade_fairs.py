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
# A line that says the company stays away is the opposite of a fair it took part in. Real run, 2026-11-24: the model wrote
# `Trade fair: Patagonia has famously maintained a long-standing boycott of major industry trade shows...` and it was stored.
REFUSALS = ("boycott", "withdr", "no longer", "does not", "doesn't", "has not", "have not", "not attend", "not exhibit", "skipp",
            "absent", "declin", "pulled out", "stopped", "ceased", "refus", "shifted away", "instead of")


def build_trade_fair_prompt(facts: PublicCompanyFacts, window: str = "three years") -> str:
    """A plain question first, the format after (see `build_news_prompt` for why)."""
    return (
        f"Which trade fairs or trade shows has {facts.as_subject()} exhibited at or attended in the last {window}? "
        "Answer as a bulleted list, one bullet per fair. Start each bullet with `Trade fair:`, then the company's name, the fair, "
        "the city and the year. Add an exact date at the end as YYYY-MM-DD only if you know the exact day."
    )


def build_trade_fair_retry_prompt(facts: PublicCompanyFacts, window: str = "three years") -> str:
    return (
        f"Has {facts.as_subject()} exhibited at any trade fairs or trade shows in the last {window}? Answer as a bulleted list; start "
        "each bullet with `Trade fair:`, then the company's name, the fair, the city and the year."
    )


class TradeFairHandler(NewsEventsHandler):
    agent_type = AgentType.TRADE_FAIR
    label = "tradefair.find_events"
    prefixes = {"trade fair": EventType.TRADE_FAIR}
    field_of = {EventType.TRADE_FAIR: F_TRADE_FAIRS}
    event_fields = (F_TRADE_FAIRS,)
    judgement_fields = ()
    extra_questions = ()
    require_year = True  # a fair line says which year; a statement that the company stays away does not
    refusals = REFUSALS

    @staticmethod
    def prompt(facts: PublicCompanyFacts, window: str | None = None) -> str:
        return build_trade_fair_prompt(facts, window or "three years")

    @staticmethod
    def retry_prompt(facts: PublicCompanyFacts, window: str | None = None) -> str:
        return build_trade_fair_retry_prompt(facts, window or "three years")


def register_trade_fairs() -> None:
    register(TradeFairHandler())
