from datetime import datetime

from django.conf import settings
from django.db import models
from django.utils import timezone

from tradepilot_apps.common.models import TimestampedModel


class IssuedRefreshToken(TimestampedModel):
    """Bookkeeping for refresh tokens. Only the token id (`jti`) is stored, never the token itself,
    so a copy of the database cannot be used to sign in."""

    refresh_token_id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="refresh_tokens",
        verbose_name="User",
    )
    jti = models.CharField(max_length=64, unique=True, verbose_name="Token id")
    expires_at = models.DateTimeField(verbose_name="Expires at")
    revoked_at = models.DateTimeField(null=True, blank=True, verbose_name="Revoked at")

    class Meta:
        db_table = "refresh_token"
        ordering = ["-created_at", "-refresh_token_id"]
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="refresh_token_user_revoked"),
            models.Index(fields=["expires_at"], name="refresh_token_expires_at"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.jti[:8]}"

    @staticmethod
    def create(user, jti: str, expires_at: datetime) -> "IssuedRefreshToken":
        return IssuedRefreshToken.objects.create(user=user, jti=jti, expires_at=expires_at)

    @staticmethod
    def is_usable(jti: str) -> bool:
        return IssuedRefreshToken.objects.filter(
            jti=jti, revoked_at__isnull=True, expires_at__gt=timezone.now()
        ).exists()

    @staticmethod
    def revoke_all_for_user(user_id: int) -> int:
        """Signs the user out everywhere (used after a password change). Returns how many were revoked."""
        now = timezone.now()
        return IssuedRefreshToken.objects.filter(user_id=user_id, revoked_at__isnull=True).update(
            revoked_at=now, updated_at=now
        )

    @staticmethod
    def revoke(jti: str) -> bool:
        """Revokes a token. Returns False when it was unknown or already revoked, so two requests
        racing to use the same refresh token cannot both succeed."""
        now = timezone.now()
        changed = IssuedRefreshToken.objects.filter(jti=jti, revoked_at__isnull=True).update(
            revoked_at=now, updated_at=now
        )
        return changed == 1
