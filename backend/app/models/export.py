"""Domain models and Pydantic schemas for rendering engine, export presets, and captions."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator
from app.models.timeline import clamp_font_size, MIN_SUBTITLE_FONT_SIZE, MAX_SUBTITLE_FONT_SIZE


class CaptionConfig(BaseModel):
    """Configuration for subtitle and on-screen caption rendering."""

    mode: str = Field(
        default="word_highlight",
        description="Caption style: 'none', 'standard', 'word_highlight', 'phrase', 'sentence'",
    )
    font_family: str = Field(default="Arial", description="Font face family name")
    font_size: int = Field(default=24, ge=12, le=72, description="Font point size for target canvas")
    bold: bool = Field(default=True, description="Bold typeface")
    text_color: str = Field(default="#FFFFFF", description="Base font hex color (e.g. #FFFFFF)")
    highlight_color: str = Field(default="#FACC15", description="Spoken word highlight hex color (e.g. #FACC15 amber/yellow)")
    outline_color: str = Field(default="#000000", description="Text outline border color")
    outline_width: float = Field(default=2.5, ge=0.0, le=10.0, description="Outline stroke width in px")
    shadow_depth: float = Field(default=1.5, ge=0.0, le=10.0, description="Drop shadow depth in px")
    alignment: int = Field(default=2, ge=1, le=9, description="ASS alignment code (2 = bottom-center)")
    margin_v: int = Field(default=90, ge=10, le=500, description="Vertical safe margin from canvas edge in px")
    max_words_per_line: int = Field(default=5, ge=2, le=12, description="Maximum words displayed per phrase/burst")
    max_lines: int = Field(default=2, ge=1, le=4, description="Maximum concurrent lines")
    burn_in: bool = Field(default=True, description="Hardcode/burn captions into exported video")

    @field_validator("font_size", mode="before")
    @classmethod
    def validate_font_size(cls, v: Any) -> int:
        return clamp_font_size(v, min_size=MIN_SUBTITLE_FONT_SIZE, max_size=MAX_SUBTITLE_FONT_SIZE, default=24)


class AudioConfig(BaseModel):
    """Configuration for audio filters, normalization, and volume adjustments."""

    volume: float = Field(default=1.0, ge=0.0, le=3.0, description="Linear volume multiplier (1.0 = 100%)")
    fade_in_seconds: float = Field(default=0.0, ge=0.0, le=5.0, description="Audio fade-in duration")
    fade_out_seconds: float = Field(default=0.0, ge=0.0, le=5.0, description="Audio fade-out duration")
    normalize_loudness: bool = Field(default=False, description="Apply EBU R128 loudness normalization")
    sample_rate: int = Field(default=48000, description="Output audio sample rate (Hz)")
    channels: int = Field(default=2, ge=1, le=2, description="Output audio channels (1=mono, 2=stereo)")


class ExportPreset(BaseModel):
    """Standardized output export preset specification."""

    preset_id: str
    name: str
    description: str
    target_aspect_ratio: str  # '9:16', '16:9', '1:1'
    target_width: int
    target_height: int
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    pixel_fmt: str = "yuv420p"
    fps: float = 30.0
    crf: int = 22
    video_bitrate: Optional[str] = None
    audio_bitrate: str = "128k"
    acceleration_mode: Optional[str] = None  # None / 'auto' / 'cpu' / 'qsv' / 'nvenc' / 'amf'


STANDARD_EXPORT_PRESETS: Dict[str, ExportPreset] = {
    "shorts_reels_9_16": ExportPreset(
        preset_id="shorts_reels_9_16",
        name="YouTube Shorts / Reels (9:16)",
        description="Vertical portrait 1080x1920 high-quality H.264 video for YouTube Shorts, Instagram Reels, and TikTok.",
        target_aspect_ratio="9:16",
        target_width=1080,
        target_height=1920,
        crf=22,
        audio_bitrate="128k",
        fps=30.0,
    ),
    "landscape_16_9": ExportPreset(
        preset_id="landscape_16_9",
        name="Widescreen Landscape (16:9)",
        description="Standard widescreen 1920x1080 landscape video for YouTube, desktop monitors, and TV displays.",
        target_aspect_ratio="16:9",
        target_width=1920,
        target_height=1080,
        crf=22,
        audio_bitrate="128k",
        fps=30.0,
    ),
    "square_1_1": ExportPreset(
        preset_id="square_1_1",
        name="Square Social (1:1)",
        description="Square 1080x1080 video for Instagram posts, LinkedIn feeds, and Facebook video carousels.",
        target_aspect_ratio="1:1",
        target_width=1080,
        target_height=1080,
        crf=22,
        audio_bitrate="128k",
        fps=30.0,
    ),
    "portrait_4_5": ExportPreset(
        preset_id="portrait_4_5",
        name="Portrait Social (4:5)",
        description="Portrait 1080x1350 video for Instagram portrait feed and social posts.",
        target_aspect_ratio="4:5",
        target_width=1080,
        target_height=1350,
        crf=22,
        audio_bitrate="128k",
        fps=30.0,
    ),
    "standard_4_3": ExportPreset(
        preset_id="standard_4_3",
        name="Standard TV / Tablet (4:3)",
        description="Classic 1440x1080 video for standard monitors, presentations, and tablets.",
        target_aspect_ratio="4:3",
        target_width=1440,
        target_height=1080,
        crf=22,
        audio_bitrate="128k",
        fps=30.0,
    ),
    "tall_3_4": ExportPreset(
        preset_id="tall_3_4",
        name="Vertical Tablet (3:4)",
        description="Vertical 1080x1440 video for portrait tablets and reading feeds.",
        target_aspect_ratio="3:4",
        target_width=1080,
        target_height=1440,
        crf=22,
        audio_bitrate="128k",
        fps=30.0,
    ),
    "hevc_master_16_9": ExportPreset(
        preset_id="hevc_master_16_9",
        name="HEVC Master (16:9)",
        description="High-efficiency 1920x1080 HEVC/H.265 video with 10-bit color retention.",
        target_aspect_ratio="16:9",
        target_width=1920,
        target_height=1080,
        video_codec="libx265",
        pixel_fmt="yuv420p10le",
        crf=24,
        audio_bitrate="192k",
        fps=30.0,
    ),
    "hevc_shorts_9_16": ExportPreset(
        preset_id="hevc_shorts_9_16",
        name="HEVC Shorts / Reels (9:16)",
        description="Vertical portrait 1080x1920 HEVC/H.265 high-efficiency video.",
        target_aspect_ratio="9:16",
        target_width=1080,
        target_height=1920,
        video_codec="libx265",
        pixel_fmt="yuv420p10le",
        crf=24,
        audio_bitrate="128k",
        fps=30.0,
    ),
}


ARTISTIC_STYLE_PRESETS: Dict[str, Dict[str, Any]] = {
    "natural": {
        "id": "natural",
        "label": "Natural Clean",
        "description": "True-to-source color and natural cut pacing.",
        "creative_direction": "best_overall",
        "beat_max_sec": 14.0,
        "video_filter": "",
        "audio_fade_sec": 0.025,
    },
    "action_fight": {
        "id": "action_fight",
        "label": "Action & Fight Punch",
        "description": "Fast punchy cuts with crisp contrast and edge clarity.",
        "creative_direction": "action_motion",
        "beat_max_sec": 4.8,
        "video_filter": "eq=contrast=1.12:saturation=1.15,unsharp=3:3:0.5",
        "audio_fade_sec": 0.020,
    },
    "attitude_sigma": {
        "id": "attitude_sigma",
        "label": "Attitude / Sigma Look",
        "description": "High-contrast moody desaturated aesthetic with sharp attitude pacing.",
        "creative_direction": "attitude_edit",
        "beat_max_sec": 6.0,
        "video_filter": "eq=contrast=1.18:brightness=-0.03:saturation=0.72,unsharp=3:3:0.4",
        "audio_fade_sec": 0.030,
    },
    "emotional_sad": {
        "id": "emotional_sad",
        "label": "Emotional / Sad Story",
        "description": "Muted somber tone with longer expressive pauses and gentle fades.",
        "creative_direction": "emotional_sad",
        "beat_max_sec": 10.0,
        "video_filter": "eq=contrast=1.05:brightness=-0.04:saturation=0.68",
        "audio_fade_sec": 0.075,
    },
    "cinematic_teal": {
        "id": "cinematic_teal",
        "label": "Cinematic Film",
        "description": "Warm highlights and cool shadows for dramatic storytelling.",
        "creative_direction": "dramatic",
        "beat_max_sec": 8.0,
        "video_filter": "colorbalance=bs=0.06:gs=-0.02:rs=-0.06:rh=0.05:bh=-0.04,eq=contrast=1.08:saturation=1.08",
        "audio_fade_sec": 0.045,
    },
    "viral_punch": {
        "id": "viral_punch",
        "label": "Vibrant Reels Pop",
        "description": "Punchy color vibrancy and crisp hook pacing for Shorts/Reels.",
        "creative_direction": "viral_punchy",
        "beat_max_sec": 5.5,
        "video_filter": "eq=contrast=1.09:saturation=1.22:brightness=0.02",
        "audio_fade_sec": 0.025,
    },
}


class RenderExportRequest(BaseModel):
    """Request payload to initiate a candidate export render job."""

    candidate_id: str = Field(..., description="ID of the approved candidate clip to render")
    preset_id: str = Field(default="shorts_reels_9_16", description="Export preset ID")
    reframing_plan_id: Optional[str] = Field(default=None, description="Optional reframing plan ID")
    framing_revision_id: Optional[str] = Field(default=None, description="Optional specific framing revision ID")
    title: Optional[str] = Field(default=None, description="Custom title for the export output")
    caption_config: Optional[CaptionConfig] = Field(default=None, description="Caption styling and mode settings")
    audio_config: Optional[AudioConfig] = Field(default=None, description="Audio levels and normalization")
    crf: Optional[int] = Field(default=None, ge=14, le=35, description="Optional custom CRF quality override")
    is_preview: bool = Field(default=False, description="Generate fast 480p preview rather than full 1080p")
    acceleration_mode: Optional[str] = Field(default=None, description="Hardware acceleration mode: 'auto', 'cpu', 'qsv', 'nvenc', 'amf'")
    artistic_style: Optional[str] = Field(default=None, description="Artistic editing style preset ID")


class ValidationDetails(BaseModel):
    """Detailed post-render probe and decode verification data."""

    is_valid: bool = False
    duration: float = 0.0
    width: int = 0
    height: int = 0
    video_codec: str = ""
    audio_codec: Optional[str] = None
    pixel_fmt: str = ""
    file_size_bytes: int = 0
    playable: bool = False
    even_dimensions: bool = True
    aspect_ratio_accuracy: bool = True
    full_decode_success: bool = False
    stream_topology: Optional[Dict[str, Any]] = None
    errors: List[str] = Field(default_factory=list)


class MultiTargetExportRequest(BaseModel):
    """Request to export an editing sequence (candidate or timeline) into multiple aspect ratios."""

    candidate_id: Optional[str] = Field(default=None, description="Shorts candidate ID to export")
    timeline_id: Optional[str] = Field(default=None, description="Timeline sequence ID to export")
    target_aspect_ratios: List[str] = Field(
        default_factory=lambda: ["9:16", "16:9", "1:1", "4:5"],
        min_length=1,
        description="List of target aspect ratios to render: '9:16', '16:9', '1:1', '4:5'",
    )
    title: Optional[str] = Field(default=None, description="Base title for the exports")
    caption_config: Optional[CaptionConfig] = Field(default=None, description="Caption styling and mode settings")
    audio_config: Optional[AudioConfig] = Field(default=None, description="Audio levels and normalization")
    crf: Optional[int] = Field(default=None, ge=14, le=35, description="CRF quality override")
    is_preview: bool = Field(default=False, description="Generate fast 480p preview renders")
    acceleration_mode: Optional[str] = Field(default=None, description="Hardware acceleration mode: 'auto', 'cpu', 'qsv', 'nvenc', 'amf'")


class ExportBatchItem(BaseModel):
    """Summary of an individual export item inside a multi-target batch."""

    export_id: str
    target_aspect_ratio: str
    preset_id: str
    status: str
    progress_pct: float = 0.0
    output_filename: str
    file_size_bytes: int = 0
    validation_status: str = "unvalidated"
    error_message: Optional[str] = None


class ExportBatchRecord(BaseModel):
    """Complete record of an export batch across multiple targets."""

    id: str
    project_id: str
    timeline_id: Optional[str] = None
    candidate_id: Optional[str] = None
    source_revision: Optional[int] = None
    title: str
    requested_targets: List[str]
    total_targets: int
    completed_targets: int
    failed_targets: int
    status: str
    progress_pct: float
    error_message: Optional[str] = None
    created_at: str
    updated_at: str
    completed_at: Optional[str] = None
    items: List[ExportBatchItem] = Field(default_factory=list)


@dataclass
class ExportRecord:
    """Dataclass mapping database record for an export."""

    id: str
    project_id: str
    candidate_id: Optional[str]
    media_asset_id: str
    reframing_plan_id: Optional[str]
    framing_revision_id: Optional[str]
    render_job_id: Optional[str]
    title: str
    export_preset: str
    target_aspect_ratio: str
    target_width: int
    target_height: int
    video_codec: str
    audio_codec: str
    pixel_fmt: str
    fps: float
    crf: int
    video_bitrate: Optional[str]
    audio_bitrate: str
    caption_config: Dict[str, Any]
    audio_config: Dict[str, Any]
    output_path: Optional[str]
    output_filename: str
    file_size_bytes: int
    duration_seconds: float
    status: str
    validation_status: str
    validation_details: Dict[str, Any]
    error_message: Optional[str]
    created_at: str
    completed_at: Optional[str]
    timeline_id: Optional[str] = None
    batch_id: Optional[str] = None
    stream_topology: Optional[Dict[str, Any]] = None
    encoder_requested: Optional[str] = None
    encoder_used: Optional[str] = None
    encode_fps: Optional[float] = None
    acceleration_mode: Optional[str] = None
    sha256: Optional[str] = None


class BulkDeleteExportsRequest(BaseModel):
    export_ids: List[str] = Field(..., min_length=1, description="List of export IDs to delete")


class BulkDeleteExportsResponse(BaseModel):
    deleted_export_ids: List[str]
    failed_export_ids: List[str] = Field(default_factory=list)
    skipped_active_export_ids: List[str] = Field(default_factory=list)
    failures: List[Dict[str, Any]] = Field(default_factory=list)
    files_removed_count: int = 0
    total_deleted: int
    total_skipped: int = 0


class ExportDeletionPreviewRequest(BaseModel):
    export_ids: List[str] = Field(..., min_length=1, description="List of export IDs to preview for deletion")


class ExportDeletionPreviewResponse(BaseModel):
    selected_exports: List[Dict[str, Any]]
    total_selected: int
    eligible_count: int
    active_skipped: List[Dict[str, Any]] = Field(default_factory=list)
    published_count: int = 0
    published_notes: List[str] = Field(default_factory=list)
    total_bytes_to_reclaim: int = 0
    can_safely_delete: bool = True
    warnings: List[str] = Field(default_factory=list)


class BulkExportDownloadRequest(BaseModel):
    export_ids: List[str] = Field(..., min_length=1, description="List of export IDs to package into ZIP archive")


class BulkExportDownloadInfoRequest(BaseModel):
    export_ids: List[str] = Field(..., min_length=1, description="List of export IDs to inspect before download")


class BulkExportDownloadInfoResponse(BaseModel):
    total_requested: int
    ready_count: int
    unavailable_count: int
    ready_items: List[Dict[str, Any]] = Field(default_factory=list)
    unavailable_items: List[Dict[str, Any]] = Field(default_factory=list)
    total_bytes: int = 0
    can_download: bool = True
    warnings: List[str] = Field(default_factory=list)

