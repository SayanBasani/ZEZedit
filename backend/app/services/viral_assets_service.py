"""ZE-15.5 Viral Stickers/Badges, Outlined Banner Helpers & 1-Click Song Energy Matcher.

Provides:
- Built-in royalty-free RGBA PNG sticker/icon badges rendered cleanly via OpenCV
  (lightning, crown, trophy, shield, fire, skull_badge, vs_badge) — zero external deps
- Custom PNG/WebP/JPG sticker upload validation & safe RGBA storage
- 1-Click Song Energy Matcher scoring user-uploaded project music tracks against
  any selected style's ideal audio texture profile (no external audio fetching)
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.music_analyzer import MusicAnalyzerService
from app.services.music_hooks_service import MusicHooksService
from app.services.music_import_service import MusicImportService
from app.services.music_metadata import SUPPORTED_MUSIC_MOODS, _MOOD_KEYWORDS
from app.services.style_registry import StyleRegistry

logger = logging.getLogger("zezedit.viral_assets")

MAX_STICKER_BYTES = 5 * 1024 * 1024


class StickerAssetRecord(BaseModel):
    id: str
    media_asset_id: str
    label: str
    category: str = "builtin"  # "builtin" | "custom"
    width: int = 256
    height: int = 256
    preview_url: str


class StyleMusicMatchItem(BaseModel):
    track_id: str
    title: str
    artist: Optional[str] = None
    match_score: int = Field(ge=0, le=100)
    audio_profile: str
    bpm: float
    bass_energy_ratio: float
    recommended_start_time: float
    recommended_end_time: float
    reason: str
    # ZE-16.5 Multi-mood + hook metadata
    matched_mood: Optional[str] = None
    mood_score: float = 0.0
    hook_id: Optional[str] = None
    hook_source: Optional[str] = None  # "manual" | "ai" | "recommendation"
    hook_label: Optional[str] = None
    hook_is_pinned: bool = False
    hook_prompt_note: Optional[str] = None


class StyleMusicMatchRequest(BaseModel):
    style_id: str
    target_duration_sec: float = Field(default=20.0, ge=3.0, le=90.0)
    preferred_mood: Optional[str] = None
    context_text: Optional[str] = None
    include_global: bool = True
    exclude_track_ids: List[str] = Field(default_factory=list)


BUILTIN_STICKER_SPECS: List[Tuple[str, str]] = [
    ("lightning", "Lightning"),
    ("crown", "Aura Crown"),
    ("trophy", "WIN Trophy"),
    ("shield", "VS Shield"),
    ("fire", "Hype Fire"),
    ("skull_badge", "Skull Freeze"),
    ("vs_badge", "VS Badge"),
]

# Style -> preferred AudioTextureProfile archetypes & target BPM/bass bands (complete 33/33 registry)
_STYLE_AUDIO_TARGETS: Dict[str, Tuple[Tuple[str, ...], float, float]] = {
    # style_id -> (preferred_profiles, ideal_bpm, ideal_bass_ratio)
    "multi_clip_storytelling": (("ambient_aesthetic", "slowed_phonk", "dialogue_review"), 104.0, 0.36),
    "moment_highlight": (("pop_sfx", "dialogue_review", "ambient_aesthetic"), 112.0, 0.38),
    "action_music_sync": (("slowed_phonk", "fast_funk"), 128.0, 0.60),
    "anime_cartoon_action": (("slowed_phonk", "fast_funk"), 130.0, 0.60),
    "character_edit": (("slowed_phonk", "fast_funk"), 114.0, 0.58),
    "velocity_edit": (("slowed_phonk", "fast_funk"), 118.0, 0.58),
    "cinematic_mood": (("ambient_aesthetic", "slowed_phonk"), 105.0, 0.40),
    "action_compilation": (("fast_funk", "slowed_phonk"), 134.0, 0.58),
    "beat_sync": (("fast_funk", "slowed_phonk", "pop_sfx"), 128.0, 0.55),
    "emotional_montage": (("ambient_aesthetic",), 96.0, 0.28),
    "typography_based": (("pop_sfx", "fast_funk", "dialogue_review"), 118.0, 0.42),
    "transcript_based": (("dialogue_review", "ambient_aesthetic"), 94.0, 0.26),
    "ai_voice_commentary": (("dialogue_review", "ambient_aesthetic"), 98.0, 0.28),
    "ai_avatar_presenter": (("dialogue_review", "ambient_aesthetic"), 98.0, 0.28),
    "parallel_comparison": (("slowed_phonk", "fast_funk", "pop_sfx"), 116.0, 0.48),
    "transition_based": (("pop_sfx", "fast_funk", "slowed_phonk"), 126.0, 0.50),
    "sound_design": (("slowed_phonk", "ambient_aesthetic", "fast_funk"), 110.0, 0.52),
    "music_driven_montage": (("fast_funk", "slowed_phonk", "pop_sfx"), 124.0, 0.52),
    "trailer_teaser": (("slowed_phonk", "ambient_aesthetic", "fast_funk"), 108.0, 0.54),
    "comedy_meme": (("pop_sfx", "dialogue_review"), 116.0, 0.34),
    "educational_explainer": (("dialogue_review", "ambient_aesthetic"), 96.0, 0.26),
    "sports_highlight": (("fast_funk", "slowed_phonk"), 132.0, 0.56),
    "gaming_montage": (("fast_funk", "pop_sfx", "slowed_phonk"), 140.0, 0.54),
    "travel_aesthetic": (("ambient_aesthetic",), 104.0, 0.30),
    "custom_prompt_edit": (("ambient_aesthetic", "slowed_phonk", "pop_sfx"), 114.0, 0.44),
    "aura_sigma_freeze": (("slowed_phonk", "fast_funk"), 110.0, 0.68),
    "sfx_amv_flash": (("pop_sfx", "fast_funk", "slowed_phonk"), 142.0, 0.48),
    "vs_crossover_blur": (("slowed_phonk", "fast_funk"), 112.0, 0.64),
    "season_round_progression": (("slowed_phonk", "fast_funk"), 120.0, 0.56),
    "split_commentary_presenter": (("dialogue_review", "ambient_aesthetic"), 98.0, 0.28),
    "meme_card_comedy": (("dialogue_review", "pop_sfx"), 100.0, 0.32),
    "twixtor_scenic_aesthetic": (("ambient_aesthetic", "slowed_phonk"), 108.0, 0.35),
    "two_phase_narrative_drop": (("slowed_phonk", "fast_funk"), 112.0, 0.62),
}


def _draw_builtin_sticker_rgba(sticker_key: str) -> np.ndarray:
    """Render a crisp anti-aliased 256x256 RGBA PNG badge (supersampled from 512x512)."""
    s = 512
    img = np.zeros((s, s, 4), dtype=np.uint8)  # BGRA for OpenCV
    dark = (18, 20, 28, 255)
    white = (255, 255, 255, 255)

    def _poly(pts: list[tuple[int, int]], fill: tuple[int, int, int, int], outline_px: int = 16) -> None:
        arr = np.array(pts, dtype=np.int32)
        cv2.polylines(img, [arr], True, dark, outline_px * 2, lineType=cv2.LINE_AA)
        cv2.fillPoly(img, [arr], fill, lineType=cv2.LINE_AA)
        cv2.polylines(img, [arr], True, dark, outline_px, lineType=cv2.LINE_AA)

    if sticker_key == "lightning":
        pts = [(290, 48), (118, 278), (244, 278), (206, 464), (394, 218), (266, 218)]
        _poly(pts, (21, 204, 250, 255), outline_px=14)
    elif sticker_key == "crown":
        pts = [(68, 376), (52, 168), (176, 260), (256, 112), (336, 260), (460, 168), (444, 376)]
        _poly(pts, (11, 178, 245, 255), outline_px=14)
        cv2.rectangle(img, (72, 360), (440, 412), dark, -1)
        cv2.rectangle(img, (86, 372), (426, 398), (36, 191, 251, 255), -1)
        for cx in (152, 256, 360):
            cv2.circle(img, (cx, 322), 20, (80, 90, 245, 255), -1, lineType=cv2.LINE_AA)
    elif sticker_key == "trophy":
        # Cup body
        cup = [(128, 92), (384, 92), (352, 268), (296, 320), (216, 320), (160, 268)]
        _poly(cup, (21, 204, 250, 255), outline_px=14)
        cv2.ellipse(img, (124, 178), (52, 68), 0, 90, 270, (21, 204, 250, 255), 24, lineType=cv2.LINE_AA)
        cv2.ellipse(img, (388, 178), (52, 68), 0, -90, 90, (21, 204, 250, 255), 24, lineType=cv2.LINE_AA)
        cv2.rectangle(img, (228, 320), (284, 384), (11, 158, 245, 255), -1)
        cv2.rectangle(img, (156, 382), (356, 428), dark, -1)
        cv2.rectangle(img, (168, 392), (344, 418), (11, 158, 245, 255), -1)
    elif sticker_key == "shield":
        pts = [(256, 52), (424, 120), (392, 312), (256, 456), (120, 312), (88, 120)]
        _poly(pts, (241, 102, 99, 255), outline_px=16)
        inner = [(256, 98), (380, 148), (354, 294), (256, 404), (158, 294), (132, 148)]
        cv2.polylines(img, [np.array(inner, dtype=np.int32)], True, white, 10, lineType=cv2.LINE_AA)
    elif sticker_key == "fire":
        outer = [(256, 48), (348, 168), (402, 260), (384, 382), (308, 456), (204, 456), (128, 382), (114, 268), (176, 172), (212, 220)]
        _poly(outer, (22, 115, 249, 255), outline_px=14)
        inner = [(256, 198), (318, 290), (314, 376), (256, 422), (198, 376), (196, 292)]
        cv2.fillPoly(img, [np.array(inner, dtype=np.int32)], (21, 204, 250, 255), lineType=cv2.LINE_AA)
    elif sticker_key == "skull_badge":
        # Clean iconic geometric skull for aura/meme B&W freeze endings
        cv2.circle(img, (256, 220), 148, dark, -1, lineType=cv2.LINE_AA)
        cv2.rectangle(img, (162, 286), (350, 424), dark, -1)
        cv2.circle(img, (256, 220), 130, white, -1, lineType=cv2.LINE_AA)
        cv2.rectangle(img, (180, 288), (332, 404), white, -1)
        cv2.circle(img, (206, 232), 36, dark, -1, lineType=cv2.LINE_AA)
        cv2.circle(img, (306, 232), 36, dark, -1, lineType=cv2.LINE_AA)
        cv2.fillPoly(img, [np.array([(256, 276), (234, 322), (278, 322)], dtype=np.int32)], dark, lineType=cv2.LINE_AA)
        for tx in (212, 256, 300):
            cv2.line(img, (tx, 348), (tx, 406), dark, 12, lineType=cv2.LINE_AA)
    else:  # vs_badge
        pts = [(256, 56), (456, 256), (256, 456), (56, 256)]
        _poly(pts, (68, 68, 239, 255), outline_px=16)
        cv2.putText(img, "VS", (134, 306), cv2.FONT_HERSHEY_DUPLEX, 4.4, dark, 22, cv2.LINE_AA)
        cv2.putText(img, "VS", (134, 306), cv2.FONT_HERSHEY_DUPLEX, 4.4, white, 10, cv2.LINE_AA)

    return cv2.resize(img, (256, 256), interpolation=cv2.INTER_AREA)


def _register_sticker_asset(
    conn: sqlite3.Connection,
    *,
    asset_id: str,
    project_id: str,
    path: Path,
    label: str,
    category: str,
    w: int,
    h: int,
) -> None:
    existing = conn.execute("SELECT id FROM media_assets WHERE id = ?", (asset_id,)).fetchone()
    if existing:
        return
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO media_assets (
            id, project_id, original_filename, storage_path, is_external, media_type,
            file_size_bytes, duration_seconds, width, height,
            availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, 0, 'image', ?, 0.0, ?, ?, 'available', 'extracted', ?, 'none', ?, ?)
        """,
        (
            asset_id,
            project_id,
            path.name,
            str(path),
            path.stat().st_size,
            w,
            h,
            json.dumps({"sticker_category": category, "label": label}),
            now,
            now,
        ),
    )


