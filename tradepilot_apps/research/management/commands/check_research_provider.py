from django.core.management.base import BaseCommand, CommandError

from tradepilot_apps.common.exceptions import BusinessRuleError
from tradepilot_apps.common.models import QueryOutcome
from tradepilot_apps.research.models import ProviderConfig
from tradepilot_apps.research.providers.gateway import PROVIDER_CODE, ResearchGateway

# A public question about a company that is not a customer; no company data of ours is sent.
PROBE = "What is the official website domain of Google LLC? Answer in one sentence."


class Command(BaseCommand):
    help = (
        "Makes one small grounded call to prove the Gemini key and model work, and records the result. On success the "
        "provider is marked 'access verified'. It never enables the provider: that is an ADMIN decision in the admin site."
    )

    def handle(self, *args, **options) -> None:
        try:
            answer = ResearchGateway(require_enabled=False).ask(PROBE)
        except BusinessRuleError as error:
            raise CommandError(str(error)) from error
        self.stdout.write(f"model={answer.model} outcome={answer.outcome} citations={len(answer.citations)} status={answer.status_code}")
        if answer.outcome != QueryOutcome.FOUND or not answer.usable:
            raise CommandError(f"The probe did not come back grounded ({answer.outcome}: {answer.detail or 'no detail'})")
        config, _ = ProviderConfig.objects.get_or_create(provider_code=PROVIDER_CODE)
        config.access_verified = True
        config.save()
        self.stdout.write("Access verified. Enable the provider in the admin site when you want research to run.")
