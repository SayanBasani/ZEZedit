"""Declarative Editing Style Registry & Compatibility Resolver (ZE-1.1).

Represents all 25 creative editing styles as reusable configurations mapped onto
the shared ZEZEdit analysis pipeline, TimelineRecord IR, and TimelineRenderer.
No style duplicates FFmpeg rendering code; subtitles default to OFF everywhere.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.errors import NotFoundError, ValidationError
from app.models.export import ARTISTIC_STYLE_PRESETS


class StyleCategory(str, Enum):
    NARRATIVE = "narrative"
    HIGHLIGHT = "highlight"
    ACTION = "action"
    MUSIC = "music"
    VISUAL = "visual"
    CHARACTER = "character"
    DIALOGUE = "dialogue"
    VOICE_AI = "voice_ai"
    CONTENT = "content"
    CUSTOM = "custom"


class StyleColorDefaults(BaseModel):
    brightness: float = Field(default=0.0, ge=-1.0, le=1.0)
    contrast: float = Field(default=1.0, ge=0.0, le=2.0)
    saturation: float = Field(default=1.0, ge=0.0, le=3.0)
    gamma: float = Field(default=1.0, ge=0.1, le=10.0)
    temperature: float = Field(default=0.0, ge=-1.0, le=1.0)
    tint: float = Field(default=0.0, ge=-1.0, le=1.0)
    vignette: float = Field(default=0.0, ge=0.0, le=1.0)
    sharpen: float = Field(default=0.0, ge=0.0, le=2.0)
    blur: float = Field(default=0.0, ge=0.0, le=20.0)
    is_grayscale: bool = False


class StyleDefaults(BaseModel):
    creative_direction: str = "best_overall"
    artistic_preset_id: str = "natural"
    edit_mode: str = "montage"  # "single" | "montage" | "auto"
    story_mode: str = "auto"  # "auto" | "chronological" | "storyline" | "thematic" | "teaser_hook"
    pacing: str = "moderate"  # "slow" | "moderate" | "fast" | "very_fast" | "music_driven" | "dynamic"
    mood: str = "cinematic"
    energy: str = "medium"  # "low" | "medium" | "high" | "explosive"
    min_duration_sec: float = 12.0
    max_duration_sec: float = 90.0
    recommended_duration_sec: float = 45.0
    beat_max_sec: float = 10.0
    transition_type: str = "none"  # "none" | "fade" | "dissolve" | "wipeleft" | "slideup" | "fadeblack" | "fadewhite"
    transition_duration_sec: float = 0.0
    audio_mode: str = "original"  # "original" | "music_only" | "music_plus_original" | "ai_voice_plus_music" | "ai_avatar_plus_music"
    preserve_original_audio: bool = True
    music_ducking_enabled: bool = True
    music_ducking_db: float = -12.0
    audio_fade_sec: float = 0.03
    subtitles_enabled: bool = False  # Mandatory default: OFF unless user explicitly opts in
    text_mode: str = "none"  # "none" | "hook_only" | "selected_text" | "full_subtitles"
    # ZE-15.4 Viral layout, pacing & VFX defaults (all optional, default OFF/None)
    layout_template: Optional[str] = None
    cut_density: Optional[str] = None
    recommended_aspect: Optional[str] = None
    vfx_profile: Dict[str, Any] = Field(default_factory=dict)
    color: StyleColorDefaults = Field(default_factory=StyleColorDefaults)


class StyleSpec(BaseModel):
    """Immutable declarative definition of one creative editing style."""

    id: str
    number: int
    name: str
    category: StyleCategory
    description: str
    required_capabilities: List[str] = Field(default_factory=list)
    optional_capabilities: List[str] = Field(default_factory=list)
    required_analysis: List[str] = Field(default_factory=list)
    compatible_modifiers: List[str] = Field(default_factory=list)
    incompatible_styles: List[str] = Field(default_factory=list)
    can_be_modifier: bool = False
    requires_music: bool = False
    requires_tts: bool = False
    requires_avatar: bool = False
    implementation_phase: str = "phase_4"
    supports_multi_source: bool = True
    defaults: StyleDefaults = Field(default_factory=StyleDefaults)
    user_options: List[str] = Field(default_factory=list)


class StyleConflict(BaseModel):
    code: str
    message: str
    style_ids: List[str] = Field(default_factory=list)


class StyleResolutionRequest(BaseModel):
    primary_style_id: str
    modifier_ids: List[str] = Field(default_factory=list)
    overrides: Dict[str, Any] = Field(default_factory=dict)


class ResolvedStyleConfig(BaseModel):
    primary_style_id: str
    primary_style_name: str
    modifier_ids: List[str] = Field(default_factory=list)
    creative_direction: str
    artistic_preset_id: str
    edit_mode: str
    story_mode: str
    pacing: str
    mood: str
    energy: str
    min_duration_sec: float
    max_duration_sec: float
    recommended_duration_sec: float = 45.0
    beat_max_sec: float
    transition_type: str
    transition_duration_sec: float
    audio_mode: str
    preserve_original_audio: bool
    music_ducking_enabled: bool
    music_ducking_db: float
    audio_fade_sec: float
    subtitles_enabled: bool = False
    text_mode: str = "none"
    layout_template: Optional[str] = None
    cut_density: Optional[str] = None
    recommended_aspect: Optional[str] = None
    vfx_profile: Dict[str, Any] = Field(default_factory=dict)
    requires_music: bool = False
    requires_tts: bool = False
    requires_avatar: bool = False
    required_capabilities: List[str] = Field(default_factory=list)
    required_analysis: List[str] = Field(default_factory=list)
    color: StyleColorDefaults = Field(default_factory=StyleColorDefaults)
    warnings: List[str] = Field(default_factory=list)


_COMMON_MODIFIERS = [
    "beat_sync",
    "velocity_edit",
    "cinematic_mood",
    "transition_based",
    "typography_based",
    "sound_design",
]


def _make_style_catalog() -> List[StyleSpec]:
    """Build the authoritative 33-style declarative catalog (25 core + 8 viral presets)."""
    return [
        StyleSpec(
            id="multi_clip_storytelling",
            number=1,
            name="Multi-Clip Storytelling",
            category=StyleCategory.NARRATIVE,
            description="Selects related scenes across a long video and arranges them into a coherent narrative sequence.",
            required_capabilities=["scene_detection", "narrative_graph", "timeline_render"],
            optional_capabilities=["transcription", "music_analysis", "tts"],
            required_analysis=["scenes", "visual_signals"],
            compatible_modifiers=["cinematic_mood", "emotional_montage", "transition_based", "sound_design", "typography_based"],
            incompatible_styles=["moment_highlight"],
            implementation_phase="ZE-4.1",
            defaults=StyleDefaults(
                creative_direction="dramatic",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                story_mode="storyline",
                pacing="moderate",
                mood="dramatic",
                energy="medium",
                beat_max_sec=10.0,
                transition_type="fade",
                transition_duration_sec=0.25,
                audio_fade_sec=0.045,
                color=StyleColorDefaults(contrast=1.06, saturation=1.05, temperature=-0.06),
            ),
            user_options=["theme", "target_duration", "mood", "music", "preserve_original_audio", "text_mode"],
        ),
        StyleSpec(
            id="moment_highlight",
            number=2,
            name="Moment Highlight Edit",
            category=StyleCategory.HIGHLIGHT,
            description="Extracts the single strongest funny, emotional, dramatic, surprising, or informative moment.",
            required_capabilities=["scene_detection", "highlight_ranking", "timeline_render"],
            optional_capabilities=["transcription", "reframing"],
            required_analysis=["scenes"],
            compatible_modifiers=["cinematic_mood", "typography_based", "sound_design"],
            incompatible_styles=["multi_clip_storytelling", "action_compilation"],
            supports_multi_source=False,
            implementation_phase="ZE-4.1",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="natural",
                edit_mode="single",
                story_mode="chronological",
                pacing="moderate",
                mood="natural",
                energy="medium",
                min_duration_sec=10.0,
                max_duration_sec=90.0,
                beat_max_sec=90.0,
                transition_type="none",
                audio_fade_sec=0.025,
            ),
            user_options=["highlight_category", "target_duration", "include_context_padding", "text_mode"],
        ),
        StyleSpec(
            id="action_music_sync",
            number=3,
            name="Action & Music Synchronization Edit",
            category=StyleCategory.ACTION,
            description="Pairs high-impact action clips with musical structure, drops, and selective beat cuts.",
            required_capabilities=["action_detection", "music_analysis", "beat_sync", "timeline_render"],
            optional_capabilities=["velocity", "transitions", "sfx"],
            required_analysis=["scenes", "motion", "visual_signals"],
            compatible_modifiers=["velocity_edit", "beat_sync", "cinematic_mood", "transition_based", "sound_design", "typography_based"],
            incompatible_styles=["transcript_based"],
            requires_music=True,
            implementation_phase="ZE-4.2",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                story_mode="auto",
                pacing="music_driven",
                mood="energetic",
                energy="explosive",
                min_duration_sec=10.0,
                max_duration_sec=60.0,
                recommended_duration_sec=30.0,
                beat_max_sec=4.5,
                transition_type="fade",
                transition_duration_sec=0.12,
                audio_mode="music_plus_original",
                audio_fade_sec=0.02,
                color=StyleColorDefaults(contrast=1.12, saturation=1.15, sharpen=0.5),
            ),
            user_options=["music", "beat_sensitivity", "velocity_intensity", "transition_intensity", "preserve_original_audio"],
        ),
        StyleSpec(
            id="anime_cartoon_action",
            number=4,
            name="Anime & Cartoon Action Edit",
            category=StyleCategory.ACTION,
            description="Series-agnostic animated action profile focusing on fights, transformations, reveals, and beat energy.",
            required_capabilities=["action_detection", "music_analysis", "beat_sync", "timeline_render"],
            optional_capabilities=["entity_tracking", "velocity", "transitions"],
            required_analysis=["scenes", "motion", "visual_signals"],
            compatible_modifiers=["velocity_edit", "beat_sync", "cinematic_mood", "transition_based", "sound_design", "typography_based"],
            incompatible_styles=["transcript_based"],
            requires_music=True,
            implementation_phase="ZE-4.2",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                story_mode="auto",
                pacing="music_driven",
                mood="aggressive",
                energy="explosive",
                min_duration_sec=10.0,
                max_duration_sec=60.0,
                recommended_duration_sec=28.0,
                beat_max_sec=4.2,
                transition_type="fadewhite",
                transition_duration_sec=0.12,
                audio_mode="music_plus_original",
                audio_fade_sec=0.02,
                color=StyleColorDefaults(contrast=1.14, saturation=1.18, sharpen=0.45),
            ),
            user_options=["character_id", "music", "beat_sensitivity", "velocity_intensity", "color_mood"],
        ),
        StyleSpec(
            id="character_edit",
            number=5,
            name="Character Edit",
            category=StyleCategory.CHARACTER,
            description="Highlights one selected character, person, or recurring entity across scenes with manual override support.",
            required_capabilities=["entity_tracking", "scene_detection", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "velocity"],
            required_analysis=["scenes", "characters"],
            compatible_modifiers=_COMMON_MODIFIERS,
            implementation_phase="ZE-4.3",
            defaults=StyleDefaults(
                creative_direction="attitude_edit",
                artistic_preset_id="attitude_sigma",
                edit_mode="montage",
                story_mode="thematic",
                pacing="dynamic",
                mood="dramatic",
                energy="high",
                beat_max_sec=6.0,
                transition_type="fade",
                transition_duration_sec=0.18,
                audio_mode="music_plus_original",
                audio_fade_sec=0.03,
                color=StyleColorDefaults(contrast=1.18, brightness=-0.03, saturation=0.72, sharpen=0.4),
            ),
            user_options=["character_id", "theme", "music", "beat_sensitivity", "text_mode"],
        ),
        StyleSpec(
            id="velocity_edit",
            number=6,
            name="Velocity Edit",
            category=StyleCategory.VISUAL,
            description="Rhythm-driven speed ramps with smooth acceleration and deceleration aligned to motion and beats.",
            required_capabilities=["motion_analysis", "speed_ramping", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "transition_based", "sound_design"],
            can_be_modifier=True,
            implementation_phase="ZE-5.1",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                pacing="music_driven",
                mood="energetic",
                energy="high",
                beat_max_sec=3.0,
                transition_type="fade",
                transition_duration_sec=0.10,
                audio_mode="music_plus_original",
                audio_fade_sec=0.03,
            ),
            user_options=["slow_mo_intensity", "speed_up_intensity", "beat_sensitivity", "music"],
        ),
        StyleSpec(
            id="cinematic_mood",
            number=7,
            name="Cinematic Mood Edit",
            category=StyleCategory.VISUAL,
            description="Atmospheric color grading, contrast, lighting balance, and smooth pacing for a cohesive cinematic mood.",
            required_capabilities=["color_grading", "scene_detection", "timeline_render"],
            optional_capabilities=["music_analysis", "transitions"],
            required_analysis=["scenes"],
            compatible_modifiers=["beat_sync", "velocity_edit", "transition_based", "sound_design", "typography_based"],
            can_be_modifier=True,
            implementation_phase="ZE-5.2",
            defaults=StyleDefaults(
                creative_direction="dramatic",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                pacing="slow",
                mood="cinematic",
                energy="medium",
                beat_max_sec=9.0,
                transition_type="dissolve",
                transition_duration_sec=0.35,
                audio_fade_sec=0.05,
                color=StyleColorDefaults(contrast=1.08, saturation=1.06, temperature=-0.12, vignette=0.25),
            ),
            user_options=["mood_preset", "color_intensity", "music", "pacing"],
        ),
        StyleSpec(
            id="action_compilation",
            number=8,
            name="Action Compilation Edit",
            category=StyleCategory.ACTION,
            description="Combines diverse, non-duplicate high-impact action moments ordered for sustained visual energy.",
            required_capabilities=["action_detection", "highlight_ranking", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "velocity"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=_COMMON_MODIFIERS,
            incompatible_styles=["moment_highlight"],
            implementation_phase="ZE-4.2",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                pacing="fast",
                mood="energetic",
                energy="explosive",
                beat_max_sec=4.8,
                transition_type="fade",
                transition_duration_sec=0.10,
                audio_fade_sec=0.02,
                color=StyleColorDefaults(contrast=1.12, saturation=1.14, sharpen=0.45),
            ),
            user_options=["target_duration", "music", "pacing", "preserve_original_audio"],
        ),
        StyleSpec(
            id="beat_sync",
            number=9,
            name="Beat-Sync Edit",
            category=StyleCategory.MUSIC,
            description="Synchronizes cuts, transitions, and visual accents to detected musical beats and downbeats.",
            required_capabilities=["music_analysis", "beat_sync", "timeline_render"],
            optional_capabilities=["velocity", "transitions"],
            required_analysis=["scenes"],
            compatible_modifiers=["velocity_edit", "cinematic_mood", "transition_based", "sound_design", "typography_based"],
            can_be_modifier=True,
            requires_music=True,
            implementation_phase="ZE-4.4",
            defaults=StyleDefaults(
                creative_direction="viral_punchy",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                pacing="music_driven",
                mood="energetic",
                energy="high",
                beat_max_sec=4.0,
                transition_type="fade",
                transition_duration_sec=0.10,
                audio_mode="music_only",
                preserve_original_audio=False,
                audio_fade_sec=0.02,
            ),
            user_options=["music", "beat_sensitivity", "cut_density", "transition_type"],
        ),
        StyleSpec(
            id="emotional_montage",
            number=10,
            name="Emotional Montage",
            category=StyleCategory.NARRATIVE,
            description="Builds an emotionally coherent sequence matching sadness, hope, love, friendship, loss, or triumph.",
            required_capabilities=["emotion_estimation", "narrative_graph", "timeline_render"],
            optional_capabilities=["music_analysis", "transcription"],
            required_analysis=["scenes", "visual_signals"],
            compatible_modifiers=["cinematic_mood", "transition_based", "sound_design", "typography_based"],
            can_be_modifier=True,
            implementation_phase="ZE-5.2",
            defaults=StyleDefaults(
                creative_direction="emotional_sad",
                artistic_preset_id="emotional_sad",
                edit_mode="montage",
                story_mode="thematic",
                pacing="slow",
                mood="emotional",
                energy="low",
                beat_max_sec=10.5,
                transition_type="dissolve",
                transition_duration_sec=0.40,
                audio_mode="music_plus_original",
                audio_fade_sec=0.075,
                color=StyleColorDefaults(contrast=1.05, brightness=-0.04, saturation=0.68, vignette=0.20),
            ),
            user_options=["emotion_theme", "music", "preserve_original_audio", "text_mode"],
        ),
        StyleSpec(
            id="typography_based",
            number=11,
            name="Typography-Based Edit",
            category=StyleCategory.VISUAL,
            description="Enhances selected moments with carefully timed animated hook text or statement overlays.",
            required_capabilities=["text_overlay", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync"],
            required_analysis=["scenes"],
            compatible_modifiers=_COMMON_MODIFIERS,
            can_be_modifier=True,
            implementation_phase="ZE-5.4",
            defaults=StyleDefaults(
                creative_direction="viral_punchy",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                pacing="moderate",
                mood="dramatic",
                energy="medium",
                beat_max_sec=7.0,
                text_mode="hook_only",
                subtitles_enabled=False,
            ),
            user_options=["hook_text", "closing_text", "font_style", "placement"],
        ),
        StyleSpec(
            id="transcript_based",
            number=12,
            name="Transcript-Based Edit",
            category=StyleCategory.DIALOGUE,
            description="Builds Shorts from complete, meaningful spoken sentences while removing unnecessary dead pauses.",
            required_capabilities=["transcription", "speech_segmentation", "timeline_render"],
            optional_capabilities=["reframing", "tts"],
            required_analysis=["transcript", "scenes"],
            compatible_modifiers=["cinematic_mood", "typography_based", "sound_design"],
            incompatible_styles=["action_music_sync", "anime_cartoon_action"],
            implementation_phase="ZE-6.1",
            defaults=StyleDefaults(
                creative_direction="engaging_dialogue",
                artistic_preset_id="natural",
                edit_mode="montage",
                story_mode="chronological",
                pacing="moderate",
                mood="natural",
                energy="medium",
                beat_max_sec=18.0,
                transition_type="none",
                audio_mode="original",
                preserve_original_audio=True,
                subtitles_enabled=False,
                text_mode="none",
            ),
            user_options=["topic_filter", "trim_silence", "subtitles_enabled"],
        ),
        StyleSpec(
            id="ai_voice_commentary",
            number=13,
            name="AI Voice Commentary",
            category=StyleCategory.VOICE_AI,
            description="Pairs generated, editable narration with selected clips, background music ducking, and optional original audio.",
            required_capabilities=["tts", "script_generation", "audio_ducking", "timeline_render"],
            optional_capabilities=["music_analysis", "transcription"],
            required_analysis=["scenes"],
            compatible_modifiers=["cinematic_mood", "transition_based", "typography_based", "sound_design"],
            requires_tts=True,
            implementation_phase="ZE-7.1",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="natural",
                edit_mode="montage",
                story_mode="storyline",
                pacing="moderate",
                mood="storytelling",
                energy="medium",
                beat_max_sec=12.0,
                audio_mode="ai_voice_plus_music",
                preserve_original_audio=True,
                music_ducking_enabled=True,
                subtitles_enabled=False,
            ),
            user_options=["script", "voice_id", "speaking_rate", "delivery_style", "source_audio_volume", "music", "subtitles_enabled"],
        ),
        StyleSpec(
            id="ai_avatar_presenter",
            number=14,
            name="AI Avatar Presenter / Face Commentary",
            category=StyleCategory.VOICE_AI,
            description="Adds an optional original synthetic virtual presenter (PiP, corner, or full-screen intro) synced to AI narration.",
            required_capabilities=["avatar_presenter", "tts", "script_generation", "timeline_render"],
            optional_capabilities=["music_analysis"],
            required_analysis=["scenes"],
            compatible_modifiers=["cinematic_mood", "typography_based"],
            requires_tts=True,
            requires_avatar=True,
            implementation_phase="ZE-7.2",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="natural",
                edit_mode="montage",
                story_mode="storyline",
                pacing="moderate",
                mood="conversational",
                energy="medium",
                audio_mode="ai_avatar_plus_music",
                preserve_original_audio=True,
                music_ducking_enabled=True,
                subtitles_enabled=False,
            ),
            user_options=["avatar_enabled", "presenter_id", "layout", "script", "voice_id", "source_audio_volume", "background"],
        ),
        StyleSpec(
            id="parallel_comparison",
            number=15,
            name="Parallel Cut / Comparison Edit",
            category=StyleCategory.VISUAL,
            description="Compares two or more related scenes side-by-side, split-screen, PiP, or sequentially.",
            required_capabilities=["compositing", "scene_detection", "timeline_render"],
            optional_capabilities=["typography", "music_analysis"],
            required_analysis=["scenes"],
            compatible_modifiers=["cinematic_mood", "typography_based", "sound_design"],
            implementation_phase="ZE-5.4",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="natural",
                edit_mode="montage",
                pacing="moderate",
                mood="dramatic",
                energy="medium",
                beat_max_sec=10.0,
                transition_type="fade",
                transition_duration_sec=0.20,
            ),
            user_options=["layout_mode", "labels", "music"],
        ),
        StyleSpec(
            id="transition_based",
            number=16,
            name="Transition-Based Edit",
            category=StyleCategory.VISUAL,
            description="Connects compatible scenes with motion-aware zoom, wipe, flash, blur, or match-cut transitions.",
            required_capabilities=["transitions", "motion_continuity", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=["beat_sync", "velocity_edit", "cinematic_mood", "sound_design"],
            can_be_modifier=True,
            implementation_phase="ZE-5.3",
            defaults=StyleDefaults(
                creative_direction="viral_punchy",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                pacing="dynamic",
                mood="energetic",
                energy="high",
                beat_max_sec=5.5,
                transition_type="wipeleft",
                transition_duration_sec=0.25,
            ),
            user_options=["transition_pack", "transition_intensity", "match_cut_enabled"],
        ),
        StyleSpec(
            id="sound_design",
            number=17,
            name="Sound Design Edit",
            category=StyleCategory.MUSIC,
            description="Layers optional impacts, whooshes, risers, booms, and dramatic silences at key visual moments.",
            required_capabilities=["sfx_mixing", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync"],
            required_analysis=["scenes", "audio_energy"],
            compatible_modifiers=_COMMON_MODIFIERS,
            can_be_modifier=True,
            implementation_phase="ZE-5.4",
            defaults=StyleDefaults(
                creative_direction="dramatic",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                pacing="dynamic",
                mood="suspenseful",
                energy="high",
                beat_max_sec=6.5,
                audio_mode="music_plus_original",
                audio_fade_sec=0.03,
            ),
            user_options=["sfx_intensity", "sfx_pack", "music"],
        ),
        StyleSpec(
            id="music_driven_montage",
            number=18,
            name="Music-Driven Visual Montage",
            category=StyleCategory.MUSIC,
            description="Uses the full music track's intro, build-up, drop, breakdown, and outro to structure clip selection and pacing.",
            required_capabilities=["music_analysis", "section_matching", "timeline_render"],
            optional_capabilities=["velocity", "transitions", "color_grading"],
            required_analysis=["scenes", "motion", "visual_signals"],
            compatible_modifiers=["velocity_edit", "cinematic_mood", "transition_based", "sound_design"],
            requires_music=True,
            implementation_phase="ZE-4.4",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                pacing="music_driven",
                mood="cinematic",
                energy="high",
                beat_max_sec=6.0,
                transition_type="dissolve",
                transition_duration_sec=0.20,
                audio_mode="music_only",
                preserve_original_audio=False,
            ),
            user_options=["music", "music_segment", "pacing_curve", "color_mood"],
        ),
        StyleSpec(
            id="trailer_teaser",
            number=19,
            name="Trailer / Teaser Edit",
            category=StyleCategory.NARRATIVE,
            description="Builds an opening hook, rising tension, climax burst, and dramatic reveal without spoiling everything.",
            required_capabilities=["narrative_graph", "scene_detection", "timeline_render"],
            optional_capabilities=["music_analysis", "sfx_mixing", "typography"],
            required_analysis=["scenes", "visual_signals"],
            compatible_modifiers=["cinematic_mood", "sound_design", "typography_based", "transition_based"],
            implementation_phase="ZE-5.4",
            defaults=StyleDefaults(
                creative_direction="dramatic",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                story_mode="teaser_hook",
                pacing="dynamic",
                mood="suspenseful",
                energy="high",
                beat_max_sec=6.0,
                transition_type="fadeblack",
                transition_duration_sec=0.25,
                audio_mode="music_plus_original",
                audio_fade_sec=0.04,
            ),
            user_options=["spoiler_guard", "hook_text", "music", "sfx_intensity"],
        ),
        StyleSpec(
            id="comedy_meme",
            number=20,
            name="Comedy / Meme Edit",
            category=StyleCategory.CONTENT,
            description="Finds humorous moments while preserving setup-to-punchline timing with optional SFX or short text.",
            required_capabilities=["highlight_ranking", "transcription", "timeline_render"],
            optional_capabilities=["sfx_mixing", "typography"],
            required_analysis=["scenes", "transcript"],
            compatible_modifiers=["sound_design", "typography_based", "transition_based"],
            implementation_phase="ZE-6.2",
            defaults=StyleDefaults(
                creative_direction="humorous",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                story_mode="chronological",
                pacing="fast",
                mood="funny",
                energy="high",
                beat_max_sec=12.0,
                audio_mode="original",
                preserve_original_audio=True,
                subtitles_enabled=False,
            ),
            user_options=["preserve_setup_sec", "sfx_intensity", "hook_text"],
        ),
        StyleSpec(
            id="educational_explainer",
            number=21,
            name="Educational / Explainer Edit",
            category=StyleCategory.CONTENT,
            description="Extracts complete, clear explanatory segments in logical order with optional intro narration.",
            required_capabilities=["transcription", "speech_segmentation", "timeline_render"],
            optional_capabilities=["tts", "typography"],
            required_analysis=["transcript", "scenes"],
            compatible_modifiers=["typography_based", "cinematic_mood"],
            implementation_phase="ZE-6.1",
            defaults=StyleDefaults(
                creative_direction="educational",
                artistic_preset_id="natural",
                edit_mode="montage",
                story_mode="chronological",
                pacing="moderate",
                mood="informative",
                energy="medium",
                beat_max_sec=20.0,
                audio_mode="original",
                preserve_original_audio=True,
                subtitles_enabled=False,
            ),
            user_options=["topic_filter", "target_duration", "subtitles_enabled"],
        ),
        StyleSpec(
            id="sports_highlight",
            number=22,
            name="Sports Highlight Edit",
            category=StyleCategory.CONTENT,
            description="Sport-agnostic highlight reel capturing peak motion plays, scores, saves, and celebrations.",
            required_capabilities=["action_detection", "motion_analysis", "timeline_render"],
            optional_capabilities=["music_analysis", "velocity", "beat_sync"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=_COMMON_MODIFIERS,
            implementation_phase="ZE-6.2",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                pacing="fast",
                mood="energetic",
                energy="explosive",
                beat_max_sec=6.0,
                transition_type="fade",
                transition_duration_sec=0.12,
                audio_mode="music_plus_original",
            ),
            user_options=["music", "slow_mo_on_peak", "target_duration"],
        ),
        StyleSpec(
            id="gaming_montage",
            number=23,
            name="Gaming Montage",
            category=StyleCategory.CONTENT,
            description="Game-agnostic high-intensity gameplay highlights paired with beat energy and optional SFX.",
            required_capabilities=["action_detection", "motion_analysis", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "velocity", "sfx_mixing"],
            required_analysis=["scenes", "motion", "audio_energy"],
            compatible_modifiers=_COMMON_MODIFIERS,
            implementation_phase="ZE-6.2",
            defaults=StyleDefaults(
                creative_direction="viral_punchy",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                pacing="very_fast",
                mood="aggressive",
                energy="explosive",
                beat_max_sec=4.5,
                transition_type="fade",
                transition_duration_sec=0.10,
                audio_mode="music_plus_original",
            ),
            user_options=["music", "beat_sensitivity", "sfx_intensity"],
        ),
        StyleSpec(
            id="travel_aesthetic",
            number=24,
            name="Travel / Aesthetic Montage",
            category=StyleCategory.CONTENT,
            description="Scenic, location-driven visual flow with smooth transitions and cohesive warm or soft grading.",
            required_capabilities=["scene_detection", "color_grading", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync"],
            required_analysis=["scenes", "visual_signals"],
            compatible_modifiers=["cinematic_mood", "beat_sync", "transition_based", "typography_based"],
            implementation_phase="ZE-6.2",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                pacing="slow",
                mood="aesthetic",
                energy="low",
                beat_max_sec=8.0,
                transition_type="dissolve",
                transition_duration_sec=0.40,
                audio_mode="music_only",
                preserve_original_audio=False,
                color=StyleColorDefaults(contrast=1.06, saturation=1.12, temperature=0.08),
            ),
            user_options=["mood_preset", "music", "pacing"],
        ),
        StyleSpec(
            id="custom_prompt_edit",
            number=25,
            name="Custom Prompt-Driven Edit",
            category=StyleCategory.CUSTOM,
            description="Converts a natural-language creative instruction into a structured, editable timeline plan.",
            required_capabilities=["prompt_planning", "timeline_render"],
            optional_capabilities=["scene_detection", "music_analysis", "entity_tracking", "tts"],
            required_analysis=["scenes"],
            compatible_modifiers=_COMMON_MODIFIERS,
            implementation_phase="ZE-8.1",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="natural",
                edit_mode="auto",
                story_mode="auto",
                pacing="dynamic",
                mood="custom",
                energy="medium",
                beat_max_sec=10.0,
                subtitles_enabled=False,
                text_mode="none",
            ),
            user_options=["prompt", "music", "target_duration", "preserve_original_audio"],
        ),
        # ------------------------------------------------------------------
        # ZE-15.4 — 8 Data-Backed Viral Style Presets (#26–#33)
        # ------------------------------------------------------------------
        StyleSpec(
            id="aura_sigma_freeze",
            number=26,
            name="Aura Sigma Freeze Edit",
            category=StyleCategory.CHARACTER,
            description="Sub-second high-bass aura cuts ending on a desaturated B&W freeze-frame with optional icon/label slot.",
            required_capabilities=["scene_detection", "action_detection", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "entity_tracking", "typography"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "typography_based", "sound_design"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="attitude_edit",
                artistic_preset_id="attitude_sigma",
                edit_mode="montage",
                story_mode="thematic",
                pacing="very_fast",
                mood="aggressive",
                energy="explosive",
                min_duration_sec=8.0,
                max_duration_sec=45.0,
                recommended_duration_sec=16.0,
                beat_max_sec=0.85,
                transition_type="none",
                transition_duration_sec=0.0,
                audio_mode="music_only",
                preserve_original_audio=False,
                audio_fade_sec=0.015,
                subtitles_enabled=False,
                text_mode="hook_only",
                cut_density="micro",
                recommended_aspect="1:1",
                vfx_profile={
                    "shake_intensity": 0.55,
                    "shake_duration_sec": 0.22,
                    "impact_flash_duration_sec": 0.08,
                    "impact_flash_mode": "white",
                    "glow_intensity": 0.25,
                    "bw_freeze_hold_sec": 1.2,
                },
                color=StyleColorDefaults(contrast=1.22, brightness=-0.04, saturation=0.82, sharpen=0.55, vignette=0.20),
            ),
            user_options=["character_id", "music", "hook_text", "layout_template", "target_duration"],
        ),
        StyleSpec(
            id="sfx_amv_flash",
            number=27,
            name="SFX AMV Flash Edit",
            category=StyleCategory.ACTION,
            description="Ultra-fast 0.4s beat-locked action cuts with white/negate impact flashes, RGB split, shake, and auto SFX hits.",
            required_capabilities=["action_detection", "sfx_mixing", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "velocity"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "sound_design", "typography_based"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                pacing="very_fast",
                mood="explosive",
                energy="explosive",
                min_duration_sec=6.0,
                max_duration_sec=45.0,
                recommended_duration_sec=14.0,
                beat_max_sec=0.60,
                transition_type="none",
                transition_duration_sec=0.0,
                audio_mode="music_plus_original",
                preserve_original_audio=True,
                audio_fade_sec=0.015,
                subtitles_enabled=False,
                text_mode="none",
                cut_density="micro",
                recommended_aspect="9:16",
                vfx_profile={
                    "shake_intensity": 0.55,
                    "shake_duration_sec": 0.18,
                    "impact_flash_duration_sec": 0.09,
                    "impact_flash_mode": "white",
                    "rgb_split_px": 5,
                    "rgb_split_duration_sec": 0.18,
                    "whip_blur_intensity": 0.45,
                    "whip_blur_duration_sec": 0.12,
                },
                color=StyleColorDefaults(contrast=1.18, saturation=1.22, sharpen=0.60),
            ),
            user_options=["music", "sfx_intensity", "beat_sensitivity", "layout_template", "target_duration"],
        ),
        StyleSpec(
            id="vs_crossover_blur",
            number=28,
            name="VS Crossover Blur-Stack",
            category=StyleCategory.VISUAL,
            description="3-zone blurred-background stack with bold A VS B title banner and alternating high-impact clash cuts.",
            required_capabilities=["compositing", "action_detection", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "entity_tracking", "typography"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "sound_design", "typography_based"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="action_motion",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                pacing="very_fast",
                mood="aggressive",
                energy="explosive",
                min_duration_sec=10.0,
                max_duration_sec=60.0,
                recommended_duration_sec=28.0,
                beat_max_sec=0.75,
                transition_type="none",
                transition_duration_sec=0.0,
                audio_mode="music_only",
                preserve_original_audio=False,
                audio_fade_sec=0.015,
                subtitles_enabled=False,
                text_mode="hook_only",
                layout_template="blur_stack_vs",
                cut_density="micro",
                recommended_aspect="9:16",
                vfx_profile={
                    "shake_intensity": 0.60,
                    "shake_duration_sec": 0.22,
                    "impact_flash_duration_sec": 0.08,
                    "impact_flash_mode": "negate",
                    "rgb_split_px": 4,
                    "rgb_split_duration_sec": 0.16,
                },
                color=StyleColorDefaults(contrast=1.16, saturation=1.18, sharpen=0.50),
            ),
            user_options=["character_id", "opponent_character_key", "hook_text", "music", "target_duration"],
        ),
        StyleSpec(
            id="season_round_progression",
            number=29,
            name="Season / Round Progression",
            category=StyleCategory.VISUAL,
            description="1:1 square progression showcase dividing footage into ROUND/SEASON 1–3 chapters with a bold WIN verdict label.",
            required_capabilities=["scene_detection", "text_overlay", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "typography"],
            required_analysis=["scenes"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "sound_design", "typography_based"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="viral_punchy",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                story_mode="chronological",
                pacing="fast",
                mood="energetic",
                energy="high",
                min_duration_sec=10.0,
                max_duration_sec=60.0,
                recommended_duration_sec=22.0,
                beat_max_sec=1.50,
                transition_type="fade",
                transition_duration_sec=0.10,
                audio_mode="music_only",
                preserve_original_audio=False,
                audio_fade_sec=0.02,
                subtitles_enabled=False,
                text_mode="selected_text",
                layout_template="square_1x1",
                cut_density="high",
                recommended_aspect="1:1",
                vfx_profile={
                    "shake_intensity": 0.45,
                    "shake_duration_sec": 0.20,
                    "impact_flash_duration_sec": 0.07,
                    "impact_flash_mode": "white",
                },
                color=StyleColorDefaults(contrast=1.14, saturation=1.16, sharpen=0.45),
            ),
            user_options=["theme", "hook_text", "closing_text", "music", "layout_template", "target_duration"],
        ),
        StyleSpec(
            id="split_commentary_presenter",
            number=30,
            name="50/50 Split B-Roll + Presenter",
            category=StyleCategory.VOICE_AI,
            description="Full-frame curated B-roll with a compact corner studio host (default) or optional 50/50 split and ducked music.",
            required_capabilities=["avatar_presenter", "tts", "script_generation", "compositing", "timeline_render"],
            optional_capabilities=["music_analysis"],
            required_analysis=["scenes"],
            compatible_modifiers=["cinematic_mood", "typography_based"],
            requires_tts=True,
            requires_avatar=True,
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="natural",
                edit_mode="montage",
                story_mode="storyline",
                pacing="fast",
                mood="conversational",
                energy="medium",
                min_duration_sec=12.0,
                max_duration_sec=75.0,
                recommended_duration_sec=35.0,
                beat_max_sec=3.0,
                audio_mode="ai_avatar_plus_music",
                preserve_original_audio=True,
                music_ducking_enabled=True,
                subtitles_enabled=False,
                text_mode="none",
                layout_template=None,
                recommended_aspect="9:16",
            ),
            user_options=["avatar_enabled", "presenter_id", "layout", "script", "voice_id", "source_audio_volume", "music", "target_duration"],
        ),
        StyleSpec(
            id="meme_card_comedy",
            number=31,
            name="Branded Meme-Card Comedy",
            category=StyleCategory.CONTENT,
            description="Dark card plate over blurred backdrop framing setup-to-punchline comedy with a B&W freeze punchline ending.",
            required_capabilities=["compositing", "highlight_ranking", "timeline_render"],
            optional_capabilities=["sfx_mixing", "typography"],
            required_analysis=["scenes"],
            compatible_modifiers=["sound_design", "typography_based"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="humorous",
                artistic_preset_id="viral_punch",
                edit_mode="montage",
                story_mode="chronological",
                pacing="fast",
                mood="funny",
                energy="high",
                min_duration_sec=8.0,
                max_duration_sec=45.0,
                recommended_duration_sec=15.0,
                beat_max_sec=6.0,
                audio_mode="original",
                preserve_original_audio=True,
                subtitles_enabled=False,
                text_mode="hook_only",
                layout_template="meme_card",
                recommended_aspect="9:16",
                vfx_profile={
                    "bw_freeze_hold_sec": 1.1,
                },
            ),
            user_options=["hook_text", "preserve_setup_sec", "sfx_intensity", "target_duration"],
        ),
        StyleSpec(
            id="twixtor_scenic_aesthetic",
            number=32,
            name="Twixtor Scenic Aesthetic (90°)",
            category=StyleCategory.VISUAL,
            description="0.55s beat-locked scenic cuts with optional 90° vertical rotation, soft highlight glow, and CPU-gated peak slow-mo.",
            required_capabilities=["scene_detection", "color_grading", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync"],
            required_analysis=["scenes", "visual_signals"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "typography_based"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="best_overall",
                artistic_preset_id="cinematic_teal",
                edit_mode="montage",
                pacing="music_driven",
                mood="aesthetic",
                energy="medium",
                min_duration_sec=6.0,
                max_duration_sec=40.0,
                recommended_duration_sec=12.0,
                beat_max_sec=0.70,
                transition_type="none",
                transition_duration_sec=0.0,
                audio_mode="music_only",
                preserve_original_audio=False,
                audio_fade_sec=0.025,
                subtitles_enabled=False,
                text_mode="none",
                layout_template="rotate_90_scenic",
                cut_density="micro",
                recommended_aspect="9:16",
                vfx_profile={
                    "glow_intensity": 0.55,
                    "smooth_slowmo": True,
                },
                color=StyleColorDefaults(contrast=1.10, saturation=1.22, temperature=0.06, vignette=0.18, sharpen=0.35),
            ),
            user_options=["music", "layout_template", "mood_preset", "target_duration"],
        ),
        StyleSpec(
            id="two_phase_narrative_drop",
            number=33,
            name="Two-Phase Narrative → Drop",
            category=StyleCategory.NARRATIVE,
            description="Opens with letterboxed dialogue/setup framing, then explodes into full-bleed sub-second beat-drop montage cuts.",
            required_capabilities=["scene_detection", "action_detection", "compositing", "timeline_render"],
            optional_capabilities=["music_analysis", "beat_sync", "sfx_mixing", "typography"],
            required_analysis=["scenes", "motion"],
            compatible_modifiers=["beat_sync", "cinematic_mood", "sound_design", "typography_based"],
            implementation_phase="ZE-15.4",
            defaults=StyleDefaults(
                creative_direction="dramatic",
                artistic_preset_id="action_fight",
                edit_mode="montage",
                story_mode="storyline",
                pacing="dynamic",
                mood="dramatic",
                energy="explosive",
                min_duration_sec=12.0,
                max_duration_sec=75.0,
                recommended_duration_sec=32.0,
                beat_max_sec=0.75,
                transition_type="none",
                transition_duration_sec=0.0,
                audio_mode="music_plus_original",
                preserve_original_audio=True,
                audio_fade_sec=0.02,
                subtitles_enabled=False,
                text_mode="hook_only",
                cut_density="micro",
                recommended_aspect="9:16",
                vfx_profile={
                    "shake_intensity": 0.65,
                    "shake_duration_sec": 0.22,
                    "impact_flash_duration_sec": 0.09,
                    "impact_flash_mode": "white",
                    "rgb_split_px": 5,
                    "rgb_split_duration_sec": 0.16,
                    "whip_blur_intensity": 0.40,
                    "whip_blur_duration_sec": 0.12,
                },
                color=StyleColorDefaults(contrast=1.16, saturation=1.14, sharpen=0.45),
            ),
            user_options=["music", "hook_text", "preserve_original_audio", "target_duration"],
        ),
    ]


_CATALOG_LIST: List[StyleSpec] = _make_style_catalog()
_CATALOG_BY_ID: Dict[str, StyleSpec] = {s.id: s for s in _CATALOG_LIST}


class StyleRegistry:
    """Authoritative registry and compatibility resolver for ZEZEdit editing styles."""

    def list_styles(
        self,
        category: Optional[str] = None,
        modifiers_only: bool = False,
    ) -> List[StyleSpec]:
        styles = _CATALOG_LIST
        if category:
            cat_norm = category.strip().lower()
            styles = [s for s in styles if s.category.value == cat_norm]
        if modifiers_only:
            styles = [s for s in styles if s.can_be_modifier]
        return list(styles)

    def get_style(self, style_id: str) -> StyleSpec:
        norm = (style_id or "").strip().lower()
        spec = _CATALOG_BY_ID.get(norm)
        if not spec:
            raise NotFoundError(
                f"Editing style '{style_id}' not found in registry.",
                details={"available_count": len(_CATALOG_LIST)},
            )
        return spec

    def check_compatibility(
        self,
        primary_style_id: str,
        modifier_ids: List[str],
    ) -> Tuple[List[StyleConflict], List[str]]:
        """Validate primary + modifier stacking without silently ignoring conflicts."""
        primary = self.get_style(primary_style_id)
        conflicts: List[StyleConflict] = []
        warnings: List[str] = []
        seen: set[str] = {primary.id}

        for raw_mod in modifier_ids:
            mod_id = (raw_mod or "").strip().lower()
            if not mod_id:
                continue
            if mod_id in seen:
                warnings.append(f"Duplicate modifier '{mod_id}' ignored.")
                continue
            mod = _CATALOG_BY_ID.get(mod_id)
            if not mod:
                conflicts.append(
                    StyleConflict(
                        code="UNKNOWN_MODIFIER",
                        message=f"Unknown style modifier '{mod_id}'.",
                        style_ids=[primary.id, mod_id],
                    )
                )
                continue
            if not mod.can_be_modifier:
                conflicts.append(
                    StyleConflict(
                        code="NOT_A_MODIFIER",
                        message=f"Style '{mod.name}' ({mod.id}) cannot be stacked as a modifier.",
                        style_ids=[primary.id, mod.id],
                    )
                )
                continue
            if mod.id in primary.incompatible_styles or primary.id in mod.incompatible_styles:
                conflicts.append(
                    StyleConflict(
                        code="INCOMPATIBLE_STYLE_COMBINATION",
                        message=f"Style '{primary.name}' is incompatible with '{mod.name}'.",
                        style_ids=[primary.id, mod.id],
                    )
                )
                continue
            if primary.compatible_modifiers and mod.id not in primary.compatible_modifiers:
                conflicts.append(
                    StyleConflict(
                        code="MODIFIER_NOT_COMPATIBLE",
                        message=f"Modifier '{mod.name}' is not declared compatible with '{primary.name}'.",
                        style_ids=[primary.id, mod.id],
                    )
                )
                continue
            seen.add(mod.id)

        return conflicts, warnings

    def resolve(self, request: StyleResolutionRequest) -> ResolvedStyleConfig:
        """Resolve primary style + compatible modifiers + explicit user overrides."""
        primary = self.get_style(request.primary_style_id)
        conflicts, warnings = self.check_compatibility(primary.id, request.modifier_ids)
        if conflicts:
            raise ValidationError(
                conflicts[0].message,
                details={"conflicts": [c.model_dump() for c in conflicts]},
            )

        dedup_mods: List[str] = []
        for raw in request.modifier_ids:
            mid = (raw or "").strip().lower()
            if mid and mid != primary.id and mid not in dedup_mods:
                dedup_mods.append(mid)

        d = primary.defaults.model_copy(deep=True)
        color = d.color.model_copy(deep=True)
        requires_music = primary.requires_music
        requires_tts = primary.requires_tts
        requires_avatar = primary.requires_avatar
        req_caps = list(primary.required_capabilities)
        req_analysis = list(primary.required_analysis)

        # Merge compatible modifier contributions cleanly
        for mid in dedup_mods:
            mod = _CATALOG_BY_ID[mid]
            requires_music = requires_music or mod.requires_music
            requires_tts = requires_tts or mod.requires_tts
            requires_avatar = requires_avatar or mod.requires_avatar
            for c in mod.required_capabilities:
                if c not in req_caps:
                    req_caps.append(c)
            for a in mod.required_analysis:
                if a not in req_analysis:
                    req_analysis.append(a)
            if mid == "cinematic_mood":
                color = mod.defaults.color.model_copy(deep=True)
                d.artistic_preset_id = mod.defaults.artistic_preset_id
            elif mid == "transition_based" and d.transition_type == "none":
                d.transition_type = mod.defaults.transition_type
                d.transition_duration_sec = mod.defaults.transition_duration_sec
            elif mid == "beat_sync":
                d.pacing = "music_driven"
                d.beat_max_sec = min(d.beat_max_sec, mod.defaults.beat_max_sec)
            elif mid == "typography_based" and d.text_mode == "none":
                d.text_mode = "hook_only"
            elif mid == "sound_design" and d.audio_mode == "original":
                d.audio_mode = "music_plus_original"

        # Apply explicit user overrides (subtitles remain False unless explicitly True)
        ov = request.overrides or {}
        if ov.get("artistic_preset_id") in ARTISTIC_STYLE_PRESETS:
            d.artistic_preset_id = str(ov["artistic_preset_id"])
        for field_name in (
            "creative_direction",
            "edit_mode",
            "story_mode",
            "pacing",
            "mood",
            "energy",
            "transition_type",
            "audio_mode",
            "text_mode",
        ):
            if field_name in ov and ov[field_name] is not None:
                setattr(d, field_name, str(ov[field_name]))

        for num_field in (
            "min_duration_sec",
            "max_duration_sec",
            "recommended_duration_sec",
            "beat_max_sec",
            "transition_duration_sec",
            "music_ducking_db",
            "audio_fade_sec",
        ):
            if num_field in ov and ov[num_field] is not None:
                setattr(d, num_field, float(ov[num_field]))

        for opt_field in ("layout_template", "cut_density", "recommended_aspect"):
            if opt_field in ov and ov[opt_field] is not None:
                setattr(d, opt_field, str(ov[opt_field]))

        if "preserve_original_audio" in ov and ov["preserve_original_audio"] is not None:
            d.preserve_original_audio = bool(ov["preserve_original_audio"])
        if "music_ducking_enabled" in ov and ov["music_ducking_enabled"] is not None:
            d.music_ducking_enabled = bool(ov["music_ducking_enabled"])
        if "subtitles_enabled" in ov and ov["subtitles_enabled"] is not None:
            d.subtitles_enabled = bool(ov["subtitles_enabled"])
        if d.min_duration_sec > d.max_duration_sec:
            raise ValidationError("min_duration_sec cannot exceed max_duration_sec.")

        return ResolvedStyleConfig(
            primary_style_id=primary.id,
            primary_style_name=primary.name,
            modifier_ids=dedup_mods,
            creative_direction=d.creative_direction,
            artistic_preset_id=d.artistic_preset_id,
            edit_mode=d.edit_mode,
            story_mode=d.story_mode,
            pacing=d.pacing,
            mood=d.mood,
            energy=d.energy,
            min_duration_sec=d.min_duration_sec,
            max_duration_sec=d.max_duration_sec,
            recommended_duration_sec=d.recommended_duration_sec,
            beat_max_sec=d.beat_max_sec,
            transition_type=d.transition_type,
            transition_duration_sec=d.transition_duration_sec,
            audio_mode=d.audio_mode,
            preserve_original_audio=d.preserve_original_audio,
            music_ducking_enabled=d.music_ducking_enabled,
            music_ducking_db=d.music_ducking_db,
            audio_fade_sec=d.audio_fade_sec,
            subtitles_enabled=d.subtitles_enabled,
            text_mode=d.text_mode,
            layout_template=d.layout_template,
            cut_density=d.cut_density,
            recommended_aspect=d.recommended_aspect,
            vfx_profile=dict(d.vfx_profile or {}),
            requires_music=requires_music,
            requires_tts=requires_tts,
            requires_avatar=requires_avatar,
            required_capabilities=req_caps,
            required_analysis=req_analysis,
            color=color,
            warnings=warnings,
        )


def get_style_registry() -> StyleRegistry:
    return StyleRegistry()
