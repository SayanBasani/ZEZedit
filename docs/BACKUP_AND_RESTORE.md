# ZEZEdit 2.0 — Disaster Recovery, Backup & Restore Guide

This operational guide details backup, recovery, and integrity verification procedures for ZEZEdit 2.0.

---

## 1. Data Integrity Model

1. **SQLite Relational State:** `storage/db/zezedit.db` using `WAL` journal mode and foreign key constraints (migrations `0001`–`0040`).
2. **Media & Export Storage:** `storage/media`, `storage/proxies`, `storage/thumbnails`, `storage/analysis`, `storage/shorts`, and `storage/exports`.
3. **Cryptographic Key:** `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` in `.env`, required for AES-256-GCM decryption of `access_token_enc` and `refresh_token_enc` in `social_accounts`.

> [!IMPORTANT]
> Always back up the SQLite database, `storage/` media directories, and `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` together. Restoring a database without its matching encryption key renders stored OAuth tokens undecryptable.

---

## 2. Backup Procedures

### A. Online SQLite Backup (Zero Downtime)
```python
import sqlite3
from pathlib import Path
from datetime import datetime

storage_db = Path("D:/ZezEdit/storage/db/zezedit.db")
backup_dir = Path("D:/ZezEdit/storage/backups")
backup_dir.mkdir(parents=True, exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
backup_file = backup_dir / f"zezedit_backup_{timestamp}.db"

src = sqlite3.connect(str(storage_db))
dst = sqlite3.connect(str(backup_file))
with dst:
    src.backup(dst, pages=100)
src.close()
dst.close()
```

### B. Full Cold Backup (Application Stopped)
1. Stop running ZEZEdit backend/frontend processes so `zezedit.db` is not locked.
2. Archive `D:\ZezEdit\storage` and `D:\ZezEdit\.env` together into a secure, offline backup location.

---

## 3. Restore & Verification Procedure

> [!NOTE]
> Live restore against the active production database was **not** executed during release-gate verification; isolated backup/restore integrity was verified in Phase 6.

1. **Stop the application** and confirm no process holds `storage/db/zezedit.db`.
2. **Restore files:** Copy the backed-up `.db` file to `storage/db/zezedit.db`, remove stale `-wal` / `-shm` sidecar files if restoring a cold snapshot, restore `storage/media` and `storage/exports`, and ensure `.env` contains the matching `ZEZEDIT_SOCIAL_ENCRYPTION_KEY`.
3. **Verify SQLite integrity before restart:**
   ```powershell
   & "D:\ZezEdit\backend\.venv\Scripts\python.exe" -c "import sqlite3; conn = sqlite3.connect('D:/ZezEdit/storage/db/zezedit.db'); print('Integrity:', conn.execute('PRAGMA integrity_check;').fetchall()); print('FK Check:', conn.execute('PRAGMA foreign_key_check;').fetchall()); ver = conn.execute('SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1;').fetchone(); print('Schema Version:', ver[0])"
   ```
   Expected output: `Integrity: [('ok',)]`, `FK Check: []`, `Schema Version: 0040`.

---

## 4. Disaster Recovery Scenarios

| Scenario | Impact | Remediation |
| :--- | :--- | :--- |
| **Database Corruption / WAL Desync** | SQLite open/query failure | Stop server, restore latest clean `.db` snapshot from `storage/backups`, verify `PRAGMA integrity_check = ok`. |
| **Accidental Media Deletion** | Missing source files | Relink source media from the UI or inspect storage diagnostics. |
| **Lost `ZEZEDIT_SOCIAL_ENCRYPTION_KEY`** | `SOCIAL_CREDENTIAL_DECRYPTION_FAILED` (`401`) | Configure a valid 256-bit key in `.env`, clear/remove affected `social_accounts` rows (whose tokens are stored in `access_token_enc` and `refresh_token_enc`), and reconnect accounts via OAuth. Local projects, timelines, and exports are unaffected. |
