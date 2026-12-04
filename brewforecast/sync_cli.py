"""Run a read-only sync explicitly; scheduling is a separate integration."""
import os

from brewforecast.db import initialize
from brewforecast.loyverse import LoyverseClient
from brewforecast.sync import synchronize


def main():
    database = os.environ.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")
    token = os.environ.get("LOYVERSE_API_TOKEN", "")
    with LoyverseClient(token) as client:
        initialize(database)
        for resource in ("stores", "categories", "items", "receipts"):
            print(f"{resource}: {synchronize(database, client, resource)} records processed")


if __name__ == "__main__":
    main()
