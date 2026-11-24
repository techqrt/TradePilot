import logging

from django.apps import apps
from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save

from tradepilot_apps.activity_log.context import current_request
from tradepilot_apps.activity_log.models import ActivityLog, LogAction

logger = logging.getLogger(__name__)

# Never logged: the log itself, and refresh-token bookkeeping (rows change on every sign-in and hold no business data).
EXCLUDED = {"activity_log.ActivityLog", "activity_log.ArchiveLog", "accounts.IssuedRefreshToken"}
# Columns that change as a side effect and say nothing about what a person did.
IGNORED_FIELDS = {"updated_at", "last_login"}
EMPTY = (None, "", [], {})


def register_all() -> None:
    """Connects the handlers for every business model, once (the `dispatch_uid`s make it safe to call twice).
    A model is a business model when it belongs to this project."""
    for model in apps.get_models():
        if not model.__module__.startswith("tradepilot_apps.") or model._meta.label in EXCLUDED:
            continue
        label = model._meta.label
        pre_save.connect(_before_save, sender=model, dispatch_uid=f"activity_log_pre_save_{label}")
        post_save.connect(_after_save, sender=model, dispatch_uid=f"activity_log_post_save_{label}")
        post_delete.connect(_after_delete, sender=model, dispatch_uid=f"activity_log_post_delete_{label}")
        for field in model._meta.many_to_many:
            through = field.remote_field.through
            m2m_changed.connect(_after_links_changed, sender=through, dispatch_uid=f"activity_log_m2m_{label}_{field.name}")


def _before_save(sender, instance, raw=False, update_fields=None, **kwargs) -> None:
    """Works out which columns this save changes, by comparing with the stored row. Skipped outside a request."""
    instance._activity_changed = None
    if raw or instance._state.adding or instance.pk is None or current_request.get() is None:
        return
    stored = sender._default_manager.filter(pk=instance.pk).values().first()
    if stored is None:
        return
    wanted = None if update_fields is None else set(update_fields)
    instance._activity_changed = [
        field.name
        for field in sender._meta.concrete_fields
        if field.name not in IGNORED_FIELDS
        and (wanted is None or field.name in wanted or field.attname in wanted)
        and stored[field.attname] != getattr(instance, field.attname)
    ]


def _after_save(sender, instance, created, raw=False, **kwargs) -> None:
    if raw or current_request.get() is None:
        return
    if created:
        fields = [
            field.name for field in sender._meta.concrete_fields
            if field.name not in IGNORED_FIELDS and not field.primary_key and getattr(instance, field.attname) not in EMPTY
        ]
        _write(sender, instance.pk, LogAction.CREATE, fields)
    elif getattr(instance, "_activity_changed", None):
        _write(sender, instance.pk, LogAction.UPDATE, instance._activity_changed)


def _after_delete(sender, instance, **kwargs) -> None:
    if current_request.get() is not None:
        _write(sender, instance.pk, LogAction.DELETE, None)


def _after_links_changed(sender, instance, action, reverse, **kwargs) -> None:
    """A link added to or removed from a many-to-many column (for example the claims behind a row)."""
    if reverse or action not in ("post_add", "post_remove", "post_clear") or current_request.get() is None:
        return
    for field in type(instance)._meta.many_to_many:
        if field.remote_field.through is sender:
            _write(type(instance), instance.pk, LogAction.UPDATE, [field.name])


def record_update(model, pk, fields: list[str]) -> None:
    """For a change made with a bulk `update()` (which sends no signal), so the person who made it is still on record.
    Field names only. Does nothing outside a web request, like every other entry."""
    if current_request.get() is not None:
        _write(model, pk, LogAction.UPDATE, fields)


def _write(model, pk, action: str, fields: list[str] | None) -> None:
    """Stores one entry. It records the model, the row id and field names only, never a value. A failure to
    write the log is reported but never stops the change that triggered it."""
    request = current_request.get()
    user = getattr(request, "user", None)
    details = {"id": pk} if fields is None else {"id": pk, "fields": sorted(fields)}
    try:
        with transaction.atomic():  # a savepoint: a failed log insert cannot poison the caller's transaction
            ActivityLog.objects.create(
                user_id=user.pk if user is not None and user.is_authenticated else None,
                ip_address=request.META.get("REMOTE_ADDR", "")[:45],  # never X-Forwarded-For (lock L19)
                user_agent=request.META.get("HTTP_USER_AGENT", "")[:1000],
                action=action,
                model=model.__name__[:64],
                method=request.method[:10],
                end_point=request.path[:255],
                details=details,
                request_id=getattr(request, "request_id", "")[:64],
            )
    except Exception as error:  # noqa: BLE001 - the audit write must not break the business write
        logger.error("Could not write the activity log for %s", model.__name__, exc_info=error)
