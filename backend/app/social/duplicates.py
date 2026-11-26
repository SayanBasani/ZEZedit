"""Duplicate Video Upload Detection Engine (Stage 8 Part B).

Provides two-level duplicate detection:
  Level 1 — Exact file match via streaming SHA-256 fingerprinting.
  Level 2 — Content similarity via candidate and temporal interval correlation.
Provides user-controlled re-uploading without blocking intentional user requests.
"""

import hashlib
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.errors import NotFoundError
from app.db.connection import sqlite_session
from app.social.publishing.storage import resolve_safe_export_file
from app.social.schemas import DuplicateCheckResponse, DuplicateMatchItem

logger = logging.getLogger("zezedit.social.duplicates")

STREAMING_HASH_CHUNK_SIZE = 64 * 1024  # 64 KB streaming buffer for O(1) memory


def compute_streaming_sha256(file_path: Path, chunk_size: int = STREAMING_HASH_CHUNK_SIZE) -> str:
    """Stream file from disk in 64KB chunks to calculate SHA-256 with minimal RAM footprint."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def get_or_compute_export_sha256(
    conn: sqlite3.Connection,
    export_id: str,
    storage_root: Path,
) -> Optional[str]:
    """Retrieve cached SHA-256 for an export, or calculate and persist it if missing."""
    row = conn.execute(
        "SELECT id, output_path, sha256 FROM exports WHERE id = ?",
        (export_id,),
    ).fetchone()
    if not row:
        return None

    existing_hash = row["sha256"]
    if existing_hash and len(str(existing_hash).strip()) == 64:
        return str(existing_hash).strip()

    output_path = row["output_path"]
    if not output_path:
        return None

    try:
        resolved_file = resolve_safe_export_file(
            storage_root=storage_root,
            output_path=output_path,
        )
        calculated_hash = compute_streaming_sha256(resolved_file)
        conn.execute(
            "UPDATE exports SET sha256 = ? WHERE id = ?",
            (calculated_hash, export_id),
        )
        return calculated_hash
    except Exception as exc:
        logger.warning("Could not calculate SHA-256 for export %s: %s", export_id, exc)
        return None


class DuplicateDetector:
    """Detects previously uploaded videos across connected platforms and accounts."""

    def __init__(self, db_path: Path, storage_root: Path) -> None:
        self.db_path = db_path
        self.storage_root = storage_root

    def check_duplicates(
        self,
        export_id: str,
        owner_key: str = "default",
    ) -> DuplicateCheckResponse:
        """Inspect publications and active jobs for exact file or content duplicates."""
        with sqlite_session(self.db_path) as conn:
            export_row = conn.execute(
                "SELECT * FROM exports WHERE id = ?",
                (export_id,),
            ).fetchone()
            if not export_row:
                raise NotFoundError(f"Export '{export_id}' not found.")

            file_sha256 = get_or_compute_export_sha256(conn, export_id, self.storage_root)

            exact_matches: List[DuplicateMatchItem] = []
            similar_matches: List[DuplicateMatchItem] = []
            seen_match_keys: Set[Tuple[str, str, str]] = set()

            # Map account IDs to account names
            account_rows = conn.execute(
                "SELECT id, platform, account_name, user_label FROM social_accounts WHERE owner_key = ?",
                (owner_key,),
            ).fetchall()
            account_names = {
                r["id"]: (r["user_label"] or r["account_name"]) for r in account_rows
            }
            account_platforms = {r["id"]: r["platform"] for r in account_rows}

            # -------------------------------------------------------------
            # LEVEL 1: Exact File Match
            # -------------------------------------------------------------
            # Match 1a: Publications matching this export_id or this export's sha256
            pub_query = """
                SELECT sp.*, exp.title AS export_title
                FROM social_publications sp
                LEFT JOIN exports exp ON sp.export_id = exp.id
                WHERE (sp.export_id = ? OR (sp.sha256 IS NOT NULL AND sp.sha256 = ?))
            """
            pub_params: List[Any] = [export_id, file_sha256 or ""]
            if file_sha256:
                pub_query += " OR sp.export_id IN (SELECT id FROM exports WHERE sha256 = ?)"
                pub_params.append(file_sha256)

            pub_rows = conn.execute(pub_query, tuple(pub_params)).fetchall()
            for r in pub_rows:
                meta = json.loads(r["metadata_json"] or "{}")
                acc_id = meta.get("account_id")
                acc_name = account_names.get(acc_id) if acc_id else None
                key = (r["platform"], str(acc_id or ""), str(r["external_post_id"] or r["id"]))
                if key not in seen_match_keys:
                    seen_match_keys.add(key)
                    exact_matches.append(
                        DuplicateMatchItem(
                            publication_id=r["id"],
                            export_id=r["export_id"],
                            platform=r["platform"],
                            account_id=acc_id,
                            account_name=acc_name,
                            published_at=r["published_at"],
                            status=r["status"],
                            title=r["title"] or r["export_title"] or export_row["title"],
                            remote_id=r["external_post_id"],
                            post_url=r["post_url"],
                            match_type="exact_file_match",
                            match_reason="Exact file match — identical video file was previously uploaded.",
                        )
                    )

            # Match 1b: Active or completed jobs in social_publish_jobs
            job_query = """
                SELECT j.*, a.account_name, a.user_label
                FROM social_publish_jobs j
                LEFT JOIN social_accounts a ON j.account_id = a.id
                WHERE (j.export_id = ? OR (j.sha256 IS NOT NULL AND j.sha256 = ?))
                  AND j.owner_key = ?
                  AND j.status IN ('queued', 'validating', 'uploading', 'processing', 'publishing', 'published')
            """
            job_params = [export_id, file_sha256 or "", owner_key]
            job_rows = conn.execute(job_query, tuple(job_params)).fetchall()
            for j in job_rows:
                key = (j["platform"], str(j["account_id"]), str(j["remote_publication_id"] or j["id"]))
                if key not in seen_match_keys:
                    seen_match_keys.add(key)
                    meta_snap = json.loads(j["metadata_snapshot_json"] or "{}")
                    exact_matches.append(
                        DuplicateMatchItem(
                            publication_id=j["id"],
                            export_id=j["export_id"],
                            platform=j["platform"],
                            account_id=j["account_id"],
                            account_name=j["user_label"] or j["account_name"] or account_names.get(j["account_id"]),
                            published_at=j["completed_at"] or j["created_at"],
                            status=j["status"],
                            title=meta_snap.get("title") or export_row["title"],
                            remote_id=j["remote_publication_id"] or j["remote_media_id"],
                            post_url=j["published_url"],
                            match_type="exact_file_match",
                            match_reason="Exact file match — identical video file was previously uploaded.",
                        )
                    )

            # -------------------------------------------------------------
            # LEVEL 2: Possible Content Match
            # -------------------------------------------------------------
            cand_id = export_row["candidate_id"]
            media_asset_id = export_row["media_asset_id"]

            related_export_ids: List[str] = []
            if cand_id:
                # Find other exports sharing the exact same shorts_candidate
                other_exp_rows = conn.execute(
                    "SELECT id FROM exports WHERE candidate_id = ? AND id != ?",
                    (cand_id, export_id),
                ).fetchall()
                related_export_ids.extend(r["id"] for r in other_exp_rows)

            if media_asset_id and not related_export_ids:
                # Find exports with overlapping clip intervals from the same source asset
                if cand_id:
                    cand_info = conn.execute(
                        "SELECT start_time, end_time FROM shorts_candidates WHERE id = ?",
                        (cand_id,),
                    ).fetchone()
                    if cand_info:
                        s_time, e_time = cand_info["start_time"], cand_info["end_time"]
                        overlapping = conn.execute(
                            """
                            SELECT e.id FROM exports e
                            JOIN shorts_candidates sc ON e.candidate_id = sc.id
                            WHERE e.media_asset_id = ? AND e.id != ?
                              AND sc.start_time < ? AND sc.end_time > ?
                            """,
                            (media_asset_id, export_id, e_time, s_time),
                        ).fetchall()
                        related_export_ids.extend(r["id"] for r in overlapping)

            if related_export_ids:
                placeholders = ",".join("?" for _ in related_export_ids)
                sim_pubs = conn.execute(
                    f"""
                    SELECT sp.*, exp.title AS export_title
                    FROM social_publications sp
                    LEFT JOIN exports exp ON sp.export_id = exp.id
                    WHERE sp.export_id IN ({placeholders})
                    """,
                    tuple(related_export_ids),
                ).fetchall()
                for r in sim_pubs:
                    meta = json.loads(r["metadata_json"] or "{}")
                    acc_id = meta.get("account_id")
                    acc_name = account_names.get(acc_id) if acc_id else None
                    key = (r["platform"], str(acc_id or ""), str(r["external_post_id"] or r["id"]))
                    if key not in seen_match_keys:
                        seen_match_keys.add(key)
                        similar_matches.append(
                            DuplicateMatchItem(
                                publication_id=r["id"],
                                export_id=r["export_id"],
                                platform=r["platform"],
                                account_id=acc_id,
                                account_name=acc_name,
                                published_at=r["published_at"],
                                status=r["status"],
                                title=r["title"] or r["export_title"] or "Similar Short",
                                remote_id=r["external_post_id"],
                                post_url=r["post_url"],
                                match_type="similar_content",
                                match_reason="Possible duplicate — video content appears similar.",
                            )
                        )

            # Sort matches so active and successful publications appear first, followed by date
            status_priority = {
                "published": 0,
                "publishing": 1,
                "uploading": 2,
                "processing": 3,
                "validating": 4,
                "queued": 5,
                "failed": 6,
                "cancelled": 7,
                "manual_fallback": 8,
            }

            def _sort_key(m: DuplicateMatchItem):
                priority = status_priority.get(m.status.lower(), 9)
                date_str = m.published_at or ""
                return (priority, -len(m.post_url or ""), date_str)

            exact_matches.sort(key=_sort_key)
            similar_matches.sort(key=_sort_key)

            all_matches = exact_matches + similar_matches
            return DuplicateCheckResponse(
                has_duplicates=bool(all_matches),
                export_id=export_id,
                file_sha256=file_sha256,
                matches=all_matches,
                exact_matches=exact_matches,
                similar_matches=similar_matches,
            )


def backfill_publication_hashes(db_path: Path, storage_root: Path) -> int:
    """Backfill missing sha256 column in social_publications and exports from existing files."""
    backfilled_count = 0
    with sqlite_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT sp.id AS pub_id, sp.export_id, exp.output_path, exp.sha256 AS exp_hash
            FROM social_publications sp
            JOIN exports exp ON sp.export_id = exp.id
            WHERE sp.sha256 IS NULL OR exp.sha256 IS NULL
            """
        ).fetchall()

        for r in rows:
            pub_id = r["pub_id"]
            exp_id = r["export_id"]
            exp_hash = r["exp_hash"]

            if not exp_hash or len(str(exp_hash).strip()) != 64:
                exp_hash = get_or_compute_export_sha256(conn, exp_id, storage_root)

            if exp_hash:
                conn.execute(
                    "UPDATE social_publications SET sha256 = ? WHERE id = ?",
                    (exp_hash, pub_id),
                )
                backfilled_count += 1

    return backfilled_count