def ensure_builtin_stickers(
    settings: Settings,
    db_path: Path,
    project_id: Optional[str] = None,
) -> List[StickerAssetRecord]:
    layout = StorageLayout.from_root(settings.storage_root)
    sticker_dir = layout.media / "_builtin_stickers"
    sticker_dir.mkdir(parents=True, exist_ok=True)
    records: List[StickerAssetRecord] = []

    with sqlite_session(db_path) as conn:
        for key, label in BUILTIN_STICKER_SPECS:
            png_path = sticker_dir / f"{key}.png"
            if not png_path.is_file() or png_path.stat().st_size == 0:
                rgba = _draw_builtin_sticker_rgba(key)
                cv2.imwrite(str(png_path), rgba)
            asset_id = f"stk_builtin_{key}"
            if project_id:
                _register_sticker_asset(
                    conn,
                    asset_id=asset_id,
                    project_id=project_id,
                    path=png_path,
                    label=label,
                    category="builtin",
                    w=256,
                    h=256,
                )
            records.append(
                StickerAssetRecord(
                    id=key,
                    media_asset_id=asset_id,
                    label=label,
                    category="builtin",
                    width=256,
                    height=256,
                    preview_url=f"/api/v1/styles/stickers/{key}/file",
                )
            )
        if project_id:
            conn.commit()
    return records


