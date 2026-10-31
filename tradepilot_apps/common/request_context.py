import logging
from contextvars import ContextVar

NO_REQUEST_ID = "-"

request_id_var: ContextVar[str] = ContextVar("request_id", default=NO_REQUEST_ID)


class RequestIdFilter(logging.Filter):
    """Adds the current correlation id to every log record as `request_id`. Django logs a 4xx or 5xx response after
    the middleware has finished, so such a record carries its request and the id is read from there."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = getattr(getattr(record, "request", None), "request_id", None) or request_id_var.get()
        return True
