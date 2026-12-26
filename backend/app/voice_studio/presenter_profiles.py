"""Persistent Custom Presenter Profile Service (ZE-13.2).

Stores reusable presenter identities (synthetic 2D preset, locked exact reference photo,
or prompt-based draft) with OpenCV image validation, SHA-256 identity lock fingerprinting,
linked voice profile references, and mandatory consent confirmation for real-person photos.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import cv2
import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session

PresenterSourceType = Literal["synthetic_2d", "reference_photo", "prompt_generated"]
PresenterProviderId = Literal["synthetic_2d", "cpu_photo_rig", "local_gpu_portrait", "byo_api"]
PresenterLayout = Literal["pip_br", "pip_bl", "side_by_side", "fullscreen_intro", "fullscreen"]

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_REFERENCE_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB
MIN_IMAGE_DIMENSION = 128


class PresenterImageValidationResult(BaseModel):
    width: int
    height: int
    sha256: str
    face_count: int
    primary_face_box: Optional[Dict[str, int]] = None
    warnings: List[str] = Field(default_factory=list)


class PresenterProfileCreateRequest(BaseModel):
    project_id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=100)
    source_type: PresenterSourceType = "synthetic_2d"
    provider_id: PresenterProviderId = "synthetic_2d"
    preset_id: Optional[str] = "alex_studio"
    identity_prompt: Optional[str] = Field(default=None, max_length=1000)
    default_layout: PresenterLayout = "pip_br"
    linked_voice_profile_id: Optional[str] = None
    consent_confirmed: bool = False
    is_locked: bool = True


class PresenterProfileUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    preset_id: Optional[str] = None
    identity_prompt: Optional[str] = Field(default=None, max_length=1000)
    default_layout: Optional[PresenterLayout] = None
    linked_voice_profile_id: Optional[str] = None
    consent_confirmed: Optional[bool] = None
    is_locked: Optional[bool] = None


class PresenterProfileResponse(BaseModel):
    id: str
    project_id: Optional[str] = None
    name: str
    source_type: str
    provider_id: str
    preset_id: Optional[str] = None
    identity_prompt: Optional[str] = None
    has_reference_image: bool = False
    reference_image_url: Optional[str] = None
    reference_image_sha256: Optional[str] = None
    expression_pack: Dict[str, str] = Field(default_factory=dict)
    default_layout: str
    linked_voice_profile_id: Optional[str] = None
    consent_confirmed: bool
    consent_timestamp: Optional[str] = None
    is_locked: bool
    created_at: str
    updated_at: str


class PresenterProfileUploadResponse(BaseModel):
    profile: PresenterProfileResponse
    validation: PresenterImageValidationResult


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _detect_faces_opencv(img_bgr: np.ndarray) -> tuple[int, Optional[Dict[str, int]]]:
    """Run lightweight CPU Haar cascade face detection without modifying the image."""
    try:
        cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        detector = cv2.CascadeClassifier(cascade_path)
        if detector.empty():
            return 0, None
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
        faces = detector.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=4,
            minSize=(40, 40),
        )
        if len(faces) == 0:
            return 0, None
        # Pick largest face box as primary presenter anchor
        x, y, w, h = max(faces, key=lambda b: int(b[2]) * int(b[3]))
        return int(len(faces)), {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}
    except Exception:
        return 0, None


class PresenterProfileService:
    """CRUD and validated reference-image storage for persistent presenter profiles."""

    def __init__(self, settings: Optional[Settings] = None, db_path: Optional[Path] = None):
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.presenters_root = self.layout.root / "presenters"

    def _row_to_response(self, row: sqlite3.Row) -> PresenterProfileResponse:
        ref_path = row["reference_image_path"]
        has_img = bool(ref_path)
        try:
            expr_pack = json.loads(row["expression_pack_json"] or "{}")
            if not isinstance(expr_pack, dict):
                expr_pack = {}
        except Exception:
            expr_pack = {}
        pid = str(row["id"])
        return PresenterProfileResponse(
            id=pid,
            project_id=row["project_id"],
            name=str(row["name"]),
            source_type=str(row["source_type"]),
            provider_id=str(row["provider_id"]),
            preset_id=row["preset_id"],
            identity_prompt=row["identity_prompt"],
            has_reference_image=has_img,
            reference_image_url=f"/api/v1/voice-studio/presenters/{pid}/reference-image" if has_img else None,
            reference_image_sha256=row["reference_image_sha256"],
            expression_pack=expr_pack,
            default_layout=str(row["default_layout"] or "pip_br"),
            linked_voice_profile_id=row["linked_voice_profile_id"],
            consent_confirmed=bool(row["consent_confirmed"]),
            consent_timestamp=row["consent_timestamp"],
            is_locked=bool(row["is_locked"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def _ensure_fk_exists(self, conn: sqlite3.Connection, table: str, record_id: str, label: str) -> None:
        row = conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (record_id,)).fetchone()
        if not row:
            raise NotFoundError(f"{label} '{record_id}' not found.")

    def list_profiles(self, project_id: Optional[str] = None) -> List[PresenterProfileResponse]:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if project_id:
                rows = conn.execute(
                    """
                    SELECT * FROM presenter_profiles
                    WHERE project_id IS NULL OR project_id = ?
                    ORDER BY updated_at DESC
                    """,
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM presenter_profiles ORDER BY updated_at DESC"
                ).fetchall()
        return [self._row_to_response(r) for r in rows]

    def get_profile(self, profile_id: str) -> PresenterProfileResponse:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM presenter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Presenter profile '{profile_id}' not found.")
        return self._row_to_response(row)

    def create_profile(self, req: PresenterProfileCreateRequest) -> PresenterProfileResponse:
        clean_name = req.name.strip()
        if not clean_name:
            raise ValidationError("Presenter profile name cannot be empty.")
        if req.source_type == "reference_photo" and not req.consent_confirmed:
            raise ValidationError(
                "Explicit consent confirmation is required when creating a real-person reference photo presenter."
            )

        now = _utc_now()
        profile_id = f"prs_{uuid.uuid4().hex[:12]}"
        consent_ts = now if req.consent_confirmed else None

        # Normalize default provider to match honest source type if left at synthetic_2d
        provider_id = req.provider_id
        if req.source_type == "reference_photo" and provider_id == "synthetic_2d":
            provider_id = "cpu_photo_rig"

        with sqlite_session(self.db_path) as conn:
            if req.project_id:
                self._ensure_fk_exists(conn, "projects", req.project_id, "Project")
            if req.linked_voice_profile_id:
                self._ensure_fk_exists(
                    conn, "voice_profiles", req.linked_voice_profile_id, "Voice profile"
                )
            conn.execute(
                """
                INSERT INTO presenter_profiles (
                    id, project_id, name, source_type, provider_id, preset_id,
                    identity_prompt, reference_image_path, reference_image_sha256,
                    expression_pack_json, default_layout, linked_voice_profile_id,
                    consent_confirmed, consent_timestamp, is_locked, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, '{}', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    req.project_id,
                    clean_name,
                    req.source_type,
                    provider_id,
                    req.preset_id if req.source_type == "synthetic_2d" else None,
                    (req.identity_prompt or "").strip() or None,
                    req.default_layout,
                    req.linked_voice_profile_id,
                    1 if req.consent_confirmed else 0,
                    consent_ts,
                    1 if req.is_locked else 0,
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_profile(profile_id)

    def update_profile(
        self, profile_id: str, req: PresenterProfileUpdateRequest
    ) -> PresenterProfileResponse:
        now = _utc_now()
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            existing = conn.execute(
                "SELECT * FROM presenter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            if not existing:
                raise NotFoundError(f"Presenter profile '{profile_id}' not found.")

            new_name = req.name.strip() if req.name is not None else str(existing["name"])
            if not new_name:
                raise ValidationError("Presenter profile name cannot be empty.")

            new_voice_id = (
                req.linked_voice_profile_id
                if "linked_voice_profile_id" in req.model_fields_set
                else existing["linked_voice_profile_id"]
            )
            if new_voice_id:
                self._ensure_fk_exists(conn, "voice_profiles", new_voice_id, "Voice profile")

            new_consent = (
                bool(req.consent_confirmed)
                if req.consent_confirmed is not None
                else bool(existing["consent_confirmed"])
            )
            new_consent_ts = existing["consent_timestamp"]
            if new_consent and not new_consent_ts:
                new_consent_ts = now
            elif not new_consent:
                new_consent_ts = None

            conn.execute(
                """
                UPDATE presenter_profiles
                SET name = ?, preset_id = ?, identity_prompt = ?,
                    default_layout = ?, linked_voice_profile_id = ?,
                    consent_confirmed = ?, consent_timestamp = ?,
                    is_locked = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    req.preset_id if "preset_id" in req.model_fields_set else existing["preset_id"],
                    (
                        (req.identity_prompt or "").strip() or None
                        if "identity_prompt" in req.model_fields_set
                        else existing["identity_prompt"]
                    ),
                    req.default_layout if req.default_layout is not None else str(existing["default_layout"]),
                    new_voice_id,
                    1 if new_consent else 0,
                    new_consent_ts,
                    1 if (req.is_locked if req.is_locked is not None else bool(existing["is_locked"])) else 0,
                    now,
                    profile_id,
                ),
            )
            conn.commit()
        return self.get_profile(profile_id)

    def delete_profile(self, profile_id: str) -> Dict[str, Any]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT id FROM presenter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Presenter profile '{profile_id}' not found.")
            conn.execute("DELETE FROM presenter_profiles WHERE id = ?", (profile_id,))
            conn.commit()

        # Safely clean up profile directory strictly under storage_root/presenters/
        profile_dir = (self.presenters_root / profile_id).resolve()
        if profile_dir.exists() and profile_dir.is_relative_to(self.presenters_root.resolve()):
            shutil.rmtree(profile_dir, ignore_errors=True)
        return {"deleted": True, "id": profile_id}

    def upload_reference_image(
        self,
        profile_id: str,
        content: bytes,
        filename: str,
        consent_confirmed: bool = False,
    ) -> PresenterProfileUploadResponse:
        if not content:
            raise ValidationError("Uploaded reference image file is empty.")
        if len(content) > MAX_REFERENCE_IMAGE_BYTES:
            raise ValidationError("Reference image exceeds the 15 MB size limit.")

        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise ValidationError(
                f"Unsupported image format '{ext}'. Use PNG, JPG, JPEG, or WebP."
            )

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            existing = conn.execute(
                "SELECT * FROM presenter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
            if not existing:
                raise NotFoundError(f"Presenter profile '{profile_id}' not found.")

            effective_consent = consent_confirmed or bool(existing["consent_confirmed"])
            if not effective_consent:
                raise ValidationError(
                    "Explicit consent confirmation is required before storing a real-person face photo."
                )

        # Decode strictly in memory via OpenCV to validate image integrity (never alters bytes on disk)
        arr = np.frombuffer(content, dtype=np.uint8)
        img_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img_bgr is None or img_bgr.size == 0:
            raise ValidationError("Could not decode image file. Upload a valid PNG, JPG, or WebP image.")

        height, width = img_bgr.shape[:2]
        if width < MIN_IMAGE_DIMENSION or height < MIN_IMAGE_DIMENSION:
            raise ValidationError(
                f"Image resolution ({width}x{height}) is too small. Minimum required is {MIN_IMAGE_DIMENSION}x{MIN_IMAGE_DIMENSION}."
            )

        face_count, primary_box = _detect_faces_opencv(img_bgr)
        warnings: List[str] = []
        if face_count == 0:
            warnings.append("No clear frontal face detected; framing will fall back to center crop.")
        elif face_count > 1:
            warnings.append(f"Detected {face_count} faces; largest face selected as primary presenter anchor.")

        sha256_hex = hashlib.sha256(content).hexdigest()
        profile_dir = self.presenters_root / profile_id
        profile_dir.mkdir(parents=True, exist_ok=True)
        dest_path = (profile_dir / f"master_{sha256_hex[:12]}{ext}").resolve()
        if not dest_path.is_relative_to(self.presenters_root.resolve()):
            raise ValidationError("Resolved presenter image path escapes managed storage.")
        dest_path.write_bytes(content)

        now = _utc_now()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE presenter_profiles
                SET source_type = 'reference_photo',
                    provider_id = CASE WHEN provider_id = 'synthetic_2d' THEN 'cpu_photo_rig' ELSE provider_id END,
                    reference_image_path = ?,
                    reference_image_sha256 = ?,
                    consent_confirmed = 1,
                    consent_timestamp = COALESCE(consent_timestamp, ?),
                    is_locked = 1,
                    updated_at = ?
                WHERE id = ?
                """,
                (str(dest_path), sha256_hex, now, now, profile_id),
            )
            conn.commit()

        return PresenterProfileUploadResponse(
            profile=self.get_profile(profile_id),
            validation=PresenterImageValidationResult(
                width=int(width),
                height=int(height),
                sha256=sha256_hex,
                face_count=face_count,
                primary_face_box=primary_box,
                warnings=warnings,
            ),
        )

    def resolve_reference_image_path(self, profile_id: str) -> Path:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT reference_image_path FROM presenter_profiles WHERE id = ?",
                (profile_id,),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Presenter profile '{profile_id}' not found.")
        raw_path = row["reference_image_path"]
        if not raw_path:
            raise NotFoundError(f"Presenter profile '{profile_id}' has no reference image.")
        resolved = Path(raw_path).resolve()
        if not resolved.is_relative_to(self.presenters_root.resolve()):
            raise ValidationError("Reference image path escapes managed presenters directory.")
        if not resolved.exists() or not resolved.is_file():
            raise NotFoundError("Stored reference image file is missing on disk.")
        return resolved