def list_stickers(
    settings: Settings,
    db_path: Path,
    project_id: Optional[str] = None,
) -> List[StickerAssetRecord]:
    items = ensure_builtin_stickers(settings, db_path, project_id=None)
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, original_filename, width, height, metadata_json
            FROM media_assets
            WHERE media_type = 'image' AND id LIKE 'stk_custom_%'
            ORDER BY created_at DESC
            """
        ).fetchall()
        for r in rows:
            meta = json.loads(r["metadata_json"] or "{}")
            sid = str(r["id"])
            items.append(
                StickerAssetRecord(
                    id=sid,
                    media_asset_id=sid,
                    label=str(meta.get("label") or r["original_filename"]),
                    category="custom",
                    width=int(r["width"] or 256),
                    height=int(r["height"] or 256),
                    preview_url=f"/api/v1/styles/stickers/{sid}/file",
                )
            )
    return items


def upload_custom_sticker(
    settings: Settings,
    db_path: Path,
    *,
    project_id: str,
    filename: str,
    raw_bytes: bytes,
    label: Optional[str] = None,
) -> StickerAssetRecord:
    if not raw_bytes:
        raise ValidationError("Empty sticker upload.")
    if len(raw_bytes) > MAX_STICKER_BYTES:
        raise ValidationError("Sticker image must be 5 MB or smaller.")

    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    decoded = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if decoded is None or decoded.ndim < 2:
        raise ValidationError("Invalid image file. Upload a valid PNG, WebP, or JPG sticker.")

    # Ensure 4-channel BGRA for clean alpha compositing
    if decoded.ndim == 2:
        bgra = cv2.cvtColor(decoded, cv2.COLOR_GRAY2BGRA)
    elif decoded.shape[2] == 3:
        bgra = cv2.cvtColor(decoded, cv2.COLOR_BGR2BGRA)
    else:
        bgra = decoded[:, :, :4]

    h, w = bgra.shape[:2]
    max_dim = 512
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        bgra = cv2.resize(bgra, (max(16, int(w * scale)), max(16, int(h * scale))), interpolation=cv2.INTER_AREA)
        h, w = bgra.shape[:2]

    layout = StorageLayout.from_root(settings.storage_root)
    custom_dir = layout.media / "_custom_stickers"
    custom_dir.mkdir(parents=True, exist_ok=True)
    sticker_id = f"stk_custom_{uuid.uuid4().hex[:10]}"
    out_path = custom_dir / f"{sticker_id}.png"
    cv2.imwrite(str(out_path), bgra)
    clean_label = (label or Path(filename or "Custom Sticker").stem).strip()[:40] or "Custom Sticker"

    with sqlite_session(db_path) as conn:
        _register_sticker_asset(
            conn,
            asset_id=sticker_id,
            project_id=project_id,
            path=out_path,
            label=clean_label,
            category="custom",
            w=w,
            h=h,
        )
        conn.commit()

    return StickerAssetRecord(
        id=sticker_id,
        media_asset_id=sticker_id,
        label=clean_label,
        category="custom",
        width=w,
        height=h,
        preview_url=f"/api/v1/styles/stickers/{sticker_id}/file",
    )


def resolve_sticker_for_plan(
    settings: Settings,
    db_path: Path,
    project_id: str,
    sticker_id: str,
) -> Optional[StickerAssetRecord]:
    sid = (sticker_id or "").strip()
    if not sid:
        return None
    builtins = ensure_builtin_stickers(settings, db_path, project_id=project_id)
    for b in builtins:
        if sid in (b.id, b.media_asset_id):
            return b
    for s in list_stickers(settings, db_path, project_id=project_id):
        if sid in (s.id, s.media_asset_id):
            return s
    return None


def resolve_sticker_file_path(settings: Settings, db_path: Path, sticker_id: str) -> Path:
    sid = (sticker_id or "").strip()
    if not sid or "/" in sid or "\\" in sid or ".." in sid:
        raise NotFoundError(f"Sticker '{sticker_id}' not found.")

    layout = StorageLayout.from_root(settings.storage_root)
    builtin_dir = (layout.media / "_builtin_stickers").resolve()
    custom_dir = (layout.media / "_custom_stickers").resolve()

    clean_key = sid.replace("stk_builtin_", "")
    if clean_key in {k for k, _ in BUILTIN_STICKER_SPECS}:
        ensure_builtin_stickers(settings, db_path, project_id=None)
        cand = (builtin_dir / f"{clean_key}.png").resolve()
        if cand.parent == builtin_dir and cand.is_file():
            return cand

    cand_custom = (custom_dir / f"{sid}.png").resolve()
    if cand_custom.parent == custom_dir and cand_custom.is_file():
        return cand_custom

    raise NotFoundError(f"Sticker '{sticker_id}' not found.")


def resolve_sticker_box(position: str, canvas_w: int, canvas_h: int) -> str:
    pos = (position or "top_right").strip().lower()
    size = max(72, (int(min(canvas_w, canvas_h) * 0.16) // 2) * 2)
    pad = max(18, int(min(canvas_w, canvas_h) * 0.04))
    if pos == "top_left":
        x, y = pad, pad + int(canvas_h * 0.04)
    elif pos == "bottom_right":
        x, y = canvas_w - size - pad, canvas_h - size - pad - int(canvas_h * 0.04)
    elif pos == "bottom_left":
        x, y = pad, canvas_h - size - pad - int(canvas_h * 0.04)
    elif pos == "center_bottom":
        x, y = (canvas_w - size) // 2, int(canvas_h * 0.66)
    elif pos == "center":
        x, y = (canvas_w - size) // 2, (canvas_h - size) // 2
    else:  # top_right
        x, y = canvas_w - size - pad, pad + int(canvas_h * 0.04)
    return f"box:{size}:{size}:{max(0, x)}:{max(0, y)}"


# Complete 33/33 style -> canonical mood defaults (all in SUPPORTED_MUSIC_MOODS)
_STYLE_DEFAULT_MOODS: Dict[str, str] = {
    "multi_clip_storytelling": "dramatic",
    "moment_highlight": "dramatic",
    "action_music_sync": "action",
    "anime_cartoon_action": "action",
    "character_edit": "dramatic",
    "velocity_edit": "action",
    "cinematic_mood": "dramatic",
    "action_compilation": "action",
    "beat_sync": "action",
    "emotional_montage": "sad",
    "typography_based": "dramatic",
    "transcript_based": "ambient",
    "ai_voice_commentary": "ambient",
    "ai_avatar_presenter": "ambient",
    "parallel_comparison": "dramatic",
    "transition_based": "action",
    "sound_design": "suspense",
    "music_driven_montage": "dramatic",
    "trailer_teaser": "dramatic",
    "comedy_meme": "comedy",
    "educational_explainer": "ambient",
    "sports_highlight": "action",
    "gaming_montage": "action",
    "travel_aesthetic": "ambient",
    "custom_prompt_edit": "dramatic",
    "aura_sigma_freeze": "action",
    "sfx_amv_flash": "action",
    "vs_crossover_blur": "action",
    "season_round_progression": "action",
    "split_commentary_presenter": "ambient",
    "meme_card_comedy": "comedy",
    "twixtor_scenic_aesthetic": "ambient",
    "two_phase_narrative_drop": "dramatic",
}

_THEME_MOOD_MAP: Dict[str, str] = {
    "sad": "sad",
    "sadness": "sad",
    "emotional_sad": "sad",
    "heartbreak": "sad",
    "failure": "sad",
    "sacrifice": "sad",
    "loneliness": "sad",
    "grief": "sad",
    "emotional_journey": "sad",
    "romantic": "romantic",
    "romance": "romantic",
    "love": "romantic",
    "compassion": "romantic",
    "hope": "nostalgic",
    "nostalgic": "nostalgic",
    "nostalgia": "nostalgic",
    "vintage": "nostalgic",
    "dreamy": "ambient",
    "atmospheric": "ambient",
    "ambient": "ambient",
    "minimal": "ambient",
    "travel_aesthetic": "ambient",
    "scenic": "ambient",
    "suspense": "suspense",
    "suspenseful": "suspense",
    "mystery": "suspense",
    "fear_tension": "suspense",
    "villain": "suspense",
    "dark_cinematic": "dramatic",
    "dramatic": "dramatic",
    "dramatic_decision": "dramatic",
    "betrayal": "dramatic",
    "epic": "dramatic",
    "victory": "dramatic",
    "triumph": "dramatic",
    "transformation": "dramatic",
    "character_journey": "dramatic",
    "funny": "comedy",
    "comedy": "comedy",
    "humor": "comedy",
    "meme": "comedy",
    "revenge": "action",
    "powerful": "action",
    "best_action": "action",
    "vs_opponent": "action",
    "exciting": "action",
    "action": "action",
}

_EMOTION_TO_MUSIC_MOOD: Dict[str, str] = {
    "sadness": "sad",
    "loneliness": "sad",
    "grief": "sad",
    "joy": "comedy",
    "humor": "comedy",
    "comedy": "comedy",
    "romance": "romantic",
    "love": "romantic",
    "compassion": "romantic",
    "fear_tension": "suspense",
    "suspense": "suspense",
    "surprise": "suspense",
    "anger": "action",
    "determination": "dramatic",
    "triumph": "dramatic",
    "hope": "nostalgic",
    "nostalgia": "nostalgic",
    "confidence_attitude": "action",
    "physical_action_combat": "action",
    "explosion_impact": "action",
    "chase_motion": "action",
    "sports_play": "action",
    "gameplay_event": "action",
    "confrontation_argument": "dramatic",
    "transformation_reveal": "dramatic",
    "travel_aesthetic": "ambient",
    "animal_nature": "ambient",
    "quiet_contemplation": "ambient",
}

_GENERIC_STYLES_FOR_SCENE_MOOD = {
    "multi_clip_storytelling",
    "moment_highlight",
    "character_edit",
    "beat_sync",
    "music_driven_montage",
    "transition_based",
    "typography_based",
    "sound_design",
    "parallel_comparison",
    "transcript_based",
    "educational_explainer",
    "custom_prompt_edit",
}


def infer_target_mood(
    *,
    style_id: str,
    preferred_mood: Optional[str] = None,
    theme: Optional[str] = None,
    highlight_category: Optional[str] = None,
    mood_preset: Optional[str] = None,
    context_text: Optional[str] = None,
    moment_signals: Optional[Dict[str, float]] = None,
) -> str:
    """Resolve the best standardized 8-mood target from explicit hints, style, prompt, and scene signals."""
    if preferred_mood and preferred_mood.strip().lower() in SUPPORTED_MUSIC_MOODS:
        return preferred_mood.strip().lower()

    for raw in (theme, highlight_category, mood_preset):
        key = (raw or "").strip().lower()
        if key in _THEME_MOOD_MAP:
            return _THEME_MOOD_MAP[key]

    # Keyword scan over prompt / context text before falling back to style default
    text_low = (context_text or "").strip().lower()
    if text_low:
        best_mood: Optional[str] = None
        best_hits = 0
        for mood_name, kws in _MOOD_KEYWORDS.items():
            hits = 0
            for kw in kws:
                if kw in text_low:
                    hits += 2 if " " in kw else 1
            if hits > best_hits:
                best_hits = hits
                best_mood = mood_name
        if best_mood and best_hits > 0:
            return best_mood

    # For generic/narrative styles (or when moments strongly skew toward a mood), trust scene signals
    if moment_signals and (style_id in _GENERIC_STYLES_FOR_SCENE_MOOD or style_id not in _STYLE_DEFAULT_MOODS):
        mood_totals: Dict[str, float] = {m: 0.0 for m in SUPPORTED_MUSIC_MOODS}
        for sig, weight in moment_signals.items():
            mapped = _EMOTION_TO_MUSIC_MOOD.get(sig.lower())
            if mapped:
                mood_totals[mapped] += float(weight)
        top_m, top_w = max(mood_totals.items(), key=lambda kv: kv[1])
        if top_w >= 0.35:
            return top_m

    return _STYLE_DEFAULT_MOODS.get(style_id, "dramatic")


def _select_best_hook_window(
    *,
    hooks: List[Any],
    analysis: Any,
    target_mood: str,
    target_duration_sec: float,
    rec_key: str,
    context_tokens: set[str],
    excluded_hook_counts: Optional[Dict[str, int]] = None,
) -> Tuple[float, float, float, Optional[str], str, Optional[str], bool, Optional[str]]:
    """Select the highest-priority hook window (manual/pinned > AI bar-quality > recommendation).

    Returns:
      (start, end, hook_score_0_15, hook_id, hook_source, hook_label, is_pinned, prompt_note)
    """
    dur_total = float(getattr(analysis, "duration_seconds", 0.0) or 0.0)

    def _fit_window(s: float, e: float) -> Tuple[float, float]:
        # Expand short hook peaks into a continuous window covering target_duration_sec
        # so videos play naturally from the best hook instead of repeating a 3-second loop
        # or truncating the entire montage down to 3 seconds.
        s_clamped = max(0.0, s)
        target_dur = max(0.5, float(target_duration_sec or 20.0))
        if dur_total > 0.5:
            s_clamped = min(s_clamped, max(0.0, dur_total - 0.5))
        hook_len = max(0.0, e - s_clamped)
        if hook_len >= target_dur - 0.25:
            e_clamped = min(dur_total, s_clamped + target_dur) if dur_total > 0.5 else (s_clamped + target_dur)
            return round(s_clamped, 2), round(max(s_clamped + 0.5, e_clamped), 2)

        # Anchor at hook start (or shift earlier if near end of track so we get a full continuous span)
        desired_end = s_clamped + target_dur
        if dur_total > 0.5 and desired_end > dur_total:
            desired_end = dur_total
            s_clamped = max(0.0, desired_end - target_dur)
        elif dur_total > 0.5:
            desired_end = min(dur_total, desired_end)
        return round(s_clamped, 2), round(max(s_clamped + 0.5, desired_end), 2)

    best_tuple: Optional[Tuple[float, float, float, float, Optional[str], str, Optional[str], bool, Optional[str]]] = None

    for hk in hooks or []:
        hk_mood = (getattr(hk, "mood_tag", None) or "").strip().lower()
        hk_src = str(getattr(hk, "source", "ai") or "ai")
        hk_pin = bool(getattr(hk, "is_pinned", False))
        hk_note = getattr(hk, "prompt_note", None) or ""
        hk_label = getattr(hk, "label", None) or "Hook"
        hk_energy = float(getattr(hk, "energy_score", None) or 0.65)
        hk_id = getattr(hk, "id", None)

        mood_match = 1.0 if hk_mood == target_mood else (0.65 if not hk_mood else 0.15)
        note_overlap = 0.0
        if context_tokens and (hk_note or hk_label):
            hk_toks = set(f"{hk_note} {hk_label}".lower().replace("_", " ").split())
            if hk_toks & context_tokens:
                note_overlap = min(1.0, len(hk_toks & context_tokens) * 0.35)

        # Manual / pinned hooks always outrank AI hooks when compatible or untagged
        rank_pts = 0.0
        if hk_pin:
            rank_pts += 7.0 if mood_match >= 0.65 else 2.5
        elif hk_src == "manual":
            rank_pts += 5.0 if mood_match >= 0.65 else 2.0
        else:
            rank_pts += 2.5

        pts = min(15.0, rank_pts + mood_match * 3.5 + hk_energy * 2.5 + note_overlap * 2.0)
        if excluded_hook_counts and hk_id and excluded_hook_counts.get(str(hk_id), 0) > 0:
            pts -= 4.5 * int(excluded_hook_counts[str(hk_id)])
        hs, he = _fit_window(float(hk.start_time), float(hk.end_time))
        cand = (pts, hs, he, pts, hk_id, hk_src, hk_label, hk_pin, hk_note or None)
        if best_tuple is None or cand[0] > best_tuple[0]:
            best_tuple = cand

    if best_tuple is not None:
        _, hs, he, pts, hk_id, hk_src, hk_label, hk_pin, hk_note = best_tuple
        return hs, he, pts, hk_id, hk_src, hk_label, hk_pin, hk_note

    # Fallback to analysis.hooks (bar-quality AI windows)
    det_hooks = list(getattr(analysis, "hooks", None) or [])
    if det_hooks:
        def _det_score(dh: Any) -> float:
            dm = (getattr(dh, "mood_tag", "") or "").lower()
            return float(getattr(dh, "quality_score", 0.5)) + (0.25 if dm == target_mood else 0.0)
        top_dh = max(det_hooks, key=_det_score)
        hs, he = _fit_window(float(top_dh.start_time), float(top_dh.end_time))
        pts = min(12.0, 5.0 + float(top_dh.quality_score) * 7.0)
        return hs, he, pts, None, "ai", str(top_dh.label), False, top_dh.reason or None

    rec = analysis.recommendations.get(rec_key) or analysis.recommendations.get("high") or analysis.recommendations.get("medium")
    r_start = round(float(rec.start_time if rec else 0.0), 2)
    r_end = round(float(rec.end_time if rec else min(target_duration_sec, dur_total or target_duration_sec)), 2)
    return r_start, r_end, 4.0, None, "recommendation", "Best Window", False, None


def match_songs_for_style(
    settings: Settings,
    db_path: Path,
    *,
    project_id: str,
    style_id: str,
    target_duration_sec: float = 20.0,
    preferred_mood: Optional[str] = None,
    context_text: Optional[str] = None,
    include_global: bool = True,
    exclude_track_ids: Optional[List[str]] = None,
    exclude_hook_ids: Optional[List[str]] = None,
) -> List[StyleMusicMatchItem]:
    """Score all project + global music library tracks across DSP, 8 moods, metadata, and pinned hooks."""
    registry = StyleRegistry()
    spec = registry.get_style(style_id)
    importer = MusicImportService(settings=settings, db_path=db_path)
    analyzer = MusicAnalyzerService(settings=settings, db_path=db_path)
    hooks_svc = MusicHooksService(settings=settings, db_path=db_path)

    tracks = importer.list_tracks(project_id, include_global=include_global)
    if not tracks:
        return []

    target_mood = infer_target_mood(
        style_id=spec.id,
        preferred_mood=preferred_mood,
        context_text=context_text,
    )
    excluded_track_counts: Dict[str, int] = {}
    for tid in (exclude_track_ids or []):
        if tid:
            excluded_track_counts[tid] = excluded_track_counts.get(tid, 0) + 1
    excluded_hook_counts: Dict[str, int] = {}
    for hid in (exclude_hook_ids or []):
        if hid:
            excluded_hook_counts[hid] = excluded_hook_counts.get(hid, 0) + 1
    context_tokens = {
        tok
        for tok in (context_text or "").lower().replace("_", " ").replace(",", " ").split()
        if len(tok) >= 3
    }

    if spec.id in _STYLE_AUDIO_TARGETS:
        pref_profiles, ideal_bpm, ideal_bass = _STYLE_AUDIO_TARGETS[spec.id]
    elif spec.defaults.energy == "explosive":
        pref_profiles, ideal_bpm, ideal_bass = ("slowed_phonk", "fast_funk"), 122.0, 0.62
    elif spec.defaults.energy == "high":
        pref_profiles, ideal_bpm, ideal_bass = ("fast_funk", "pop_sfx", "slowed_phonk"), 126.0, 0.50
    elif spec.defaults.energy == "low":
        pref_profiles, ideal_bpm, ideal_bass = ("ambient_aesthetic",), 100.0, 0.30
    else:
        pref_profiles, ideal_bpm, ideal_bass = ("ambient_aesthetic", "dialogue_review", "pop_sfx"), 108.0, 0.38

    rec_key = "high" if spec.defaults.energy in ("high", "explosive") else ("low" if spec.defaults.energy == "low" else "medium")
    matches: List[StyleMusicMatchItem] = []

    for tr in tracks:
        try:
            analysis = analyzer.analyze_track(tr.id, window_duration=max(3.0, min(90.0, target_duration_sec)))
        except Exception as exc:
            logger.debug("Skipping music track %s during match: %s", tr.id, exc)
            continue

        profile = analysis.audio_profile
        archetype = profile.profile_id if profile else "pop_sfx"
        bass = float(profile.bass_energy_ratio) if profile else 0.38
        bpm = float(analysis.bpm or 110.0)

        # 1. DSP texture + BPM + bass (40 pts)
        profile_bonus = 20.0 if archetype == pref_profiles[0] else (13.0 if archetype in pref_profiles else 4.0)
        bpm_diff = min(abs(bpm - ideal_bpm), abs(bpm * 2 - ideal_bpm), abs(bpm / 2 - ideal_bpm))
        bpm_score = max(0.0, 10.0 * (1.0 - min(1.0, bpm_diff / 45.0)))
        bass_score = max(0.0, 10.0 * (1.0 - min(1.0, abs(bass - ideal_bass) / 0.55)))
        dsp_pts = profile_bonus + bpm_score + bass_score

        # 2. Multi-mood affinity (35 pts: 27 DSP mood score + 8 track metadata mood tag bonus)
        mood_map = analysis.mood_scores or {}
        dsp_mood_val = float(mood_map.get(target_mood, 0.0))
        track_moods_low = {m.lower() for m in (tr.mood_tags or [])}
        tag_mood_bonus = 8.0 if target_mood in track_moods_low else 0.0
        mood_pts = dsp_mood_val * 27.0 + tag_mood_bonus

        # 3. Hook quality & manual/pinned priority (15 pts)
        try:
            db_hooks = hooks_svc.list_hooks(tr.id)
        except Exception:
            db_hooks = []
        r_start, r_end, hook_pts, hk_id, hk_src, hk_label, hk_pin, hk_note = _select_best_hook_window(
            hooks=db_hooks,
            analysis=analysis,
            target_mood=target_mood,
            target_duration_sec=target_duration_sec,
            rec_key=rec_key,
            context_tokens=context_tokens,
            excluded_hook_counts=excluded_hook_counts,
        )

        # 4. Context / prompt-note keyword relevance (10 pts)
        note_pts = 0.0
        if context_tokens:
            hay = " ".join(
                [
                    tr.title or "",
                    tr.description or "",
                    tr.genre_hint or "",
                    tr.user_notes or "",
                    " ".join(tr.tags or []),
                    hk_note or "",
                ]
            ).lower().replace("_", " ")
            hits = sum(1 for tok in context_tokens if tok in hay)
            note_pts = min(10.0, hits * 2.5)

        raw_score = dsp_pts + mood_pts + hook_pts + note_pts
        # Soft round-robin batch-diversity penalty so multi-video batches and repeat runs
        # rotate evenly across all matching tracks instead of repeating the same song.
        tr_uses = excluded_track_counts.get(tr.id, 0)
        if tr_uses > 0:
            raw_score -= 18.0 * tr_uses
        total_score = int(round(max(5.0, min(99.0, raw_score))))

        label_map = {
            "slowed_phonk": "Slowed Phonk / High-Bass",
            "fast_funk": "Fast Funk / Drop",
            "pop_sfx": "Pop / Rhythmic SFX",
            "ambient_aesthetic": "Ambient / Aesthetic",
            "dialogue_review": "Clean / Dialogue-Safe",
        }
        hook_tag = "Pinned Hook" if hk_pin else ("Manual Hook" if hk_src == "manual" else ("AI Hook" if hk_src == "ai" else "Window"))
        reason = (
            f"{target_mood.title()} match · {label_map.get(archetype, archetype)} ({bpm:.0f} BPM, {int(round(bass * 100))}% bass)"
            f" · {hook_tag} '{hk_label or 'Best'}' {r_start:.1f}s–{r_end:.1f}s"
        )

        matches.append(
            StyleMusicMatchItem(
                track_id=tr.id,
                title=tr.title,
                artist=tr.artist,
                match_score=total_score,
                audio_profile=archetype,
                bpm=round(bpm, 1),
                bass_energy_ratio=round(bass, 3),
                recommended_start_time=r_start,
                recommended_end_time=r_end,
                reason=reason,
                matched_mood=target_mood,
                mood_score=round(dsp_mood_val, 3),
                hook_id=hk_id,
                hook_source=hk_src,
                hook_label=hk_label,
                hook_is_pinned=hk_pin,
                hook_prompt_note=hk_note,
            )
        )

    matches.sort(key=lambda x: (x.match_score, 1 if x.hook_is_pinned else 0, x.mood_score), reverse=True)
    return matches
