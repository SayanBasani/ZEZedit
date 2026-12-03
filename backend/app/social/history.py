"""Isolated persistence repository for social publication history records."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db.connection import sqlite_session
from app.social.schemas import SocialPublicationRecordResponse


class SocialHistoryRepository:
    """Encapsulates read/write access to `social_publications`."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def record_publication(
        self,
        *,
        pub_id: str,
        export_id: str,
        project_id: str,
        platform: str,
        external_post_id: Optional[str],
        post_url: Optional[str],
        title: Optional[str],
        caption: Optional[str],
        status: str,
        error_message: Optional[str],
        published_at: str,
        metadata: Dict[str, Any],
        sha256: Optional[str] = None,
    ) -> None:
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO social_publications (
                    id, export_id, project_id, platform, external_post_id,
                    post_url, title, caption, status, error_message, published_at,
                    sha256, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pub_id,
                    export_id,
                    project_id,
                    platform,
                    external_post_id,
                    post_url,
                    title,
                    caption,
                    status,
                    error_message,
                    published_at,
                    sha256,
                    json.dumps(metadata),
                ),
            )

    def list_publications(
        self,
        project_id: Optional[str] = None,
        export_id: Optional[str] = None,
        limit: int = 50,
        owner_key: str = "default",
    ) -> List[SocialPublicationRecordResponse]:
        if owner_key != "default":
            return []
        query = "SELECT * FROM social_publications WHERE 1=1"
        params: List[Any] = []
        if project_id:
            query += " AND project_id = ?"
            params.append(project_id)
        if export_id:
            query += " AND export_id = ?"
            params.append(export_id)
        query += " ORDER BY published_at DESC LIMIT ?"
        params.append(limit)

        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [
                SocialPublicationRecordResponse(
                    id=r["id"],
                    export_id=r["export_id"],
                    project_id=r["project_id"],
                    platform=r["platform"],
                    external_post_id=r["external_post_id"],
                    post_url=r["post_url"],
                    title=r["title"],
                    caption=r["caption"],
                    status=r["status"],
                    error_message=r["error_message"],
                    published_at=r["published_at"],
                    sha256=r["sha256"] if "sha256" in r.keys() else None,
                    metadata=json.loads(r["metadata_json"] or "{}"),
                )
                for r in rows
            ]
