"""Structured, allowlisted operational logging; never serialize arbitrary messages."""
import json
import logging
import os
import sys
from datetime import datetime, timezone

LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
FIELDS = {"method", "route", "status", "duration_ms", "outcome", "resource",
          "records", "page", "page_records", "attempt", "retry_seconds", "mode", "job", "error_type", "error_code", "error_reason", "event_id", "beer_id", "stock_type",
          "kind", "batch_id", "batch_status", "equipment_id", "draft_ml",
          "can_ml", "volume_ml", "schema_version"}
EVENTS = {"app_start", "app_stop", "startup_failed", "http_request",
          "worker_start", "worker_stop", "worker_locked", "job_result",
          "sync_resource", "sync_progress", "sync_retry", "notification_result", "inventory_recorded",
          "inventory_event_edited", "inventory_event_deleted", "inventory_event_restored",
          "batch_created", "batch_rescheduled", "batch_progress",
          "batch_completed", "equipment_updated", "backup_result"}
LOG = logging.getLogger("brewforecast")


class JsonFormatter(logging.Formatter):
    def format(self, record):
        event = getattr(record, "event", None)
        payload = {"timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                   "level": record.levelname, "logger": "brewforecast",
                   "event": event if event in EVENTS else "internal_log"}
        if event in EVENTS:
            payload.update({key: value for key, value in getattr(record, "fields", {}).items()
                            if key in FIELDS and isinstance(value, (str, int, float, bool))})
        return json.dumps(payload, ensure_ascii=True, allow_nan=False)


def configure_logging(env=None, stream=None):
    env = os.environ if env is None else env
    level = env.get("BREWFORECAST_LOG_LEVEL", env.get("LOG_LEVEL", "INFO")).upper()
    if level not in LEVELS:
        raise ValueError("Invalid BrewForecast log level")
    handler = logging.StreamHandler(sys.stdout if stream is None else stream)
    handler.setFormatter(JsonFormatter())
    for previous in tuple(LOG.handlers):
        if getattr(previous, "_brewforecast_handler", False):
            LOG.removeHandler(previous)
            previous.close()
    handler._brewforecast_handler = True
    LOG.addHandler(handler)
    LOG.setLevel(level)
    LOG.propagate = False
    # These libraries can emit URLs, query parameters or exception messages.
    for name in ("httpx", "httpcore", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.disabled = True


def event(name, level=logging.INFO, **fields):
    if name not in EVENTS:
        raise ValueError("Unknown operational log event")
    LOG.log(level, name, extra={"event": name, "fields": fields})
