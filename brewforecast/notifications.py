"""Explicit SMTP alert delivery with persistent daily deduplication."""
from datetime import datetime, timezone
from email.message import EmailMessage
import hashlib
import fcntl
from pathlib import Path
import os
import logging
from brewforecast.logging_config import configure_logging, event
import smtplib
import ssl
from zoneinfo import ZoneInfo

from brewforecast.db import connection
from brewforecast.forecast import forecasts
from brewforecast.secrets import smtp_credentials


def alert_lines(report):
    lines = []
    if report["stale_sales"]:
        lines.append("POS sales data is stale or unavailable.")
    if report["unmapped_variants"]:
        lines.append(f'{len(report["unmapped_variants"])} POS variants require mapping.')
    if report["invalid_receipt_count"]:
        lines.append("Some POS receipt data is invalid.")
    for row in report["forecasts"]:
        label = f'{row["name"]} ({row["stock_type"]})'
        if row["status"] == "brew_now":
            qualifier = "Provisional: " if row["provisional"] else ""
            lines.append(f'{qualifier}{label}: review brewing now; projected stockout {row["stockout_date"]}.')
        if row["stock_ml"] is not None and row["stock_ml"] < 0:
            lines.append(f"{label}: negative inventory; reconcile physical count.")
    return sorted(set(lines))


def smtp_sender(lines, env):
    username, password = smtp_credentials(env)
    host = env["SMTP_HOST"]
    port = int(env.get("SMTP_PORT", "587"))
    mode = env.get("SMTP_TLS", "starttls")
    if mode not in ("starttls", "implicit"):
        raise ValueError("SMTP_TLS must be starttls or implicit")
    recipients = [a.strip() for a in env["SMTP_TO"].split(",") if a.strip()]
    if not recipients:
        raise ValueError("At least one SMTP recipient is required")
    message = EmailMessage()
    message["Subject"] = "BrewForecast: brewery operations alerts"
    message["From"] = env["SMTP_FROM"]
    message["To"] = ", ".join(recipients)
    message.set_content("\n".join(lines))
    context = ssl.create_default_context()
    if mode == "implicit":
        session = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
    else:
        session = smtplib.SMTP(host, port, timeout=15)
    with session as smtp:
        if mode == "starttls":
            smtp.starttls(context=context)
        if username:
            smtp.login(username, password)
        refused = smtp.send_message(message)
        if refused:
            raise RuntimeError("SMTP refused one or more recipients")


def deliver(database, sender, *, now=None):
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(ZoneInfo("America/Costa_Rica")).date().isoformat()
    # Serialize cooperating notification processes, not all SQLite writers.
    lock_path = Path(database).resolve().with_suffix(".notification.lock")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with connection(database) as db:
            db.execute("BEGIN")
            lines = alert_lines(forecasts(db, now=now))
            if not lines:
                return False
            fingerprint = hashlib.sha256((day + "\n" + "\n".join(lines)).encode()).hexdigest()
            if db.execute("SELECT 1 FROM notification_state WHERE fingerprint=?", (fingerprint,)).fetchone():
                return False
        # No SQLite transaction or connection remains open during SMTP.
        sender(lines)
        with connection(database) as db:
            db.execute("INSERT INTO notification_state VALUES (?,?)", (fingerprint, now.isoformat()))
        return True


def main():
    if os.environ.get("BREWFORECAST_EMAIL_ENABLED") != "1":
        return
    database = os.environ.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")
    try:
        sent = deliver(database, lambda lines: smtp_sender(lines, os.environ))
    except Exception as error:
        event("notification_result", logging.ERROR, outcome="failed", error_type=type(error).__name__)
        raise
    event("notification_result", outcome="sent" if sent else "suppressed")


if __name__ == "__main__":
    configure_logging()
    try:
        main()
    except Exception:
        raise SystemExit(1) from None
