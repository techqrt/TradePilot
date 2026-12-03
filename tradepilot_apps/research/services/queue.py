import logging
from abc import ABC, abstractmethod

from django.conf import settings

from tradepilot_apps.research.models import QUEUE_FOR_LANE, ResearchStep, RunLane

logger = logging.getLogger(__name__)


class RunQueue(ABC):
    """Where READY steps are sent. Celery in real use. The research code only knows this interface, so the queue can be
    replaced without touching the steps."""

    @abstractmethod
    def available(self) -> bool:
        """False when nothing can be sent (no broker configured): runs wait as PLANNED and the sweeper sends them later."""

    @abstractmethod
    def send(self, step_id: int, queue: str) -> None:
        """Raises when the broker cannot be reached; the caller treats that as 'not sent yet'."""

    @abstractmethod
    def send_gleif_details(self, company_id: int, legal_entity_id: int) -> None:
        """Asks a worker to read everything GLEIF holds about one legal entity. Raises like `send`."""


class CeleryRunQueue(RunQueue):
    def available(self) -> bool:
        return bool(getattr(settings, "RESEARCH_QUEUE_AVAILABLE", False))

    def send(self, step_id: int, queue: str) -> None:
        from tradepilot_apps.research.tasks import run_step

        run_step.apply_async(args=[step_id], queue=queue)

    def send_gleif_details(self, company_id: int, legal_entity_id: int) -> None:
        from tradepilot_apps.research.tasks import gleif_details

        gleif_details.apply_async(args=[company_id, legal_entity_id], queue=QUEUE_FOR_LANE[RunLane.BULK])


class InMemoryRunQueue(RunQueue):
    """For tests: keeps what was sent. `fail` makes the broker look down."""

    def __init__(self, fail: bool = False, available: bool = True) -> None:
        self.sent: list[tuple[int, str]] = []
        self.gleif_sent: list[tuple[int, int]] = []
        self.fail = fail
        self._available = available

    def available(self) -> bool:
        return self._available

    def send(self, step_id: int, queue: str) -> None:
        if self.fail:
            raise ConnectionError("broker is down")
        self.sent.append((step_id, queue))

    def send_gleif_details(self, company_id: int, legal_entity_id: int) -> None:
        if self.fail:
            raise ConnectionError("broker is down")
        self.gleif_sent.append((company_id, legal_entity_id))


_override: RunQueue | None = None


def get_run_queue() -> RunQueue:
    return _override or CeleryRunQueue()


def use_run_queue(queue: RunQueue | None) -> None:
    """Tests install a stand-in here (and pass None to put the real one back)."""
    global _override
    _override = queue


def enqueue_gleif_details(company_id: int, legal_entity_id: int) -> bool:
    """Like `enqueue_step`: never raises. When nothing can be sent, a later run or the `gleif_details` command fetches it."""
    queue = get_run_queue()
    if not queue.available():
        return False
    try:
        queue.send_gleif_details(company_id, legal_entity_id)
    except Exception as error:  # noqa: BLE001
        logger.warning("Could not enqueue GLEIF details: legal_entity_id=%s %s", legal_entity_id, type(error).__name__)
        return False
    return True


def enqueue_step(step: ResearchStep, lane: str | RunLane) -> bool:
    """Sends the step and stamps `enqueued_at`. Returns False (and stamps nothing) when the broker is unavailable or
    down; the sweeper tries again. Never raises: a broker problem must not break the caller."""
    from django.utils import timezone

    queue = get_run_queue()
    if not queue.available():
        return False
    try:
        queue.send(step.step_id, QUEUE_FOR_LANE[RunLane(lane)])
    except Exception as error:  # noqa: BLE001 - any broker/connection failure means 'not sent'
        logger.warning("Could not enqueue step_id=%s: %s", step.step_id, type(error).__name__)
        return False
    ResearchStep.objects.filter(pk=step.pk).update(enqueued_at=timezone.now(), updated_at=timezone.now())
    return True
