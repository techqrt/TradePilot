import logging

from django.conf import settings
from django.core.mail import EmailMessage

from tradepilot.constants import Constants
from tradepilot_apps.common.exceptions import ProviderUnavailableError

logger = logging.getLogger(__name__)


class FollowUpEmail:
    """Sends one follow-up through the configured mail server: to the contact, from EMAIL_FROM, replies to the person
    who sent it. Plain text, exactly as written. Never logs the address, subject or message."""

    @staticmethod
    def deliver(action, sender) -> None:
        if not settings.EMAIL_READY:
            logger.warning("Follow-up action_id=%s not sent: email is not set up (EMAIL_HOST)", action.action_id)
            raise ProviderUnavailableError(Constants.email_not_set_up)
        email = EmailMessage(
            subject=action.subject, body=action.message, to=[action.contact.email], reply_to=[sender.email],
        )
        try:
            email.send(fail_silently=False)
        except Exception as error:  # the action stays as it was; only the kind of failure is logged
            logger.error("Follow-up action_id=%s could not be sent: %s", action.action_id, type(error).__name__)
            raise ProviderUnavailableError(Constants.email_not_sent) from error
