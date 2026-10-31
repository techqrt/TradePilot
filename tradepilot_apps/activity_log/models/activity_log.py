from django.conf import settings
from django.db import models

from tradepilot_apps.common.models import TimestampedModel


class LogAction(models.TextChoices):
    CREATE = "Create"
    UPDATE = "Update"
    DELETE = "Delete"


class LogMethod(models.TextChoices):
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"


class BaseLog(models.Model):
    """Who changed what, from where. `details` holds field **names** and the row id, never values: values can be
    personal data (note bodies, contact emails and phones) and the log would outlive the row they came from
    (design lock L14). The wider columns fix PMS's 20-character model name and 32-bit id."""

    log_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="%(class)s_entries",
        verbose_name="User",
    )
    ip_address = models.CharField(max_length=45, blank=True, default="", verbose_name="IP address")
    user_agent = models.TextField(blank=True, default="", verbose_name="User agent")
    action = models.CharField(max_length=6, choices=LogAction.choices, verbose_name="Action")
    model = models.CharField(max_length=64, verbose_name="Model")
    method = models.CharField(max_length=10, blank=True, default="", verbose_name="HTTP method")
    end_point = models.CharField(max_length=255, blank=True, default="", verbose_name="Endpoint")
    details = models.JSONField(default=dict, blank=True, verbose_name="Details (field names and id only)")
    request_id = models.CharField(max_length=64, blank=True, default="", verbose_name="Request id")

    class Meta:
        abstract = True
        ordering = ["-created_at", "-log_id"]


class ActivityLog(BaseLog, TimestampedModel):
    class Meta(BaseLog.Meta):
        db_table = "activity_log"
        indexes = [
            models.Index(fields=["model", "created_at"], name="activity_log_model_created"),
            models.Index(fields=["user", "created_at"], name="activity_log_user_created"),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.model} {self.details.get('id', '')}"


class ArchiveLog(BaseLog):
    """Receives rows moved out of `activity_log` by a later archival job. It keeps the source row's dates, so its
    two date columns are plain: nothing sets them automatically."""

    created_at = models.DateTimeField(verbose_name="Created at")
    updated_at = models.DateTimeField(verbose_name="Updated at")

    class Meta(BaseLog.Meta):
        db_table = "archive_log"
        indexes = [
            models.Index(fields=["model", "created_at"], name="archive_log_model_created"),
            models.Index(fields=["user", "created_at"], name="archive_log_user_created"),
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.model} {self.details.get('id', '')}"
