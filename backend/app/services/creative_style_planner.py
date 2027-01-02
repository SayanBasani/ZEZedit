"""Phase 4 Core Creative Style Planner (ZE-4.1 to ZE-4.4).

Unifies Styles 1, 2, 3, 4, 5, 8, 9, and 18 onto one shared planning layer backed
by cached UniversalMomentIndexService scenes, MusicAnalyzerService, beat matching,
and EditingPlanCompiler -> TimelineRecord. Zero duplicate FFmpeg rendering engines.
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

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.models.timeline import TimelineRecord
from app.services.advanced_visual_planner import (
    CINEMATIC_MOOD_PRESETS,
    EMOTIONAL_THEMES,
    apply_velocity_ramps_to_segments,
    build_sfx_events_for_segments,
    build_typography_overlays,
    ensure_builtin_sfx_assets,
    plan_match_cut_transitions,
    plan_parallel_comparison_segments,
)
from app.services.director_selection_engine import (
    assign_jl_cut_metadata,
    select_with_mmr_and_director_laws,
)
from app.services.shot_suitability_engine import (
    annotate_segments_with_suitability,
    classify_shot_and_effect_suitability,
    enforce_effect_suitability_gate,
    load_speech_intervals_for_assets,
)
from app.services.beat_sync_planner import (
    BeatSyncClipInput,
    match_clips_to_music_sections,
)
from app.services.content_style_planner import (
    plan_comedy_meme,
    plan_sports_or_gaming,
    plan_transcript_or_educational,
    plan_travel_aesthetic,
)
from app.services.custom_prompt_planner import (
    ParsedPromptPlan,
    PromptEditInterpreter,
)
from app.services.editing_plan_compiler import (
    CreativeEditingPlan,
    EditingPlanCompiler,
    EditingPlanSegment,
    EditingPlanSfxEvent,
    EditingPlanStickerOverlay,
    EditingPlanTextOverlay,
    EditingPlanVoiceover,
)
from app.services.music_analyzer import MusicAnalyzerService, MusicTrackAnalysis
from app.services.music_hooks_service import MusicHooksService
from app.services.music_import_service import MusicImportService
from app.services.style_registry import (
    ResolvedStyleConfig,
    StyleRegistry,
    StyleResolutionRequest,
)
from app.services.universal_moment_index import (
    MomentIndexEntry,
    MomentSearchRequest,
    UniversalMomentIndexService,
    enrich_moment_with_telemetry,
    find_telemetry_impact_peak,
    load_anime_action_telemetry,
)
from app.services.viral_style_planner import VIRAL_STYLE_IDS, plan_viral_style
from app.services.viral_assets_service import (
    StyleMusicMatchItem,
    infer_target_mood,
    match_songs_for_style,
    resolve_sticker_box,
    resolve_sticker_for_plan,
)
from app.services.media_probe import probe_media_file
from app.voice_studio.avatar_generator import AvatarGeneratorService
from app.voice_studio.presenter_profiles import PresenterProfileService
from app.voice_studio.reference_voice import AutoMatchVoiceRequest, ReferenceVoiceService
from app.voice_studio.avatar_presenter import (
    PRESENTER_PRESETS,
    AvatarPresenterService,
    PresenterRenderRequest,
)
from app.voice_studio.tts_service import (
    ScriptGenerateRequest,
    TtsSynthesizeRequest,
    TtsVoiceService,
    resolve_gender_matched_voice,
    sanitize_scene_summary,
)

logger = logging.getLogger("zezedit.creative_style_planner")

# Highlight sub-categories for Style 2 (moment_highlight)
HIGHLIGHT_CATEGORY_AFFINITIES: Dict[str, Tuple[str, ...]] = {
    "exciting": ("joy", "surprise", "triumph", "explosion_impact", "sports_play", "action"),
    "funny": ("joy", "comedy", "surprise", "reaction_gesture"),
    "emotional": ("sadness", "compassion", "hope", "romance", "emotional", "loneliness"),
    "dramatic": ("anger", "fear_tension", "dramatic", "confrontation_argument", "suspense"),
    "surprising": ("surprise", "fear_tension", "transformation_reveal", "attention_hook"),
    "informative": ("educational", "task_craft_demo", "documentary"),
    "dialogue": ("confrontation_argument", "dramatic", "comedy", "educational"),
    "visually_impressive": ("transformation_reveal", "explosion_impact", "travel_aesthetic", "animal_nature"),
    "best_overall": ("dramatic", "action", "attention_hook", "joy"),
}

# Story theme affinities for Style 1 (multi_clip_storytelling)
STORY_THEME_AFFINITIES: Dict[str, Tuple[str, ...]] = {
    "friendship": ("joy", "compassion", "hope", "celebration_triumph", "inspirational"),
    "betrayal": ("anger", "fear_tension", "surprise", "confrontation_argument", "dramatic", "suspense"),
    "revenge": ("anger", "determination", "physical_action_combat", "confrontation_argument", "action"),
    "sacrifice": ("sadness", "compassion", "determination", "hero", "emotional"),
    "victory": ("triumph", "joy", "determination", "celebration_triumph", "inspirational"),
    "failure": ("sadness", "loneliness", "fear_tension", "emotional"),
    "character_journey": ("determination", "hope", "sadness", "triumph", "quiet_contemplation"),
    "dramatic_decision": ("fear_tension", "determination", "dramatic", "suspense"),
    "mystery": ("fear_tension", "suspense", "surprise", "quiet_contemplation"),
    "transformation": ("transformation_reveal", "determination", "triumph", "hope"),
}

# Character edit themes for Style 5 (character_edit)
CHARACTER_THEME_AFFINITIES: Dict[str, Tuple[str, ...]] = {
    "powerful": ("confidence_attitude", "determination", "physical_action_combat", "explosion_impact"),
    "villain": ("anger", "confidence_attitude", "fear_tension", "confrontation_argument"),
    "hero": ("determination", "compassion", "triumph", "physical_action_combat"),
    "transformation": ("transformation_reveal", "determination", "triumph", "surprise"),
    "emotional_journey": ("sadness", "loneliness", "hope", "compassion", "emotional"),
    "best_action": ("physical_action_combat", "chase_motion", "explosion_impact", "action"),
    "introduction": ("confidence_attitude", "transformation_reveal", "quiet_contemplation"),
    "vs_opponent": ("physical_action_combat", "confrontation_argument", "anger", "dramatic"),
    "personality": ("joy", "confidence_attitude", "reaction_gesture", "comedy"),
}


class CreativeGenerateRequest(BaseModel):
    """Unified generation request across Phase 4 core creative styles."""

    project_id: str
    media_asset_ids: List[str] = Field(min_length=1)
    primary_style_id: str
    modifier_ids: List[str] = Field(default_factory=list)
    overrides: Dict[str, Any] = Field(default_factory=dict)

    # Creative options
    theme: Optional[str] = None  # Story theme (Style 1), Character theme (Style 5), or Emotion theme (Style 10)
    highlight_category: Optional[str] = None  # Style 2
    character_key: Optional[str] = None  # Style 5 / Target-Person Lock
    character_keys: List[str] = Field(default_factory=list)  # ZE-26.4 multi-character lock across all styles
    focus_person_crop: bool = True  # ZE-26.4 auto smart-crop onto locked target person
    opponent_character_key: Optional[str] = None  # Style 5 vs_opponent
    include_context_padding_sec: float = Field(default=0.75, ge=0.0, le=5.0)
    mood_preset: Optional[str] = None  # Style 7: dark_cinematic, warm_cinematic, vintage, etc.
    layout_mode: str = "split_vertical"  # Style 15: split_vertical | side_by_side | pip | sequential
    hook_text: Optional[str] = None  # Style 11 / 19 optional text overlay
    closing_text: Optional[str] = None  # Style 11 optional closing card
    sticker_id: Optional[str] = None  # ZE-15.5 optional built-in or custom PNG sticker/badge
    sticker_position: str = "top_right"  # top_right | top_left | bottom_right | bottom_left | center_bottom | center
    sticker_start_sec: Optional[float] = Field(default=None, ge=0.0)
    sticker_duration_sec: Optional[float] = Field(default=None, gt=0.05)
    slow_mo_intensity: float = Field(default=0.7, ge=0.0, le=1.0)  # Style 6
    speed_up_intensity: float = Field(default=0.7, ge=0.0, le=1.0)  # Style 6
    transition_intensity: float = Field(default=0.55, ge=0.0, le=1.0)  # Style 16
    preferred_transition: Optional[str] = None  # Style 16
    match_cut_enabled: bool = True  # Style 16
    sfx_intensity: float = Field(default=0.7, ge=0.0, le=1.0)  # Style 17 / 19
    spoiler_guard: bool = True  # Style 19
    topic_filter: Optional[str] = None  # Style 12 / 21
    trim_silence: bool = True  # Style 12 / 21
    preserve_setup_sec: float = Field(default=1.5, ge=0.0, le=5.0)  # Style 20
    slow_mo_on_peak: bool = True  # Style 22

    # Style 13 / 14 (AI Voice & Optional Synthetic Presenter)
    script_text: Optional[str] = None
    topic: Optional[str] = None
    language: Optional[str] = None  # "en" | "hi" | etc. for script generation & TTS
    delivery_style: str = "storytelling"
    voice_provider_id: Optional[str] = None
    voice_id: Optional[str] = None
    voice_profile_id: Optional[str] = None  # ZE-13.4/13.5 linked reference voice profile
    speaking_rate: float = Field(default=1.0, ge=0.5, le=1.8)
    pronunciation_map: Dict[str, str] = Field(default_factory=dict)
    voice_volume: float = Field(default=1.1, ge=0.1, le=2.5)
    source_audio_volume: float = Field(default=0.30, ge=0.0, le=1.5)  # ZE-17.3 balanced B-roll bed under voiceover
    avatar_enabled: bool = True  # ZE-17.3 explicit ON/OFF toggle for #14 / split_commentary_presenter
    presenter_id: str = "alex_studio"
    presenter_profile_id: Optional[str] = None  # ZE-13.2/13.5 locked custom presenter identity
    presenter_layout: str = "pip_br"  # "pip_br" | "pip_bl" | "pip_tr" | "pip_tl" | "split_50_50" | "side_by_side" | "fullscreen_intro" | "fullscreen"
    presenter_mood: str = "neutral"
    avatar_mode: str = "2d"  # "2d" | "3d" (optional modular avatar_3d plug-in, ZE-21.2)
    avatar_3d_preset_id: str = "neo_3d"
    avatar_3d_silent_observer: bool = False
    bg_color_hex: Optional[str] = None
    shirt_color_hex: Optional[str] = None

    # Music & pacing options
    music_mode: Optional[str] = None  # None (legacy) | "none" | "auto" | "specific"
    music_track_id: Optional[str] = None
    music_hook_id: Optional[str] = None
    music_start_time: Optional[float] = Field(default=None, ge=0.0)
    music_end_time: Optional[float] = Field(default=None, gt=0.0)
    music_volume: float = Field(default=0.45, ge=0.0, le=2.0)
    exclude_music_track_ids: List[str] = Field(default_factory=list)
    exclude_music_hook_ids: List[str] = Field(default_factory=list)
    beat_sensitivity: float = Field(default=0.75, ge=0.0, le=1.0)
    cut_density: str = "medium"  # "low" | "medium" | "high"

    # Style 25 (Custom Prompt-Driven Edit)
    prompt_text: Optional[str] = None

    # Output dimensions & behavior
    target_duration_sec: float = Field(default=30.0, ge=3.0, le=90.0)
    title: Optional[str] = None
    canvas_width: int = 1080
    canvas_height: int = 1920
    layout_template: Optional[str] = None
    fps: int = 30
    compile_timeline: bool = True
    save_to_db: bool = True
    # ZE-14.4 / ZE-17.4: Repeat-run novelty exclusion & strict combinatorial Jaccard diversity gate
    avoid_prior_segments: bool = True
    exclude_windows: List[Dict[str, Any]] = Field(default_factory=list)
    exclude_combos: List[List[Dict[str, Any]]] = Field(default_factory=list)
    batch_index: Optional[int] = Field(default=None, ge=0, le=999)
    diversity_max_jaccard: float = Field(default=0.60, ge=0.0, le=1.0)
    diversity_min_clip_diff: int = Field(default=2, ge=1, le=20)


class CreativeGenerateResponse(BaseModel):
    plan: CreativeEditingPlan
    timeline: Optional[TimelineRecord] = None
    music_analysis: Optional[MusicTrackAnalysis] = None
    matched_music: Optional[StyleMusicMatchItem] = None
    music_mode_used: str = "none"
    selected_character: Optional[str] = None
    generated_script: Optional[str] = None
    voiceover_asset_id: Optional[str] = None
    presenter_asset_id: Optional[str] = None
    parsed_prompt: Optional[ParsedPromptPlan] = None
    diversity_info: Optional[Dict[str, Any]] = None
    warnings: List[str] = Field(default_factory=list)


_BROLL_REJECT_SUMMARY_TERMS = (
    "credits",
    "end card",
    "title card",
    "opening theme",
    "ending theme",
    "black screen",
    "blank screen",
    "dark hallway",
    "empty corridor",
    "empty room",
    "disclaimer",
    "copyright",
    "staff list",
    "cast list",
    "next episode preview",
)


def score_broll_frame_cleanliness(frame_bgr: Any) -> Tuple[float, List[str]]:
    """CPU-light visual cleanliness check penalizing black/dark, flat empty, and OP/ED credit frames.

    Returns (score in [0.0, 1.0], list of penalty flags).
    """
    try:
        import cv2
        import numpy as np

        if frame_bgr is None or frame_bgr.size == 0:
            return 0.5, []
        small = cv2.resize(frame_bgr, (160, 90), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        mean_luma = float(np.mean(gray))
        luma_std = float(np.std(gray))
        sat_mean = float(np.mean(hsv[:, :, 1]))
        edges = cv2.Canny(gray, 80, 180)
        edge_density = float(np.count_nonzero(edges)) / float(edges.size)
        # Inspect top/bottom/outer bands where anime OP/ED credits and title cards concentrate
        h, w = edges.shape
        band_mask = np.zeros_like(edges, dtype=bool)
        band_mask[: int(h * 0.22), :] = True
        band_mask[int(h * 0.78) :, :] = True
        band_mask[:, : int(w * 0.16)] = True
        band_mask[:, int(w * 0.84) :] = True
        border_edge_density = float(np.count_nonzero(edges[band_mask])) / float(max(1, np.count_nonzero(band_mask)))
        center_edges = edges[int(h * 0.25) : int(h * 0.75), int(w * 0.22) : int(w * 0.78)]
        center_edge_density = float(np.count_nonzero(center_edges)) / float(max(1, center_edges.size))

        score = 1.0
        flags: List[str] = []
        if mean_luma < 26.0:
            score -= 0.72
            flags.append("dark_frame")
        elif mean_luma < 40.0 and sat_mean < 28.0:
            score -= 0.40
            flags.append("dim_low_color")

        if luma_std < 18.0 and edge_density < 0.03:
            score -= 0.48
            flags.append("flat_empty")

        # Classic OP/ED or credit-card signature: stark dark/desaturated background with heavy crisp text in borders
        if (mean_luma < 48.0 or sat_mean < 18.0) and border_edge_density > 0.12 and border_edge_density >= center_edge_density * 1.15:
            score -= 0.55
            flags.append("credits_like")

        return round(max(0.0, min(1.0, score)), 3), flags
    except Exception:
        return 0.5, []


def filter_clean_broll_moments(
    pool: List[MomentIndexEntry],
    db_path: Path,
    *,
    min_keep: int = 2,
    max_probe: int = 18,
    warnings: Optional[List[str]] = None,
) -> List[MomentIndexEntry]:
    """Filter dark/empty corridors and OP/ED credit scenes from commentary B-roll candidates.

    Falls back gracefully to the best-scored remaining moments so pool is never emptied.
    """
    if len(pool) <= min_keep:
        return pool

    # Lookup disk paths and durations for fast CPU midpoint sampling
    asset_info: Dict[str, Tuple[Optional[Path], float]] = {}
    asset_ids = sorted({m.media_asset_id for m in pool if m.media_asset_id})
    if asset_ids:
        try:
            with sqlite_session(db_path) as conn:
                placeholders = ",".join("?" for _ in asset_ids)
                rows = conn.execute(
                    f"SELECT id, storage_path, duration_seconds FROM media_assets WHERE id IN ({placeholders})",
                    tuple(asset_ids),
                ).fetchall()
                for rid, spath, dur in rows:
                    p = Path(str(spath)) if spath else None
                    asset_info[str(rid)] = (p if p and p.is_file() else None, float(dur or 0.0))
        except Exception:
            asset_info = {}

    caps: Dict[str, Any] = {}
    scored: List[Tuple[MomentIndexEntry, float, List[str]]] = []
    probed = 0
    try:
        import cv2
    except Exception:
        cv2 = None  # type: ignore[assignment]

    try:
        for m in pool:
            score = 1.0
            flags: List[str] = []
            text_low = (m.summary_text or "").lower()
            if any(term in text_low for term in _BROLL_REJECT_SUMMARY_TERMS):
                score -= 0.70
                flags.append("credit_summary")

            media_path, asset_dur = asset_info.get(m.media_asset_id, (None, 0.0))
            # Soft penalty for extreme intro logo / outro credits positions on long episodes only
            if asset_dur >= 180.0:
                if m.start_time < 6.0 and m.end_time < 12.0:
                    score -= 0.15
                    flags.append("early_intro")
                elif m.start_time > asset_dur - 20.0:
                    score -= 0.20
                    flags.append("late_outro")

            if cv2 is not None and media_path is not None and probed < max_probe:
                cap = caps.get(m.media_asset_id)
                if cap is None:
                    c = cv2.VideoCapture(str(media_path))
                    if c.isOpened():
                        cap = c
                        caps[m.media_asset_id] = cap
                    else:
                        c.release()
                if cap is not None:
                    mid_ms = max(0.0, ((m.start_time + m.end_time) * 0.5) * 1000.0)
                    cap.set(cv2.CAP_PROP_POS_MSEC, mid_ms)
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        f_score, f_flags = score_broll_frame_cleanliness(frame)
                        score = min(score, f_score) if f_flags else score
                        flags.extend(f_flags)
                        probed += 1

            scored.append((m, round(max(0.0, score), 3), flags))
    finally:
        for cap in caps.values():
            try:
                cap.release()
            except Exception:
                pass

    clean = [m for m, sc, _fl in scored if sc >= 0.55]
    dropped = len(pool) - len(clean)
    if len(clean) >= min_keep:
        if dropped > 0 and warnings is not None:
            warnings.append(f"Filtered {dropped} dark/empty or credit-like scene(s) from B-roll.")
        return clean

    # Not enough strictly clean frames — keep highest-scoring moments first
    scored.sort(key=lambda item: item[1], reverse=True)
    if warnings is not None and any(fl for _m, _sc, fl in scored):
        warnings.append("Limited bright B-roll footage; prioritized highest-visibility scenes.")
    return [m for m, _sc, _fl in scored[: max(min_keep, len(clean))]]


def _window_overlap_ratio(
    a: Tuple[str, float, float],
    b: Tuple[str, float, float],
) -> float:
    """Overlap ratio between two (source_media_id, source_in, source_out) windows."""
    if a[0] != b[0]:
        return 0.0
    ov = max(0.0, min(a[2], b[2]) - max(a[1], b[1]))
    if ov <= 0.0:
        return 0.0
    shorter = max(0.01, min(a[2] - a[1], b[2] - b[1]))
    return ov / shorter


def _windows_match(
    a: Tuple[str, float, float],
    b: Tuple[str, float, float],
    threshold: float = 0.50,
) -> bool:
    return _window_overlap_ratio(a, b) >= threshold


def evaluate_combo_diversity(
    candidate: List[Tuple[str, float, float]],
    prior_combos: List[List[Tuple[str, float, float]]],
    *,
    max_jaccard: float = 0.60,
    min_clip_diff: int = 2,
) -> Tuple[bool, float, int]:
    """Check combinatorial diversity of a clip combo against all prior video combos.

    Rules (ZE-17.4):
      - Jaccard similarity |A ∩ B| / |A ∪ B| <= max_jaccard (0.60)
      - Symmetric clip difference |A Δ B| >= min_clip_diff (2) whenever |A ∪ B| >= 2
      - Exact same ordered sequence is always blocked.
    Examples:
      (1,2,5) vs (7,8,10)       -> PASS (J=0.00, diff=6)
      (1,2,5) vs (8,1,2)        -> PASS (J=0.50, diff=2)
      (1,2,3,4,5) vs (1,2,3,4,6)-> BLOCK (J=0.667 > 0.60)
      (1,2,3) vs (1,2,3)        -> BLOCK (J=1.00, diff=0)
    Returns (passed, worst_jaccard, min_symmetric_diff).
    """
    if not candidate:
        return False, 1.0, 0
    if not prior_combos:
        return True, 0.0, len(candidate)

    worst_jaccard = 0.0
    min_sym_diff = 10**9
    passed = True
    for prior in prior_combos:
        if not prior:
            continue
        # 1-to-1 greedy overlap matching between candidate and prior clips
        used_p: set[int] = set()
        matched = 0
        for c_win in candidate:
            best_j = -1
            best_ov = 0.0
            for j, p_win in enumerate(prior):
                if j in used_p:
                    continue
                ov = _window_overlap_ratio(c_win, p_win)
                if ov >= 0.50 and ov > best_ov:
                    best_ov = ov
                    best_j = j
            if best_j >= 0:
                used_p.add(best_j)
                matched += 1
        union = len(candidate) + len(prior) - matched
        jaccard = matched / float(max(1, union))
        sym_diff = union - matched
        if jaccard > worst_jaccard:
            worst_jaccard = jaccard
        if sym_diff < min_sym_diff:
            min_sym_diff = sym_diff
        if jaccard > max_jaccard + 1e-9:
            passed = False
        if union >= 2 and sym_diff < min_clip_diff:
            passed = False
        # Exact same ordered sequence (even if short) is always blocked
        if len(candidate) == len(prior) and matched == len(candidate):
            passed = False

    if min_sym_diff == 10**9:
        min_sym_diff = len(candidate)
    return passed, round(worst_jaccard, 3), int(min_sym_diff)


def score_moment_peak_quality(m: MomentIndexEntry) -> float:
    """Rank candidate moments by peak action, expression intensity, framing, and punchy pacing."""
    motion = max(0.0, min(1.0, float(m.motion_score or 0.0)))
    emo_peak = max([0.0, *(float(v or 0.0) for v in (m.emotions or {}).values())])
    act_peak = max([0.0, *(float(v or 0.0) for v in (m.actions or {}).values())])
    shot = str(m.camera_shot or "").lower()
    if "close" in shot or "portrait" in shot:
        framing_bonus = 0.14
    elif "medium" in shot or "mid" in shot:
        framing_bonus = 0.09
    else:
        framing_bonus = 0.02
    char_bonus = 0.08 if (m.character_ids or (m.character_count or 0) >= 1) else 0.0
    punch_bonus = 0.06 if 0.5 <= float(m.duration or 0.0) <= 6.5 else 0.0
    anime_bonus = (float(m.anime_action_score) * 0.24) if m.anime_action_score is not None else 0.0
    pan_penalty = 0.22 if m.camera_pan_suspect else 0.0
    raw = motion * 0.30 + act_peak * 0.22 + emo_peak * 0.20 + framing_bonus + char_bonus + punch_bonus + anime_bonus - pan_penalty
    return round(min(1.0, max(0.0, raw)), 4)


def select_diverse_clip_combination(
    pool: List[MomentIndexEntry],
    target_dur: float,
    prior_combos: List[List[Tuple[str, float, float]]],
    *,
    clip_cap_sec: float = 6.5,
    max_jaccard: float = 0.60,
    min_clip_diff: int = 2,
    seed: int = 0,
    max_attempts: int = 240,
) -> Tuple[List[MomentIndexEntry], bool, float, int]:
    """Deterministically pick a high-diversity subset & order passing the Jaccard gate.

    Prefers least-used scenes across prior combos so large batches (1–100 videos)
    spread evenly across the source footage without exact repeats or 1-clip swaps.
    """
    import random

    if not pool:
        return [], False, 1.0, 0

    def _entry_win(m: MomentIndexEntry) -> Tuple[str, float, float]:
        return (m.media_asset_id, float(m.start_time), float(m.end_time))

    # Track how often each pool moment appeared in prior combos
    usage_counts: List[int] = [0] * len(pool)
    for combo in prior_combos:
        for i, m in enumerate(pool):
            mw = _entry_win(m)
            if any(_windows_match(mw, pw) for pw in combo):
                usage_counts[i] += 1

    # Estimate target clip count from typical duration
    avg_clip = max(1.2, min(clip_cap_sec, sum(min(m.duration, clip_cap_sec) for m in pool) / float(len(pool))))
    est_k = max(1, min(len(pool), int(round(target_dur / avg_clip))))
    rng = random.Random(17400 + int(seed) * 997 + len(prior_combos) * 31)

    best_pick: Optional[List[MomentIndexEntry]] = None
    best_key: Tuple[float, int, float] = (2.0, 10**9, 1.0)

    # Precompute peak action/expression quality score per candidate moment (ZE-18.5)
    peak_scores: List[float] = [score_moment_peak_quality(m) for m in pool]

    # Order indices least-used first, breaking ties by peak action/expression quality
    base_indices = list(range(len(pool)))
    by_usage = sorted(base_indices, key=lambda idx: (usage_counts[idx], -peak_scores[idx], idx))

    for attempt in range(max_attempts):
        if attempt == 0:
            # First deterministic attempt: least-used high-peak scenes shifted by seed
            shift = seed % max(1, len(by_usage))
            cand_order = by_usage[shift:] + by_usage[:shift]
            target_k = est_k
        elif attempt < 40:
            # Structured stride/rotation across usage-balanced high-peak pool for crisp (1,2,5)/(7,8,10)/(8,1,2) coverage
            stride = 1 + (attempt % max(1, min(7, len(pool) - 1)))
            start = (attempt * 3 + seed) % len(pool)
            cand_order = [by_usage[(start + j * stride) % len(by_usage)] for j in range(len(by_usage))]
            # Deduplicate preserving order
            seen_i: set[int] = set()
            cand_order = [idx for idx in cand_order if not (idx in seen_i or seen_i.add(idx))]
            target_k = max(1, min(len(pool), est_k if attempt < 24 else max(2, est_k - 1)))
        else:
            # Weighted random sampling favoring least-used AND high-peak action/expression moments
            weights = [
                (1.0 / (1.0 + usage_counts[i] * 1.4)) * (0.45 + peak_scores[i])
                for i in base_indices
            ]
            remaining = list(base_indices)
            rem_w = list(weights)
            cand_order = []
            while remaining:
                chosen = rng.choices(remaining, weights=rem_w, k=1)[0]
                pos = remaining.index(chosen)
                cand_order.append(chosen)
                remaining.pop(pos)
                rem_w.pop(pos)
            # Slightly vary clip count in late attempts when source pool is tight
            delta = 0 if attempt < 150 else rng.choice([-1, 0])
            target_k = max(1, min(len(pool), est_k + delta))

        picked: List[MomentIndexEntry] = []
        acc = 0.0
        for idx in cand_order:
            m = pool[idx]
            if m.duration < 0.4:
                continue
            take = min(m.duration, clip_cap_sec)
            picked.append(
                m.model_copy(update={"end_time": round(m.start_time + take, 3), "duration": round(take, 3)})
                if take < m.duration
                else m
            )
            acc += take
            if len(picked) >= target_k and acc >= max(3.0, target_dur * 0.55):
                break
            if acc >= target_dur - 0.2:
                break

        if not picked:
            continue
        wins = [_entry_win(m) for m in picked]
        ok, worst_j, min_diff = evaluate_combo_diversity(
            wins,
            prior_combos,
            max_jaccard=max_jaccard,
            min_clip_diff=min_clip_diff,
        )
        avg_usage = sum(usage_counts[pool.index(next(x for x in pool if x.id == m.id))] for m in picked) / float(len(picked))
        if ok:
            return picked, True, worst_j, min_diff

        rank_key = (worst_j, -min_diff, avg_usage)
        if rank_key < best_key:
            best_key = rank_key
            best_pick = picked

    if best_pick is None:
        return pool[: max(1, est_k)], False, 1.0, 0
    wins_best = [_entry_win(m) for m in best_pick]
    ok_b, wj_b, md_b = evaluate_combo_diversity(
        wins_best,
        prior_combos,
        max_jaccard=max_jaccard,
        min_clip_diff=min_clip_diff,
    )
    return best_pick, ok_b, wj_b, md_b


class CoreStylePlannerService:
    """Executes discovery -> ranking -> ordering -> EditingPlanCompiler for Styles 1-5, 8, 9, 18."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.registry = StyleRegistry()
        self.moment_index = UniversalMomentIndexService(self.settings, self.db_path)
        self.music_importer = MusicImportService(self.settings, self.db_path)
        self.music_analyzer = MusicAnalyzerService(self.settings, self.db_path)
        self.music_hooks = MusicHooksService(self.settings, self.db_path)
        self.compiler = EditingPlanCompiler(self.settings, self.db_path)
        self.tts_service = TtsVoiceService(self.settings, self.db_path)
        self.presenter_service = AvatarPresenterService(self.settings, self.db_path)
        self.presenter_profiles = PresenterProfileService(self.settings, self.db_path)
        self.avatar_generator = AvatarGeneratorService(self.settings, self.db_path)
        self.reference_voice = ReferenceVoiceService(self.settings, self.db_path)
        self.prompt_interpreter = PromptEditInterpreter(self.registry)

    # ------------------------------------------------------------------
    # Shared Pool Loading & Scoring Helpers
    # ------------------------------------------------------------------

    def _balance_moment_pool(
        self,
        moments: List[MomentIndexEntry],
        *,
        max_pool: int = 240,
    ) -> List[MomentIndexEntry]:
        """ZE-28.5: Stratify >240-scene episodes across action, dialogue, and emotional/scenic buckets."""
        if len(moments) <= max_pool:
            ordered = list(moments)
            ordered.sort(key=lambda m: (m.media_asset_id, m.start_time))
            return ordered

        ranked = sorted(
            moments,
            key=lambda m: (float(m.relevance_score or 0.0), float(m.anime_action_score or 0.0), float(m.motion_score or 0.0)),
            reverse=True,
        )
        action_bucket: List[MomentIndexEntry] = []
        dialogue_bucket: List[MomentIndexEntry] = []
        emo_scenic_bucket: List[MomentIndexEntry] = []

        emo_keys = (
            "sadness", "joy", "romance", "love", "fear_tension", "hope",
            "nostalgia", "triumph", "surprise", "loneliness", "compassion", "determination",
        )
        act_keys = ("physical_action_combat", "explosion_impact", "chase_motion", "sports_play", "gameplay_event", "action")

        for m in ranked:
            is_action = (
                float(m.anime_action_score or 0.0) >= 0.42
                or float(m.motion_score or 0.0) >= 0.55
                or any(float((m.actions or {}).get(k, 0.0)) >= 0.35 for k in act_keys)
            )
            is_dialogue = (
                m.interaction_mode in ("dialogue", "conversation", "monologue")
                or (
                    m.character_count >= 1
                    and float(m.motion_score or 0.0) < 0.55
                    and m.interaction_mode != "scenery"
                    and not any(float((m.emotions or {}).get(k, 0.0)) >= 0.50 for k in emo_keys)
                )
            )
            is_emo_scenic = (
                m.interaction_mode == "scenery"
                or any(float((m.emotions or {}).get(k, 0.0)) >= 0.25 for k in emo_keys)
            )
            if is_action:
                action_bucket.append(m)
            elif is_dialogue:
                dialogue_bucket.append(m)
            elif is_emo_scenic:
                emo_scenic_bucket.append(m)
            else:
                emo_scenic_bucket.append(m)

        quota = max(1, max_pool // 3)
        selected: List[MomentIndexEntry] = []
        seen_ids: set[str] = set()
        for bucket in (action_bucket, dialogue_bucket, emo_scenic_bucket):
            taken = 0
            for m in bucket:
                if m.id in seen_ids:
                    continue
                selected.append(m)
                seen_ids.add(m.id)
                taken += 1
                if taken >= quota or len(selected) >= max_pool:
                    break

        if len(selected) < max_pool:
            for m in ranked:
                if m.id in seen_ids:
                    continue
                selected.append(m)
                seen_ids.add(m.id)
                if len(selected) >= max_pool:
                    break

        selected.sort(key=lambda m: (m.media_asset_id, m.start_time))
        return selected

    def _synthesize_fallback_signals(
        self,
        *,
        change_score: float,
        entry: MomentIndexEntry,
        speech_texts: List[str],
        prosody_energy: float,
    ) -> None:
        """ZE-28.5: Populate clean baseline emotion/action/genre signals for raw video_scenes fallback."""
        eff_action = max(float(entry.anime_action_score or 0.0), float(change_score))
        has_hits = bool(entry.flash_timestamps or entry.audio_impact_timestamps or entry.lighting_burst_timestamps)
        if speech_texts:
            joined = " ".join(speech_texts).lower()
            entry.interaction_mode = "dialogue"
            entry.character_count = max(1, entry.character_count)
            snippet = speech_texts[0].strip()[:80]
            if snippet:
                entry.summary_text = snippet
            cue_map = (
                ("sadness", ("sad", "cry", "sorry", "lost", "dead", "miss", "alone", "pain")),
                ("joy", ("haha", "laugh", "funny", "happy", "awesome", "great", "joke", "smile")),
                ("anger", ("angry", "hate", "shut up", "bastard", "kill", "revenge", "damn")),
                ("fear_tension", ("scared", "afraid", "run", "trap", "wait", "no way", "danger")),
                ("romance", ("love", "heart", "kiss", "miss you", "marry")),
                ("determination", ("must", "promise", "never give up", "protect", "win", "fight")),
            )
            for emo_key, kws in cue_map:
                if any(kw in joined for kw in kws):
                    entry.emotions[emo_key] = max(entry.emotions.get(emo_key, 0.0), 0.55)
            if prosody_energy >= 0.65:
                entry.emotions["fear_tension"] = max(entry.emotions.get("fear_tension", 0.0), 0.45)

        if eff_action >= 0.48 or has_hits:
            entry.actions["physical_action_combat"] = max(entry.actions.get("physical_action_combat", 0.0), round(min(1.0, eff_action), 3))
            if has_hits:
                entry.actions["explosion_impact"] = max(entry.actions.get("explosion_impact", 0.0), round(min(1.0, max(0.45, eff_action)), 3))
            entry.genres["action"] = max(entry.genres.get("action", 0.0), round(min(1.0, eff_action), 3))
            if not speech_texts:
                entry.interaction_mode = "action"
        elif not speech_texts:
            entry.emotions["quiet_contemplation"] = max(entry.emotions.get("quiet_contemplation", 0.0), 0.35)
            entry.genres["ambient"] = max(entry.genres.get("ambient", 0.0), 0.40)

    def _load_moment_pool(self, media_asset_ids: List[str]) -> List[MomentIndexEntry]:
        """Load cached scene moments across 1+ videos balanced across action/dialogue/emotion."""
        ids = [m.strip() for m in media_asset_ids if m and m.strip()]
        if not ids:
            raise ValidationError("At least one media_asset_id is required.")

        moments = self.moment_index.search_moments(
            MomentSearchRequest(media_asset_ids=ids, limit=1000)
        )
        if moments:
            return self._balance_moment_pool(moments, max_pool=240)

        # Fallback: construct MomentIndexEntry objects from basic video_scenes + telemetry + speech/prosody cues
        placeholders = ",".join("?" for _ in ids)
        fallback: List[MomentIndexEntry] = []
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""
                SELECT * FROM video_scenes
                WHERE media_asset_id IN ({placeholders})
                ORDER BY media_asset_id, start_time ASC
                """,
                ids,
            ).fetchall()
            telemetry_by_asset = load_anime_action_telemetry(conn, ids)
            # Optional dialogue + prosody enrichment for richer fallback mood/action/trailer signals
            speech_by_asset: Dict[str, List[Tuple[float, float, str]]] = {}
            try:
                t_rows = conn.execute(
                    f"""
                    SELECT media_asset_id, start_time, end_time, text
                    FROM transcript_segments
                    WHERE media_asset_id IN ({placeholders})
                    ORDER BY media_asset_id, start_time ASC
                    """,
                    ids,
                ).fetchall()
                for tr in t_rows:
                    txt = str(tr["text"] or "").strip()
                    if txt:
                        speech_by_asset.setdefault(str(tr["media_asset_id"]), []).append(
                            (float(tr["start_time"]), float(tr["end_time"]), txt)
                        )
            except Exception:
                pass
            prosody_by_asset: Dict[str, List[Dict[str, Any]]] = {}
            try:
                ar_rows = conn.execute(
                    f"""
                    SELECT media_asset_id, stage_details_json FROM analysis_runs
                    WHERE media_asset_id IN ({placeholders}) AND status = 'completed'
                    ORDER BY created_at DESC
                    """,
                    ids,
                ).fetchall()
                for ar in ar_rows:
                    mid_ar = str(ar["media_asset_id"])
                    if mid_ar in prosody_by_asset:
                        continue
                    details = json.loads(ar["stage_details_json"] or "{}")
                    pros = details.get("audio_prosody")
                    if isinstance(pros, list):
                        prosody_by_asset[mid_ar] = pros
                    elif isinstance(pros, dict) and isinstance(pros.get("windows"), list):
                        prosody_by_asset[mid_ar] = pros["windows"]
            except Exception:
                pass

            for r in rows:
                s_t, e_t = float(r["start_time"]), float(r["end_time"])
                if e_t <= s_t + 0.2:
                    continue
                mid = str(r["media_asset_id"])
                chg = round(float(r["change_score"] or 0.3), 4)
                entry = MomentIndexEntry(
                    id=str(r["id"]),
                    media_asset_id=mid,
                    analysis_run_id=str(r["analysis_run_id"]),
                    scene_index=int(r["scene_index"]),
                    start_time=round(s_t, 3),
                    end_time=round(e_t, 3),
                    duration=round(e_t - s_t, 3),
                    motion_score=chg,
                    camera_shot="medium",
                    character_count=0,
                    interaction_mode="scenery",
                    summary_text=f"Scene {int(r['scene_index']) + 1}",
                )
                entry = enrich_moment_with_telemetry(entry, telemetry_by_asset.get(mid))
                ov_speech = [
                    txt for ts0, ts1, txt in speech_by_asset.get(mid, [])
                    if min(e_t, ts1) - max(s_t, ts0) > 0.1
                ]
                pros_wins = [
                    float(w.get("energy", w.get("rms_norm", 0.0)) or 0.0)
                    for w in prosody_by_asset.get(mid, [])
                    if isinstance(w, dict)
                    and min(e_t, float(w.get("end_time", w.get("end", 0.0)) or 0.0))
                    - max(s_t, float(w.get("start_time", w.get("start", 0.0)) or 0.0)) > 0.05
                ]
                self._synthesize_fallback_signals(
                    change_score=chg,
                    entry=entry,
                    speech_texts=ov_speech,
                    prosody_energy=max(pros_wins) if pros_wins else 0.0,
                )
                fallback.append(entry)
        if not fallback:
            raise NotFoundError(
                "No analyzed scenes found for the selected media. Run video analysis first.",
                details={"media_asset_ids": ids},
            )
        return self._balance_moment_pool(fallback, max_pool=240)

    def _affinity_score(
        self,
        m: MomentIndexEntry,
        affinity_keys: Tuple[str, ...],
        theme_words: Tuple[str, ...] = (),
    ) -> float:
        sig_pool: Dict[str, float] = {}
        sig_pool.update(m.emotions)
        sig_pool.update(m.actions)
        sig_pool.update(m.genres)

        score = 0.0
        for idx, k in enumerate(affinity_keys):
            weight = max(0.3, 1.0 - idx * 0.12)
            score += float(sig_pool.get(k, 0.0)) * weight

        text = m.summary_text.lower()
        for w in affinity_keys + theme_words:
            clean_w = w.replace("_", " ")
            if clean_w in text:
                score += 0.35
        return score

    def _load_prior_segment_windows(
        self,
        project_id: str,
        media_asset_ids: List[str],
    ) -> List[Tuple[str, float, float]]:
        """Read previously used (source_media_id, source_in, source_out) windows from saved plans."""
        if not media_asset_ids:
            return []
        asset_set = set(media_asset_ids)
        windows: List[Tuple[str, float, float]] = []
        try:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT plan_json FROM creative_editing_plans
                    WHERE project_id = ?
                    ORDER BY created_at DESC
                    LIMIT 50
                    """,
                    (project_id,),
                ).fetchall()
            for r in rows:
                raw = r["plan_json"]
                if not raw:
                    continue
                data = json.loads(raw) if isinstance(raw, str) else raw
                for seg in data.get("segments", []):
                    src_id = str(seg.get("source_media_id") or "")
                    if src_id not in asset_set:
                        continue
                    s_in = float(seg.get("source_in", 0.0) or 0.0)
                    s_out = float(seg.get("source_out", 0.0) or 0.0)
                    if s_out > s_in + 0.2:
                        windows.append((src_id, s_in, s_out))
        except Exception:
            # Never block generation if novelty table lookup encounters a malformed historical row
            return windows
        return windows

    def _load_prior_segment_combos(
        self,
        project_id: str,
        media_asset_ids: List[str],
        *,
        limit: int = 120,
    ) -> List[List[Tuple[str, float, float]]]:
        """Load per-plan segment window lists from recent saved creative plans for Jaccard diversity checks."""
        if not media_asset_ids:
            return []
        asset_set = set(media_asset_ids)
        combos: List[List[Tuple[str, float, float]]] = []
        try:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT plan_json FROM creative_editing_plans
                    WHERE project_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (project_id, int(limit)),
                ).fetchall()
            for r in rows:
                raw = r["plan_json"]
                if not raw:
                    continue
                data = json.loads(raw) if isinstance(raw, str) else raw
                combo: List[Tuple[str, float, float]] = []
                for seg in data.get("segments", []):
                    if seg.get("track_slot") == "secondary":
                        continue
                    src_id = str(seg.get("source_media_id") or "")
                    if src_id not in asset_set:
                        continue
                    s_in = float(seg.get("source_in", 0.0) or 0.0)
                    s_out = float(seg.get("source_out", 0.0) or 0.0)
                    if s_out > s_in + 0.2:
                        combo.append((src_id, s_in, s_out))
                if combo:
                    combos.append(combo)
        except Exception:
            return combos
        return combos

    def _collect_prior_combos(self, req: CreativeGenerateRequest) -> List[List[Tuple[str, float, float]]]:
        combos: List[List[Tuple[str, float, float]]] = []
        if req.avoid_prior_segments:
            combos.extend(self._load_prior_segment_combos(req.project_id, req.media_asset_ids))
        for raw_combo in req.exclude_combos or []:
            parsed: List[Tuple[str, float, float]] = []
            for w in raw_combo or []:
                src_id = str(w.get("source_media_id") or req.media_asset_ids[0])
                s_in = float(w.get("source_in", 0.0) or 0.0)
                s_out = float(w.get("source_out", 0.0) or 0.0)
                if s_out > s_in + 0.2:
                    parsed.append((src_id, s_in, s_out))
            if parsed:
                combos.append(parsed)
        return combos

    def _filter_novel_pool(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        warnings: List[str],
        *,
        prior_combos: Optional[List[List[Tuple[str, float, float]]]] = None,
    ) -> Tuple[List[MomentIndexEntry], str]:
        """Exclude moments used in prior plans (Tier 1 disjoint), then rotate combinatorially (Tier 2).

        Returns (selected_pool, strategy) where strategy is 'none' | 'disjoint' | 'combinatorial_diverse'.
        """
        if not pool:
            return pool, "none"
        blocked: List[Tuple[str, float, float]] = []
        if req.avoid_prior_segments:
            blocked.extend(self._load_prior_segment_windows(req.project_id, req.media_asset_ids))
        for w in req.exclude_windows or []:
            src_id = str(w.get("source_media_id") or req.media_asset_ids[0])
            s_in = float(w.get("source_in", 0.0) or 0.0)
            s_out = float(w.get("source_out", 0.0) or 0.0)
            if s_out > s_in + 0.2:
                blocked.append((src_id, s_in, s_out))
        if prior_combos:
            for c in prior_combos:
                blocked.extend(c)
        if not blocked:
            return pool, "none"

        def _overlap_ratio(m: MomentIndexEntry) -> float:
            dur = max(0.01, m.end_time - m.start_time)
            max_r = 0.0
            for b_id, b_in, b_out in blocked:
                if b_id != m.media_asset_id:
                    continue
                ov = max(0.0, min(m.end_time, b_out) - max(m.start_time, b_in))
                r = ov / dur
                if r > max_r:
                    max_r = r
            return max_r

        fresh = [m for m in pool if _overlap_ratio(m) < 0.5]
        min_needed = max(2, min(len(pool), int(max(1.0, req.target_duration_sec / 6.0))))
        if len(fresh) >= min_needed:
            return fresh, "disjoint"

        # Tier 2: Combinatorial diversity pool selection across ALL moments (scales 1-100 videos)
        combos = prior_combos if prior_combos is not None else self._collect_prior_combos(req)
        # ZE-29.6: Adaptively tighten overlap ceiling to <= 0.25 when pool is large enough
        est_clips_per_video = max(3, int(round(max(1.0, req.target_duration_sec) / 3.5)))
        effective_max_jaccard = (
            min(float(req.diversity_max_jaccard), 0.25)
            if len(pool) >= est_clips_per_video * 3
            else float(req.diversity_max_jaccard)
        )
        diverse_pick, ok, worst_j, min_diff = select_diverse_clip_combination(
            pool,
            req.target_duration_sec,
            combos,
            max_jaccard=effective_max_jaccard,
            min_clip_diff=req.diversity_min_clip_diff,
            seed=(req.batch_index if req.batch_index is not None else len(combos)),
        )
        if ok:
            warnings.append(
                f"Using diverse re-combination (max overlap {worst_j:.2f} ≤ {effective_max_jaccard:.2f}, min diff {min_diff} clips)."
            )
            return diverse_pick, "combinatorial_diverse"

        # Exhausted unique combinations for this footage pool — still avoid identical ordering
        warnings.append(
            f"Limited distinct clip combinations left for {len(pool)} scene(s) (best overlap {worst_j:.2f}, min diff {min_diff})."
        )
        return diverse_pick, "best_effort_limit"

    @staticmethod
    def _resolve_locked_character_keys(req: CreativeGenerateRequest) -> List[str]:
        raw: List[str] = []
        if req.character_key and str(req.character_key).strip():
            raw.append(str(req.character_key).strip())
        for k in (req.character_keys or []):
            ks = str(k or "").strip()
            if ks and ks not in raw:
                raw.append(ks)
        return raw

    def _apply_target_person_lock(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        warnings: List[str],
    ) -> Tuple[List[MomentIndexEntry], List[str]]:
        """ZE-26.4: Filter moment pool to scenes containing the locked character(s) across ALL styles."""
        locked = self._resolve_locked_character_keys(req)
        if not locked:
            return pool, []
        locked_set = set(locked)
        matched = [
            m
            for m in pool
            if any(cid in locked_set for cid in (m.character_ids or []))
        ]
        if matched:
            return matched, locked
        warnings.append(
            f"No analyzed scenes matched locked character(s) {', '.join(locked)}; using full pool."
        )
        return pool, locked

    def _apply_target_person_focus_crops(
        self,
        segments: List[EditingPlanSegment],
        media_asset_ids: List[str],
        locked_keys: List[str],
    ) -> None:
        """ZE-26.4: Set `focus:fx:fy` crop_reference per segment onto the locked person's detected face."""
        if not locked_keys or not segments:
            return
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore
            import subprocess
            from app.services.character_reid import _cosine_similarity
            from app.services.neural_person_detector import (
                detect_faces_neural,
                extract_neural_person_descriptor,
            )
        except Exception:
            return

        centroids: List[List[float]] = []
        media_paths: Dict[str, Path] = {}
        try:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                c_ph = ",".join("?" for _ in locked_keys)
                m_ph = ",".join("?" for _ in media_asset_ids)
                c_rows = conn.execute(
                    f"""
                    SELECT descriptor_json FROM narrative_characters
                    WHERE character_key IN ({c_ph}) AND media_asset_id IN ({m_ph})
                    """,
                    (*locked_keys, *media_asset_ids),
                ).fetchall()
                for r in c_rows:
                    try:
                        desc_obj = json.loads(r["descriptor_json"] or "{}")
                        c_vec = desc_obj.get("centroid") if isinstance(desc_obj, dict) else desc_obj
                        if isinstance(c_vec, list) and c_vec:
                            centroids.append([float(x) for x in c_vec])
                    except Exception:
                        pass
                m_rows = conn.execute(
                    f"SELECT id, storage_path FROM media_assets WHERE id IN ({m_ph})",
                    tuple(media_asset_ids),
                ).fetchall()
                for r in m_rows:
                    raw_p = str(r["storage_path"])
                    p = Path(raw_p)
                    if not p.is_absolute():
                        from app.core.storage import StorageLayout

                        p = StorageLayout.from_root(self.settings.storage_root).media / raw_p
                    if p.is_file():
                        media_paths[str(r["id"])] = p
        except Exception:
            return

        if not media_paths:
            return

        ffmpeg_bin = self.settings.ffmpeg_path or "ffmpeg"
        for seg in segments:
            if seg.track_slot == "secondary" or seg.layout_box is not None:
                continue
            vid_p = media_paths.get(seg.source_media_id)
            if vid_p is None:
                continue
            s_in = float(seg.source_in)
            s_out = float(seg.source_out)
            seg_dur = max(0.1, s_out - s_in)
            sample_times = (
                [s_in + seg_dur * 0.20, s_in + seg_dur * 0.50, s_in + seg_dur * 0.80]
                if seg_dur >= 2.0
                else [max(0.0, (s_in + s_out) * 0.5)]
            )
            pts: List[Tuple[float, float, float]] = []
            for st_t in sample_times:
                try:
                    res = subprocess.run(
                        [
                            ffmpeg_bin,
                            "-v", "error",
                            "-ss", f"{max(0.0, st_t):.3f}",
                            "-i", str(vid_p),
                            "-frames:v", "1",
                            "-f", "image2pipe",
                            "-vcodec", "png",
                            "-",
                        ],
                        capture_output=True,
                        timeout=8,
                    )
                    if res.returncode != 0 or not res.stdout:
                        continue
                    img = cv2.imdecode(np.frombuffer(res.stdout, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if img is None or img.size == 0:
                        continue
                    fh, fw = img.shape[:2]
                    faces = detect_faces_neural(
                        img, allow_structural_fallback=False, storage_root=self.layout.root
                    )
                    if not faces:
                        continue
                    chosen = faces[0]
                    if len(faces) > 1 and centroids:
                        best_sim = -2.0
                        for fdet in faces:
                            vec = extract_neural_person_descriptor(
                                img, fdet.bbox, face_det=fdet, storage_root=self.layout.root
                            )
                            if not vec:
                                continue
                            sim = max(
                                _cosine_similarity(vec, c_vec)
                                for c_vec in centroids
                                if len(c_vec) == len(vec)
                            ) if any(len(c_vec) == len(vec) for c_vec in centroids) else -1.0
                            if sim > best_sim:
                                best_sim = sim
                                chosen = fdet
                    bx, by, bw, bh = chosen.bbox
                    fx = max(0.05, min(0.95, (bx + bw * 0.5) / float(max(1, fw))))
                    fy = max(0.05, min(0.95, (by + bh * 0.5) / float(max(1, fh))))
                    pts.append((round(max(0.0, st_t - s_in), 2), round(fx, 3), round(fy, 3)))
                except Exception:
                    continue

            if not pts:
                continue
            mid_pt = pts[len(pts) // 2]
            fx0, fy0 = mid_pt[1], mid_pt[2]
            dx_span = max(p[1] for p in pts) - min(p[1] for p in pts)
            dy_span = max(p[2] for p in pts) - min(p[2] for p in pts)
            if len(pts) >= 2 and (dx_span >= 0.04 or dy_span >= 0.04):
                path_str = "|".join(f"{pt[0]:.2f},{pt[1]:.3f},{pt[2]:.3f}" for pt in pts)
                seg.layout_box = f"focus:{fx0:.3f}:{fy0:.3f}:path={path_str}"
                seg.metadata["target_person_focus"] = {
                    "fx": fx0,
                    "fy": fy0,
                    "trajectory": [{"t": p[0], "fx": p[1], "fy": p[2]} for p in pts],
                }
            else:
                seg.layout_box = f"focus:{fx0:.3f}:{fy0:.3f}"
                seg.metadata["target_person_focus"] = {"fx": fx0, "fy": fy0}

    def _dedup_and_trim_clips(
        self,
        ranked_moments: List[Tuple[MomentIndexEntry, float]],
        target_dur: float,
        *,
        min_gap_same_asset: float = 0.5,
        clip_cap_sec: float = 6.5,
        min_clip_sec: float = 1.2,
        style_id: Optional[str] = None,
        category: Optional[str] = None,
        use_mmr: bool = False,
        preserve_chronological: bool = False,
    ) -> List[MomentIndexEntry]:
        """Select high-scoring, non-overlapping clips up to target_dur (optional ZE-29.7 MMR + Murch laws)."""
        eligible = [(m, sc) for m, sc in ranked_moments if m.duration >= 0.4]
        if use_mmr and eligible:
            picked = select_with_mmr_and_director_laws(
                eligible,
                target_dur,
                style_id=style_id,
                category=category,
                clip_cap_sec=clip_cap_sec,
                preserve_chronological=preserve_chronological,
            )
            trimmed_out: List[MomentIndexEntry] = []
            acc = 0.0
            for m in picked:
                take = min(m.duration, clip_cap_sec)
                if acc + take > target_dur and acc >= max(3.0, target_dur * 0.65):
                    rem = target_dur - acc
                    if rem >= min_clip_sec:
                        trimmed_out.append(
                            m.model_copy(update={"end_time": round(m.start_time + rem, 3), "duration": round(rem, 3)})
                        )
                    break
                if take < m.duration:
                    m = m.model_copy(update={"end_time": round(m.start_time + take, 3), "duration": round(take, 3)})
                trimmed_out.append(m)
                acc += m.duration
                if acc >= target_dur - 0.3:
                    break
            return trimmed_out

        selected: List[MomentIndexEntry] = []
        acc = 0.0
        for m, _sc in eligible:
            overlaps = any(
                sel.media_asset_id == m.media_asset_id
                and not (m.end_time + min_gap_same_asset <= sel.start_time or m.start_time - min_gap_same_asset >= sel.end_time)
                for sel in selected
            )
            if overlaps:
                continue
            take = min(m.duration, clip_cap_sec)
            if acc + take > target_dur and acc >= max(3.0, target_dur * 0.65):
                rem = target_dur - acc
                if rem >= min_clip_sec:
                    trimmed = m.model_copy(
                        update={"end_time": round(m.start_time + rem, 3), "duration": round(rem, 3)}
                    )
                    selected.append(trimmed)
                    acc += rem
                break
            if take < m.duration:
                m = m.model_copy(update={"end_time": round(m.start_time + take, 3), "duration": round(take, 3)})
            selected.append(m)
            acc += m.duration
            if acc >= target_dur - 0.3:
                break
        return selected or [ranked_moments[0][0]]

    @staticmethod
    def _clean_clip_label(m: MomentIndexEntry) -> str:
        """ZE-29.6: Strip raw debug telemetry labels ('Multi-frame strip ... KB') into clean UI labels."""
        raw = str(m.summary_text or "").strip()
        low = raw.lower()
        if (
            not raw
            or low.startswith("multi-frame strip")
            or low.startswith("visual keyframe at")
            or ("motion=" in low and "kb" in low)
        ):
            return f"Scene {m.scene_index + 1} · {m.start_time:.1f}s"
        return raw[:48]

    def _to_segments(
        self,
        moments: List[MomentIndexEntry],
        style_cfg: ResolvedStyleConfig,
        *,
        apply_transitions_every: int = 2,
    ) -> List[EditingPlanSegment]:
        segs: List[EditingPlanSegment] = []
        for idx, m in enumerate(moments):
            use_trans = (
                idx > 0
                and style_cfg.transition_type != "none"
                and (idx % max(1, apply_transitions_every) == 1 or style_cfg.transition_type == "dissolve")
            )
            tel_peak = find_telemetry_impact_peak(m, m.duration)
            pk_off = tel_peak[2] if tel_peak is not None else None
            meta_dict: Dict[str, Any] = {"scene_index": m.scene_index, "motion_score": m.motion_score}
            if pk_off is not None:
                meta_dict["peak_offset_sec"] = round(float(pk_off), 3)
            segs.append(
                EditingPlanSegment(
                    source_media_id=m.media_asset_id,
                    source_in=round(m.start_time, 3),
                    source_out=round(m.end_time, 3),
                    label=self._clean_clip_label(m),
                    transition_in=style_cfg.transition_type if use_trans else None,
                    transition_duration_sec=(style_cfg.transition_duration_sec or 0.2) if use_trans else 0.0,
                    metadata=meta_dict,
                )
            )
        return segs

    def _to_beat_clips(self, moments: List[MomentIndexEntry]) -> List[BeatSyncClipInput]:
        clips: List[BeatSyncClipInput] = []
        for m in moments:
            tel_peak = find_telemetry_impact_peak(m, m.duration)
            pk_off = tel_peak[2] if tel_peak is not None else None
            rel_peaks = sorted(
                set(
                    round(float(ts) - float(m.start_time), 3)
                    for ts in (*(m.flash_timestamps or []), *(m.lighting_burst_timestamps or []), *(m.audio_impact_timestamps or []))
                    if float(m.start_time) <= float(ts) <= float(m.end_time)
                )
            )
            eff_motion = float(m.anime_action_score) if m.anime_action_score is not None else float(m.motion_score)
            clips.append(
                BeatSyncClipInput(
                    source_media_id=m.media_asset_id,
                    source_in=m.start_time,
                    source_out=m.end_time,
                    label=self._clean_clip_label(m),
                    motion_score=max(0.05, min(1.0, eff_motion)),
                    emotional_score=max([0.2, *m.emotions.values()]),
                    peak_offset_sec=pk_off,
                    peak_offsets_sec=rel_peaks,
                )
            )
        return clips

    # ------------------------------------------------------------------
    # Style Family Planners (ZE-4.1 .. ZE-4.4)
    # ------------------------------------------------------------------

    def _lookup_media_durations(self, asset_ids: List[str]) -> Dict[str, float]:
        durs: Dict[str, float] = {}
        uniq = [str(a) for a in set(asset_ids) if a]
        if not uniq:
            return durs
        try:
            ph = ",".join("?" for _ in uniq)
            with sqlite_session(self.db_path) as conn_d:
                for row in conn_d.execute(
                    f"SELECT id, duration_seconds FROM media_assets WHERE id IN ({ph})",
                    uniq,
                ).fetchall():
                    if float(row[1] or 0.0) > 0.1:
                        durs[str(row[0])] = float(row[1])
        except Exception:
            pass
        return durs

    def _plan_moment_highlight(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
    ) -> List[EditingPlanSegment]:
        """ZE-4.1 / ZE-30.1 Style 2: Single strongest contiguous highlight expanded to target_duration_sec."""
        cat = (req.highlight_category or "best_overall").strip().lower()
        keys = HIGHLIGHT_CATEGORY_AFFINITIES.get(cat, HIGHLIGHT_CATEGORY_AFFINITIES["best_overall"])

        scored = []
        for m in pool:
            aff = self._affinity_score(m, keys)
            # Balance affinity + motion/visual presence + healthy duration fit
            dur_fit = 1.0 - min(1.0, abs(m.duration - min(req.target_duration_sec, 15.0)) / 30.0)
            total = aff * 0.65 + m.motion_score * 0.20 + dur_fit * 0.15
            scored.append((m, total))
        scored.sort(key=lambda x: x[1], reverse=True)
        best = scored[0][0]

        pad = max(0.0, float(req.include_context_padding_sec or 0.0))
        target_dur = max(0.5, float(req.target_duration_sec))
        media_durs = self._lookup_media_durations([best.media_asset_id])
        media_lim = media_durs.get(best.media_asset_id)
        if media_lim is None:
            media_lim = max((m.end_time for m in pool if m.media_asset_id == best.media_asset_id), default=best.end_time)

        s_in = max(0.0, best.start_time - pad)
        s_out = min(media_lim, best.end_time + pad) if media_lim > 0.5 else (best.end_time + pad)
        # ZE-30.1: Expand symmetrically around the peak scene so 30s/40s requests never return a 13s fragment
        if (s_out - s_in) < target_dur:
            extra = target_dur - (s_out - s_in)
            s_in = max(0.0, s_in - extra * 0.5)
            s_out = s_in + target_dur
            if media_lim > 0.5 and s_out > media_lim:
                s_out = media_lim
                s_in = max(0.0, s_out - target_dur)
        else:
            s_out = min(s_out, s_in + target_dur)

        return [
            EditingPlanSegment(
                source_media_id=best.media_asset_id,
                source_in=round(s_in, 3),
                source_out=round(max(s_in + 0.5, s_out), 3),
                label=f"Highlight ({cat}): {self._clean_clip_label(best)[:36]}",
                metadata={"highlight_category": cat},
            )
        ]

    def _plan_storytelling(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
    ) -> List[EditingPlanSegment]:
        """ZE-4.1 Style 1: Theme-driven Beginning -> Middle -> Climax chronological sequence."""
        theme = (req.theme or "character_journey").strip().lower()
        keys = STORY_THEME_AFFINITIES.get(theme, STORY_THEME_AFFINITIES["character_journey"])
        theme_words = tuple(theme.split("_"))

        scored: List[Tuple[MomentIndexEntry, float]] = []
        for m in pool:
            aff = self._affinity_score(m, keys, theme_words=theme_words)
            peak_q = score_moment_peak_quality(m)
            score = aff * 0.56 + peak_q * 0.30 + (0.14 if m.character_ids else 0.0)
            scored.append((m, score))
        scored.sort(key=lambda x: x[1], reverse=True)

        chosen = self._dedup_and_trim_clips(
            scored,
            req.target_duration_sec,
            clip_cap_sec=style_cfg.beat_max_sec or 8.0,
        )
        # Preserve narrative chronological progression inside source order, moving peak climax toward final third if appropriate
        chosen.sort(key=lambda m: (m.media_asset_id, m.start_time))
        return self._to_segments(chosen, style_cfg, apply_transitions_every=2)

    def _plan_action_family(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
        music_analysis: Optional[MusicTrackAnalysis],
        warnings: List[str],
        music_start_time: Optional[float] = None,
        music_end_time: Optional[float] = None,
    ) -> Tuple[Optional[float], Optional[float], List[EditingPlanSegment]]:
        """ZE-4.2 Styles 3, 4, 8: Action Compilation, Action+Music Sync, Series-Agnostic Anime Action."""
        filtered = pool
        if req.character_key:
            char_matches = [m for m in pool if req.character_key in m.character_ids]
            if char_matches:
                filtered = char_matches
            else:
                warnings.append(f"No scenes directly tagged '{req.character_key}'; using best action scenes.")

        action_keys = (
            "physical_action_combat",
            "explosion_impact",
            "transformation_reveal",
            "chase_motion",
            "sports_play",
            "gameplay_event",
            "action",
        )
        # ZE-29.3: Load real transcript speech intervals & OP/ED windows for strict action-vs-dialogue gating
        speech_by_asset: Dict[str, List[Tuple[float, float]]] = {}
        op_ed_by_asset: Dict[str, List[Tuple[float, float]]] = {}
        try:
            asset_ids_u = list({m.media_asset_id for m in filtered})
            if asset_ids_u:
                ph_u = ",".join("?" for _ in asset_ids_u)
                with sqlite_session(self.db_path) as conn_u:
                    for rv in conn_u.execute(
                        f"SELECT media_asset_id, start_time, end_time FROM transcript_segments WHERE media_asset_id IN ({ph_u})",
                        asset_ids_u,
                    ).fetchall():
                        speech_by_asset.setdefault(str(rv[0]), []).append((float(rv[1] or 0.0), float(rv[2] or 0.0)))
                    for rv in conn_u.execute(
                        f"SELECT media_asset_id, stage_details_json FROM analysis_runs WHERE media_asset_id IN ({ph_u}) AND status='completed' ORDER BY created_at DESC",
                        asset_ids_u,
                    ).fetchall():
                        aid = str(rv[0])
                        if aid in op_ed_by_asset:
                            continue
                        try:
                            sd = json.loads(rv[1] or "{}")
                            wins = (sd.get("anime_action_telemetry") or {}).get("op_ed_windows") or []
                            op_ed_by_asset[aid] = [
                                (float(w.get("start_time", 0.0)), float(w.get("end_time", 0.0)))
                                for w in wins
                                if isinstance(w, dict) and float(w.get("end_time", 0.0)) > float(w.get("start_time", 0.0))
                            ]
                        except Exception:
                            op_ed_by_asset[aid] = []
        except Exception:
            pass

        def _speech_ratio(m: MomentIndexEntry) -> float:
            segs_t = speech_by_asset.get(m.media_asset_id) or []
            if not segs_t:
                return 0.0
            dur = max(0.01, m.end_time - m.start_time)
            ov = sum(max(0.0, min(m.end_time, se) - max(m.start_time, ss)) for ss, se in segs_t)
            return min(1.0, ov / dur)

        def _in_op_ed(m: MomentIndexEntry) -> bool:
            wins = op_ed_by_asset.get(m.media_asset_id) or []
            if not wins:
                return False
            dur = max(0.01, m.end_time - m.start_time)
            return any(max(0.0, min(m.end_time, oe) - max(m.start_time, os_)) >= 0.25 * dur for os_, oe in wins)

        # ZE-29.6 / ZE-29.3 / ZE-29.5: Hard intro/OP/ED, frozen-frame, pan & talking-scene suitability gates
        def _is_intro_logo(m: MomentIndexEntry) -> bool:
            return (m.start_time < 5.0 and m.end_time <= 15.0) or _in_op_ed(m)

        def _has_hits(m: MomentIndexEntry) -> bool:
            return bool(m.flash_timestamps or m.audio_impact_timestamps or m.lighting_burst_timestamps)

        def _has_flash(m: MomentIndexEntry) -> bool:
            return bool(m.flash_timestamps)

        def _has_visual_hit(m: MomentIndexEntry) -> bool:
            return bool(m.flash_timestamps or m.lighting_burst_timestamps)

        non_intro = [m for m in filtered if not _is_intro_logo(m)]
        if len(non_intro) >= 3:
            filtered = non_intro

        dynamic_only = [
            m for m in filtered
            if not classify_shot_and_effect_suitability(m, _speech_ratio(m)).exclude_from_action
            and (m.motion_score >= 0.35 or (m.anime_action_score or 0.0) >= 0.42 or _has_hits(m))
            and not (m.camera_pan_suspect and not _has_visual_hit(m))
            and not (_speech_ratio(m) >= 0.55 and not _has_flash(m) and (m.anime_action_score or 0.0) < 0.78)
        ]
        dyn_dur = sum(max(0.0, m.end_time - m.start_time) for m in dynamic_only)
        if len(dynamic_only) >= 3 and dyn_dur >= min(req.target_duration_sec * 0.6, 12.0):
            filtered = dynamic_only
        elif dynamic_only and len(dynamic_only) < len(filtered):
            warnings.append(
                f"Only {len(dynamic_only)} non-talking high-motion scene(s) ({dyn_dur:.1f}s) met the ZE-29.3 action gate; relaxing filter to avoid truncation."
            )

        scored: List[Tuple[MomentIndexEntry, float]] = []
        for m in filtered:
            act_aff = self._affinity_score(m, action_keys)
            sp_r = _speech_ratio(m)
            has_hits = _has_hits(m)
            # Short, crisp dynamic scenes rank strongly for action edits
            punch_bonus = 0.2 if m.duration <= 6.0 else 0.05
            hit_bonus = 0.14 if (has_hits and not m.camera_pan_suspect) else 0.0
            if m.anime_action_score is not None:
                score = float(m.anime_action_score) * 0.65 + m.motion_score * 0.15 + act_aff * 0.20 + punch_bonus + hit_bonus
            else:
                score = m.motion_score * 0.50 + act_aff * 0.40 + punch_bonus + hit_bonus
            if m.camera_pan_suspect and not has_hits:
                score -= 0.45
            elif m.camera_pan_suspect:
                score -= 0.25
            if not has_hits and (m.anime_action_score or 0.0) < 0.45:
                if sp_r >= 0.55:
                    score -= 0.38
                elif m.interaction_mode in ("dialogue", "conversation", "monologue"):
                    score -= 0.25
            scored.append((m, max(0.0, score)))
        scored.sort(key=lambda x: x[1], reverse=True)

        chosen = self._dedup_and_trim_clips(
            scored,
            req.target_duration_sec * 1.25,  # small surplus pool for beat slots
            clip_cap_sec=style_cfg.beat_max_sec or 4.5,
            style_id=style_cfg.primary_style_id,
            category="action",
            use_mmr=True,
        )

        # If music is analyzed (required or optional for action_music_sync / anime_cartoon_action / action_compilation):
        if music_analysis:
            m_start, m_end, segs = match_clips_to_music_sections(
                self._to_beat_clips(chosen),
                music_analysis,
                music_start_time=music_start_time if music_start_time is not None else req.music_start_time,
                music_end_time=music_end_time if music_end_time is not None else req.music_end_time,
                target_duration_sec=req.target_duration_sec,
                style_energy=style_cfg.energy,
                beat_sensitivity=req.beat_sensitivity,
                cut_density=req.cut_density,
            )
            # Apply selective transition accents on drop/climax beats
            for i, seg in enumerate(segs):
                if i > 0 and style_cfg.transition_type != "none" and seg.metadata.get("on_drop"):
                    seg.transition_in = style_cfg.transition_type
                    seg.transition_duration_sec = min(0.15, style_cfg.transition_duration_sec or 0.12)
            return m_start, m_end, segs

        if style_cfg.requires_music:
            warnings.append(
                f"Style '{style_cfg.primary_style_name}' recommends a music track; falling back to intensity-paced action compilation."
            )

        # ZE-29.7: Preserves MMR retention arc (Hook -> Breathe -> Buildup -> Climax)
        return None, None, self._to_segments(chosen, style_cfg, apply_transitions_every=2)

    def _plan_character_edit(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
        music_analysis: Optional[MusicTrackAnalysis],
        warnings: List[str],
        music_start_time: Optional[float] = None,
        music_end_time: Optional[float] = None,
    ) -> Tuple[Optional[str], Optional[float], Optional[float], List[EditingPlanSegment]]:
        """ZE-4.3 Style 5: Character Edit reusing entity timeline & manual overrides."""
        # Collect entity timelines across selected videos (respects excluded / merged overrides!)
        primary_vid = req.media_asset_ids[0]
        entities = [e for e in self.moment_index.get_entity_timeline(primary_vid) if not e.excluded]

        target_key = req.character_key
        selected_label = target_key
        if not target_key and entities:
            target_key = entities[0].character_key
            selected_label = entities[0].display_name
        elif target_key:
            matched_ent = next((e for e in entities if e.character_key == target_key), None)
            if matched_ent:
                selected_label = matched_ent.display_name

        theme = (req.theme or "powerful").strip().lower()
        keys = CHARACTER_THEME_AFFINITIES.get(theme, CHARACTER_THEME_AFFINITIES["powerful"])

        char_pool = [m for m in pool if target_key and target_key in m.character_ids] if target_key else []
        if theme == "vs_opponent" and req.opponent_character_key:
            opp_pool = [m for m in pool if req.opponent_character_key in m.character_ids]
            combined_ids = {m.id for m in char_pool}
            for om in opp_pool:
                if om.id not in combined_ids:
                    char_pool.append(om)

        if not char_pool:
            warnings.append(
                f"No scenes found for character '{target_key or 'auto'}'; falling back to solo/character-focused scenes."
            )
            char_pool = [m for m in pool if m.character_count > 0] or pool

        scored: List[Tuple[MomentIndexEntry, float]] = []
        for m in char_pool:
            aff = self._affinity_score(m, keys)
            # Solo close-ups score higher for character presence
            solo_bonus = 0.20 if m.interaction_mode == "solo" else (0.10 if m.interaction_mode == "duo" else 0.0)
            score = aff * 0.55 + m.motion_score * 0.25 + solo_bonus
            scored.append((m, score))
        scored.sort(key=lambda x: x[1], reverse=True)

        chosen = self._dedup_and_trim_clips(
            scored,
            req.target_duration_sec * (1.2 if music_analysis else 1.0),
            clip_cap_sec=style_cfg.beat_max_sec or 6.0,
        )

        if music_analysis:
            m_start, m_end, segs = match_clips_to_music_sections(
                self._to_beat_clips(chosen),
                music_analysis,
                music_start_time=music_start_time if music_start_time is not None else req.music_start_time,
                music_end_time=music_end_time if music_end_time is not None else req.music_end_time,
                target_duration_sec=req.target_duration_sec,
                style_energy=style_cfg.energy,
                beat_sensitivity=req.beat_sensitivity,
                cut_density=req.cut_density,
            )
            return selected_label, m_start, m_end, segs

        if theme in {"emotional_journey", "character_journey", "transformation"}:
            chosen.sort(key=lambda m: (m.media_asset_id, m.start_time))
        return selected_label, None, None, self._to_segments(chosen, style_cfg, apply_transitions_every=2)

    def _plan_music_driven_family(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
        music_analysis: Optional[MusicTrackAnalysis],
        warnings: List[str],
        music_start_time: Optional[float] = None,
        music_end_time: Optional[float] = None,
    ) -> Tuple[Optional[float], Optional[float], List[EditingPlanSegment]]:
        """ZE-4.4 Styles 9 & 18: Beat-Sync Edit & Music-Driven Visual Montage."""
        # Diversity across visual shots + motion mix so intro gets calmer shots & drop gets dynamic shots
        scored = [(m, m.motion_score * 0.6 + max([0.0, *m.genres.values()]) * 0.4) for m in pool]
        scored.sort(key=lambda x: x[1], reverse=True)
        # Keep mix of high-energy and calmer scenic shots when available
        top_half = scored[: max(2, len(scored) // 2)]
        low_tail = list(reversed(scored[max(2, len(scored) // 2) :]))[: max(1, len(scored) // 4)]
        balanced_pool = [m for m, _ in (top_half + low_tail)]
        chosen = self._dedup_and_trim_clips(
            [(m, m.motion_score) for m in balanced_pool],
            req.target_duration_sec * 1.35,
            clip_cap_sec=style_cfg.beat_max_sec or 6.0,
        )

        if not music_analysis:
            warnings.append(
                f"No music_track_id provided for '{style_cfg.primary_style_name}'; compiled steady visual montage without beat grid."
            )
            return None, None, self._to_segments(chosen, style_cfg, apply_transitions_every=2)

        cut_density = req.cut_density
        if style_cfg.primary_style_id == "music_driven_montage":
            # Full-track structural flow naturally favors intro-to-peak section dynamics
            style_energy = "medium" if any(s.label in {"intro", "buildup"} for s in music_analysis.sections) else style_cfg.energy
        else:
            style_energy = style_cfg.energy

        m_start, m_end, segs = match_clips_to_music_sections(
            self._to_beat_clips(chosen),
            music_analysis,
            music_start_time=music_start_time if music_start_time is not None else req.music_start_time,
            music_end_time=music_end_time if music_end_time is not None else req.music_end_time,
            target_duration_sec=req.target_duration_sec,
            style_energy=style_energy,
            beat_sensitivity=req.beat_sensitivity,
            cut_density=cut_density,
        )
        for i, seg in enumerate(segs):
            if i > 0 and style_cfg.transition_type != "none" and (seg.metadata.get("on_drop") or i % 2 == 1):
                seg.transition_in = style_cfg.transition_type
                seg.transition_duration_sec = min(0.20, style_cfg.transition_duration_sec or 0.15)
        return m_start, m_end, segs

    # ------------------------------------------------------------------
    # Style 25: Custom Prompt-Driven Edit (ZE-8.1)
    # ------------------------------------------------------------------

    def _generate_custom_prompt_edit(
        self,
        req: CreativeGenerateRequest,
        warnings: List[str],
    ) -> CreativeGenerateResponse:
        raw_prompt = (req.prompt_text or req.topic or req.title or "").strip()
        if not raw_prompt:
            raise ValidationError("Style 'custom_prompt_edit' requires non-empty prompt_text.")

        primary_vid = req.media_asset_ids[0]
        entities = [
            (e.character_key, e.display_name)
            for e in self.moment_index.get_entity_timeline(primary_vid)
            if not e.excluded
        ]
        explicit_dur = (
            req.target_duration_sec
            if "target_duration_sec" in req.model_fields_set
            else None
        )
        parsed = self.prompt_interpreter.parse(
            raw_prompt,
            has_music=bool(req.music_track_id or (req.music_mode or "").strip().lower() == "auto"),
            available_characters=entities,
            explicit_target_duration_sec=explicit_dur,
        )

        delegate_spec = self.registry.get_style(parsed.resolved_delegate_style_id)
        allowed_mods = set(delegate_spec.compatible_modifiers)
        merged_mods: List[str] = []
        for mid in [*req.modifier_ids, *parsed.inferred_modifiers]:
            norm = (mid or "").strip().lower()
            if norm and norm != delegate_spec.id and norm in allowed_mods and norm not in merged_mods:
                merged_mods.append(norm)

        merged_overrides = dict(req.overrides or {})
        if "subtitles_enabled" not in merged_overrides:
            merged_overrides["subtitles_enabled"] = parsed.subtitles_enabled
        if parsed.preserve_original_audio is not None and "preserve_original_audio" not in merged_overrides:
            merged_overrides["preserve_original_audio"] = parsed.preserve_original_audio
        if parsed.preferred_transition and "transition_type" not in merged_overrides:
            merged_overrides["transition_type"] = parsed.preferred_transition

        eff_mood = req.mood_preset or parsed.mood_preset
        delegated_req = req.model_copy(
            update={
                "primary_style_id": parsed.resolved_delegate_style_id,
                "modifier_ids": merged_mods,
                "overrides": merged_overrides,
                "theme": req.theme or parsed.theme,
                "highlight_category": req.highlight_category or parsed.highlight_category,
                "character_key": req.character_key or parsed.matched_character,
                "mood_preset": eff_mood,
                "preferred_transition": req.preferred_transition or parsed.preferred_transition,
                "cut_density": req.cut_density if "cut_density" in req.model_fields_set else parsed.cut_density,
                "hook_text": req.hook_text or parsed.hook_text,
                "layout_mode": req.layout_mode if "layout_mode" in req.model_fields_set else parsed.layout_mode,
                "topic": req.topic or raw_prompt,
                "target_duration_sec": explicit_dur if explicit_dur is not None else parsed.target_duration_sec,
                "title": req.title or f"Custom Prompt: {raw_prompt[:38]}",
                "compile_timeline": False,
                "save_to_db": False,
            }
        )

        delegated_res = self.generate(delegated_req)
        plan = delegated_res.plan

        # Stamp Style 25 identity onto plan while preserving delegated color, pacing & audio setup
        final_style = plan.style.model_copy(
            update={
                "primary_style_id": "custom_prompt_edit",
                "primary_style_name": "Custom Prompt-Driven Edit",
                "subtitles_enabled": bool(merged_overrides.get("subtitles_enabled", False)),
            }
        )
        if eff_mood and eff_mood in CINEMATIC_MOOD_PRESETS:
            color_def, tr_name, tr_dur = CINEMATIC_MOOD_PRESETS[eff_mood]
            if any(k in raw_prompt.lower() for k in ("noir", "black and white", "monochrome")):
                color_def = color_def.model_copy(update={"is_grayscale": True})
            final_style = final_style.model_copy(
                update={
                    "color": color_def,
                    "mood": eff_mood,
                    "transition_type": parsed.preferred_transition or tr_name,
                    "transition_duration_sec": tr_dur,
                }
            )
        plan = plan.model_copy(update={"style": final_style})

        timeline: Optional[TimelineRecord] = None
        if req.compile_timeline:
            plan, timeline = self.compiler.compile_to_timeline(plan, save_plan=req.save_to_db)
        elif req.save_to_db:
            self.compiler.save_plan(plan)

        return CreativeGenerateResponse(
            plan=plan,
            timeline=timeline,
            music_analysis=delegated_res.music_analysis,
            matched_music=delegated_res.matched_music,
            music_mode_used=delegated_res.music_mode_used,
            selected_character=delegated_res.selected_character or parsed.matched_character,
            generated_script=delegated_res.generated_script,
            voiceover_asset_id=delegated_res.voiceover_asset_id,
            presenter_asset_id=delegated_res.presenter_asset_id,
            parsed_prompt=parsed,
            warnings=[*warnings, *delegated_res.warnings],
        )

    # ------------------------------------------------------------------
    # Unified Entry Point
    # ------------------------------------------------------------------

    def _assert_video_source_assets(self, media_asset_ids: List[str]) -> None:
        if not media_asset_ids:
            return
        placeholders = ",".join("?" for _ in media_asset_ids)
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                f"SELECT id, media_type, original_filename FROM media_assets WHERE id IN ({placeholders})",
                tuple(media_asset_ids),
            ).fetchall()
        for row in rows:
            mtype = str(row["media_type"] or "").strip().lower()
            if mtype and mtype != "video":
                fname = row["original_filename"] or row["id"]
                raise ValidationError(
                    f"Audio-only or non-video file '{fname}' cannot be used as the source for short video generation. "
                    "Please select an .mp4 or .mkv video file."
                )

    def _filter_pool_for_style_mood(
        self,
        pool: List[MomentIndexEntry],
        style_cfg: ResolvedStyleConfig,
    ) -> List[MomentIndexEntry]:
        """Select style-relevant moments before inferring target music mood (ZE-28.4)."""
        if not pool:
            return pool
        pid = style_cfg.primary_style_id
        action_styles = {
            "action_music_sync",
            "anime_cartoon_action",
            "action_compilation",
            "sports_highlight",
            "gaming_montage",
            "aura_sigma_freeze",
            "sfx_amv_flash",
            "vs_crossover_blur",
            "velocity_edit",
            "season_round_progression",
        }
        comedy_styles = {"comedy_meme", "meme_card_comedy"}
        scenic_styles = {"emotional_montage", "twixtor_scenic_aesthetic", "travel_aesthetic"}
        dramatic_styles = {"trailer_teaser", "cinematic_mood", "two_phase_narrative_drop", "multi_clip_storytelling"}

        if pid in action_styles:
            filtered = [
                m
                for m in pool
                if (
                    float(m.motion_score or 0.0) >= 0.45
                    or float(m.anime_action_score or 0.0) >= 0.45
                    or any(
                        float(v or 0.0) >= 0.35
                        for k, v in (m.actions or {}).items()
                        if any(tok in k.lower() for tok in ("action", "combat", "fight", "explosion", "impact", "chase", "sport", "gameplay"))
                    )
                )
            ]
        elif pid in comedy_styles:
            filtered = [
                m
                for m in pool
                if any(
                    float(v or 0.0) >= 0.30
                    for k, v in (m.emotions or {}).items()
                    if any(tok in k.lower() for tok in ("humor", "comedy", "joy", "funny"))
                )
            ]
        elif pid in scenic_styles:
            if pid == "emotional_montage":
                filtered = [
                    m
                    for m in pool
                    if any(
                        float(v or 0.0) >= 0.25
                        for k, v in (m.emotions or {}).items()
                        if any(tok in k.lower() for tok in ("sad", "grief", "lonel", "romance", "love", "compassion", "nostalg", "hope"))
                    )
                ]
            else:
                filtered = [
                    m
                    for m in pool
                    if float(m.motion_score or 0.0) < 0.55
                    or any(
                        float(v or 0.0) >= 0.25
                        for k, v in {**(m.emotions or {}), **(m.genres or {})}.items()
                        if any(tok in k.lower() for tok in ("scenic", "travel", "nature", "quiet", "calm", "ambient"))
                    )
                ]
        elif pid in dramatic_styles:
            filtered = [
                m
                for m in pool
                if any(
                    float(v or 0.0) >= 0.30
                    for k, v in {**(m.emotions or {}), **(m.actions or {})}.items()
                    if any(tok in k.lower() for tok in ("dramat", "fear", "tension", "suspense", "triumph", "determin", "confront", "reveal"))
                )
                or float(m.anime_action_score or 0.0) >= 0.55
            ]
        else:
            return pool
        return filtered if filtered else pool

    def generate(self, req: CreativeGenerateRequest) -> CreativeGenerateResponse:
        self._assert_video_source_assets(req.media_asset_ids)
        style_cfg = self.registry.resolve(
            StyleResolutionRequest(
                primary_style_id=req.primary_style_id,
                modifier_ids=req.modifier_ids,
                overrides=req.overrides,
            )
        )
        warnings: List[str] = list(style_cfg.warnings)
        if style_cfg.primary_style_id == "custom_prompt_edit":
            return self._generate_custom_prompt_edit(req, warnings)
        # ZE-28.5: Honor StyleDefaults.recommended_duration_sec when target_duration_sec was not explicitly supplied
        if "target_duration_sec" not in req.model_fields_set and style_cfg.recommended_duration_sec:
            rec_dur = max(3.0, min(90.0, float(style_cfg.recommended_duration_sec)))
            req = req.model_copy(update={"target_duration_sec": rec_dur})
        full_pool = self._load_moment_pool(req.media_asset_ids)
        prior_combos: List[List[Tuple[str, float, float]]] = []
        diversity_strategy = "none"
        pool = full_pool
        if req.avoid_prior_segments or req.exclude_windows or req.exclude_combos:
            prior_combos = self._collect_prior_combos(req)
            pool, diversity_strategy = self._filter_novel_pool(
                full_pool, req, warnings, prior_combos=prior_combos
            )
        pool, locked_character_keys = self._apply_target_person_lock(pool, req, warnings)

        # ZE-16.5: Resolve generation-time 3-mode music ("none" | "auto" | "specific")
        raw_mode = (req.music_mode or "").strip().lower()
        if raw_mode and raw_mode not in {"none", "auto", "specific"}:
            raise ValidationError(f"Unsupported music_mode '{req.music_mode}'. Allowed: none, auto, specific.")
        eff_music_mode = raw_mode or ("specific" if req.music_track_id else "none")
        if eff_music_mode == "specific" and not req.music_track_id:
            raise ValidationError("music_mode='specific' requires music_track_id.")

        # ZE-28.4: Infer target mood AFTER style-relevant pool filtering so dialogue noise in
        # unrelated scenes doesn't override the style's dominant mood signals.
        mood_pool = self._filter_pool_for_style_mood(pool, style_cfg)
        moment_signals: Dict[str, float] = {}
        pool_summaries: List[str] = []
        for _m in mood_pool[:18]:
            for _d in (_m.emotions, _m.actions, _m.genres):
                for _k, _v in (_d or {}).items():
                    moment_signals[_k] = moment_signals.get(_k, 0.0) + float(_v or 0.0)
            if _m.summary_text:
                pool_summaries.append(_m.summary_text)
        context_text = " ".join(
            x for x in (req.theme, req.highlight_category, req.mood_preset, req.prompt_text, req.topic, " ".join(pool_summaries[:6]))
            if x
        )
        inferred_mood = infer_target_mood(
            style_id=style_cfg.primary_style_id,
            theme=req.theme,
            highlight_category=req.highlight_category,
            mood_preset=req.mood_preset,
            context_text=context_text,
            moment_signals=moment_signals,
        )

        music_media_id: Optional[str] = None
        music_track_id_used: Optional[str] = None
        music_hook_id_used: Optional[str] = None
        music_hook_source_used: Optional[str] = None
        music_match_reason_used: Optional[str] = None
        matched_music_item: Optional[StyleMusicMatchItem] = None
        music_analysis: Optional[MusicTrackAnalysis] = None
        m_start: Optional[float] = req.music_start_time
        m_end: Optional[float] = req.music_end_time

        if eff_music_mode == "auto":
            eff_excl_tracks = list(req.exclude_music_track_ids or [])
            eff_excl_hooks = list(req.exclude_music_hook_ids or [])
            if not eff_excl_tracks and not eff_excl_hooks and req.avoid_prior_segments:
                # ZE-30.5: Rotate away from recently used auto-picked tracks/hooks on repeat runs
                try:
                    with sqlite_session(self.db_path) as conn:
                        recent_rows = conn.execute(
                            """
                            SELECT p.music_media_id, p.plan_json, t.id AS track_id
                            FROM creative_editing_plans p
                            LEFT JOIN music_tracks t ON t.media_asset_id = p.music_media_id
                            WHERE p.project_id = ? AND p.music_media_id IS NOT NULL
                            ORDER BY p.created_at DESC
                            LIMIT 6
                            """,
                            (req.project_id,),
                        ).fetchall()
                    for r in recent_rows:
                        tid = r["track_id"]
                        if tid:
                            eff_excl_tracks.append(str(tid))
                        raw_pj = r["plan_json"]
                        if raw_pj:
                            try:
                                pj = json.loads(raw_pj)
                                hid = pj.get("music_hook_id")
                                if hid:
                                    eff_excl_hooks.append(str(hid))
                            except Exception:
                                pass
                except Exception:
                    pass
            matches = match_songs_for_style(
                self.settings,
                self.db_path,
                project_id=req.project_id,
                style_id=style_cfg.primary_style_id,
                target_duration_sec=req.target_duration_sec,
                preferred_mood=inferred_mood,
                context_text=context_text,
                include_global=True,
                exclude_track_ids=eff_excl_tracks,
                exclude_hook_ids=eff_excl_hooks,
            )
            if matches:
                top = matches[0]
                matched_music_item = top
                tr = self.music_importer.get_track(top.track_id)
                music_track_id_used = tr.id
                music_media_id = tr.media_asset_id
                music_hook_id_used = top.hook_id
                music_hook_source_used = top.hook_source
                music_match_reason_used = top.reason
                if m_start is None:
                    m_start = top.recommended_start_time
                if m_end is None:
                    m_end = top.recommended_end_time
                music_analysis = self.music_analyzer.analyze_track(
                    tr.id,
                    window_duration=max(3.0, min(90.0, req.target_duration_sec)),
                )
            else:
                warnings.append("No music tracks available in the library; generated without background music.")
                eff_music_mode = "none"
        elif eff_music_mode == "specific" and req.music_track_id:
            tr = self.music_importer.get_track(req.music_track_id)
            music_track_id_used = tr.id
            music_media_id = tr.media_asset_id
            music_analysis = self.music_analyzer.analyze_track(
                tr.id,
                window_duration=max(3.0, min(90.0, req.target_duration_sec)),
            )
            # Honor explicit hook selection or top pinned/manual hook when start/end weren't passed
            if m_start is None:
                try:
                    t_hooks = self.music_hooks.list_hooks(tr.id)
                except Exception:
                    t_hooks = []
                chosen_hk = None
                if req.music_hook_id:
                    chosen_hk = next((h for h in t_hooks if h.id == req.music_hook_id), None)
                if chosen_hk is None:
                    chosen_hk = next(
                        (
                            h
                            for h in t_hooks
                            if (h.is_pinned or h.source == "manual")
                            and (not h.mood_tag or h.mood_tag.lower() == inferred_mood)
                        ),
                        None,
                    )
                if chosen_hk is not None:
                    music_hook_id_used = chosen_hk.id
                    music_hook_source_used = chosen_hk.source
                    music_match_reason_used = f"{'Pinned' if chosen_hk.is_pinned else 'Manual'} hook '{chosen_hk.label}'"
                    m_start = float(chosen_hk.start_time)
                    if m_end is None:
                        dur_lim = float(music_analysis.duration_seconds or 0.0)
                        raw_end = float(chosen_hk.end_time)
                        target_dur = max(0.5, float(req.target_duration_sec or 20.0))
                        # Play continuously from the best hook across target_duration_sec (no 3s repetitive loop)
                        if raw_end - m_start >= target_dur - 0.25:
                            cand_end = m_start + target_dur
                        else:
                            cand_end = m_start + target_dur
                            if dur_lim > 0.5 and cand_end > dur_lim:
                                cand_end = dur_lim
                                m_start = max(0.0, cand_end - target_dur)
                        m_end = min(dur_lim, cand_end) if dur_lim > 0.5 else cand_end
        selected_character: Optional[str] = None
        generated_script: Optional[str] = None
        voiceover_asset_id: Optional[str] = None
        presenter_asset_id: Optional[str] = None
        voiceover_clips: List[EditingPlanVoiceover] = []
        text_overlays: List[EditingPlanTextOverlay] = []
        sfx_events: List[EditingPlanSfxEvent] = []
        plan_layout_template: Optional[str] = req.layout_template or style_cfg.layout_template

        pid = style_cfg.primary_style_id
        speech_by_asset = load_speech_intervals_for_assets(self.db_path, req.media_asset_ids)
        if pid == "moment_highlight":
            segments = self._plan_moment_highlight(pool, req, style_cfg)
        elif pid == "multi_clip_storytelling":
            segments = self._plan_storytelling(pool, req, style_cfg)
            if music_analysis and m_start is None:
                rec = music_analysis.recommendations.get(style_cfg.energy) or music_analysis.recommendations.get("medium")
                if rec:
                    m_start, m_end = rec.start_time, rec.end_time
        elif pid in {"action_compilation", "action_music_sync", "anime_cartoon_action"}:
            m_start, m_end, segments = self._plan_action_family(
                pool, req, style_cfg, music_analysis, warnings, music_start_time=m_start, music_end_time=m_end
            )
        elif pid == "character_edit":
            selected_character, m_start, m_end, segments = self._plan_character_edit(
                pool, req, style_cfg, music_analysis, warnings, music_start_time=m_start, music_end_time=m_end
            )
        elif pid in {"beat_sync", "music_driven_montage"}:
            m_start, m_end, segments = self._plan_music_driven_family(
                pool, req, style_cfg, music_analysis, warnings, music_start_time=m_start, music_end_time=m_end
            )
        elif pid == "velocity_edit":
            m_start, m_end, segments = self._plan_action_family(
                pool, req, style_cfg, music_analysis, warnings, music_start_time=m_start, music_end_time=m_end
            )
            annotate_segments_with_suitability(segments, full_pool, speech_by_asset, respect_slot_micro=True)
            vel_media_durs: Dict[str, float] = {}
            try:
                ph_v = ",".join("?" for _ in req.media_asset_ids)
                with sqlite_session(self.db_path) as conn_v:
                    for rv in conn_v.execute(
                        f"SELECT id, duration_seconds FROM media_assets WHERE id IN ({ph_v})",
                        list(set(req.media_asset_ids)),
                    ).fetchall():
                        if float(rv[1] or 0.0) > 0.1:
                            vel_media_durs[str(rv[0])] = float(rv[1])
            except Exception:
                pass
            segments = apply_velocity_ramps_to_segments(
                segments,
                music_analysis=music_analysis,
                slow_mo_intensity=req.slow_mo_intensity,
                speed_up_intensity=req.speed_up_intensity,
                preserve_beat_duration=True,
                media_durations=vel_media_durs or None,
                eased_curve=True,
                duck_source_audio_volume=0.08 if music_analysis else 0.18,
                apply_impact_vfx=True,
                enable_smooth_slowmo=True,
            )
            # ZE-29.4: Layer subtle beat-synced whoosh/impact SFX on ramp drops
            if req.sfx_intensity > 0.05 and not sfx_events:
                try:
                    sfx_map = ensure_builtin_sfx_assets(self.settings, self.db_path, req.project_id)
                    sfx_events, _ = build_sfx_events_for_segments(
                        segments,
                        sfx_map,
                        sfx_intensity=min(0.85, max(0.35, req.sfx_intensity)),
                        include_riser=False,
                    )
                except Exception as exc:
                    warnings.append(f"Velocity SFX layering skipped: {exc}")
        elif pid == "cinematic_mood":
            mood_key = (req.mood_preset or "dark_cinematic").strip().lower()
            if mood_key in CINEMATIC_MOOD_PRESETS:
                color_def, tr_name, tr_dur = CINEMATIC_MOOD_PRESETS[mood_key]
                style_cfg = style_cfg.model_copy(
                    update={
                        "color": color_def,
                        "mood": mood_key,
                        "transition_type": tr_name,
                        "transition_duration_sec": tr_dur,
                    }
                )
            scored = [(m, max([0.2, *m.genres.values()]) * 0.6 + (1.0 - abs(m.motion_score - 0.5)) * 0.4) for m in pool]
            scored.sort(key=lambda x: x[1], reverse=True)
            chosen = self._dedup_and_trim_clips(scored, req.target_duration_sec, clip_cap_sec=style_cfg.beat_max_sec or 8.0)
            chosen.sort(key=lambda m: (m.media_asset_id, m.start_time))
            segments = self._to_segments(chosen, style_cfg, apply_transitions_every=1)
        elif pid == "emotional_montage":
            emo_key = (req.theme or "sadness").strip().lower()
            aff_keys = EMOTIONAL_THEMES.get(emo_key, EMOTIONAL_THEMES["sadness"])
            scored = [(m, self._affinity_score(m, aff_keys, theme_words=(emo_key,)) * 0.75 + m.motion_score * 0.25) for m in pool]
            scored.sort(key=lambda x: x[1], reverse=True)
            chosen = self._dedup_and_trim_clips(scored, req.target_duration_sec, clip_cap_sec=style_cfg.beat_max_sec or 9.0)
            chosen.sort(key=lambda m: (m.media_asset_id, m.start_time))
            segments = self._to_segments(chosen, style_cfg, apply_transitions_every=1)
        elif pid == "transition_based":
            scored = [(m, m.motion_score * 0.6 + max([0.2, *m.actions.values()]) * 0.4) for m in pool]
            scored.sort(key=lambda x: x[1], reverse=True)
            chosen = self._dedup_and_trim_clips(scored, req.target_duration_sec, clip_cap_sec=style_cfg.beat_max_sec or 5.5)
            segments = plan_match_cut_transitions(
                chosen,
                self.db_path,
                style_cfg,
                preferred_transition=req.preferred_transition,
                transition_intensity=req.transition_intensity,
                match_cut_enabled=req.match_cut_enabled,
            )
        elif pid == "typography_based":
            segments = self._plan_storytelling(pool, req, style_cfg)
            text_overlays = build_typography_overlays(
                segments,
                hook_text=req.hook_text or "Watch Closer",
                closing_text=req.closing_text,
            )
        elif pid == "sound_design":
            segments = self._plan_storytelling(pool, req, style_cfg)
            sfx_map = ensure_builtin_sfx_assets(self.settings, self.db_path, req.project_id)
            sfx_events, _ = build_sfx_events_for_segments(
                segments,
                sfx_map,
                sfx_intensity=req.sfx_intensity,
                include_riser=True,
            )
        elif pid == "parallel_comparison":
            par_media_durs = self._lookup_media_durations([m.media_asset_id for m in pool])
            segments = plan_parallel_comparison_segments(
                pool,
                layout_mode=req.layout_mode,
                canvas_width=req.canvas_width,
                canvas_height=req.canvas_height,
                target_duration_sec=req.target_duration_sec,
                media_durations=par_media_durs or None,
            )
        elif pid == "trailer_teaser":
            scored = [
                (m, m.motion_score * 0.45 + max([0.2, *m.emotions.values(), *m.actions.values()]) * 0.55)
                for m in pool
            ]
            scored.sort(key=lambda x: x[1], reverse=True)
            # Spoiler guard trims ending scenes slightly shorter unless disabled
            cap_dur = req.target_duration_sec * (0.85 if req.spoiler_guard else 1.0)
            chosen = self._dedup_and_trim_clips(scored, cap_dur, clip_cap_sec=4.5)
            if len(chosen) >= 3:
                # Hook -> build -> blackout reveal climax
                chosen = [chosen[0]] + chosen[2:] + [chosen[1]]
            segments = self._to_segments(chosen, style_cfg, apply_transitions_every=2)
            if req.hook_text:
                text_overlays = build_typography_overlays(segments, hook_text=req.hook_text)
            if req.sfx_intensity > 0.1:
                sfx_map = ensure_builtin_sfx_assets(self.settings, self.db_path, req.project_id)
                sfx_events, _ = build_sfx_events_for_segments(
                    segments,
                    sfx_map,
                    sfx_intensity=req.sfx_intensity,
                    include_riser=True,
                )
        elif pid in {"transcript_based", "educational_explainer"}:
            segments = plan_transcript_or_educational(
                self.db_path,
                req.media_asset_ids,
                pool,
                style_cfg,
                is_educational=(pid == "educational_explainer"),
                topic_filter=req.topic_filter,
                trim_silence=req.trim_silence,
                target_duration_sec=req.target_duration_sec,
                warnings=warnings,
            )
        elif pid == "comedy_meme":
            segments = plan_comedy_meme(
                self.db_path,
                req.media_asset_ids,
                pool,
                style_cfg,
                preserve_setup_sec=req.preserve_setup_sec,
                target_duration_sec=req.target_duration_sec,
            )
            if req.sfx_intensity > 0.5 and len(segments) >= 2:
                sfx_map = ensure_builtin_sfx_assets(self.settings, self.db_path, req.project_id)
                sfx_events, _ = build_sfx_events_for_segments(
                    segments,
                    sfx_map,
                    sfx_intensity=min(0.6, req.sfx_intensity),
                    include_riser=False,
                )
        elif pid in {"sports_highlight", "gaming_montage"}:
            m_start, m_end, segments = plan_sports_or_gaming(
                pool,
                style_cfg,
                music_analysis,
                is_gaming=(pid == "gaming_montage"),
                slow_mo_on_peak=req.slow_mo_on_peak,
                target_duration_sec=req.target_duration_sec,
                music_start_time=m_start,
                music_end_time=m_end,
                beat_sensitivity=req.beat_sensitivity,
                cut_density=req.cut_density,
                db_path=self.db_path,
            )
        elif pid == "travel_aesthetic":
            if req.mood_preset and req.mood_preset in CINEMATIC_MOOD_PRESETS:
                color_def, tr_name, tr_dur = CINEMATIC_MOOD_PRESETS[req.mood_preset]
                style_cfg = style_cfg.model_copy(
                    update={"color": color_def, "mood": req.mood_preset, "transition_type": tr_name, "transition_duration_sec": tr_dur}
                )
            m_start, m_end, segments = plan_travel_aesthetic(
                pool,
                style_cfg,
                music_analysis,
                target_duration_sec=req.target_duration_sec,
                music_start_time=m_start,
                music_end_time=m_end,
            )
        elif pid in VIRAL_STYLE_IDS and pid != "split_commentary_presenter":
            (
                m_start,
                m_end,
                segments,
                text_overlays,
                sfx_events,
                plan_layout_template,
            ) = plan_viral_style(
                style_cfg=style_cfg,
                pool=pool,
                settings=self.settings,
                db_path=self.db_path,
                project_id=req.project_id,
                media_asset_ids=req.media_asset_ids,
                music_analysis=music_analysis,
                music_start_time=m_start,
                music_end_time=m_end,
                target_duration_sec=req.target_duration_sec,
                beat_sensitivity=req.beat_sensitivity,
                sfx_intensity=req.sfx_intensity,
                hook_text=req.hook_text,
                closing_text=req.closing_text,
                character_key=req.character_key,
                opponent_character_key=req.opponent_character_key,
                theme=req.theme,
                preserve_setup_sec=req.preserve_setup_sec,
                layout_template_override=req.layout_template,
                canvas_width=req.canvas_width,
                canvas_height=req.canvas_height,
                warnings=warnings,
            )
        elif pid in {"ai_voice_commentary", "ai_avatar_presenter", "split_commentary_presenter"}:
            # Resolve optional locked custom presenter identity & linked reference voice (ZE-13.5)
            locked_profile = None
            if req.presenter_profile_id:
                locked_profile = self.presenter_profiles.get_profile(req.presenter_profile_id)
            effective_voice_profile_id = req.voice_profile_id or (
                locked_profile.linked_voice_profile_id if locked_profile else None
            )
            eff_voice_provider = req.voice_provider_id
            eff_voice_id = req.voice_id
            eff_delivery = req.delivery_style
            eff_rate = req.speaking_rate

            if effective_voice_profile_id and not eff_voice_id:
                try:
                    matched = self.reference_voice.auto_match_tts_voice(
                        AutoMatchVoiceRequest(
                            project_id=req.project_id,
                            presenter_profile_id=req.presenter_profile_id,
                            voice_profile_id=effective_voice_profile_id,
                        ),
                        tts_service=self.tts_service,
                    )
                    if not eff_voice_provider:
                        eff_voice_provider = matched.provider_id
                    eff_voice_id = matched.voice_id
                    if matched.used_reference_voice:
                        eff_delivery = matched.delivery_style
                        eff_rate = matched.speaking_rate
                        warnings.append(matched.match_reason)
                except Exception as exc:
                    warnings.append(f"Reference voice auto-match skipped: {exc}")

            # ZE-17.3: Filter dark/empty corridors & OP/ED credit scenes from commentary B-roll
            broll_pool = filter_clean_broll_moments(
                pool,
                self.db_path,
                min_keep=max(2, min(len(pool), int(max(2.0, req.target_duration_sec / 8.0)))),
                warnings=warnings,
            )
            # Synthesize or generate script -> natural speech -> optional presenter layout
            base_segs = self._plan_storytelling(broll_pool, req, style_cfg)

            # ZE-17.3: Keep original video audio softly balanced under narration when preserved
            if style_cfg.preserve_original_audio:
                eff_src_vol = float(req.source_audio_volume)
                for s in base_segs:
                    s.volume = round(eff_src_vol, 3)

            if req.script_text and req.script_text.strip():
                generated_script = req.script_text.strip()
            else:
                clean_summaries = [
                    s
                    for s in (sanitize_scene_summary(m.summary_text) for m in broll_pool[:8] if m.summary_text)
                    if s
                ]
                seg_windows = [(float(s.source_in), float(s.source_out)) for s in base_segs]
                topic_hint = (req.topic or "").strip() or None
                if not topic_hint:
                    try:
                        with sqlite_session(self.db_path) as conn_t:
                            r_t = conn_t.execute(
                                "SELECT original_filename FROM media_assets WHERE id = ?",
                                (req.media_asset_ids[0],),
                            ).fetchone()
                            if r_t and r_t[0]:
                                stem = Path(str(r_t[0])).stem.replace("_", " ").replace("-", " ").strip()
                                if len(stem) >= 3:
                                    topic_hint = stem[:64]
                    except Exception:
                        topic_hint = None

                eff_script_lang = (req.language or "").strip().lower()
                if not eff_script_lang:
                    v_low = (eff_voice_id or "").lower()
                    if v_low.startswith(("hi-", "hf_", "hm_")):
                        eff_script_lang = "hi"
                    else:
                        eff_script_lang = "en"
                scr_res = self.tts_service.generate_script(
                    ScriptGenerateRequest(
                        project_id=req.project_id,
                        media_asset_id=req.media_asset_ids[0],
                        topic=topic_hint,
                        scene_summaries=clean_summaries,
                        segment_windows=seg_windows,
                        delivery_style=eff_delivery,
                        language=eff_script_lang,
                        target_duration_sec=max(5.0, req.target_duration_sec),
                    )
                )
                generated_script = scr_res.script

            # ZE-18.2: Auto-match neural voice gender & persona to chosen presenter when no voice override is set
            matched_gender: Optional[str] = None
            if not eff_voice_id and req.avatar_enabled and pid in {"ai_avatar_presenter", "split_commentary_presenter"}:
                p_meta = PRESENTER_PRESETS.get(req.presenter_id, PRESENTER_PRESETS["alex_studio"])
                matched_gender = str(p_meta.get("gender") or "neutral")
                try:
                    mv_prov, mv_voice, mv_reason = resolve_gender_matched_voice(
                        self.tts_service,
                        gender=matched_gender,
                        preferred_provider_id=eff_voice_provider,
                        preferred_voice_id=p_meta.get("default_kokoro_voice"),
                    )
                    if not eff_voice_provider:
                        eff_voice_provider = mv_prov
                    eff_voice_id = mv_voice
                    warnings.append(f"{mv_reason} (Presenter: {p_meta['name']})")
                except Exception as exc:
                    warnings.append(f"Avatar voice auto-match skipped: {exc}")

            tts_res = self.tts_service.synthesize(
                TtsSynthesizeRequest(
                    project_id=req.project_id,
                    text=generated_script,
                    provider_id=eff_voice_provider,
                    voice_id=eff_voice_id,
                    delivery_style=eff_delivery,
                    speaking_rate=eff_rate,
                    pronunciation_map=req.pronunciation_map,
                    emotion_blending=True,
                    preferred_gender=matched_gender,
                    title=f"{style_cfg.primary_style_name} Narration",
                )
            )
            voiceover_asset_id = tts_res.media_asset_id
            vo_dur = round(max(0.5, tts_res.duration_seconds), 3)
            if voiceover_asset_id:
                voiceover_clips.append(
                    EditingPlanVoiceover(
                        media_asset_id=voiceover_asset_id,
                        timeline_start=0.0,
                        duration=vo_dur,
                        label="AI Narration",
                        volume=req.voice_volume,
                    )
                )

            want_avatar = pid in {"ai_avatar_presenter", "split_commentary_presenter"} and bool(req.avatar_enabled)
            if pid in {"ai_avatar_presenter", "split_commentary_presenter"} and not req.avatar_enabled:
                # ZE-17.3: Explicit Avatar OFF mode — keep full-frame B-roll + grounded VO + balanced audio
                plan_layout_template = req.layout_template
                style_cfg = style_cfg.model_copy(
                    update={"requires_avatar": False, "layout_template": req.layout_template}
                )
                warnings.append("AI Avatar disabled; rendered full-frame B-roll with voiceover and balanced original audio.")

            if want_avatar:
                # ZE-18.4: Default to compact corner PiP inset so B-roll stays prominent (split_50_50 stays selectable!)
                raw_layout = (req.presenter_layout or "").strip().lower()
                layout = raw_layout or (locked_profile.default_layout if locked_profile else "pip_br")
                cw = (req.canvas_width // 2) * 2
                ch = (req.canvas_height // 2) * 2
                if layout == "side_by_side":
                    pw, ph = (cw // 4) * 2, ch
                elif layout == "split_50_50":
                    pw, ph = cw, ((ch // 2) // 2) * 2
                elif layout in {"fullscreen", "fullscreen_intro"}:
                    pw, ph = cw, ch
                else:
                    # ZE-21.2: Strictly non-obstructive corner PiP (<= 8.5% screen area on ANY aspect ratio!)
                    max_area_side = int(math.sqrt(0.085 * cw * ch))
                    raw_side = min(int(min(cw, ch) * 0.28), int(cw * 0.30), max_area_side)
                    side = max(96, (raw_side // 2) * 2)
                    pw = side
                    ph = side

                if locked_profile is not None:
                    out_dir = self.layout.media / req.project_id / "_presenter"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    out_mp4 = out_dir / f"presenter_{uuid.uuid4().hex[:10]}.mp4"
                    rendered_dur = self.avatar_generator.render_profile_presenter(
                        profile_id=locked_profile.id,
                        wav_path=Path(tts_res.file_path),
                        output_mp4=out_mp4,
                        mood=req.presenter_mood,
                        width=pw,
                        height=ph,
                        fps=float(req.fps),
                    )
                    probe = probe_media_file(out_mp4, ffprobe_path=self.settings.ffprobe_path)
                    presenter_asset_id = f"avt_{uuid.uuid4().hex[:10]}"
                    now_iso = datetime.now(timezone.utc).isoformat()
                    with sqlite_session(self.db_path) as conn:
                        conn.execute(
                            """
                            INSERT INTO media_assets (
                                id, project_id, original_filename, storage_path, is_external, media_type,
                                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                                availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', ?, 'none', ?, ?)
                            """,
                            (
                                presenter_asset_id,
                                req.project_id,
                                out_mp4.name,
                                str(out_mp4),
                                out_mp4.stat().st_size,
                                round(float(probe.duration_seconds or rendered_dur), 3),
                                int(probe.width or pw),
                                int(probe.height or ph),
                                float(probe.fps or req.fps),
                                probe.video_codec or "h264",
                                probe.audio_codec or "aac",
                                json.dumps(
                                    {
                                        "presenter_profile_id": locked_profile.id,
                                        "provider_id": locked_profile.provider_id,
                                        "identity_sha256": locked_profile.reference_image_sha256,
                                        "is_locked": True,
                                    }
                                ),
                                now_iso,
                                now_iso,
                            ),
                        )
                        conn.commit()
                elif (req.avatar_mode or "2d").strip().lower() == "3d":
                    # ZE-21.2: Optional modular 3D avatar render with clean fallback if module is removed
                    rendered_3d = False
                    try:
                        from app.voice_studio.avatar_3d import Avatar3DRenderRequest, render_3d_avatar_video

                        res_3d = render_3d_avatar_video(
                            Avatar3DRenderRequest(
                                project_id=req.project_id,
                                audio_path=tts_res.file_path,
                                preset_id=req.avatar_3d_preset_id or "neo_3d",
                                mood=req.presenter_mood,
                                silent_observer=bool(req.avatar_3d_silent_observer),
                                width=pw,
                                height=ph,
                                fps=min(24.0, float(req.fps)),
                            ),
                            settings=self.settings,
                        )
                        out_mp4 = Path(res_3d.video_path)
                        probe = probe_media_file(out_mp4, ffprobe_path=self.settings.ffprobe_path)
                        presenter_asset_id = f"avt_3d_{uuid.uuid4().hex[:8]}"
                        now_iso = datetime.now(timezone.utc).isoformat()
                        with sqlite_session(self.db_path) as conn:
                            conn.execute(
                                """
                                INSERT INTO media_assets (
                                    id, project_id, original_filename, storage_path, is_external, media_type,
                                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                                ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, ?, ?, ?, ?, ?, 'available', 'extracted', ?, 'none', ?, ?)
                                """,
                                (
                                    presenter_asset_id,
                                    req.project_id,
                                    out_mp4.name,
                                    str(out_mp4),
                                    out_mp4.stat().st_size,
                                    round(float(probe.duration_seconds or res_3d.duration_seconds), 3),
                                    int(probe.width or pw),
                                    int(probe.height or ph),
                                    float(probe.fps or min(24.0, float(req.fps))),
                                    probe.video_codec or "h264",
                                    probe.audio_codec or "aac",
                                    json.dumps(
                                        {
                                            "provider_id": "cpu_3d_rig",
                                            "preset_id": res_3d.preset_id,
                                            "silent_observer": bool(res_3d.silent_observer),
                                        }
                                    ),
                                    now_iso,
                                    now_iso,
                                ),
                            )
                            conn.commit()
                        rendered_3d = True
                    except ImportError:
                        warnings.append("Modular 3D Avatar Engine is not installed; fell back to Built-in 2D Host.")
                    if not rendered_3d:
                        av_res = self.presenter_service.render_presenter(
                            PresenterRenderRequest(
                                project_id=req.project_id,
                                audio_path=tts_res.file_path,
                                presenter_id=req.presenter_id,
                                mood=req.presenter_mood,
                                width=pw,
                                height=ph,
                                fps=float(req.fps),
                                bg_color_hex=req.bg_color_hex,
                                shirt_color_hex=req.shirt_color_hex,
                            )
                        )
                        presenter_asset_id = av_res.media_asset_id
                else:
                    av_res = self.presenter_service.render_presenter(
                        PresenterRenderRequest(
                            project_id=req.project_id,
                            audio_path=tts_res.file_path,
                            presenter_id=req.presenter_id,
                            mood=req.presenter_mood,
                            width=pw,
                            height=ph,
                            fps=float(req.fps),
                            bg_color_hex=req.bg_color_hex,
                            shirt_color_hex=req.shirt_color_hex,
                        )
                    )
                    presenter_asset_id = av_res.media_asset_id
                if presenter_asset_id:
                    if layout == "fullscreen":
                        segments = [
                            EditingPlanSegment(
                                source_media_id=presenter_asset_id,
                                source_in=0.0,
                                source_out=vo_dur,
                                label="AI Presenter",
                                track_slot="main",
                                timeline_start_override=0.0,
                            )
                        ]
                    elif layout == "fullscreen_intro":
                        intro_dur = round(min(vo_dur, max(1.0, vo_dur * 0.45)), 3)
                        segments = [
                            EditingPlanSegment(
                                source_media_id=presenter_asset_id,
                                source_in=0.0,
                                source_out=intro_dur,
                                label="Presenter Intro",
                            )
                        ] + base_segs
                    else:
                        # PiP corner or side-by-side overlaid on background footage
                        if layout == "side_by_side":
                            half_w = (cw // 4) * 2
                            for s in base_segs:
                                s.layout_box = f"box:{half_w}:{ch}:0:0"
                            p_box = f"box:{half_w}:{ch}:{half_w}:0"
                        elif layout == "split_50_50":
                            half_h = ((ch // 2) // 2) * 2
                            for s in base_segs:
                                s.layout_box = f"box:{cw}:{half_h}:0:0"
                            p_box = f"box:{cw}:{ch - half_h}:0:{half_h}"
                            plan_layout_template = "split_50_50"
                        else:
                            pad = max(12, int(min(cw, ch) * 0.032))
                            is_left = layout in {"pip_bl", "pip_tl"}
                            is_top = layout in {"pip_tl", "pip_tr"}
                            x_pos = pad if is_left else (cw - pw - pad)
                            y_pos = pad if is_top else (ch - ph - pad)
                            p_box = f"box:{pw}:{ph}:{x_pos}:{y_pos}"
                        segments = base_segs + [
                            EditingPlanSegment(
                                source_media_id=presenter_asset_id,
                                source_in=0.0,
                                source_out=min(vo_dur, max(0.5, sum(s.timeline_duration for s in base_segs))),
                                label="AI Presenter Overlay",
                                track_slot="secondary",
                                timeline_start_override=0.0,
                                layout_box=p_box,
                            )
                        ]
                else:
                    segments = base_segs
            else:
                segments = base_segs
        else:
            if music_analysis:
                m_start, m_end, segments = self._plan_music_driven_family(pool, req, style_cfg, music_analysis, warnings)
            else:
                segments = self._plan_storytelling(pool, req, style_cfg)

        if locked_character_keys and not selected_character:
            selected_character = ", ".join(locked_character_keys)

        # Apply stackable modifier augmentations when stacked on any style
        if "velocity_edit" in style_cfg.modifier_ids and pid != "velocity_edit":
            annotate_segments_with_suitability(segments, full_pool, speech_by_asset, respect_slot_micro=True)
            segments = apply_velocity_ramps_to_segments(
                segments,
                music_analysis=music_analysis,
                slow_mo_intensity=req.slow_mo_intensity,
                speed_up_intensity=req.speed_up_intensity,
                eased_curve=True,
                duck_source_audio_volume=0.10 if music_analysis else 0.18,
                apply_impact_vfx=True,
                enable_smooth_slowmo=True,
            )
        if "sound_design" in style_cfg.modifier_ids and not sfx_events and pid != "sound_design":
            sfx_map = ensure_builtin_sfx_assets(self.settings, self.db_path, req.project_id)
            sfx_events, _ = build_sfx_events_for_segments(
                segments,
                sfx_map,
                sfx_intensity=req.sfx_intensity,
                include_riser=True,
            )
        if "typography_based" in style_cfg.modifier_ids and not text_overlays and req.hook_text:
            text_overlays = build_typography_overlays(
                segments,
                hook_text=req.hook_text,
                closing_text=req.closing_text,
            )

        # ZE-26.4: Smart focus crop onto locked target character(s) when aspect differs
        if req.focus_person_crop and locked_character_keys and not plan_layout_template:
            self._apply_target_person_focus_crops(
                segments,
                req.media_asset_ids,
                locked_character_keys,
            )

        total_dur_est = round(sum(s.timeline_duration for s in segments), 3)
        # ZE-15.5: Optional top hook banner for any style when user enters hook_text (subtitles stay OFF)
        if req.hook_text and req.hook_text.strip() and not text_overlays:
            text_overlays.append(
                EditingPlanTextOverlay(
                    text=req.hook_text.strip()[:48],
                    timeline_start=0.0,
                    duration=round(min(2.6, max(0.8, total_dur_est)), 3),
                    font_size=56,
                    color="#FFFFFF",
                    alignment="center",
                    x=0.0,
                    y=-0.76,
                )
            )

        # ZE-15.5: Optional transparent PNG sticker/icon overlay
        sticker_overlays: List[EditingPlanStickerOverlay] = []
        if req.sticker_id and req.sticker_id.strip():
            stk_rec = resolve_sticker_for_plan(self.settings, self.db_path, req.project_id, req.sticker_id)
            if stk_rec is not None:
                is_freeze_style = pid in ("aura_sigma_freeze", "meme_card_comedy")
                last_hold = float((segments[-1].effects_override or {}).get("bw_freeze_hold_sec", 0.0)) if segments else 0.0
                if req.sticker_start_sec is not None:
                    s_start = req.sticker_start_sec
                elif is_freeze_style and last_hold > 0.1:
                    s_start = max(0.0, total_dur_est - last_hold)
                else:
                    s_start = 0.0
                s_dur = req.sticker_duration_sec if req.sticker_duration_sec is not None else (
                    last_hold if (is_freeze_style and last_hold > 0.1) else min(3.0, max(0.5, total_dur_est - s_start))
                )
                sticker_overlays.append(
                    EditingPlanStickerOverlay(
                        media_asset_id=stk_rec.media_asset_id,
                        timeline_start=round(s_start, 3),
                        duration=round(max(0.2, s_dur), 3),
                        label=stk_rec.label,
                        layout_box=resolve_sticker_box(req.sticker_position, req.canvas_width, req.canvas_height),
                    )
                )
            else:
                warnings.append(f"Sticker '{req.sticker_id}' not found; skipping overlay.")

        # ZE-17.4: Post-plan Jaccard & clip-difference diversity gate verification
        diversity_info: Optional[Dict[str, Any]] = None
        if prior_combos and segments:
            main_wins = [
                (s.source_media_id, float(s.source_in), float(s.source_out))
                for s in segments
                if s.track_slot != "secondary"
            ]
            d_ok, d_jaccard, d_diff = evaluate_combo_diversity(
                main_wins,
                prior_combos,
                max_jaccard=req.diversity_max_jaccard,
                min_clip_diff=req.diversity_min_clip_diff,
            )
            if not d_ok and len(full_pool) >= 2 and diversity_strategy != "best_effort_limit":
                sec_segs = [s for s in segments if s.track_slot == "secondary"]
                alt_pick, alt_ok, alt_j, alt_d = select_diverse_clip_combination(
                    full_pool,
                    req.target_duration_sec,
                    prior_combos,
                    clip_cap_sec=style_cfg.beat_max_sec or 6.5,
                    max_jaccard=req.diversity_max_jaccard,
                    min_clip_diff=req.diversity_min_clip_diff,
                    seed=(req.batch_index if req.batch_index is not None else len(prior_combos)) + 17,
                )
                if alt_pick and (alt_ok or alt_j < d_jaccard):
                    orig_main = [s for s in segments if s.track_slot != "secondary"]
                    rebuilt = self._to_segments(alt_pick, style_cfg, apply_transitions_every=2)
                    # ZE-28.1: Preserve style-specific VFX, speed ramps, layouts, transitions & metadata from original plan
                    if orig_main:
                        for idx_r, r_seg in enumerate(rebuilt):
                            tmpl = orig_main[min(idx_r, len(orig_main) - 1)]
                            if tmpl.effects_override and not r_seg.effects_override:
                                r_seg.effects_override = dict(tmpl.effects_override)
                            if tmpl.color_override and not r_seg.color_override:
                                r_seg.color_override = dict(tmpl.color_override)
                            if tmpl.layout_box and not r_seg.layout_box:
                                r_seg.layout_box = tmpl.layout_box
                            if tmpl.speed_segments and not r_seg.speed_segments:
                                r_seg.speed_segments = [sp.model_copy() for sp in tmpl.speed_segments]
                            if tmpl.transition_in and idx_r > 0:
                                r_seg.transition_in = tmpl.transition_in
                                r_seg.transition_duration_sec = tmpl.transition_duration_sec
                            if tmpl.metadata:
                                merged_meta = dict(tmpl.metadata)
                                merged_meta.update(r_seg.metadata or {})
                                r_seg.metadata = merged_meta
                    if style_cfg.preserve_original_audio and pid in {
                        "ai_voice_commentary",
                        "ai_avatar_presenter",
                        "split_commentary_presenter",
                    }:
                        for s in rebuilt:
                            s.volume = round(float(req.source_audio_volume), 3)
                    segments = rebuilt + sec_segs
                    d_ok, d_jaccard, d_diff = alt_ok, alt_j, alt_d
                    diversity_strategy = "combinatorial_diverse" if alt_ok else "best_effort_limit"
            diversity_info = {
                "max_jaccard_overlap": d_jaccard,
                "min_clip_diff": d_diff,
                "passed_gate": d_ok,
                "prior_combos_checked": len(prior_combos),
                "strategy": diversity_strategy,
                "pool_size": len(full_pool),
            }
        elif segments:
            diversity_info = {
                "max_jaccard_overlap": 0.0,
                "min_clip_diff": len([s for s in segments if s.track_slot != "secondary"]),
                "passed_gate": True,
                "prior_combos_checked": 0,
                "strategy": "initial",
                "pool_size": len(full_pool),
            }

        # ZE-29.5: Universal per-shot suitability annotation & effect gate across all 33 styles
        annotate_segments_with_suitability(segments, full_pool, speech_by_asset, respect_slot_micro=True)
        enforce_effect_suitability_gate(segments, style_id=pid)

        # ZE-29.7: Annotate dialogue/story styles with J-Cut / L-Cut split-audio edge hints
        assign_jl_cut_metadata(
            segments,
            style_id=style_cfg.primary_style_id,
            category=getattr(style_cfg, "category", None),
        )

        primary_asset_id = req.media_asset_ids[0]
        plan = CreativeEditingPlan(
            project_id=req.project_id,
            media_asset_id=primary_asset_id,
            analysis_run_id=self.compiler.find_reusable_analysis_run(primary_asset_id),
            title=req.title or f"{style_cfg.primary_style_name}",
            style=style_cfg,
            segments=segments,
            text_overlays=text_overlays,
            sticker_overlays=sticker_overlays,
            sfx_events=sfx_events,
            voiceover_clips=voiceover_clips,
            music_media_id=music_media_id,
            music_track_id=music_track_id_used,
            music_mode=eff_music_mode,
            music_hook_id=music_hook_id_used,
            music_hook_source=music_hook_source_used,
            music_mood=inferred_mood,
            music_match_reason=music_match_reason_used,
            music_start_time=m_start,
            music_end_time=m_end,
            music_volume=req.music_volume,
            canvas_width=req.canvas_width,
            canvas_height=req.canvas_height,
            layout_template=plan_layout_template,
            fps=req.fps,
            total_duration_seconds=round(
                sum(s.timeline_duration for s in ([sg for sg in segments if sg.track_slot != "secondary"] or segments)),
                3,
            ),
        )

        timeline: Optional[TimelineRecord] = None
        if req.compile_timeline:
            plan, timeline = self.compiler.compile_to_timeline(plan, save_plan=req.save_to_db)
        elif req.save_to_db:
            self.compiler.save_plan(plan)

        return CreativeGenerateResponse(
            plan=plan,
            timeline=timeline,
            music_analysis=music_analysis,
            matched_music=matched_music_item,
            music_mode_used=eff_music_mode,
            selected_character=selected_character,
            generated_script=generated_script,
            voiceover_asset_id=voiceover_asset_id,
            presenter_asset_id=presenter_asset_id,
            diversity_info=diversity_info,
            warnings=warnings,
        )
