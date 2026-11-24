import sqlite3

conn = sqlite3.connect(r"D:\ZezEdit\storage\db\zezedit.db")
conn.execute(
    """
    INSERT OR IGNORE INTO projects (id, name, description, status, storage_subdir, created_at, updated_at)
    VALUES ('proj_p4_1_acceptance', 'P4.1 Hardware Acceptance Project', 'Acceptance test project for P4.1 hybrid encoding', 'active', 'proj_p4_1_acceptance', '2026-11-22T12:00:00Z', '2026-11-22T12:00:00Z')
    """
)
conn.commit()
fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
integrity = conn.execute("PRAGMA integrity_check;").fetchall()
print("FK Violations:", fk_violations)
print("Integrity Check:", integrity)
conn.close()
