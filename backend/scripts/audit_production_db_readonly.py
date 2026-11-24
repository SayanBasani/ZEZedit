import sqlite3
import json

conn = sqlite3.connect("file:D:/ZezEdit/storage/db/zezedit.db?mode=ro", uri=True)
cur = conn.cursor()

fk_violations = cur.execute("PRAGMA foreign_key_check;").fetchall()
integrity = cur.execute("PRAGMA integrity_check;").fetchall()

tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;").fetchall()]
migrations = [r[0] for r in cur.execute("SELECT version FROM schema_migrations ORDER BY version;").fetchall()] if "schema_migrations" in tables else []

counts = {t: cur.execute(f"SELECT count(*) FROM [{t}]").fetchone()[0] for t in tables}

print("FK Violations:", fk_violations)
print("Integrity Check:", integrity)
print("Total Tables:", len(tables))
print("Migration Count:", len(migrations))
print("Latest Migrations:", migrations[-5:])
print("Key Counts:")
for key in ["projects", "media_assets", "video_clips", "exports", "export_batches", "characters", "timelines", "timeline_tracks", "timeline_clips"]:
    if key in counts:
        print(f"  {key}: {counts[key]}")

conn.close()
