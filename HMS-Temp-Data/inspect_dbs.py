"""Read-only inspection of candidate temp fullbook databases."""
import sqlite3, sys, os

paths = [
    r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\fullbook-review-data\hms.db",
    r"D:\Documents\HMS-Creative-Engine\HMS-Creative-Engine-0.6.0\HMS-Temp-Data\runtime-data\hms.db",
    r"D:\Documents\HMS-Creative-Engine\Runtime\DevData\CodeBuddy\hms.db",
]
for p in paths:
    print("==", p, os.path.getsize(p) if os.path.exists(p) else "MISSING")
    if not os.path.exists(p):
        continue
    c = sqlite3.connect("file:" + p.replace("\\", "/") + "?mode=ro", uri=True)
    uv = c.execute("PRAGMA user_version").fetchone()[0]
    tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    print("user_version:", uv, "tables:", len(tables))
    if "staging_assets" in tables:
        print("staging_assets:", c.execute("SELECT count(*) FROM staging_assets").fetchone()[0])
        print("revisions:", c.execute("SELECT count(*) FROM staging_asset_revisions").fetchone()[0])
    c.close()
