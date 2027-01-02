"""Pydantic data models and schemas for Timeline, Tracks, Clips, Commands, and AI Assistant."""

from __future__ import annotations

import math
import uuid
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, computed_field, field_validator, model_validator

MIN_SUBTITLE_FONT_SIZE = 12
MAX_SUBTITLE_FONT_SIZE = 72
DEFAULT_SUBTITLE_FONT_SIZE = 48


def clamp_font_size(
    size: Any,
    min_size: int = MIN_SUBTITLE_FONT_SIZE,
    max_size: int = MAX_SUBTITLE_FONT_SIZE,
    default: int = DEFAULT_SUBTITLE_FONT_SIZE,
) -> int:
    """Validate and clamp subtitle font size within safe bounds [min_size, max_size]."""
    if size is None or size == "":
        return default
    try:
        val = int(round(float(size)))
        return max(min_size, min(max_size, val))
    except (ValueError, TypeError):
        return default


class TrackType(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"
    OVERLAY = "overlay"


class TrackSubtype(str, Enum):
    MAIN_VIDEO = "main_video"
    SECONDARY_VIDEO = "secondary_video"
    B_ROLL = "b_roll"
    SOURCE_AUDIO = "source_audio"
    BGM = "bgm"
    VOICEOVER = "voiceover"
    SFX = "sfx"
    TEXT = "text"
    CAPTION = "caption"
    GRAPHICS = "graphics"


class ClipType(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"
    TEXT = "text"
    OVERLAY = "overlay"
    CAPTION = "caption"


class CommandType(str, Enum):
    INSERT_CLIP = "InsertClip"
    MOVE_CLIP = "MoveClip"
    TRIM_CLIP = "TrimClip"
    SPLIT_CLIP = "SplitClip"
    DELETE_CLIP = "DeleteClip"
    DUPLICATE_CLIP = "DuplicateClip"
    ADD_TRACK = "AddTrack"
    REMOVE_TRACK = "RemoveTrack"
    UPDATE_TRACK = "UpdateTrack"
    UPDATE_CLIP_PROPS = "UpdateClipProps"
    UPDATE_AUDIO_SETTINGS = "UpdateAudioSettings"
    ADD_TEXT_OVERLAY = "AddTextOverlay"
    LINK_CLIPS = "LinkClips"
    UNLINK_CLIP = "UnlinkClip"
    RIPPLE_DELETE_CLIP = "RippleDeleteClip"
    RIPPLE_TRIM_CLIP = "RippleTrimClip"
    GENERATE_CAPTIONS = "GenerateCaptions"
    ADD_TRANSITION = "AddTransition"
    UPDATE_TRANSITION = "UpdateTransition"
    DELETE_TRANSITION = "DeleteTransition"
    ADD_KEYFRAME = "AddKeyframe"
    UPDATE_KEYFRAME = "UpdateKeyframe"
    DELETE_KEYFRAME = "DeleteKeyframe"
    SET_SPEED_CURVE = "SetSpeedCurve"
    APPLY_MOTION_PRESET = "ApplyMotionPreset"
    BATCH = "Batch"


class CaptionAnimationPreset(str, Enum):
    NONE = "none"
    KARAOKE_HIGHLIGHT = "karaoke_highlight"
    SMOOTH_COLOR = "smooth_color"
    BOUNCE = "bounce"
    POP = "pop"


class WordTiming(BaseModel):
    word: str
    start: float                       # Relative to clip start or absolute seconds
    end: float
    probability: float = 1.0
    is_estimated: bool = False
    conditioning_reason: Optional[str] = None


class TransformProps(BaseModel):
    x: float = 0.0
    y: float = 0.0
    scale: float = 1.0
    rotation: float = 0.0
    crop_reference: Optional[str] = None


class ContentProps(BaseModel):
    text: str = ""
    font_family: str = "Inter"
    font_size: int = 48
    font_weight: str = "bold"
    color: str = "#FFFFFF"
    highlight_color: str = "#FFD700"
    outline_color: str = "#000000"
    outline_width: float = 2.0
    shadow_color: str = "#000000"
    shadow_depth: float = 1.5
    alignment: str = "center"  # "left", "center", "right"
    vertical_position: str = "bottom"  # "bottom", "middle", "top"
    margin_v: int = 150
    background_color: Optional[str] = None
    animation_preset: CaptionAnimationPreset = CaptionAnimationPreset.KARAOKE_HIGHLIGHT
    speaker_label: Optional[str] = None
    source_segment_id: Optional[str] = None
    preset_id: Optional[str] = None
    words: List[WordTiming] = Field(default_factory=list)

    @field_validator("font_size", mode="before")
    @classmethod
    def validate_font_size(cls, v: Any) -> int:
        return clamp_font_size(v, min_size=MIN_SUBTITLE_FONT_SIZE, max_size=MAX_SUBTITLE_FONT_SIZE, default=DEFAULT_SUBTITLE_FONT_SIZE)


class AudioProps(BaseModel):
    fade_in: float = 0.0
    fade_out: float = 0.0
    pan: float = 0.0  # -1.0 (full left) to +1.0 (full right)
    is_muted: bool = False


# ---------------------------------------------------------------------------
# P3.3 Video Effects, Color Grading & Transitions Models
# ---------------------------------------------------------------------------

class TransitionType(str, Enum):
    FADE = "fade"
    DISSOLVE = "dissolve"
    WIPE_LEFT = "wipeleft"
    WIPE_RIGHT = "wiperight"
    SLIDE_UP = "slideup"
    SLIDE_DOWN = "slidedown"
    CIRCLE_CROP = "circlecrop"
    HBLUR = "hblur"
    FADE_BLACK = "fadeblack"
    FADE_WHITE = "fadewhite"
    ZOOM_IN = "zoomin"
    SMOOTH_LEFT = "smoothleft"
    SMOOTH_RIGHT = "smoothright"
    SLIDE_LEFT = "slideleft"
    SLIDE_RIGHT = "slideright"
    RADIAL = "radial"


class TransitionAlignment(str, Enum):
    CENTER = "center"          # Centered on cut (consumes handles from both adjacent clips)
    START_ON_CUT = "start"    # Starts at cut point (transition takes place during second clip)
    END_ON_CUT = "end"        # Ends at cut point (transition takes place during first clip)


class ColorGradingProps(BaseModel):
    brightness: float = Field(default=0.0, ge=-1.0, le=1.0)
    contrast: float = Field(default=1.0, ge=0.0, le=2.0)
    saturation: float = Field(default=1.0, ge=0.0, le=3.0)
    gamma: float = Field(default=1.0, ge=0.1, le=10.0)
    temperature: float = Field(default=0.0, ge=-1.0, le=1.0)  # -1.0 (cool/cyan/blue) to +1.0 (warm/amber)
    tint: float = Field(default=0.0, ge=-1.0, le=1.0)         # -1.0 (green) to +1.0 (magenta)

    @model_validator(mode="before")
    @classmethod
    def normalize_color_grading(cls, data: Any) -> Any:
        if isinstance(data, dict):
            b = data.get("brightness")
            if b is not None and abs(b) > 1.0:
                data["brightness"] = b / 100.0
            c = data.get("contrast")
            if c is not None and abs(c) > 2.0:
                data["contrast"] = 1.0 + c / 100.0
            s = data.get("saturation")
            if s is not None and (s > 3.0 or s < 0.0):
                data["saturation"] = max(0.0, min(3.0, 1.0 + s / 100.0))
            t = data.get("temperature")
            if t is not None and abs(t) > 1.0:
                data["temperature"] = t / 100.0
            ti = data.get("tint")
            if ti is not None and abs(ti) > 1.0:
                data["tint"] = ti / 100.0
        return data


class VideoEffectProps(BaseModel):
    blur: float = Field(default=0.0, ge=0.0, le=20.0)
    sharpen: float = Field(default=0.0, ge=0.0, le=2.0)
    vignette: float = Field(default=0.0, ge=0.0, le=1.0)
    is_grayscale: bool = False
    preset_id: Optional[str] = None
    # ZE-15.1 Viral FFmpeg VFX Primitives (all optional, default OFF for full compatibility)
    shake_intensity: float = Field(default=0.0, ge=0.0, le=1.0)
    shake_duration_sec: float = Field(default=0.28, ge=0.05, le=2.0)
    impact_flash_duration_sec: float = Field(default=0.0, ge=0.0, le=0.35)
    impact_flash_mode: str = Field(default="white")  # "white" | "negate" | "red"
    rgb_split_px: int = Field(default=0, ge=0, le=24)
    rgb_split_duration_sec: Optional[float] = Field(default=None, ge=0.04, le=5.0)
    whip_blur_intensity: float = Field(default=0.0, ge=0.0, le=1.0)
    whip_blur_duration_sec: float = Field(default=0.16, ge=0.04, le=0.5)
    glow_intensity: float = Field(default=0.0, ge=0.0, le=1.0)
    bw_freeze_at_sec: Optional[float] = Field(default=None, ge=0.0)
    bw_freeze_hold_sec: float = Field(default=0.0, ge=0.0, le=4.0)
    smooth_slowmo: bool = False  # CPU-gated minterpolate for <=2.0s slow-mo peak windows

    @model_validator(mode="before")
    @classmethod
    def normalize_effects(cls, data: Any) -> Any:
        if isinstance(data, dict):
            vig = data.get("vignette")
            if vig is not None and vig > 1.0:
                data["vignette"] = vig / 100.0
            mode = data.get("impact_flash_mode")
            if mode is not None and mode not in ("white", "negate", "red"):
                data["impact_flash_mode"] = "white"
        return data


class VideoProps(BaseModel):
    color_grading: ColorGradingProps = Field(default_factory=ColorGradingProps)
    effects: VideoEffectProps = Field(default_factory=VideoEffectProps)
    fade_in: float = Field(default=0.0, ge=0.0)   # In-clip fade in from black (seconds)
    fade_out: float = Field(default=0.0, ge=0.0)  # In-clip fade out to black (seconds)


class TimelineTransition(BaseModel):
    id: str
    timeline_id: str
    track_id: str
    from_clip_id: str
    to_clip_id: str
    transition_type: TransitionType = TransitionType.FADE
    duration_seconds: float = Field(default=0.5, gt=0.0, le=5.0)
    duration: Optional[float] = None
    alignment: TransitionAlignment = TransitionAlignment.CENTER
    created_at: str
    updated_at: str

    @model_validator(mode="before")
    @classmethod
    def sync_duration(cls, data: Any) -> Any:
        if isinstance(data, dict):
            dur = data.get("duration_seconds", data.get("duration", 0.5))
            data["duration_seconds"] = dur
            data["duration"] = dur
        return data


# ---------------------------------------------------------------------------
# P3.4 Speed Ramping, Keyframing & Motion Graphics Models
# ---------------------------------------------------------------------------

class KeyframeEasing(str, Enum):
    LINEAR = "linear"
    EASE_IN = "ease_in"
    EASE_OUT = "ease_out"
    EASE_IN_OUT = "ease_in_out"


class TransformKeyframe(BaseModel):
    id: str = Field(default_factory=lambda: f"kf_{uuid.uuid4().hex[:8]}")
    time_offset: float = Field(default=0.0, ge=0.0)  # Seconds relative to clip start
    x: float = Field(default=0.0, ge=-1920.0, le=1920.0)
    y: float = Field(default=0.0, ge=-1080.0, le=1080.0)
    scale: float = Field(default=1.0, ge=0.05, le=10.0)
    rotation: float = Field(default=0.0, ge=-360.0, le=360.0)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    easing: KeyframeEasing = KeyframeEasing.LINEAR


class SpeedInterpolation(str, Enum):
    CONSTANT = "constant"
    LINEAR = "linear"
    SMOOTH = "smooth"


class SpeedSegment(BaseModel):
    id: str = Field(default_factory=lambda: f"spd_{uuid.uuid4().hex[:8]}")
    start_offset: float = Field(default=0.0, ge=0.0)  # Source seconds relative to source_in
    end_offset: float = Field(default=1.0, ge=0.0)
    speed: float = Field(default=1.0, ge=0.1, le=8.0)
    interpolation: SpeedInterpolation = SpeedInterpolation.CONSTANT


class MotionGraphicsPreset(BaseModel):
    id: str
    name: str
    category: str = "lower_third"  # 'lower_third', 'title', 'banner', 'badge', 'callout'
    template_data_json: str
    animation_type: str = "slide"  # 'slide', 'fade', 'pop', 'wipe'
    duration_seconds: float = 4.0
    created_at: str = ""
    updated_at: str = ""


class MotionProps(BaseModel):
    keyframes: List[TransformKeyframe] = Field(default_factory=list)
    speed_segments: List[SpeedSegment] = Field(default_factory=list)
    motion_graphics_preset_id: Optional[str] = None
    title_text: Optional[str] = None
    subtitle_text: Optional[str] = None
    primary_color: str = "#FFFFFF"
    accent_color: str = "#3B82F6"
    bg_color: str = "#111827"
    bg_opacity: float = 0.85
    animation_type: str = "slide"

    def evaluate_transform(self, time_offset: float, duration: float = 0.0) -> Dict[str, float]:
        """Interpolate x, y, scale, rotation, opacity at a given clip-local time offset."""
        default_val = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}
        if not self.keyframes:
            return default_val
        kfs = sorted(self.keyframes, key=lambda k: k.time_offset)
        if len(kfs) == 1:
            kf = kfs[0]
            return {"x": kf.x, "y": kf.y, "scale": kf.scale, "rotation": kf.rotation, "opacity": kf.opacity}
        if time_offset <= kfs[0].time_offset:
            kf = kfs[0]
            return {"x": kf.x, "y": kf.y, "scale": kf.scale, "rotation": kf.rotation, "opacity": kf.opacity}
        if time_offset >= kfs[-1].time_offset:
            kf = kfs[-1]
            return {"x": kf.x, "y": kf.y, "scale": kf.scale, "rotation": kf.rotation, "opacity": kf.opacity}

        # Find bounding pair
        for i in range(len(kfs) - 1):
            kf_a = kfs[i]
            kf_b = kfs[i + 1]
            if kf_a.time_offset <= time_offset <= kf_b.time_offset:
                span = kf_b.time_offset - kf_a.time_offset
                p = (time_offset - kf_a.time_offset) / max(1e-5, span)
                # Apply easing
                easing = kf_a.easing
                if easing == KeyframeEasing.EASE_IN:
                    tau = p * p
                elif easing == KeyframeEasing.EASE_OUT:
                    tau = 1.0 - (1.0 - p) * (1.0 - p)
                elif easing == KeyframeEasing.EASE_IN_OUT:
                    tau = 0.5 * (1.0 - math.cos(math.pi * p))
                else:
                    tau = p

                return {
                    "x": round(kf_a.x + (kf_b.x - kf_a.x) * tau, 2),
                    "y": round(kf_a.y + (kf_b.y - kf_a.y) * tau, 2),
                    "scale": round(kf_a.scale + (kf_b.scale - kf_a.scale) * tau, 4),
                    "rotation": round(kf_a.rotation + (kf_b.rotation - kf_a.rotation) * tau, 2),
                    "opacity": round(kf_a.opacity + (kf_b.opacity - kf_a.opacity) * tau, 3),
                }
        return default_val

    def calculate_effective_duration(self, source_duration: float, fallback_speed: float = 1.0) -> float:
        """Calculate the timeline duration when speed ramping or constant speed is active."""
        if not self.speed_segments:
            return max(0.01, round(source_duration / max(0.1, fallback_speed), 4))
        total_dur = 0.0
        for seg in self.speed_segments:
            seg_len = max(0.0, seg.end_offset - seg.start_offset)
            total_dur += seg_len / max(0.1, seg.speed)
        return max(0.01, round(total_dur, 4))


class TimelineClip(BaseModel):
    id: str
    timeline_id: str
    track_id: str
    source_media_id: Optional[str] = None
    candidate_id: Optional[str] = None
    linked_clip_id: Optional[str] = None
    audio_stream_index: int = 0
    clip_type: ClipType = ClipType.VIDEO
    name: str
    timeline_start: float
    timeline_end: float
    source_in: float = 0.0
    source_out: float = 0.0
    speed: float = 1.0
    volume: float = 1.0
    opacity: float = 1.0
    transform_props: TransformProps = Field(default_factory=TransformProps)
    content_props: ContentProps = Field(default_factory=ContentProps)
    audio_props: AudioProps = Field(default_factory=AudioProps)
    video_props: VideoProps = Field(default_factory=VideoProps)
    motion_props: MotionProps = Field(default_factory=MotionProps)
    created_at: str
    updated_at: str

    @computed_field
    @property
    def duration(self) -> float:
        return max(0.0, round(self.timeline_end - self.timeline_start, 4))


class TimelineTrack(BaseModel):
    id: str
    timeline_id: str
    name: str
    track_type: TrackType
    track_subtype: TrackSubtype = TrackSubtype.MAIN_VIDEO
    track_order: int = 0
    is_visible: bool = True
    is_muted: bool = False
    is_locked: bool = False
    height: int = 64
    volume: float = 1.0  # 0.0 to 2.0
    pan: float = 0.0     # -1.0 to 1.0
    is_solo: bool = False
    ducking_enabled: bool = False
    ducking_target_db: float = -12.0  # -48.0 to 0.0 dB
    ducking_source_track_id: Optional[str] = None
    created_at: str
    updated_at: str
    clips: List[TimelineClip] = Field(default_factory=list)


class TimelineRecord(BaseModel):
    id: str
    project_id: str
    name: str = "Main Sequence"
    duration: float = 0.0
    fps: int = 30
    canvas_width: int = 1080
    canvas_height: int = 1920
    time_base: str = "1/30"
    revision: int = 1
    is_active: bool = True
    created_at: str
    updated_at: str
    tracks: List[TimelineTrack] = Field(default_factory=list)
    transitions: List[TimelineTransition] = Field(default_factory=list)


class CreateTimelineRequest(BaseModel):
    name: str = "Main Sequence"
    fps: int = 30
    canvas_width: int = 1080
    canvas_height: int = 1920
    create_default_tracks: bool = True


class UpdateTimelineSettingsRequest(BaseModel):
    name: Optional[str] = None
    fps: Optional[int] = None
    canvas_width: Optional[int] = None
    canvas_height: Optional[int] = None


class CreateTrackRequest(BaseModel):
    name: str
    track_type: TrackType
    track_subtype: Optional[TrackSubtype] = None
    track_order: Optional[int] = None
    volume: Optional[float] = Field(default=1.0, ge=0.0, le=2.0)
    pan: Optional[float] = Field(default=0.0, ge=-1.0, le=1.0)
    is_solo: Optional[bool] = False
    ducking_enabled: Optional[bool] = False
    ducking_target_db: Optional[float] = Field(default=-12.0, ge=-48.0, le=0.0)
    ducking_source_track_id: Optional[str] = None


class UpdateTrackRequest(BaseModel):
    name: Optional[str] = None
    is_visible: Optional[bool] = None
    is_muted: Optional[bool] = None
    is_locked: Optional[bool] = None
    track_order: Optional[int] = None
    height: Optional[int] = None
    volume: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    pan: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    is_solo: Optional[bool] = None
    ducking_enabled: Optional[bool] = None
    ducking_target_db: Optional[float] = Field(default=None, ge=-48.0, le=0.0)
    ducking_source_track_id: Optional[str] = None


class InsertClipRequest(BaseModel):
    track_id: str
    source_media_id: Optional[str] = None
    candidate_id: Optional[str] = None
    clip_type: ClipType = ClipType.VIDEO
    name: str
    timeline_start: float
    duration: float
    source_in: float = 0.0
    source_out: Optional[float] = None
    speed: float = 1.0
    volume: float = 1.0
    transform_props: Optional[TransformProps] = None
    content_props: Optional[ContentProps] = None
    audio_props: Optional[AudioProps] = None
    video_props: Optional[VideoProps] = None
    motion_props: Optional[MotionProps] = None


class MoveClipRequest(BaseModel):
    clip_id: str
    new_timeline_start: float
    new_track_id: Optional[str] = None


class TrimClipRequest(BaseModel):
    clip_id: str
    new_timeline_start: Optional[float] = None
    new_timeline_end: Optional[float] = None
    new_source_in: Optional[float] = None
    new_source_out: Optional[float] = None


class SplitClipRequest(BaseModel):
    clip_id: str
    split_time: float  # Absolute timeline time


class UpdateClipPropsRequest(BaseModel):
    clip_id: Optional[str] = None
    name: Optional[str] = None
    speed: Optional[float] = None
    volume: Optional[float] = None
    opacity: Optional[float] = None
    transform_props: Optional[TransformProps] = None
    content_props: Optional[ContentProps] = None
    audio_props: Optional[AudioProps] = None
    video_props: Optional[VideoProps] = None
    motion_props: Optional[MotionProps] = None


class CreateKeyframeRequest(BaseModel):
    time_offset: float = Field(ge=0.0)
    x: float = Field(default=0.0, ge=-1920.0, le=1920.0)
    y: float = Field(default=0.0, ge=-1080.0, le=1080.0)
    scale: float = Field(default=1.0, ge=0.05, le=10.0)
    rotation: float = Field(default=0.0, ge=-360.0, le=360.0)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    easing: KeyframeEasing = KeyframeEasing.LINEAR


class UpdateKeyframeRequest(BaseModel):
    time_offset: Optional[float] = Field(default=None, ge=0.0)
    x: Optional[float] = Field(default=None, ge=-1920.0, le=1920.0)
    y: Optional[float] = Field(default=None, ge=-1080.0, le=1080.0)
    scale: Optional[float] = Field(default=None, ge=0.05, le=10.0)
    rotation: Optional[float] = Field(default=None, ge=-360.0, le=360.0)
    opacity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    easing: Optional[KeyframeEasing] = None


class SetSpeedCurveRequest(BaseModel):
    preset_name: Optional[str] = None  # e.g. "hero", "bullet_time", "flash_in", "custom"
    segments: List[SpeedSegment] = Field(default_factory=list)
    sync_linked_audio: bool = True


class ApplyMotionPresetRequest(BaseModel):
    preset_id: str
    title_text: Optional[str] = None
    subtitle_text: Optional[str] = None
    primary_color: Optional[str] = None
    accent_color: Optional[str] = None


class CreateTransitionRequest(BaseModel):
    track_id: Optional[str] = None
    from_clip_id: str
    to_clip_id: str
    transition_type: TransitionType = TransitionType.FADE
    duration_seconds: float = Field(default=0.5, gt=0.0, le=5.0)
    duration: Optional[float] = None
    alignment: TransitionAlignment = TransitionAlignment.CENTER

    @model_validator(mode="before")
    @classmethod
    def resolve_duration(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "duration" in data and "duration_seconds" not in data:
                data["duration_seconds"] = data["duration"]
            elif "duration_seconds" in data and "duration" not in data:
                data["duration"] = data["duration_seconds"]
        return data


class UpdateTransitionRequest(BaseModel):
    transition_type: Optional[TransitionType] = None
    duration_seconds: Optional[float] = Field(default=None, gt=0.0, le=5.0)
    duration: Optional[float] = None
    alignment: Optional[TransitionAlignment] = None

    @model_validator(mode="before")
    @classmethod
    def resolve_duration(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "duration" in data and data["duration"] is not None and "duration_seconds" not in data:
                data["duration_seconds"] = data["duration"]
            elif "duration_seconds" in data and data["duration_seconds"] is not None and "duration" not in data:
                data["duration"] = data["duration_seconds"]
        return data


class AddTextOverlayRequest(BaseModel):
    track_id: Optional[str] = None  # Will create or find overlay track if None
    text: str
    timeline_start: float
    duration: float = 5.0
    font_size: int = 48
    color: str = "#FFFFFF"
    alignment: str = "center"
    x: float = 0.0
    y: float = 0.0

    @field_validator("font_size", mode="before")
    @classmethod
    def validate_font_size(cls, v: Any) -> int:
        return clamp_font_size(v, min_size=MIN_SUBTITLE_FONT_SIZE, max_size=MAX_SUBTITLE_FONT_SIZE, default=DEFAULT_SUBTITLE_FONT_SIZE)


class GenerateCaptionsRequest(BaseModel):
    source_media_id: Optional[str] = None
    preset_id: Optional[str] = "preset_tiktok_gold"
    animation_preset: Optional[CaptionAnimationPreset] = CaptionAnimationPreset.KARAOKE_HIGHLIGHT
    max_words_per_line: int = 6
    track_name: str = "Captions"


class CaptionPresetModel(BaseModel):
    id: str
    name: str
    font_family: str = "Inter"
    font_size: int = 48
    font_weight: str = "bold"
    color: str = "#FFFFFF"
    highlight_color: str = "#FFD700"
    outline_color: str = "#000000"
    outline_width: float = 2.0
    shadow_color: str = "#000000"
    shadow_depth: float = 1.5
    alignment: str = "center"
    margin_v: int = 150
    animation_preset: str = "karaoke_highlight"
    is_system_preset: bool = False

    @field_validator("font_size", mode="before")
    @classmethod
    def validate_font_size(cls, v: Any) -> int:
        return clamp_font_size(v, min_size=MIN_SUBTITLE_FONT_SIZE, max_size=MAX_SUBTITLE_FONT_SIZE, default=DEFAULT_SUBTITLE_FONT_SIZE)


class TimelineCommandRecord(BaseModel):
    id: str
    timeline_id: str
    command_type: str
    payload: Dict[str, Any]
    inverse_payload: Dict[str, Any]
    revision_before: int
    revision_after: int
    description: str
    executed_by: str = "user"
    is_undone: bool = False
    created_at: str


class TimelineHistoryResponse(BaseModel):
    timeline_id: str
    current_revision: int
    can_undo: bool
    can_redo: bool
    history: List[TimelineCommandRecord]


# ---------------------------------------------------------------------------
# AI Assistant Schemas
# ---------------------------------------------------------------------------

class AIPlanOperation(BaseModel):
    command_type: CommandType
    description: str
    parameters: Dict[str, Any]


class AIEditingPlan(BaseModel):
    id: str
    conversation_id: str
    project_id: str
    timeline_id: str
    target_revision: int
    user_instruction: str
    explanation: str
    operations: List[AIPlanOperation]
    warnings: List[str] = Field(default_factory=list)
    status: str = "proposed"  # "proposed", "approved", "rejected", "executed", "failed"
    created_at: str
    executed_at: Optional[str] = None


class AIMessage(BaseModel):
    id: str
    conversation_id: str
    role: str  # "user", "assistant", "system"
    content: str
    context_snapshot: Dict[str, Any] = Field(default_factory=dict)
    plan: Optional[AIEditingPlan] = None
    created_at: str


class AIConversation(BaseModel):
    id: str
    project_id: str
    timeline_id: str
    title: str
    created_at: str
    updated_at: str
    messages: List[AIMessage] = Field(default_factory=list)


class SendAIMessageRequest(BaseModel):
    message: str
    playhead_time: Optional[float] = None
    selected_clip_id: Optional[str] = None
    selected_track_id: Optional[str] = None


class TimelineRenderRequest(BaseModel):
    preset_id: str = "shorts_reels_9_16"
    title: Optional[str] = None
    crf: Optional[int] = None
    include_audio: bool = True
    target_aspect_ratio: Optional[str] = "9:16"
    acceleration_mode: Optional[str] = Field(default=None, description="Hardware acceleration mode: 'auto', 'cpu', 'qsv', 'nvenc', 'amf'")


class AddCandidateClipRequest(BaseModel):
    candidate_id: str
    track_id: Optional[str] = None
    timeline_start: Optional[float] = None


class AddCandidatesBatchRequest(BaseModel):
    candidate_ids: List[str]
    track_id: Optional[str] = None


class ReorderClipsRequest(BaseModel):
    track_id: Optional[str] = None
    clip_ids: Optional[List[str]] = None
    ordered_clip_ids: Optional[List[str]] = None
    ripple: bool = True


class TimelineClipSummary(BaseModel):
    clip_id: str
    name: str
    track_id: str
    candidate_id: Optional[str] = None
    source_media_id: Optional[str] = None
    source_media_name: Optional[str] = None
    timeline_start: float
    timeline_end: float
    duration: float
    source_in: float
    source_out: float
    is_valid: bool = True
    validation_error: Optional[str] = None


class TimelineValidationResult(BaseModel):
    timeline_id: str
    is_valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    clip_count: int = 0
    total_duration: float = 0.0
    clips: List[TimelineClipSummary] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# P3.1 Audio Mixing & Ripple Schemas
# ---------------------------------------------------------------------------

class LinkClipsRequest(BaseModel):
    clip_a_id: str
    clip_b_id: str


class UnlinkClipRequest(BaseModel):
    clip_id: str


class RippleDeleteClipRequest(BaseModel):
    clip_id: str
    shift_all_unlocked: bool = True


class RippleTrimClipRequest(BaseModel):
    clip_id: str
    new_timeline_start: Optional[float] = None
    new_timeline_end: Optional[float] = None
    new_source_in: Optional[float] = None
    new_source_out: Optional[float] = None
    shift_all_unlocked: bool = True


class CrossfadeClipsRequest(BaseModel):
    clip_a_id: str
    clip_b_id: str
    duration: float = Field(default=0.5, ge=0.05, le=5.0)


class WaveformResponse(BaseModel):
    media_asset_id: str
    source_signature: str
    channels: int = 1
    sample_rate: int = 100
    duration_seconds: float
    peak_count: int
    peaks: List[float] = Field(default_factory=list)  # Normalized 0.0 to 1.0
    cache_version: str = "1.0"
    is_cached: bool = True


class WaveformStatusResponse(BaseModel):
    media_asset_id: str
    status: str  # "completed", "processing", "not_found", "failed"
    has_audio: bool = True
    error_message: Optional[str] = None


# ---------------------------------------------------------------------------
# P3.3 Effect and Transition Presets
# ---------------------------------------------------------------------------

VIDEO_EFFECT_PRESETS = [
    {
        "id": "cinematic_warm",
        "name": "Cinematic Warm",
        "description": "Warm golden tones, boosted contrast, and subtle vignette",
        "color_grading": {
            "brightness": 0.02,
            "contrast": 1.15,
            "saturation": 1.1,
            "gamma": 1.0,
            "temperature": 0.25,
            "tint": 0.0,
        },
        "effects": {
            "blur": 0.0,
            "sharpen": 0.3,
            "vignette": 0.35,
            "is_grayscale": False,
        },
    },
    {
        "id": "noir_bw",
        "name": "Noir B&W",
        "description": "Dramatic high-contrast black and white with deep vignette",
        "color_grading": {
            "brightness": -0.04,
            "contrast": 1.25,
            "saturation": 0.0,
            "gamma": 1.05,
            "temperature": 0.0,
            "tint": 0.0,
        },
        "effects": {
            "blur": 0.0,
            "sharpen": 0.4,
            "vignette": 0.5,
            "is_grayscale": True,
        },
    },
    {
        "id": "cyber_neon",
        "name": "Cyber Neon",
        "description": "High saturation with cool temperature and magenta tint",
        "color_grading": {
            "brightness": 0.04,
            "contrast": 1.3,
            "saturation": 1.5,
            "gamma": 1.0,
            "temperature": -0.2,
            "tint": 0.25,
        },
        "effects": {
            "blur": 0.0,
            "sharpen": 0.5,
            "vignette": 0.2,
            "is_grayscale": False,
        },
    },
    {
        "id": "vintage_film",
        "name": "Vintage Film",
        "description": "Nostalgic retro film look with muted saturation and lens vignette",
        "color_grading": {
            "brightness": 0.03,
            "contrast": 1.05,
            "saturation": 0.85,
            "gamma": 0.95,
            "temperature": 0.3,
            "tint": -0.08,
        },
        "effects": {
            "blur": 0.0,
            "sharpen": 0.2,
            "vignette": 0.45,
            "is_grayscale": False,
        },
    },
    {
        "id": "soft_dream",
        "name": "Soft Dream",
        "description": "Ethereal glow with subtle blur and softened contrast",
        "color_grading": {
            "brightness": 0.05,
            "contrast": 0.95,
            "saturation": 1.05,
            "gamma": 1.0,
            "temperature": 0.1,
            "tint": 0.05,
        },
        "effects": {
            "blur": 1.5,
            "sharpen": 0.0,
            "vignette": 0.2,
            "is_grayscale": False,
        },
    },
]

SUPPORTED_TRANSITIONS = [
    {"type": "fade", "name": "Crossfade", "description": "Smooth dissolve blend between clips", "default_duration": 0.5},
    {"type": "dissolve", "name": "Dissolve", "description": "Filmic dissolve transition", "default_duration": 0.5},
    {"type": "wipeleft", "name": "Wipe Left", "description": "Horizontal wipe from right to left", "default_duration": 0.5},
    {"type": "wiperight", "name": "Wipe Right", "description": "Horizontal wipe from left to right", "default_duration": 0.5},
    {"type": "slideup", "name": "Slide Up", "description": "Incoming clip slides up from bottom", "default_duration": 0.5},
    {"type": "slidedown", "name": "Slide Down", "description": "Incoming clip slides down from top", "default_duration": 0.5},
    {"type": "circlecrop", "name": "Circle Iris", "description": "Circular iris transition", "default_duration": 0.6},
    {"type": "hblur", "name": "Horizontal Blur", "description": "Motion blur transition horizontally", "default_duration": 0.5},
    {"type": "fadeblack", "name": "Dip to Black", "description": "Fades to black then fades into next clip", "default_duration": 0.6},
    {"type": "fadewhite", "name": "Flash to White", "description": "Flashes to white then into next clip", "default_duration": 0.4},
    {"type": "zoomin", "name": "Zoom Punch", "description": "Dynamic zoom transition between scenes", "default_duration": 0.25},
    {"type": "smoothleft", "name": "Whip Pan Left", "description": "Smooth directional whip transition left", "default_duration": 0.25},
    {"type": "smoothright", "name": "Whip Pan Right", "description": "Smooth directional whip transition right", "default_duration": 0.25},
    {"type": "slideleft", "name": "Slide Left", "description": "Incoming clip pushes in from right", "default_duration": 0.3},
    {"type": "slideright", "name": "Slide Right", "description": "Incoming clip pushes in from left", "default_duration": 0.3},
    {"type": "radial", "name": "Radial Wipe", "description": "Clockwise radial sweep transition", "default_duration": 0.35},
]
