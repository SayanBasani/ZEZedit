"""Isolated SQLite persistence repository for `social_metadata_drafts`."""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db.connection import sqlite_session
from app.social.metadata.schemas import (
    ClipEvidenceBundle,
    MetadataValidationResult,
    MetadataVariant,
    SocialMetadataDraftResponse,
)


class SocialMetadataRepository:
    """Manages isolated persistence of platform-specific metadata drafts."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def upsert_draft(
        self,
        *,
        owner_key: str,
        project_id: str,
        export_id: str,
        platform: str,
        recommended: Dict[str, Any],
        alternatives: List[MetadataVariant],
        current: Dict[str, Any],
        active_variant_id: str,
        is_user_edited: bool,
        provider_name: Optional[str],
        model_name: Optional[str],
        generation_mode: str,
        evidence: ClipEvidenceBundle,
        validation: MetadataValidationResult,
    ) -> SocialMetadataDraftResponse:
        now_iso = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            existing = conn.execute(
                "SELECT id, created_at FROM social_metadata_drafts WHERE owner_key = ? AND export_id = ? AND platform = ?",
                (owner_key, export_id, platform),
            ).fetchone()
            draft_id = existing["id"] if existing else f"smd_{uuid.uuid4().hex[:12]}"
            created_at = existing["created_at"] if existing else now_iso

            conn.execute(
                """
                INSERT INTO social_metadata_drafts (
                    id, owner_key, project_id, export_id, platform,
                    recommended_json, alternatives_json, current_json,
                    active_variant_id, is_user_edited,
                    provider_name, model_name, generation_mode,
                    evidence_json, validation_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(owner_key, export_id, platform) DO UPDATE SET
                    recommended_json = excluded.recommended_json,
                    alternatives_json = excluded.alternatives_json,
                    current_json = excluded.current_json,
                    active_variant_id = excluded.active_variant_id,
                    is_user_edited = excluded.is_user_edited,
                    provider_name = excluded.provider_name,
                    model_name = excluded.model_name,
                    generation_mode = excluded.generation_mode,
                    evidence_json = excluded.evidence_json,
                    validation_json = excluded.validation_json,
                    updated_at = excluded.updated_at
                """,
                (
                    draft_id,
                    owner_key,
                    project_id,
                    export_id,
                    platform,
                    json.dumps(recommended),
                    json.dumps([a.model_dump() for a in alternatives]),
                    json.dumps(current),
                    active_variant_id,
                    1 if is_user_edited else 0,
                    provider_name,
                    model_name,
                    generation_mode,
                    evidence.model_dump_json(),
                    validation.model_dump_json(),
                    created_at,
                    now_iso,
                ),
            )
        draft = self.get_draft(owner_key=owner_key, export_id=export_id, platform=platform)
        assert draft is not None
        return draft

    def get_draft(
        self,
        *,
        owner_key: str,
        export_id: str,
        platform: str,
    ) -> Optional[SocialMetadataDraftResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM social_metadata_drafts WHERE owner_key = ? AND export_id = ? AND platform = ?",
                (owner_key, export_id, platform),
            ).fetchone()
        return self._row_to_response(row) if row else None

    def list_drafts_for_export(
        self,
        *,
        owner_key: str,
        export_id: str,
    ) -> List[SocialMetadataDraftResponse]:
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM social_metadata_drafts WHERE owner_key = ? AND export_id = ? ORDER BY platform ASC",
                (owner_key, export_id),
            ).fetchall()
        return [self._row_to_response(r) for r in rows]

    @staticmethod
    def _row_to_response(row) -> SocialMetadataDraftResponse:
        return SocialMetadataDraftResponse(
            id=row["id"],
            project_id=row["project_id"],
            export_id=row["export_id"],
            platform=row["platform"],
            recommended=json.loads(row["recommended_json"]),
            alternatives=[MetadataVariant(**a) for a in json.loads(row["alternatives_json"] or "[]")],
            current=json.loads(row["current_json"]),
            active_variant_id=row["active_variant_id"],
            is_user_edited=bool(row["is_user_edited"]),
            provider_name=row["provider_name"],
            model_name=row["model_name"],
            generation_mode=row["generation_mode"],
            evidence=ClipEvidenceBundle(**json.loads(row["evidence_json"] or "{}")),
            validation=MetadataValidationResult(**json.loads(row["validation_json"] or "{}")),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
