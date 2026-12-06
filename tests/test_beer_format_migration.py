"""Regression coverage for populated pre-format databases."""
from brewforecast.db import connection, initialize, SCHEMA_VERSION


def test_v14_format_migration_preserves_inventory(tmp_path):
    path = tmp_path / "legacy.sqlite"
    initialize(path)
    with connection(path) as db:
        for column in ("draft_enabled", "can_enabled", "can_inventory_mode",
                       "can_ml", "can_loss_bps"):
            db.execute(f"ALTER TABLE beers DROP COLUMN {column}")
        db.execute("DROP TABLE manual_sync")
        db.execute("PRAGMA user_version = 14")
        db.executemany(
            """INSERT INTO beers
            (id,name,keg_ml,loss_bps,lead_days,safety_days,supply_type,supplier)
            VALUES (?,?,?,?,?,?,?,?)""",
            [(1,"Synthetic house",19558,400,14,7,"house_brewed",""),
             (2,"Synthetic purchased",19558,0,0,7,"purchased","Synthetic supplier")],
        )
        db.executemany("INSERT INTO product_mappings VALUES (?,?,?,?)",
                       [("draft",1,473,"draft"),("can",1,355,"can"),
                        ("purchased",2,473,"can")])
        db.executemany(
            """INSERT INTO stock_events
            (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at,
             original_quantity,original_unit)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            [("draft-count",1,"draft","2026-01-01","count",39116,"",
              "2026-01-01","2","sixtel"),
             ("can-count",1,"can","2026-01-01","count",3550,"",
              "2026-01-01","10","can"),
             ("purchased-count",2,"can","2026-01-01","count",4730,"",
              "2026-01-01","10","can")],
        )
        db.execute("""INSERT INTO batches
            (batch_key,beer_id,brew_date,transfer_date,ready_date,brewhouse_id,
             fermenter_id,brite_id,draft_ml,can_ml,status)
            VALUES ('synthetic',1,'2026-01-01','2026-01-05','2026-01-10',
                    1,2,7,39000,3550,'planned')""")
        tables = ("product_mappings", "stock_events", "batches", "packaging_settings")
        before = {table: [tuple(row) for row in db.execute(
            f"SELECT * FROM {table} ORDER BY 1")] for table in tables}
        old_beers = [dict(row) for row in db.execute("SELECT * FROM beers ORDER BY id")]
    initialize(path)
    initialize(path)
    with connection(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        for table in tables:
            assert [tuple(row) for row in db.execute(
                f"SELECT * FROM {table} ORDER BY 1")] == before[table]
        for old, new in zip(old_beers, db.execute("SELECT * FROM beers ORDER BY id"), strict=True):
            assert all(new[key] == value for key, value in old.items())
            assert (new["draft_enabled"], new["can_enabled"],
                    new["can_inventory_mode"], new["can_ml"],
                    new["can_loss_bps"]) == (1, 1, "separate", 355, 0)
