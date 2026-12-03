"""Project management domain service."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from app.core.config import Settings
from app.core.errors import AppError
from app.db.connection import sqlite_session
from app.models.entities import ProjectEventRecord, ProjectRecord


class ProjectService:
    """Manages project lifecycles, configuration, and event tracking."""

    def __init__(self, settings: Settings, db_path: Path) -> None:
        self.settings = settings
        self.db_path = db_path

    def create_project(
        self,
        name: str,
        description: Optional[str] = None,
        project_config: Optional[dict] = None,
    ) -> ProjectRecord:
        """Create a new project record and record event."""
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        storage_subdir = project_id
        config_payload = project_config or {}

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO projects (
                    id, name, description, status, project_config_json,
                    storage_subdir, created_at, updated_at, last_opened_at
                ) VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    name.strip(),
                    description.strip() if description else None,
                    json.dumps(config_payload),
                    storage_subdir,
                    now,
                    now,
                    now,
                ),
            )
            # Record creation event
            self._record_event_internal(
                conn,
                project_id,
                "project_created",
                f"Project '{name.strip()}' created",
                {"name": name.strip()},
            )

        return self.get_project(project_id)

    def get_or_create_default_project(self, name: Optional[str] = None) -> ProjectRecord:
        """Get the most recently active project, or create a default project if none exists."""
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE status = 'active' ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            if row:
                return self._row_to_record(row)
        return self.create_project(
            name=name or "Default Studio Project",
            description="Main video editing workspace",
        )

    def list_projects(self, include_archived: bool = False) -> List[ProjectRecord]:
        """List active projects, optionally including archived."""
        query = "SELECT * FROM projects"
        if not include_archived:
            query += " WHERE status = 'active'"
        query += " ORDER BY updated_at DESC"

        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(query).fetchall()
            return [self._row_to_record(row) for row in rows]

    def get_project(self, project_id: str) -> ProjectRecord:
        """Fetch project details by ID; updates last_opened_at."""
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if not row:
                raise AppError(
                    code="PROJECT_NOT_FOUND",
                    message=f"Project with ID '{project_id}' does not exist.",
                    status_code=404,
                )
            conn.execute(
                "UPDATE projects SET last_opened_at = ? WHERE id = ?",
                (now, project_id),
            )
            return self._row_to_record(row)

    def update_project(
        self,
        project_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        project_config: Optional[dict] = None,
    ) -> ProjectRecord:
        """Update project metadata or configuration."""
        existing = self.get_project(project_id)
        now = datetime.now(timezone.utc).isoformat()

        new_name = name.strip() if name is not None else existing.name
        new_desc = description.strip() if description is not None else existing.description
        new_config = (
            json.dumps(project_config)
            if project_config is not None
            else json.dumps(existing.project_config)
        )

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE projects
                SET name = ?, description = ?, project_config_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_desc, new_config, now, project_id),
            )
            self._record_event_internal(
                conn,
                project_id,
                "project_updated",
                f"Project '{new_name}' updated",
                {"updated_fields": [k for k, v in [("name", name), ("desc", description), ("config", project_config)] if v is not None]},
            )

        return self.get_project(project_id)

    def archive_project(self, project_id: str) -> ProjectRecord:
        """Archive a project."""
        self.get_project(project_id)
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE projects SET status = 'archived', archived_at = ?, updated_at = ? WHERE id = ?",
                (now, now, project_id),
            )
            self._record_event_internal(
                conn, project_id, "project_archived", "Project archived", {}
            )
        return self.get_project(project_id)

    def restore_project(self, project_id: str) -> ProjectRecord:
        """Restore an archived project."""
        self.get_project(project_id)
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE projects SET status = 'active', archived_at = NULL, updated_at = ? WHERE id = ?",
                (now, project_id),
            )
            self._record_event_internal(
                conn, project_id, "project_restored", "Project restored to active", {}
            )
        return self.get_project(project_id)

    def delete_project(self, project_id: str, confirmation: bool = False) -> dict:
        """Permanently delete project metadata and child assets with explicit confirmation.
        Returns audit summary of deleted and preserved resources.
        """
        if not confirmation:
            raise AppError(
                code="CONFIRMATION_REQUIRED",
                message="Project deletion requires explicit confirmation parameter.",
                status_code=400,
            )
        project = self.get_project(project_id)
        storage_root = self.settings.storage_root.resolve()

        files_removed = 0
        preserved_shared = 0
        preserved_paths: List[str] = []

        with sqlite_session(self.db_path) as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

            # Cancel active jobs associated with this project
            if "jobs" in tables:
                conn.execute(
                    "UPDATE jobs SET status = 'cancelled', updated_at = ? WHERE project_id = ? AND status IN ('queued', 'running')",
                    (datetime.now(timezone.utc).isoformat(), project_id),
                )

            # Clean up generated export video files belonging exclusively to this project
            if "exports" in tables:
                exports = conn.execute(
                    "SELECT output_path FROM exports WHERE project_id = ?",
                    (project_id,),
                ).fetchall()
                for exp in exports:
                    if exp["output_path"]:
                        ep = Path(exp["output_path"])
                        try:
                            if ep.exists() and ep.resolve().is_relative_to(storage_root):
                                ep.unlink(missing_ok=True)
                                files_removed += 1
                        except Exception:
                            pass

            # Query all media assets belonging to this project before deletion
            stored_file_ids = set()
            direct_storage_paths = []
            if "media_assets" in tables:
                assets = conn.execute(
                    "SELECT id, stored_file_id, storage_path, is_external, sha256 FROM media_assets WHERE project_id = ?",
                    (project_id,),
                ).fetchall()
                for a in assets:
                    if "stored_file_id" in a.keys() and a["stored_file_id"]:
                        stored_file_ids.add(a["stored_file_id"])
                    elif a["storage_path"]:
                        direct_storage_paths.append((a["storage_path"], bool(a["is_external"])))

            conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))

            # Reconcile reference counts for affected stored media files
            if "stored_media_files" in tables and stored_file_ids:
                now = datetime.now(timezone.utc).isoformat()
                for sf_id in stored_file_ids:
                    rem_row = conn.execute(
                        "SELECT COUNT(*) FROM media_assets WHERE stored_file_id = ? AND availability_status != 'deleted'",
                        (sf_id,),
                    ).fetchone()
                    rem = rem_row[0] if rem_row else 0
                    if rem > 0:
                        conn.execute(
                            "UPDATE stored_media_files SET reference_count = ?, updated_at = ? WHERE id = ?",
                            (rem, now, sf_id),
                        )
                        sf = conn.execute(
                            "SELECT storage_path FROM stored_media_files WHERE id = ?", (sf_id,)
                        ).fetchone()
                        if sf and sf["storage_path"]:
                            preserved_shared += 1
                            preserved_paths.append(str(sf["storage_path"]))
                    else:
                        sf = conn.execute(
                            "SELECT storage_path, is_external FROM stored_media_files WHERE id = ?", (sf_id,)
                        ).fetchone()
                        if sf and not sf["is_external"]:
                            p = Path(sf["storage_path"])
                            if p.is_file():
                                try:
                                    if p.resolve().is_relative_to(storage_root):
                                        p.unlink(missing_ok=True)
                                        files_removed += 1
                                except Exception:
                                    pass
                        conn.execute("DELETE FROM stored_media_files WHERE id = ?", (sf_id,))

            # Check direct storage paths without stored_file_id
            for sp, is_ext in direct_storage_paths:
                rem_row = conn.execute(
                    "SELECT COUNT(*) FROM media_assets WHERE storage_path = ? AND availability_status != 'deleted'",
                    (sp,),
                ).fetchone()
                rem = rem_row[0] if rem_row else 0
                if rem > 0:
                    preserved_shared += 1
                    preserved_paths.append(str(sp))
                elif not is_ext:
                    p = Path(sp)
                    try:
                        if p.is_file() and p.resolve().is_relative_to(storage_root):
                            p.unlink(missing_ok=True)
                            files_removed += 1
                    except Exception:
                        pass

        # Clean up project directories inside storage root safely
        from app.core.security import safe_delete_directory
        try:
            proj_dir = storage_root / "projects" / project_id
            if proj_dir.is_dir():
                safe_delete_directory(proj_dir, storage_root / "projects", storage_root)
        except Exception:
            pass

        return {
            "project_id": project_id,
            "deleted": True,
            "files_removed": files_removed,
            "shared_files_preserved": preserved_shared,
            "preserved_paths": preserved_paths,
        }

    def preview_bulk_delete_projects(self, project_ids: List[str]) -> dict:
        """Inspect and preview the impact of deleting one or more projects."""
        if not project_ids:
            return {
                "selected_projects": [],
                "total_selected": 0,
                "exclusive_exports_count": 0,
                "exclusive_media_count": 0,
                "shared_media_count": 0,
                "shared_media_titles": [],
                "active_jobs_count": 0,
                "can_safely_delete": True,
                "warnings": [],
            }

        selected_projects = []
        exclusive_exports = 0
        exclusive_media = 0
        shared_media_count = 0
        shared_media_titles: List[str] = []
        active_jobs = 0
        warnings: List[str] = []

        with sqlite_session(self.db_path) as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]

            for pid in project_ids:
                row = conn.execute("SELECT id, name, status, created_at FROM projects WHERE id = ?", (pid,)).fetchone()
                if not row:
                    warnings.append(f"Project '{pid}' does not exist.")
                    continue
                selected_projects.append(dict(row))

                # Count active jobs
                if "jobs" in tables:
                    j_row = conn.execute(
                        "SELECT COUNT(*) FROM jobs WHERE project_id = ? AND status IN ('queued', 'running')",
                        (pid,),
                    ).fetchone()
                    if j_row:
                        active_jobs += j_row[0]

                # Count exports
                if "exports" in tables:
                    e_row = conn.execute(
                        "SELECT COUNT(*) FROM exports WHERE project_id = ?",
                        (pid,),
                    ).fetchone()
                    if e_row:
                        exclusive_exports += e_row[0]

                # Inspect media assets for sharing across projects
                if "media_assets" in tables:
                    assets = conn.execute(
                        "SELECT id, original_filename, stored_file_id, storage_path, sha256 FROM media_assets WHERE project_id = ?",
                        (pid,),
                    ).fetchall()
                    for a in assets:
                        sf_id = a["stored_file_id"] if "stored_file_id" in a.keys() else None
                        sha = a["sha256"] if "sha256" in a.keys() else None
                        sp = a["storage_path"]
                        fn = a["original_filename"] or "Untitled Media"

                        # Check if any OTHER project references this file (outside the selected set)
                        placeholders = ",".join("?" for _ in project_ids)
                        if sf_id:
                            other = conn.execute(
                                f"SELECT COUNT(*) FROM media_assets WHERE stored_file_id = ? AND project_id NOT IN ({placeholders}) AND availability_status != 'deleted'",
                                [sf_id] + project_ids,
                            ).fetchone()
                        elif sha:
                            other = conn.execute(
                                f"SELECT COUNT(*) FROM media_assets WHERE sha256 = ? AND project_id NOT IN ({placeholders}) AND availability_status != 'deleted'",
                                [sha] + project_ids,
                            ).fetchone()
                        else:
                            other = conn.execute(
                                f"SELECT COUNT(*) FROM media_assets WHERE storage_path = ? AND project_id NOT IN ({placeholders}) AND availability_status != 'deleted'",
                                [sp] + project_ids,
                            ).fetchone()

                        if other and other[0] > 0:
                            shared_media_count += 1
                            if fn not in shared_media_titles and len(shared_media_titles) < 10:
                                shared_media_titles.append(fn)
                        else:
                            exclusive_media += 1

        if shared_media_count > 0:
            warnings.append(
                f"{shared_media_count} media file(s) are shared with other projects and will be safely PRESERVED on disk."
            )
        if active_jobs > 0:
            warnings.append(
                f"{active_jobs} active or queued background job(s) will be cancelled."
            )

        return {
            "selected_projects": selected_projects,
            "total_selected": len(selected_projects),
            "exclusive_exports_count": exclusive_exports,
            "exclusive_media_count": exclusive_media,
            "shared_media_count": shared_media_count,
            "shared_media_titles": shared_media_titles,
            "active_jobs_count": active_jobs,
            "can_safely_delete": len(selected_projects) > 0,
            "warnings": warnings,
        }

    def bulk_delete_projects(self, project_ids: List[str], confirmation: bool = False) -> dict:
        """Permanently delete multiple projects and their exclusive assets safely."""
        if not confirmation:
            raise AppError(
                code="CONFIRMATION_REQUIRED",
                message="Bulk project deletion requires explicit confirmation parameter.",
                status_code=400,
            )
        if len(project_ids) > 100:
            raise AppError(
                code="BATCH_SIZE_EXCEEDED",
                message="Cannot delete more than 100 projects in a single bulk operation.",
                status_code=400,
            )

        deleted: List[str] = []
        failed: List[str] = []
        failures: List[Dict[str, Any]] = []
        total_files_removed = 0
        total_preserved_shared = 0
        preserved_files_list: List[str] = []

        for pid in project_ids:
            try:
                res = self.delete_project(pid, confirmation=True)
                deleted.append(pid)
                total_files_removed += res.get("files_removed", 0)
                total_preserved_shared += res.get("shared_files_preserved", 0)
                for p in res.get("preserved_paths", []):
                    if p not in preserved_files_list:
                        preserved_files_list.append(p)
            except Exception as exc:
                failed.append(pid)
                failures.append({
                    "project_id": pid,
                    "error_code": getattr(exc, "code", "PROJECT_DELETE_FAILED"),
                    "message": str(exc),
                })

        return {
            "deleted_project_ids": deleted,
            "failed_project_ids": failed,
            "failures": failures,
            "preserved_shared_resources_count": total_preserved_shared,
            "preserved_shared_files": preserved_files_list,
            "files_removed_count": total_files_removed,
            "cleanup_pending_count": 0,
            "total_deleted": len(deleted),
        }


    def get_events(self, project_id: str, limit: int = 50) -> List[ProjectEventRecord]:
        """Fetch project activity event history."""
        self.get_project(project_id)
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM project_events WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
            return [
                ProjectEventRecord(
                    id=r["id"],
                    project_id=r["project_id"],
                    event_type=r["event_type"],
                    event_summary=r["event_summary"],
                    payload=json.loads(r["payload_json"] or "{}"),
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def _record_event_internal(
        self, conn, project_id: str, event_type: str, summary: str, payload: dict
    ) -> None:
        event_id = f"evt_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO project_events (id, project_id, event_type, event_summary, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (event_id, project_id, event_type, summary, json.dumps(payload), now),
        )

    def _row_to_record(self, row) -> ProjectRecord:
        return ProjectRecord(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            status=row["status"],
            project_config=json.loads(row["project_config_json"] or "{}"),
            storage_subdir=row["storage_subdir"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_opened_at=row["last_opened_at"],
            archived_at=row["archived_at"],
        )
