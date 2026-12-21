"""Validate a deployed environment without importing sales or sending mail."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import smtplib
import sqlite3
import ssl
import tempfile
from zoneinfo import ZoneInfo

from brewforecast.backup import verify
from brewforecast.backup_storage import validate_backup_storage
from brewforecast.db import SCHEMA_VERSION
from brewforecast.loyverse import LoyverseClient
from brewforecast.worker import interval
from brewforecast.runtime_identity import validate_runtime
from brewforecast.secrets import read_secret, smtp_credentials


def check_configuration(env, *, role="all"):
    if role != "worker":
        if not read_secret(env, "BREWFORECAST_PASSWORD").strip():
            raise ValueError("Missing application password")
        read_secret(env, "BREWFORECAST_USERNAME", default="admin")
        read_secret(env, "BREWFORECAST_WHOLESALE_TOKEN", min_file_length=32)
    ZoneInfo(env.get("TZ", "America/Costa_Rica"))
    for key, default in (("BREWFORECAST_EMAIL_ENABLED", "0"), ("BREWFORECAST_BACKUP_ENABLED", "1")):
        if env.get(key, default) not in ("0", "1"):
            raise ValueError("Invalid enable flag")
    if role != "app" and read_secret(env, "LOYVERSE_API_TOKEN"):
        interval(env, "BREWFORECAST_SYNC_SECONDS", 900)
    if role != "app" and env.get("BREWFORECAST_EMAIL_ENABLED") == "1":
        interval(env, "BREWFORECAST_EMAIL_SECONDS", 3600)
        if not all(env.get(key, "").strip() for key in ("SMTP_HOST", "SMTP_FROM", "SMTP_TO")):
            raise ValueError("Incomplete SMTP configuration")
        if not any(a.strip() for a in env["SMTP_TO"].split(",")):
            raise ValueError("Missing SMTP recipients")
        if env.get("SMTP_TLS", "starttls") not in ("starttls", "implicit"):
            raise ValueError("Invalid SMTP TLS mode")
        if not 1 <= int(env.get("SMTP_PORT", "587")) <= 65535:
            raise ValueError("Invalid SMTP port")
        smtp_credentials(env)
    if env.get("BREWFORECAST_BACKUP_ENABLED", "1") == "1":
        interval(env, "BREWFORECAST_BACKUP_SECONDS", 86400)
        if not 1 <= int(env.get("BREWFORECAST_BACKUP_RETENTION_DAYS", "30")) <= 3650:
            raise ValueError("Invalid backup retention")


def check_database(path):
    verify(path)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise RuntimeError("Database migration required")
    if not os.access(path, os.W_OK):
        raise PermissionError("Database is not writable")


def check_directory(path):
    # Probe using the actual effective container user rather than only mode bits.
    with tempfile.TemporaryFile(dir=path) as stream:
        stream.write(b"brewforecast")
        stream.flush()
        os.fsync(stream.fileno())


def check_loyverse(env):
    with LoyverseClient(read_secret(env, "LOYVERSE_API_TOKEN")) as client:
        for resource in ("stores", "categories", "items", "receipts"):
            pages = client.pages(resource)
            try:
                next(pages)
            finally:
                pages.close()


def check_smtp(env):
    username, password = smtp_credentials(env)
    mode = env.get("SMTP_TLS", "starttls")
    port = int(env.get("SMTP_PORT", "587"))
    context = ssl.create_default_context()
    if mode == "implicit":
        session = smtplib.SMTP_SSL(env["SMTP_HOST"], port, timeout=15, context=context)
    else:
        session = smtplib.SMTP(env["SMTP_HOST"], port, timeout=15)
    with session as smtp:
        if mode == "starttls":
            smtp.starttls(context=context)
        if username:
            smtp.login(username, password)
        # No MAIL FROM, RCPT TO, DATA or message delivery.
        code, _ = smtp.noop()
        if code != 250:
            raise RuntimeError("SMTP NOOP failed")


def preflight(env=None, *, network=False, role="all"):
    env = os.environ if env is None else env
    database = Path(env.get("BREWFORECAST_DB", "data/brewforecast.sqlite3"))
    checks = {}

    def run(name, probe, *, enabled=True, optional=False):
        if not enabled:
            checks[name] = {"status": "disabled"}
            return
        if optional and not network:
            checks[name] = {"status": "not_checked"}
            return
        try:
            probe()
        except Exception as error:
            # Never print exception messages: remote replies can echo secrets.
            checks[name] = {"status": "failed", "error_type": type(error).__name__}
        else:
            checks[name] = {"status": "passed"}

    run("configuration", lambda: check_configuration(env, role=role))
    if "BREWFORECAST_RUNTIME_IDENTITY" in env:
        run("runtime_identity", lambda: validate_runtime(database, env))
    run("database", lambda: check_database(database))
    run("database_directory", lambda: check_directory(database.parent))
    backup_enabled = env.get("BREWFORECAST_BACKUP_ENABLED", "1") == "1"
    directory = Path(env.get("BREWFORECAST_BACKUP_DIR", str(database.parent / "backups")))
    # Do not create directories or run backups as part of a diagnostic.
    if env.get("BREWFORECAST_REQUIRE_ISOLATED_BACKUP") == "1":
        run("backup_isolation", lambda: validate_backup_storage(database, directory, env), enabled=backup_enabled)
    run("backup_directory", lambda: check_directory(directory if directory.exists() else directory.parent),
        enabled=backup_enabled)
    if role != "app":
        run("loyverse", lambda: check_loyverse(env),
            enabled=bool(env.get("LOYVERSE_API_TOKEN")) or "LOYVERSE_API_TOKEN_FILE" in env, optional=True)
        run("smtp", lambda: check_smtp(env), enabled=env.get("BREWFORECAST_EMAIL_ENABLED") == "1", optional=True)
    return {"local_checks_passed": not any(c["status"] == "failed" for c in checks.values()),
            "network_requested": network, "checks": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", action="store_true", help="Probe Loyverse GET and SMTP TLS/auth without sending mail")
    parser.add_argument("--role", choices=("all", "app", "worker"), default="all",
                        help="Validate only the credentials assigned to this service")
    args = parser.parse_args()
    report = preflight(network=args.network, role=args.role)
    print(json.dumps(report, indent=2))
    return 0 if report["local_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
