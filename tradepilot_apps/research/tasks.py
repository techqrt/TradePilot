import random

from celery import shared_task

from tradepilot_apps.research.services.gleif_details import GleifDetails
from tradepilot_apps.research.services.runner import StepRunner
from tradepilot_apps.research.services.sweeper import Sweeper


@shared_task(bind=True, name="research.run_step")
def run_step(self, step_id: int) -> None:
    """Runs one research step. A message delivered twice does the work once (the step is claimed in the database first)."""
    outcome = StepRunner().run(step_id)
    if outcome.retry_after is not None:
        # A little random spread so steps held back together do not all return in the same second.
        raise self.retry(countdown=outcome.retry_after + random.randint(0, 5), max_retries=None)


@shared_task(bind=True, name="research.gleif_details")
def gleif_details(self, company_id: int, legal_entity_id: int) -> None:
    """Reads one slice of what GLEIF holds about an entity, and comes back for the rest. Safe to deliver twice: stored pages are kept."""
    wait = GleifDetails.run(company_id, legal_entity_id)
    if wait is not None:
        raise self.retry(countdown=wait + random.randint(0, 5), max_retries=500)


@shared_task(name="research.sweep")
def sweep() -> dict:
    return Sweeper().sweep().as_dict()
