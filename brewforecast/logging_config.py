"""Structured, allowlisted operational logging; never serialize arbitrary messages."""
import json
import logging
import os
import sys
import stat
from pathlib import Path
from logging.handlers import RotatingFileHandler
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
          "batch_completed", "equipment_updated", "backup_result", "log_storage_unavailable"}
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


LOG_SOURCES = ("app", "worker")
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUPS = 3


def log_directory(database):
    return Path(database).parent / "logs"


class PrivateRotatingHandler(RotatingFileHandler):
    """One writer per service; do not follow symlinks or expose log contents in errors."""
    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND |
                     os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_nlink != 1:
                raise OSError("Unsafe log file")
            os.fchmod(fd, 0o600)
            return os.fdopen(fd, "a", encoding="utf-8")
        except BaseException:
            os.close(fd)
            raise

    def handleError(self, record):
        # Logging's default handler prints raw records and tracebacks to stderr.
        # Never allow that fallback to leak application data.
        if not getattr(self, "_storage_warning", False):
            self._storage_warning = True
            warning = logging.LogRecord("brewforecast", logging.WARNING, "", 0, "", (), None)
            warning.event = "log_storage_unavailable"
            for handler in LOG.handlers:
                if not isinstance(handler, PrivateRotatingHandler):
                    handler.handle(warning)


def configure_logging(env=None, stream=None, *, source=None, database=None):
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
    if source is not None:
        if source not in LOG_SOURCES:
            raise ValueError("Invalid log source")
        try:
            directory = log_directory(database)
            directory.mkdir(mode=0o700, exist_ok=True)
            if directory.is_symlink() or not directory.is_dir():
                raise OSError("Unsafe log directory")
            directory.chmod(0o700)
            max_bytes = int(env.get("BREWFORECAST_LOG_MAX_BYTES", LOG_MAX_BYTES))
            backups = int(env.get("BREWFORECAST_LOG_BACKUPS", LOG_BACKUPS))
            if not 1024 <= max_bytes <= 20 * 1024 * 1024 or not 1 <= backups <= 10:
                raise ValueError("Invalid rotation limits")
            persistent = PrivateRotatingHandler(directory / (source + ".jsonl"),
                                                maxBytes=max_bytes, backupCount=backups)
            persistent._brewforecast_handler = True
            persistent.setFormatter(JsonFormatter())
            LOG.addHandler(persistent)
        except (OSError, ValueError):
            event("log_storage_unavailable", logging.WARNING)
    # These libraries can emit URLs, query parameters or exception messages.
    for name in ("httpx", "httpcore", "uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.disabled = True


def event(name, level=logging.INFO, **fields):
    if name not in EVENTS:
        raise ValueError("Unknown operational log event")
    LOG.log(level, name, extra={"event": name, "fields": fields})
