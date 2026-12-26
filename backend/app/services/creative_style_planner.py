"""Phase 4 Core Creative Style Planner (ZE-4.1 to ZE-4.4).

Unifies Styles 1, 2, 3, 4, 5, 8, 9, and 18 onto one shared planning layer backed
by cached UniversalMomentIndexService scenes, MusicAnalyzerService, beat matching,
and EditingPlanCompiler -> TimelineRecord. Zero duplicate FFmpeg rendering engines.
"""

from __future__ import annotations

import json
import logging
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
    EditingPlanTextOverlay,
    EditingPlanVoiceover,
)
from app.services.music_analyzer import MusicAnalyzerService, MusicTrackAnalysis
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
)
from app.services.media_probe import probe_media_file
from app.voice_studio.avatar_generator import AvatarGeneratorService
from app.voice_studio.presenter_profiles import PresenterProfileService
from app.voice_studio.reference_voice import AutoMatchVoiceRequest, ReferenceVoiceService
from app.voice_studio.avatar_presenter import (
    AvatarPresenterService,
    PresenterRenderRequest,
)
from app.voice_studio.tts_service import (
    ScriptGenerateRequest,
    TtsSynthesizeRequest,
    TtsVoiceService,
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
    character_key: Optional[str] = None  # Style 5 (or anime character focus)
    opponent_character_key: Optional[str] = None  # Style 5 vs_opponent
    include_context_padding_sec: float = Field(default=0.75, ge=0.0, le=5.0)
    mood_preset: Optional[str] = None  # Style 7: dark_cinematic, warm_cinematic, vintage, etc.
    layout_mode: str = "split_vertical"  # Style 15: split_vertical | side_by_side | pip | sequential
    hook_text: Optional[str] = None  # Style 11 / 19 optional text overlay
    closing_text: Optional[str] = None  # Style 11 optional closing card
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
    delivery_style: str = "storytelling"
    voice_provider_id: Optional[str] = None
    voice_id: Optional[str] = None
    voice_profile_id: Optional[str] = None  # ZE-13.4/13.5 linked reference voice profile
    speaking_rate: float = Field(default=1.0, ge=0.5, le=1.8)
    pronunciation_map: Dict[str, str] = Field(default_factory=dict)
    voice_volume: float = Field(default=1.1, ge=0.1, le=2.5)
    presenter_id: str = "alex_studio"
    presenter_profile_id: Optional[str] = None  # ZE-13.2/13.5 locked custom presenter identity
    presenter_layout: str = "pip_br"  # "pip_br" | "pip_bl" | "side_by_side" | "fullscreen_intro" | "fullscreen"
    presenter_mood: str = "neutral"
    bg_color_hex: Optional[str] = None
    shirt_color_hex: Optional[str] = None

    # Music & pacing options
    music_track_id: Optional[str] = None
    music_start_time: Optional[float] = Field(default=None, ge=0.0)
    music_end_time: Optional[float] = Field(default=None, gt=0.0)
    music_volume: float = Field(default=0.45, ge=0.0, le=2.0)
    beat_sensitivity: float = Field(default=0.75, ge=0.0, le=1.0)
    cut_density: str = "medium"  # "low" | "medium" | "high"

    # Style 25 (Custom Prompt-Driven Edit)
    prompt_text: Optional[str] = None

    # Output dimensions & behavior
    target_duration_sec: float = Field(default=30.0, ge=3.0, le=90.0)
    title: Optional[str] = None
    canvas_width: int = 1080
    canvas_height: int = 1920
    fps: int = 30
    compile_timeline: bool = True
    save_to_db: bool = True


class CreativeGenerateResponse(BaseModel):
    plan: CreativeEditingPlan
    timeline: Optional[TimelineRecord] = None
    music_analysis: Optional[MusicTrackAnalysis] = None
    selected_character: Optional[str] = None
    generated_script: Optional[str] = None
    voiceover_asset_id: Optional[str] = None
    presenter_asset_id: Optional[str] = None
    parsed_prompt: Optional[ParsedPromptPlan] = None
    warnings: List[str] = Field(default_factory=list)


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

    def _load_moment_pool(self, media_asset_ids: List[str]) -> List[MomentIndexEntry]:
        """Load cached scene moments across 1+ videos, falling back cleanly to video_scenes if needed."""
        ids = [m.strip() for m in media_asset_ids if m and m.strip()]
        if not ids:
            raise ValidationError("At least one media_asset_id is required.")

        moments = self.moment_index.search_moments(
            MomentSearchRequest(media_asset_ids=ids, limit=200)
        )
        if moments:
            # Sort chronologically per asset for consistent base ordering
            moments.sort(key=lambda m: (m.media_asset_id, m.start_time))
            return moments

        # Fallback: construct MomentIndexEntry objects from basic video_scenes rows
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
            for r in rows:
                s_t, e_t = float(r["start_time"]), float(r["end_time"])
                if e_t <= s_t + 0.2:
                    continue
                fallback.append(
                    MomentIndexEntry(
                        id=str(r["id"]),
                        media_asset_id=str(r["media_asset_id"]),
                        analysis_run_id=str(r["analysis_run_id"]),
                        scene_index=int(r["scene_index"]),
                        start_time=round(s_t, 3),
                        end_time=round(e_t, 3),
                        duration=round(e_t - s_t, 3),
                        motion_score=round(float(r["change_score"] or 0.3), 4),
                        camera_shot="medium",
                        character_count=0,
                        interaction_mode="scenery",
                        summary_text=f"Scene {int(r['scene_index']) + 1}",
                    )
                )
        if not fallback:
            raise NotFoundError(
                "No analyzed scenes found for the selected media. Run video analysis first.",
                details={"media_asset_ids": ids},
            )
        return fallback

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

    def _dedup_and_trim_clips(
        self,
        ranked_moments: List[Tuple[MomentIndexEntry, float]],
        target_dur: float,
        *,
        min_gap_same_asset: float = 0.5,
        clip_cap_sec: float = 6.5,
        min_clip_sec: float = 1.2,
    ) -> List[MomentIndexEntry]:
        """Select high-scoring, non-overlapping clips up to target_dur."""
        selected: List[MomentIndexEntry] = []
        acc = 0.0
        for m, _sc in ranked_moments:
            if m.duration < 0.4:
                continue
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
            segs.append(
                EditingPlanSegment(
                    source_media_id=m.media_asset_id,
                    source_in=round(m.start_time, 3),
                    source_out=round(m.end_time, 3),
                    label=m.summary_text[:48] or f"Scene {m.scene_index + 1}",
                    transition_in=style_cfg.transition_type if use_trans else None,
                    transition_duration_sec=(style_cfg.transition_duration_sec or 0.2) if use_trans else 0.0,
                    metadata={"scene_index": m.scene_index, "motion_score": m.motion_score},
                )
            )
        return segs

    def _to_beat_clips(self, moments: List[MomentIndexEntry]) -> List[BeatSyncClipInput]:
        return [
            BeatSyncClipInput(
                source_media_id=m.media_asset_id,
                source_in=m.start_time,
                source_out=m.end_time,
                label=m.summary_text[:48] or f"Scene {m.scene_index + 1}",
                motion_score=max(0.05, min(1.0, m.motion_score)),
                emotional_score=max(
                    [0.2, *m.emotions.values()]
                ),
            )
            for m in moments
        ]

    # ------------------------------------------------------------------
    # Style Family Planners (ZE-4.1 .. ZE-4.4)
    # ------------------------------------------------------------------

    def _plan_moment_highlight(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
    ) -> List[EditingPlanSegment]:
        """ZE-4.1 Style 2: Single strongest contiguous highlight for chosen subcategory."""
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

        pad = req.include_context_padding_sec
        s_in = max(0.0, best.start_time - pad)
        s_out = min(best.end_time + pad, s_in + req.target_duration_sec)
        return [
            EditingPlanSegment(
                source_media_id=best.media_asset_id,
                source_in=round(s_in, 3),
                source_out=round(max(s_in + 0.5, s_out), 3),
                label=f"Highlight ({cat}): {best.summary_text[:36]}",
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
            score = aff * 0.70 + m.motion_score * 0.15 + (0.15 if m.character_ids else 0.0)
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
        scored: List[Tuple[MomentIndexEntry, float]] = []
        for m in filtered:
            act_aff = self._affinity_score(m, action_keys)
            # Short, crisp dynamic scenes rank strongly for action edits
            punch_bonus = 0.2 if m.duration <= 6.0 else 0.05
            score = m.motion_score * 0.50 + act_aff * 0.40 + punch_bonus
            scored.append((m, score))
        scored.sort(key=lambda x: x[1], reverse=True)

        chosen = self._dedup_and_trim_clips(
            scored,
            req.target_duration_sec * 1.25,  # small surplus pool for beat slots
            clip_cap_sec=style_cfg.beat_max_sec or 4.5,
        )

        # If music is analyzed (required or optional for action_music_sync / anime_cartoon_action / action_compilation):
        if music_analysis:
            m_start, m_end, segs = match_clips_to_music_sections(
                self._to_beat_clips(chosen),
                music_analysis,
                music_start_time=req.music_start_time,
                music_end_time=req.music_end_time,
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

        # Action compilation pacing: ramp intensity -> peak impact at end
        chosen = chosen[: max(1, len(chosen))]
        chosen_by_motion = sorted(chosen, key=lambda m: m.motion_score)
        if len(chosen_by_motion) >= 3:
            # Strong hook first, then escalating buildup to peak climax
            ordered = [chosen_by_motion[-2]] + chosen_by_motion[:-2] + [chosen_by_motion[-1]]
        else:
            ordered = sorted(chosen, key=lambda m: m.motion_score, reverse=True)
        return None, None, self._to_segments(ordered, style_cfg, apply_transitions_every=2)

    def _plan_character_edit(
        self,
        pool: List[MomentIndexEntry],
        req: CreativeGenerateRequest,
        style_cfg: ResolvedStyleConfig,
        music_analysis: Optional[MusicTrackAnalysis],
        warnings: List[str],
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
                music_start_time=req.music_start_time,
                music_end_time=req.music_end_time,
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
            music_start_time=req.music_start_time,
            music_end_time=req.music_end_time,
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
            has_music=bool(req.music_track_id),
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

    def generate(self, req: CreativeGenerateRequest) -> CreativeGenerateResponse:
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
        pool = self._load_moment_pool(req.media_asset_ids)

        music_media_id: Optional[str] = None
        music_analysis: Optional[MusicTrackAnalysis] = None
        if req.music_track_id:
            tr = self.music_importer.get_track(req.music_track_id)
            music_media_id = tr.media_asset_id
            music_analysis = self.music_analyzer.analyze_track(
                tr.id,
                window_duration=max(3.0, min(90.0, req.target_duration_sec)),
            )

        m_start: Optional[float] = req.music_start_time
        m_end: Optional[float] = req.music_end_time
        selected_character: Optional[str] = None
        generated_script: Optional[str] = None
        voiceover_asset_id: Optional[str] = None
        presenter_asset_id: Optional[str] = None
        voiceover_clips: List[EditingPlanVoiceover] = []
        text_overlays: List[EditingPlanTextOverlay] = []
        sfx_events: List[EditingPlanSfxEvent] = []

        pid = style_cfg.primary_style_id
        if pid == "moment_highlight":
            segments = self._plan_moment_highlight(pool, req, style_cfg)
        elif pid == "multi_clip_storytelling":
            segments = self._plan_storytelling(pool, req, style_cfg)
            if music_analysis and m_start is None:
                rec = music_analysis.recommendations.get(style_cfg.energy) or music_analysis.recommendations.get("medium")
                if rec:
                    m_start, m_end = rec.start_time, rec.end_time
        elif pid in {"action_compilation", "action_music_sync", "anime_cartoon_action"}:
            m_start, m_end, segments = self._plan_action_family(pool, req, style_cfg, music_analysis, warnings)
        elif pid == "character_edit":
            selected_character, m_start, m_end, segments = self._plan_character_edit(
                pool, req, style_cfg, music_analysis, warnings
            )
        elif pid in {"beat_sync", "music_driven_montage"}:
            m_start, m_end, segments = self._plan_music_driven_family(pool, req, style_cfg, music_analysis, warnings)
        elif pid == "velocity_edit":
            m_start, m_end, segments = self._plan_action_family(pool, req, style_cfg, music_analysis, warnings)
            segments = apply_velocity_ramps_to_segments(
                segments,
                music_analysis=music_analysis,
                slow_mo_intensity=req.slow_mo_intensity,
                speed_up_intensity=req.speed_up_intensity,
            )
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
            segments = plan_parallel_comparison_segments(
                pool,
                layout_mode=req.layout_mode,
                canvas_width=req.canvas_width,
                canvas_height=req.canvas_height,
                target_duration_sec=req.target_duration_sec,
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
                music_start_time=req.music_start_time,
                music_end_time=req.music_end_time,
                beat_sensitivity=req.beat_sensitivity,
                cut_density=req.cut_density,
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
                music_start_time=req.music_start_time,
                music_end_time=req.music_end_time,
            )
        elif pid in {"ai_voice_commentary", "ai_avatar_presenter"}:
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

            # Synthesize or generate script -> natural speech -> optional presenter layout
            base_segs = self._plan_storytelling(pool, req, style_cfg)
            if req.script_text and req.script_text.strip():
                generated_script = req.script_text.strip()
            else:
                scr_res = self.tts_service.generate_script(
                    ScriptGenerateRequest(
                        project_id=req.project_id,
                        media_asset_id=req.media_asset_ids[0],
                        topic=req.topic,
                        scene_summaries=[m.summary_text for m in pool[:6] if m.summary_text],
                        delivery_style=eff_delivery,
                        target_duration_sec=max(5.0, req.target_duration_sec),
                    )
                )
                generated_script = scr_res.script

            tts_res = self.tts_service.synthesize(
                TtsSynthesizeRequest(
                    project_id=req.project_id,
                    text=generated_script,
                    provider_id=eff_voice_provider,
                    voice_id=eff_voice_id,
                    delivery_style=eff_delivery,
                    speaking_rate=eff_rate,
                    pronunciation_map=req.pronunciation_map,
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

            if pid == "ai_avatar_presenter":
                layout = (
                    (req.presenter_layout or "").strip().lower()
                    or (locked_profile.default_layout if locked_profile else "pip_br")
                )
                cw = (req.canvas_width // 2) * 2
                ch = (req.canvas_height // 2) * 2
                if layout == "side_by_side":
                    pw, ph = (cw // 4) * 2, ch
                elif layout in {"fullscreen", "fullscreen_intro"}:
                    pw, ph = cw, ch
                else:
                    pw = max(160, (int(cw * 0.34) // 2) * 2)
                    ph = max(200, (int(ch * 0.30) // 2) * 2)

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
                        else:
                            pad = 24
                            x_pos = pad if layout == "pip_bl" else (cw - pw - pad)
                            y_pos = ch - ph - pad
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

        # Apply stackable modifier augmentations when stacked on any style
        if "velocity_edit" in style_cfg.modifier_ids and pid != "velocity_edit":
            segments = apply_velocity_ramps_to_segments(
                segments,
                music_analysis=music_analysis,
                slow_mo_intensity=req.slow_mo_intensity,
                speed_up_intensity=req.speed_up_intensity,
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

        primary_asset_id = req.media_asset_ids[0]
        plan = CreativeEditingPlan(
            project_id=req.project_id,
            media_asset_id=primary_asset_id,
            analysis_run_id=self.compiler.find_reusable_analysis_run(primary_asset_id),
            title=req.title or f"{style_cfg.primary_style_name}",
            style=style_cfg,
            segments=segments,
            text_overlays=text_overlays,
            sfx_events=sfx_events,
            voiceover_clips=voiceover_clips,
            music_media_id=music_media_id,
            music_start_time=m_start,
            music_end_time=m_end,
            music_volume=req.music_volume,
            canvas_width=req.canvas_width,
            canvas_height=req.canvas_height,
            fps=req.fps,
            total_duration_seconds=round(sum(s.timeline_duration for s in segments), 3),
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
            selected_character=selected_character,
            generated_script=generated_script,
            voiceover_asset_id=voiceover_asset_id,
            presenter_asset_id=presenter_asset_id,
            warnings=warnings,
        )
