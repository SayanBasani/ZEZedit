"""Pydantic schemas for ZEZ Voice Studio (Phase 8)."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

VoiceProviderAvailabilityStatus = Literal[
    "available_verified",
    "missing_dependencies",
    "missing_weights",
    "unsupported_hardware",
    "not_configured",
    "experimental",
]

VoiceProviderCapability = Literal[
    "separation",
    "diarization",
    "voice_conversion",
    "loudness_normalization",
]

VoiceJobStatus = Literal[
    "queued",
    "extracting",
    "analyzing",
    "separating",
    "converting",
    "mixing",
    "validating",
    "completed",
    "failed",
    "cancelled",
]


class VoiceProviderInfo(BaseModel):
    provider_id: str
    model_id: str
    display_name: str
    capability: VoiceProviderCapability
    description: str
    license_name: str
    required_env: str
    required_python: str
    min_vram_gb: Optional[float] = None
    estimated_weights_gb: Optional[float] = None
    expected_weight_files: List[str] = Field(default_factory=list)
    weights_installed: bool = False
    env_ready: bool = False
    hardware_compatible: bool = False
    availability_status: VoiceProviderAvailabilityStatus
    availability_reason: str
    experimental: bool = False


class VoiceProfileCreateRequest(BaseModel):
    project_id: str
    name: str = Field(..., min_length=2, max_length=100)
    speaker_label: str = "speaker_0"
    owner_authorized: bool = False
    authorization_note: str = ""
    reference_asset_id: Optional[str] = None


class VoiceProfileResponse(BaseModel):
    id: str
    project_id: str
    name: str
    speaker_label: str
    owner_authorized: bool
    authorization_note: str
    reference_asset_id: Optional[str] = None
    created_at: str


class AudioInspectionRequest(BaseModel):
    project_id: str
    source_asset_id: str


class AudioInspectionResponse(BaseModel):
    source_asset_id: str
    media_type: str
    has_audio: bool
    audio_stream_count: int
    codec: Optional[str] = None
    sample_rate: Optional[int] = None
    channels: Optional[int] = None
    duration_seconds: float
    silence_segments_count: int = 0
    max_volume_db: Optional[float] = None
    mean_volume_db: Optional[float] = None
    clipping_detected: bool = False
    low_volume_detected: bool = False
    warnings: List[str] = Field(default_factory=list)


class VoicePreflightRequest(BaseModel):
    project_id: str
    source_asset_id: str
    provider_id: str
    mode: Literal["preview", "full", "extract_only"] = "preview"
    voice_profile_id: Optional[str] = None
    selected_speaker_label: str = "speaker_0"
    authorization_confirmed: bool = False
    authorization_statement: str = ""
    voice_gain: float = Field(default=1.0, ge=0.0, le=2.0)
    background_gain: float = Field(default=1.0, ge=0.0, le=2.0)
    target_lufs: float = Field(default=-16.0, ge=-24.0, le=-10.0)
    preserve_background: bool = True
    pitch_semitones: float = Field(default=0.0, ge=-4.0, le=4.0)
    tone_preset: Literal["neutral", "warm", "crisp"] = "neutral"


class VoicePreflightResponse(BaseModel):
    eligible: bool
    provider_status: VoiceProviderAvailabilityStatus
    blocker_code: Optional[str] = None
    blocker_message: Optional[str] = None
    estimated_temp_disk_mb: float
    free_disk_mb: float
    audio_metadata: Dict[str, Any] = Field(default_factory=dict)
    processing_plan: Dict[str, Any] = Field(default_factory=dict)


class VoiceJobCreateRequest(VoicePreflightRequest):
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=128)
    remux_to_video: bool = True


class VoiceJobResponse(BaseModel):
    id: str
    project_id: str
    source_asset_id: str
    output_asset_id: Optional[str] = None
    output_export_id: Optional[str] = None
    provider_id: str
    model_id: str
    model_version: str
    mode: str
    voice_profile_id: Optional[str] = None
    selected_speaker_label: str
    authorization_confirmed: bool
    authorization_statement: str
    audio_metadata: Dict[str, Any] = Field(default_factory=dict)
    processing_plan: Dict[str, Any] = Field(default_factory=dict)
    mix_config: Dict[str, Any] = Field(default_factory=dict)
    validation_report: Dict[str, Any] = Field(default_factory=dict)
    status: VoiceJobStatus
    progress_pct: float
    current_stage: str
    idempotency_key: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    cancel_requested: bool = False
    created_at: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    updated_at: str
