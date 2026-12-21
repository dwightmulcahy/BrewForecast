"""SQLite schema and transactional connection lifecycle."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3

SCHEMA_VERSION = 20


@contextmanager
def connection(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 10000")
        with db:
            yield db
    finally:
        db.close()


def initialize(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connection(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("Database schema is newer than this application")
        if version == 0:
            db.execute("""
                CREATE TABLE beers (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    keg_ml INTEGER NOT NULL CHECK (keg_ml > 0),
                    loss_bps INTEGER NOT NULL CHECK (loss_bps >= 0 AND loss_bps < 10000),
                    lead_days INTEGER NOT NULL CHECK (lead_days >= 0),
                    safety_days INTEGER NOT NULL CHECK (safety_days >= 0)
                )
            """)
            db.execute("PRAGMA user_version = 1")
        if version < 2:
            db.execute("""CREATE TABLE pos_records (
                resource TEXT NOT NULL, record_id TEXT NOT NULL,
                updated_at TEXT NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(resource, record_id)
            )""")
            db.execute("""CREATE TABLE sync_state (
                resource TEXT PRIMARY KEY, watermark TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 2")
        if version < 3:
            db.execute("ALTER TABLE beers ADD COLUMN style TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE beers ADD COLUMN batch_yield_ml INTEGER NOT NULL DEFAULT 0 CHECK(batch_yield_ml >= 0)")
            db.execute("ALTER TABLE beers ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))")
            db.execute("""CREATE TABLE product_mappings (
                variant_id TEXT PRIMARY KEY,
                beer_id INTEGER REFERENCES beers(id),
                serving_ml INTEGER NOT NULL CHECK(serving_ml >= 0),
                channel TEXT NOT NULL CHECK(channel IN ('draft','can','distribution','ignored')),
                CHECK((channel = 'ignored' AND beer_id IS NULL AND serving_ml = 0)
                    OR (channel != 'ignored' AND beer_id IS NOT NULL AND serving_ml > 0))
            )""")
            db.execute("PRAGMA user_version = 3")
        if version < 4:
            db.execute("""CREATE TABLE stock_events (
                id INTEGER PRIMARY KEY,
                event_key TEXT NOT NULL UNIQUE,
                beer_id INTEGER NOT NULL REFERENCES beers(id),
                stock_type TEXT NOT NULL CHECK(stock_type IN ('draft','can')),
                occurred_at TEXT NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('count','packaged','waste','adjustment','distribution')),
                volume_ml INTEGER NOT NULL,
                note TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                CHECK(kind != 'count' OR volume_ml >= 0)
            )""")
            db.execute("CREATE INDEX stock_events_lookup ON stock_events(beer_id, stock_type, occurred_at, id)")
            db.execute("PRAGMA user_version = 4")
        if version < 5:
            db.execute("""CREATE TABLE equipment (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK(kind IN ('brewhouse','fermenter','brite')),
                capacity_ml INTEGER NOT NULL CHECK(capacity_ml > 0),
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
            )""")
            db.execute("""CREATE TABLE batches (
                id INTEGER PRIMARY KEY, batch_key TEXT NOT NULL UNIQUE,
                beer_id INTEGER NOT NULL REFERENCES beers(id),
                brew_date TEXT NOT NULL, transfer_date TEXT NOT NULL,
                ready_date TEXT NOT NULL,
                brewhouse_id INTEGER NOT NULL REFERENCES equipment(id),
                fermenter_id INTEGER NOT NULL REFERENCES equipment(id),
                brite_id INTEGER NOT NULL REFERENCES equipment(id),
                draft_ml INTEGER NOT NULL CHECK(draft_ml >= 0),
                can_ml INTEGER NOT NULL CHECK(can_ml >= 0),
                status TEXT NOT NULL CHECK(status IN ('planned','brewing','fermenting','conditioning','completed','cancelled')),
                CHECK(draft_ml + can_ml > 0)
            )""")
            for kind, count, label in (('brewhouse',1,'Brewhouse'),('fermenter',5,'FV'),('brite',2,'Brite')):
                for number in range(1, count + 1):
                    db.execute("INSERT INTO equipment(name,kind,capacity_ml) VALUES (?,?,?)",
                               (f"{label} {number}", kind, 821448))
            db.execute("PRAGMA user_version = 5")
        if version < 6:
            db.execute("""CREATE TABLE notification_state (
                fingerprint TEXT PRIMARY KEY,
                sent_at TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 6")
        if version < 7:
            db.execute("""CREATE TABLE mapping_audit (
                id INTEGER PRIMARY KEY, variant_id TEXT NOT NULL,
                old_mapping TEXT NOT NULL, new_mapping TEXT NOT NULL,
                reason TEXT NOT NULL, changed_at TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 7")
        if version < 8:
            db.execute("""CREATE TABLE monthly_sales (
                month TEXT PRIMARY KEY NOT NULL,
                taproom_pints INTEGER NOT NULL CHECK(taproom_pints >= 0),
                distribution_kegs INTEGER NOT NULL CHECK(distribution_kegs >= 0),
                distribution_cans INTEGER NOT NULL CHECK(distribution_cans >= 0),
                pint_ml INTEGER NOT NULL CHECK(pint_ml > 0),
                keg_ml INTEGER NOT NULL CHECK(keg_ml > 0),
                can_ml INTEGER NOT NULL CHECK(can_ml > 0),
                imported_at TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 8")
        if version < 9:
            db.execute("""CREATE TABLE packaging_settings (
                effective_month TEXT PRIMARY KEY NOT NULL,
                pint_ml INTEGER NOT NULL CHECK(pint_ml BETWEEN 1 AND 10000),
                keg_ml INTEGER NOT NULL CHECK(keg_ml BETWEEN 1 AND 1000000),
                can_ml INTEGER NOT NULL CHECK(can_ml BETWEEN 1 AND 10000)
            )""")
            db.executemany("INSERT INTO packaging_settings VALUES (?,?,?,?)",
                           [("0001-01-01",473,19558,473),("2026-08-01",473,19558,355)])
            db.execute("PRAGMA user_version = 9")

        if version < 10:
            db.execute("""CREATE TABLE forecast_settings (
                id INTEGER PRIMARY KEY CHECK(id=1),
                include_keg_distribution INTEGER NOT NULL CHECK(include_keg_distribution IN (0,1))
            )""")
            db.execute("INSERT INTO forecast_settings VALUES (1,1)")
            db.execute("PRAGMA user_version = 10")

        if version < 11:
            db.execute("ALTER TABLE beers ADD COLUMN supply_type TEXT NOT NULL DEFAULT 'house_brewed' CHECK(supply_type IN ('house_brewed','purchased'))")
            db.execute("ALTER TABLE beers ADD COLUMN supplier TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE beers ADD COLUMN purchase_lead_days INTEGER NOT NULL DEFAULT 7 CHECK(purchase_lead_days BETWEEN 0 AND 365)")
            db.execute("PRAGMA user_version = 11")

        if version < 12:
            db.execute("ALTER TABLE stock_events ADD COLUMN revision INTEGER NOT NULL DEFAULT 1 CHECK(revision >= 1)")
            db.execute("ALTER TABLE stock_events ADD COLUMN deleted_at TEXT")
            db.execute("""CREATE TABLE stock_event_audit (
                id INTEGER PRIMARY KEY,
                event_id INTEGER NOT NULL REFERENCES stock_events(id),
                action TEXT NOT NULL CHECK(action IN ('edit','delete','restore')),
                old_event TEXT NOT NULL,
                new_event TEXT NOT NULL,
                changed_at TEXT NOT NULL,
                actor TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX stock_event_audit_lookup ON stock_event_audit(event_id, id)")
            db.execute("PRAGMA user_version = 12")

        if version < 13:
            db.execute("ALTER TABLE stock_events ADD COLUMN original_quantity TEXT")
            db.execute("ALTER TABLE stock_events ADD COLUMN original_unit TEXT CHECK(original_unit IN ('sixtel','bbl','l','ml','can'))")
            db.execute("PRAGMA user_version = 13")

        if version < 14:
            db.execute("""CREATE TABLE IF NOT EXISTS pos_month_verification (
                month TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                verified_at TEXT NOT NULL,
                note TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 14")

        if version < 15:
            db.execute("ALTER TABLE beers ADD COLUMN draft_enabled INTEGER NOT NULL DEFAULT 1 CHECK(draft_enabled IN (0,1))")
            db.execute("ALTER TABLE beers ADD COLUMN can_enabled INTEGER NOT NULL DEFAULT 1 CHECK(can_enabled IN (0,1))")
            db.execute("ALTER TABLE beers ADD COLUMN can_inventory_mode TEXT NOT NULL DEFAULT 'separate' CHECK(can_inventory_mode IN ('separate','on_demand'))")
            db.execute("ALTER TABLE beers ADD COLUMN can_ml INTEGER NOT NULL DEFAULT 355 CHECK(can_ml BETWEEN 1 AND 10000)")
            db.execute("ALTER TABLE beers ADD COLUMN can_loss_bps INTEGER NOT NULL DEFAULT 0 CHECK(can_loss_bps BETWEEN 0 AND 9999)")
            db.execute("PRAGMA user_version = 15")

        if version < 16:
            db.execute("""CREATE TABLE IF NOT EXISTS manual_sync (
                id INTEGER PRIMARY KEY CHECK(id=1),
                state TEXT NOT NULL CHECK(state IN ('queued','running','succeeded','failed','interrupted')),
                requested_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            )""")
            db.execute("PRAGMA user_version = 16")

        if version < 17:
            db.execute("""CREATE TABLE IF NOT EXISTS variant_serving_history (
                variant_id TEXT NOT NULL REFERENCES product_mappings(variant_id),
                effective_date TEXT NOT NULL,
                serving_ml INTEGER NOT NULL CHECK(serving_ml BETWEEN 1 AND 10000000),
                reason TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                PRIMARY KEY(variant_id, effective_date)
            )""")
            db.execute("PRAGMA user_version = 17")

        if version < 18:
            db.execute("""CREATE TABLE IF NOT EXISTS variant_serving_audit (
                id INTEGER PRIMARY KEY,
                variant_id TEXT NOT NULL REFERENCES product_mappings(variant_id),
                old_entry TEXT NOT NULL,
                new_entry TEXT NOT NULL,
                reason TEXT NOT NULL,
                changed_at TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 18")

        if version < 19:
            db.execute("""CREATE TABLE IF NOT EXISTS safety_stock_policies (
                beer_id INTEGER NOT NULL REFERENCES beers(id),
                stock_type TEXT NOT NULL CHECK(stock_type IN ('draft','can')),
                policy_json TEXT NOT NULL,
                PRIMARY KEY(beer_id, stock_type)
            )""")
            db.execute("PRAGMA user_version = 19")

        if version < 20:
            db.execute("""CREATE TABLE IF NOT EXISTS wholesale_reservations (
                event_id TEXT PRIMARY KEY, original_json TEXT NOT NULL,
                event_json TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )""")
            db.execute("PRAGMA user_version = 20")


def ready(path):
    with connection(path) as db:
        return db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
