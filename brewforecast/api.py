"""BrewForecast HTTP application."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from brewforecast.auth import authorized
from brewforecast.catalog import catalog_router
from brewforecast.db import initialize, ready
from brewforecast.inventory import inventory_router
from brewforecast.forecast import forecast_router
from brewforecast.production import production_router


def create_app(database=None, *, public=None, credentials=None):
    database = database or os.environ.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")
    public = Path(public or os.environ.get("BREWFORECAST_PUBLIC", "dist/web"))
    started_at = datetime.now(timezone.utc).isoformat()

    @asynccontextmanager
    async def lifespan(app):
        configured = credentials
        if configured is None:
            password = os.environ.get("BREWFORECAST_PASSWORD", "")
            if password:
                configured = (os.environ.get("BREWFORECAST_USERNAME", "admin"), password)
        if os.environ.get("BREWFORECAST_REQUIRE_AUTH") == "1" and not configured:
            raise RuntimeError("BrewForecast credentials are required")
        app.state.credentials = configured
        initialize(database)
        yield

    app = FastAPI(title="BrewForecast", lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security(request: Request, call_next):
        configured = request.app.state.credentials
        if request.url.path != "/health" and configured and not authorized(
            request.headers.get("Authorization", ""), *configured
        ):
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
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        return response

    @app.get("/health")
    def health():
        try:
            if not ready(database):
                raise HTTPException(status_code=503, detail="Database not ready")
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="Database unavailable") from None
        return {"status": "ok"}

    @app.get("/api/about")
    def about():
        return {"started_at": started_at}

    app.include_router(catalog_router(database))
    app.include_router(inventory_router(database))
    app.include_router(forecast_router(database))
    app.include_router(production_router(database))

    if public.is_dir():
        app.mount("/", StaticFiles(directory=public, html=True), name="web")

    return app


app = create_app()
