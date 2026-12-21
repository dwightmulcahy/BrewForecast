"""BrewForecast HTTP application."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
import logging
import time
from pathlib import Path
import sqlite3

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from brewforecast.auth import authorized
from brewforecast import wholesale, reservations
from brewforecast.catalog import catalog_router
from brewforecast.db import initialize, ready, SCHEMA_VERSION, connection
from brewforecast.import_diagnostics import receipt_history
from brewforecast.logging_config import configure_logging, event
from brewforecast.inventory import inventory_router
from brewforecast.forecast import forecast_router
from brewforecast.production import production_router
from brewforecast.monthly_history import monthly_history_router
from brewforecast.packaging import packaging_router
from brewforecast.serving_history import serving_history_router
from brewforecast.worker_status import read_status
from brewforecast.worker_health import check as check_worker_health
from brewforecast.log_api import logs_router
from brewforecast.runtime_identity import validate_runtime
from brewforecast.secrets import read_secret
from brewforecast.manual_sync import enqueue, read_request, THROTTLE_SECONDS


def create_app(database=None, *, public=None, credentials=None):
    database = database or os.environ.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")
    public = Path(public or os.environ.get("BREWFORECAST_PUBLIC", "dist/web"))
    started_at = datetime.now(timezone.utc).isoformat()

    @asynccontextmanager
    async def lifespan(app):
        validate_runtime(database)
        Path(database).parent.mkdir(parents=True, exist_ok=True)
        configure_logging(source="app", database=database)
        configured = credentials
        if configured is None:
            password = read_secret(os.environ, "BREWFORECAST_PASSWORD")
            username = read_secret(os.environ, "BREWFORECAST_USERNAME", default="admin")
            if password:
                configured = (username, password)
        if os.environ.get("BREWFORECAST_REQUIRE_AUTH") == "1" and not configured:
            event("startup_failed", logging.ERROR, error_type="MissingCredentials")
            raise RuntimeError("BrewForecast credentials are required")
        app.state.credentials = configured
        app.state.wholesale_token = read_secret(
            os.environ, "BREWFORECAST_WHOLESALE_TOKEN", min_file_length=32
        )
        try:
            initialize(database)
        except Exception as error:
            event("startup_failed", logging.ERROR, error_type=type(error).__name__)
            raise
        event("app_start", schema_version=SCHEMA_VERSION)
        try:
            yield
        finally:
            event("app_stop")

    app = FastAPI(title="BrewForecast", lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security(request: Request, call_next):
        configured = request.app.state.credentials
        header = request.headers.get("Authorization", "")
        if request.url.path in (wholesale.PATH, wholesale.V2_PATH, reservations.PATH,
                                reservations.PATH + "/preview", reservations.PATH + "/transition"):
            denied = not wholesale.permitted(header, request.app.state.wholesale_token)
        else:
            denied = request.url.path != "/health" and configured and not authorized(header, *configured)
        if denied:
            response = JSONResponse({"detail": "Authentication required"}, status_code=401,
                                    headers={"WWW-Authenticate": 'Basic realm="BrewForecast", charset="UTF-8"'})
        elif request.method not in {"GET", "HEAD", "OPTIONS"} and (
            request.headers.get("X-BrewForecast-Request") != "1"
            or request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            response = JSONResponse({"detail": "Request verification required"}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        return response

    @app.middleware("http")
    async def request_logging(request: Request, call_next):
        started = time.monotonic()
        method = request.method if request.method in {"GET","HEAD","OPTIONS","POST","PUT","PATCH","DELETE"} else "OTHER"
        status = 500
        failure = {}
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        except Exception as error:
            failure = {"error_type": type(error).__name__}
            raise
        finally:
            route = getattr(request.scope.get("route"), "path", None)
            # Only trusted route templates, never actual URLs or parameter values.
            if route is None:
                route = "/health" if request.url.path == "/health" else "(unmatched)"
            if status >= 500:
                level = logging.ERROR
            elif status >= 400:
                level = logging.WARNING
            elif route == "/health" or not route.startswith("/api"):
                level = logging.DEBUG
            else:
                level = logging.INFO
            event("http_request", level, method=method, route=route, status=status,
                  duration_ms=round((time.monotonic()-started)*1000, 2), **failure)

    @app.post(wholesale.PATH)
    def wholesale_projection(snapshot: wholesale.Snapshot):
        return wholesale.project(database, snapshot)

    @app.post(wholesale.V2_PATH)
    def wholesale_projection_v2(snapshot: wholesale.SnapshotV2):
        return wholesale.project_v2(database, snapshot)

    @app.post(reservations.PATH)
    def reserve_wholesale(request: reservations.ReservationRequest):
        return reservations.reserve(database, request)

    @app.post(reservations.PATH + "/preview")
    def preview_reservations(snapshot: wholesale.SnapshotV2):
        return reservations.preview(database, snapshot)

    @app.post(reservations.PATH + "/transition")
    def transition_reservation(change: reservations.ReservationChange):
        return reservations.transition(database, change)

    @app.get("/health")
    def health():
        try:
            if not ready(database):
                raise HTTPException(status_code=503, detail="Database not ready")
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="Database unavailable") from None
        return {"status": "ok"}

    @app.get("/api/worker/status")
    def worker_status():
        return read_status(database)

    @app.get("/api/pos/manual-sync")
    def manual_sync_status():
        return {**read_request(database), "throttle_seconds": THROTTLE_SECONDS}

    @app.post("/api/pos/manual-sync", status_code=202)
    def request_manual_sync(request: Request):
        if not request.app.state.credentials:
            raise HTTPException(403, "Authentication must be configured for manual synchronization")
        worker = read_status(database)
        if ("POS sync" not in worker.get("jobs", {}) or
                not check_worker_health({**os.environ, "BREWFORECAST_DB": str(database)})["healthy"]):
            raise HTTPException(503, "POS worker is not available")
        row, outcome = enqueue(database)
        return JSONResponse({**row, "outcome": outcome, "throttle_seconds": THROTTLE_SECONDS},
                            status_code=429 if outcome == "throttled" else 202)

    @app.get("/api/about")
    def about():
        return {"started_at": started_at}

    @app.get("/api/pos/history")
    def pos_history():
        with connection(database) as db:
            db.execute("BEGIN")
            return receipt_history(db)

    app.include_router(logs_router(database))
    app.include_router(catalog_router(database))
    app.include_router(inventory_router(database))
    app.include_router(forecast_router(database))
    app.include_router(production_router(database))
    app.include_router(monthly_history_router(database))
    app.include_router(packaging_router(database))
    app.include_router(serving_history_router(database))

    if public.is_dir():
        app.mount("/", StaticFiles(directory=public, html=True), name="web")

    return app


app = create_app()
