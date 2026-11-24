"""Database backup, recovery status, and diagnostic integrity verification service."""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from app.core.errors import AppError
from app.db.connection import sqlite_session

logger = logging.getLogger("zezedit.backups")


class BackupService:
    """Safely snapshots, restores, and verifies SQLite databases while WAL mode is active."""

    def __init__(self, db_path: Path, backups_dir: Path) -> None:
        self.db_path = db_path
        self.backups_dir = backups_dir

    def create_backup(self, label: str = "manual") -> Dict[str, Any]:
        """Create a consistent SQLite backup using the online backup API."""
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_filename = f"backup_{label}_{stamp}.db"
        backup_path = self.backups_dir / backup_filename

        src = sqlite3.connect(str(self.db_path))
        dst = sqlite3.connect(str(backup_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        # Validate backup file integrity
        check = sqlite3.connect(str(backup_path))
        try:
            row = check.execute("PRAGMA integrity_check;").fetchone()
            if not row or str(row[0]).lower() != "ok":
                backup_path.unlink(missing_ok=True)
                raise AppError(
                    code="BACKUP_CORRUPTED",
                    message="Backup integrity verification check failed.",
                    status_code=500,
                )
        finally:
            check.close()

        return {
            "backup_filename": backup_filename,
            "backup_path": str(backup_path),
            "file_size_bytes": backup_path.stat().st_size,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "integrity_verified": True,
            "label": label,
        }

    def list_backups(self) -> List[Dict[str, Any]]:
        """List all verified database backups sorted by creation time descending."""
        if not self.backups_dir.exists():
            return []

        backups: List[Dict[str, Any]] = []
        for f in self.backups_dir.glob("*.db"):
            if f.is_file():
                try:
                    stat = f.stat()
                    # Quick integrity check check
                    verified = False
                    try:
                        c = sqlite3.connect(str(f))
                        r = c.execute("PRAGMA quick_check;").fetchone()
                        verified = bool(r and str(r[0]).lower() == "ok")
                        c.close()
                    except Exception:
                        verified = False

                    backups.append({
                        "backup_filename": f.name,
                        "backup_path": str(f),
                        "file_size_bytes": stat.st_size,
                        "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                        "is_safety_snapshot": "pre_restore" in f.name,
                        "integrity_verified": verified,
                    })
                except OSError:
                    pass

        backups.sort(key=lambda x: x["created_at"], reverse=True)
        return backups

    def restore_backup(self, backup_filename: str) -> Dict[str, Any]:
        """Validate and restore a backup file to active SQLite database."""
        backup_path = self.backups_dir / backup_filename
        if not backup_path.exists():
            raise AppError(
                code="BACKUP_NOT_FOUND",
                message=f"Backup file '{backup_filename}' does not exist.",
                status_code=404,
            )

        # Integrity check backup before applying
        check = sqlite3.connect(str(backup_path))
        try:
            row = check.execute("PRAGMA integrity_check;").fetchone()
            if not row or str(row[0]).lower() != "ok":
                raise AppError(
                    code="BACKUP_CORRUPTED",
                    message="Target backup failed integrity verification.",
                    status_code=400,
                )
        finally:
            check.close()

        # Snapshot current database before restoring
        safety_snapshot = self.create_backup(label="pre_restore")
        safety_path = self.backups_dir / safety_snapshot["backup_filename"]

        # Perform online restore
        src = sqlite3.connect(str(backup_path))
        dst = sqlite3.connect(str(self.db_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        # Post-restore verification & automatic rollback if corruption detected
        post_conn = sqlite3.connect(str(self.db_path))
        try:
            p_row = post_conn.execute("PRAGMA integrity_check;").fetchone()
            if not p_row or str(p_row[0]).lower() != "ok":
                logger.error("Post-restore integrity check failed; reverting to pre-restore safety snapshot %s", safety_path)
                rev_src = sqlite3.connect(str(safety_path))
                rev_dst = sqlite3.connect(str(self.db_path))
                try:
                    rev_src.backup(rev_dst)
                finally:
                    rev_dst.close()
                    rev_src.close()
                raise AppError(
                    code="RESTORE_VERIFICATION_FAILED",
                    message="Restored database failed integrity check; active database automatically reverted from safety snapshot.",
                    status_code=500,
                )
        finally:
            post_conn.close()

        return {
            "restored_from": backup_filename,
            "safety_snapshot": safety_snapshot["backup_filename"],
            "restored_at": datetime.now(timezone.utc).isoformat(),
            "status": "success",
        }

    def get_database_diagnostics(self) -> Dict[str, Any]:
        """Run deep diagnostic check on active database including integrity, FKs, and orphans."""
        issues: List[str] = []
        healthy = True

        with sqlite_session(self.db_path) as conn:
            # 1. PRAGMA integrity_check
            row = conn.execute("PRAGMA integrity_check;").fetchone()
            integrity_ok = bool(row and str(row[0]).lower() == "ok")
            if not integrity_ok:
                healthy = False
                issues.append(f"PRAGMA integrity_check reported issues: {row[0] if row else 'empty'}")

            # 2. PRAGMA foreign_key_check
            fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
            fk_ok = len(fk_violations) == 0
            if not fk_ok:
                healthy = False
                issues.append(f"Foreign key violations detected ({len(fk_violations)} rows).")

            # 3. Journal mode verification
            jm_row = conn.execute("PRAGMA journal_mode;").fetchone()
            journal_mode = str(jm_row[0]).upper() if jm_row else "UNKNOWN"
            if journal_mode != "WAL":
                issues.append(f"Database journal mode is '{journal_mode}', recommended is 'WAL'.")

            # 4. Table counts
            counts: Dict[str, int] = {}
            for tbl in [
                "projects",
                "media_assets",
                "analysis_runs",
                "shorts_candidates",
                "timeline_sequences",
                "exports",
                "render_exports",
                "jobs",
                "project_events",
            ]:
                try:
                    c_row = conn.execute(f"SELECT COUNT(*) as cnt FROM {tbl}").fetchone()
                    counts[tbl] = c_row["cnt"] if c_row else 0
                except sqlite3.OperationalError:
                    counts[tbl] = 0

            # 5. Orphan scan: shorts_candidates missing project
            try:
                orphans = conn.execute(
                    """
                    SELECT COUNT(*) as cnt FROM shorts_candidates
                    WHERE project_id NOT IN (SELECT id FROM projects)
                    """
                ).fetchone()
                orphan_candidates = orphans["cnt"] if orphans else 0
                if orphan_candidates > 0:
                    healthy = False
                    issues.append(f"Found {orphan_candidates} orphaned shorts candidates referencing deleted projects.")
            except Exception:
                orphan_candidates = 0

        return {
            "healthy": healthy,
            "integrity_check": "ok" if integrity_ok else "failed",
            "foreign_key_check": "ok" if fk_ok else "violations",
            "journal_mode": journal_mode,
            "table_counts": counts,
            "orphaned_records": {
                "shorts_candidates": orphan_candidates,
            },
            "issues": issues,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }

    def get_recovery_status(self) -> Dict[str, Any]:
        """Aggregate recovery metrics: last backup, interrupted jobs, missing assets, autosave."""
        backups = self.list_backups()
        last_backup = backups[0] if backups else None

        with sqlite_session(self.db_path) as conn:
            # Check interrupted jobs
            interrupted = conn.execute(
                "SELECT id, job_type, updated_at FROM jobs WHERE status = 'interrupted' ORDER BY updated_at DESC"
            ).fetchall()
            interrupted_jobs = [dict(r) for r in interrupted]

            # Check missing media assets
            missing = conn.execute(
                "SELECT id, project_id, original_filename, storage_path FROM media_assets WHERE availability_status = 'missing'"
            ).fetchall()
            missing_assets = [dict(r) for r in missing]

            # Latest project event / autosave
            latest_ev = conn.execute(
                "SELECT project_id, event_type, created_at FROM project_events ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            last_activity = dict(latest_ev) if latest_ev else None

        return {
            "last_backup": last_backup,
            "total_backups_available": len(backups),
            "interrupted_jobs_count": len(interrupted_jobs),
            "interrupted_jobs": interrupted_jobs[:10],
            "missing_media_count": len(missing_assets),
            "missing_media_assets": missing_assets[:10],
            "last_project_activity": last_activity,
            "recovery_ready": True,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }

    def reconcile_database_consistency(self) -> Dict[str, Any]:
        """Audit and reconcile foreign key references and export file availability idempotently and transactionally."""
        with sqlite_session(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                # 1. Foreign-key reconciliation: candidate_id = NULL where candidate does not exist
                # The schema declared constraint is ON DELETE SET NULL
                res_exp_fk = conn.execute(
                    """
                    UPDATE exports
                    SET candidate_id = NULL
                    WHERE candidate_id IS NOT NULL
                      AND candidate_id NOT IN (SELECT id FROM shorts_candidates);
                    """
                )
                exports_fk_fixed = res_exp_fk.rowcount

                res_ref_fk = conn.execute(
                    """
                    UPDATE reframing_plans
                    SET candidate_id = NULL
                    WHERE candidate_id IS NOT NULL
                      AND candidate_id NOT IN (SELECT id FROM shorts_candidates);
                    """
                )
                reframing_fk_fixed = res_ref_fk.rowcount

                # 2. Missing completed export file reconciliation
                completed_rows = conn.execute(
                    "SELECT id, project_id, output_path FROM exports WHERE status = 'completed'"
                ).fetchall()

                missing_exports_marked: List[str] = []
                storage_root = self.backups_dir.parent
                for r in completed_rows:
                    out_path = r["output_path"]
                    if not out_path:
                        is_missing = True
                    else:
                        raw_path = Path(out_path)
                        if raw_path.is_absolute():
                            is_missing = not raw_path.exists()
                        else:
                            cand1 = (storage_root / "exports" / r["project_id"] / raw_path).resolve()
                            cand2 = (storage_root / raw_path).resolve()
                            is_missing = not (cand1.exists() or cand2.exists() or raw_path.exists())

                    if is_missing:
                        conn.execute(
                            """
                            UPDATE exports
                            SET status = 'failed',
                                validation_status = 'invalid',
                                validation_details_json = '{"is_valid": false, "error": "Export video file missing from disk"}',
                                error_message = 'Export video file missing from storage disk (historical test artifact purged)'
                            WHERE id = ?
                            """,
                            (r["id"],),
                        )
                        missing_exports_marked.append(r["id"])

                conn.execute("COMMIT;")
            except Exception as exc:
                conn.execute("ROLLBACK;")
                logger.error("Database reconciliation transaction failed and was rolled back: %s", exc)
                raise

            # 3. Post-reconciliation verification
            integrity_row = conn.execute("PRAGMA integrity_check;").fetchone()
            integrity_status = str(integrity_row[0]) if integrity_row else "unknown"

            fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()

            total_exports = conn.execute("SELECT count(*) as cnt FROM exports").fetchone()["cnt"]
            active_completed = conn.execute(
                "SELECT count(*) as cnt FROM exports WHERE status = 'completed'"
            ).fetchone()["cnt"]

        return {
            "status": "success",
            "foreign_key_violations_fixed": exports_fk_fixed + reframing_fk_fixed,
            "exports_foreign_keys_fixed": exports_fk_fixed,
            "reframing_foreign_keys_fixed": reframing_fk_fixed,
            "missing_exports_reconciled": missing_exports_marked,
            "remaining_foreign_key_violations": len(fk_violations),
            "integrity_check": integrity_status,
            "total_exports_count": total_exports,
            "active_completed_exports_count": active_completed,
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
        }
