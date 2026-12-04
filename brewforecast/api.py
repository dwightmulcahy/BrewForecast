"""Application factory; production deployment is a separate phase."""
from contextlib import asynccontextmanager
import os
import sqlite3

from fastapi import FastAPI, HTTPException

from brewforecast.db import initialize, ready


def create_app(database=None):
    database = database or os.environ.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")

    @asynccontextmanager
    async def lifespan(_app):
        initialize(database)
        yield

    app = FastAPI(title="BrewForecast", lifespan=lifespan)

    @app.get("/health")
    def health():
        try:
            if not ready(database):
                raise HTTPException(status_code=503, detail="Database not ready")
        except sqlite3.Error:
            raise HTTPException(status_code=503, detail="Database unavailable") from None
        return {"status": "ok"}

    return app


app = create_app()
