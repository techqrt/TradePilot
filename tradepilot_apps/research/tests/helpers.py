from dataclasses import replace
from urllib.parse import urlsplit
from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from tradepilot.config import configurations
from tradepilot_apps.accounts.models import User, UserRole
from tradepilot_apps.common.models import AgentType
from tradepilot_apps.companies.models import Company
from tradepilot_apps.research.providers.fake import FakeProvider, found
from tradepilot_apps.research.providers.gateway import ResearchGateway
from tradepilot_apps.research.providers.website import FetchedPage, FetchRefused, PageResult
from tradepilot_apps.research.services import runner as runner_module
from tradepilot_apps.research.services import runs as runs_module
from tradepilot_apps.research.services import sweeper as sweeper_module
from tradepilot_apps.research.services import trigger as trigger_module
from tradepilot_apps.research.services.handlers import HANDLERS, StepHandler, StepResult
from tradepilot_apps.research.services.limits import LocalStore, ProviderGuard
from tradepilot_apps.research.services.queue import InMemoryRunQueue, use_run_queue
from tradepilot_apps.research.services.runner import StepRunner

PASSWORD = "correct-horse-battery-9"


class ScriptedHandler(StepHandler):
    """A stand-in agent. It asks the provider `asks` times, then reports whether it added evidence."""

    def __init__(self, agent_type: str, *, asks: int = 0, added_evidence: bool = True, stop_reason: str | None = None, before=None) -> None:
        self.agent_type = agent_type
        self.asks, self.added_evidence, self.stop_reason, self.before = asks, added_evidence, stop_reason, before
        self.calls: list[int] = []  # the step ids this handler ran for

    def run(self, context) -> StepResult:
        self.calls.append(context.step.step_id)
        if self.before is not None:
            self.before(context)
        for number in range(self.asks):
            context.ask(f"question {number}", label="test.search", fields_asked=1)
        return StepResult(added_evidence=self.added_evidence, stop_reason=self.stop_reason)


class ResearchTestCase(TestCase):
    """Real database, stand-in queue, provider and shared counters: no network, no Redis."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.user = User.objects.create_user("admin@example.com", PASSWORD, name="Admin", role=UserRole.ADMIN)
        cls.other_user = User.objects.create_user("other@example.com", PASSWORD, name="Other")
        cls.company = Company.create("Example Co", cls.user.pk)

    def setUp(self) -> None:
        cache.clear()  # pages cached by an earlier test must not leak into this one
        handlers = mock.patch.dict(HANDLERS, clear=True)
        handlers.start()
        self.addCleanup(handlers.stop)
        self.queue = InMemoryRunQueue()
        use_run_queue(self.queue)
        self.addCleanup(use_run_queue, None)
        self.store = LocalStore()
        self.guard = ProviderGuard(self.store, 100000)
        self.provider = FakeProvider(respond=lambda prompt: found("answer", ("https://a.example", "a.example")))
        self.gateway = ResearchGateway(self.provider, require_enabled=False)
        self.runner = StepRunner(self.gateway, self.guard)

    def configure(self, **changes) -> None:
        values = replace(configurations, **changes)
        for module in (runs_module, runner_module, sweeper_module, trigger_module):
            patcher = mock.patch.object(module, "configurations", values)
            patcher.start()
            self.addCleanup(patcher.stop)

    def register(self, agent: str = AgentType.IDENTITY, **options) -> ScriptedHandler:
        handler = ScriptedHandler(agent, **options)
        HANDLERS[agent] = handler
        return handler

    def deliver_all(self, limit: int = 1000) -> int:
        """What a worker does: takes messages off the queue one by one and runs them."""
        delivered = 0
        while self.queue.sent and delivered < limit:
            step_id, _ = self.queue.sent.pop(0)
            self.runner.run(step_id)
            delivered += 1
        return delivered


def make_page(url: str, title: str = "", text: str = "", headings=(), links=()) -> FetchedPage:
    return FetchedPage(
        url=url, host=urlsplit(url).hostname or "", title=title, headings=tuple(headings), text=text, links=tuple(links),
        content_hash="a" * 64, fetched_at=timezone.now(), bytes_read=len(text),
    )


class FakeReader:
    """Stands in for the website reader: pages by address; anything else is a 404. A value can be a FetchRefused to simulate a refusal."""

    def __init__(self, pages: dict | None = None, redirects: dict | None = None) -> None:
        self.pages = pages or {}
        self.redirects = redirects or {}  # a Google citation link -> the address it forwards to
        self.requested: list[str] = []
        self.resolved: list[str] = []

    def resolve(self, url: str, **_ignored) -> str | None:
        self.resolved.append(url)
        return self.redirects.get(url)

    def read(self, url: str, **_ignored) -> PageResult:
        self.requested.append(url)
        item = self.pages.get(url)
        if item is None:
            return PageResult(refusal=FetchRefused("HTTP_404", "NO_MATCH"))
        return PageResult(refusal=item) if isinstance(item, FetchRefused) else PageResult(page=item)


class ResearchSwitchedOn:
    """For API tests: research is configured the way a ready server has it (key, model, enabled provider, a queue) with two
    stand-in steps and an in-memory queue, so a request can start a run and nothing reaches a provider. Mix in before the
    test case class and call `switch_research_on()` from `setUp`."""

    def switch_research_on(self, **changes) -> None:
        from django.test import override_settings

        from tradepilot.config import Secret
        from tradepilot_apps.research.models import ProviderConfig
        from tradepilot_apps.research.providers.gateway import PROVIDER_CODE

        values = replace(configurations, **{"gemini_api_key": Secret("synthetic-key"), "gemini_model": "gemini-test-model", **changes})
        for module in (runs_module, runner_module, trigger_module):
            patcher = mock.patch.object(module, "configurations", values)
            patcher.start()
            self.addCleanup(patcher.stop)
        ProviderConfig.objects.update_or_create(provider_code=PROVIDER_CODE, defaults={"is_enabled": True})
        override = override_settings(RESEARCH_QUEUE_AVAILABLE=True)
        override.enable()
        self.addCleanup(override.disable)

    def prepare_research(self) -> None:
        patch = mock.patch.dict(HANDLERS, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.queue = InMemoryRunQueue()
        use_run_queue(self.queue)
        self.addCleanup(use_run_queue, None)
        HANDLERS[AgentType.IDENTITY] = ScriptedHandler(AgentType.IDENTITY)
        HANDLERS[AgentType.COMPANY] = ScriptedHandler(AgentType.COMPANY)
        self.switch_research_on()
