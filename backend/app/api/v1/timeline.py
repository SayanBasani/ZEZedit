"""REST API routes for Timeline Editing, Commands, Undo/Redo, AI Video Editor, and Rendering."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, Request

from app.core.config import Settings
from app.models.timeline import (
    AddCandidateClipRequest,
    AddCandidatesBatchRequest,
    AddTextOverlayRequest,
    AIConversation,
    AIEditingPlan,
    AIMessage,
    CaptionPresetModel,
    CreateTimelineRequest,
    CreateTrackRequest,
    GenerateCaptionsRequest,
    InsertClipRequest,
    LinkClipsRequest,
    MoveClipRequest,
    ReorderClipsRequest,
    RippleDeleteClipRequest,
    RippleTrimClipRequest,
    SendAIMessageRequest,
    SplitClipRequest,
    TimelineClip,
    TimelineClipSummary,
    TimelineHistoryResponse,
    TimelineRecord,
    TimelineRenderRequest,
    TimelineTrack,
    TimelineValidationResult,
    TimelineTransition,
    CreateTransitionRequest,
    UpdateTransitionRequest,
    VIDEO_EFFECT_PRESETS,
    SUPPORTED_TRANSITIONS,
    ApplyMotionPresetRequest,
    CreateKeyframeRequest,
    MotionGraphicsPreset,
    SetSpeedCurveRequest,
    UpdateKeyframeRequest,
    TrimClipRequest,
    UnlinkClipRequest,
    UpdateClipPropsRequest,
    UpdateTimelineSettingsRequest,
    UpdateTrackRequest,
    WaveformResponse,
    WaveformStatusResponse,
)
from app.services.ai_editor_service import AIEditorService
from app.services.audio_waveform_service import AudioWaveformService
from app.services.caption_service import CaptionService
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import TimelineRenderer
from app.services.timeline_service import TimelineService

logger = logging.getLogger("zezedit.api.timeline")

router = APIRouter(prefix="/projects/{project_id}", tags=["timeline"])
global_waveform_router = APIRouter(prefix="/media", tags=["waveform"])


def get_timeline_service(request: Request) -> TimelineService:
    settings: Settings = getattr(request.app.state, "settings", None)
    return TimelineService(settings=settings)


def get_command_service(request: Request) -> TimelineCommandService:
    settings: Settings = getattr(request.app.state, "settings", None)
    return TimelineCommandService(settings=settings)


def get_ai_editor_service(request: Request) -> AIEditorService:
    settings: Settings = getattr(request.app.state, "settings", None)
    return AIEditorService(settings=settings)


def get_timeline_renderer(request: Request) -> TimelineRenderer:
    settings: Settings = getattr(request.app.state, "settings", None)
    return TimelineRenderer(settings=settings)


def get_waveform_service(request: Request) -> AudioWaveformService:
    settings: Settings = getattr(request.app.state, "settings", None)
    return AudioWaveformService(settings=settings)


def get_caption_service(request: Request) -> CaptionService:
    settings: Settings = getattr(request.app.state, "settings", None)
    return CaptionService(settings=settings)


# ---------------------------------------------------------------------------
# Timeline CRUD & Settings
# ---------------------------------------------------------------------------

@router.get("/timeline", response_model=TimelineRecord)
def get_active_timeline(
    project_id: str,
    svc: TimelineService = Depends(get_timeline_service),
) -> TimelineRecord:
    """Retrieve the active project timeline or initialize default tracks."""
    return svc.get_or_create_default_timeline(project_id)


@router.post("/timelines", response_model=TimelineRecord)
def create_timeline(
    project_id: str,
    body: CreateTimelineRequest,
    svc: TimelineService = Depends(get_timeline_service),
) -> TimelineRecord:
    """Create a new sequence for a project."""
    return svc.create_timeline(project_id, body)


@router.get("/timelines/{timeline_id}", response_model=TimelineRecord)
def get_timeline(
    project_id: str,
    timeline_id: str,
    svc: TimelineService = Depends(get_timeline_service),
) -> TimelineRecord:
    """Retrieve timeline by ID."""
    return svc.get_timeline(timeline_id)


@router.patch("/timelines/{timeline_id}/settings", response_model=TimelineRecord)
def update_timeline_settings(
    project_id: str,
    timeline_id: str,
    body: UpdateTimelineSettingsRequest,
    svc: TimelineService = Depends(get_timeline_service),
) -> TimelineRecord:
    """Update timeline canvas dimensions, fps, or sequence name."""
    return svc.update_timeline_settings(timeline_id, body)


# ---------------------------------------------------------------------------
# Track Management
# ---------------------------------------------------------------------------

@router.post("/timelines/{timeline_id}/tracks", response_model=TimelineTrack)
def add_track(
    project_id: str,
    timeline_id: str,
    body: CreateTrackRequest,
    svc: TimelineService = Depends(get_timeline_service),
) -> TimelineTrack:
    """Add a video, audio, or overlay track to the timeline."""
    return svc.add_track(timeline_id, body)


@router.patch("/timelines/{timeline_id}/tracks/{track_id}", response_model=TimelineTrack)
def update_track(
    project_id: str,
    timeline_id: str,
    track_id: str,
    body: UpdateTrackRequest,
    svc: TimelineService = Depends(get_timeline_service),
) -> TimelineTrack:
    """Update track mute, lock, visibility, or name."""
    return svc.update_track(track_id, body)


@router.delete("/timelines/{timeline_id}/tracks/{track_id}")
def delete_track(
    project_id: str,
    timeline_id: str,
    track_id: str,
    svc: TimelineService = Depends(get_timeline_service),
) -> Dict[str, str]:
    """Delete a track and all its clips."""
    svc.delete_track(track_id)
    return {"message": f"Track '{track_id}' deleted."}


# ---------------------------------------------------------------------------
# Clip Operations (Validated Reversible Commands)
# ---------------------------------------------------------------------------

@router.post("/timelines/{timeline_id}/clips", response_model=TimelineClip)
def insert_clip(
    project_id: str,
    timeline_id: str,
    body: InsertClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Insert a media or overlay clip onto a track."""
    return cmd_svc.insert_clip(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/move", response_model=TimelineClip)
def move_clip(
    project_id: str,
    timeline_id: str,
    body: MoveClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Move clip to a new timeline start time or target track."""
    return cmd_svc.move_clip(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/trim", response_model=TimelineClip)
def trim_clip(
    project_id: str,
    timeline_id: str,
    body: TrimClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Trim clip in-point or out-point."""
    return cmd_svc.trim_clip(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/split", response_model=List[TimelineClip])
def split_clip(
    project_id: str,
    timeline_id: str,
    body: SplitClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[TimelineClip]:
    """Split a clip into two pieces at playhead/timestamp."""
    left, right = cmd_svc.split_clip(timeline_id, body, executed_by="user")
    return [left, right]


@router.delete("/timelines/{timeline_id}/clips/{clip_id}")
def delete_clip(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> Dict[str, str]:
    """Delete a clip (reversible via Undo)."""
    cmd_svc.delete_clip(timeline_id, clip_id, executed_by="user")
    return {"message": f"Clip '{clip_id}' deleted."}


@router.post("/timelines/{timeline_id}/clips/{clip_id}/duplicate", response_model=TimelineClip)
def duplicate_clip(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Duplicate a clip."""
    return cmd_svc.duplicate_clip(timeline_id, clip_id, executed_by="user")


@router.patch("/timelines/{timeline_id}/clips/{clip_id}", response_model=TimelineClip)
def update_clip_props(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    body: UpdateClipPropsRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Update volume, speed, transform, or content properties."""
    body.clip_id = clip_id
    return cmd_svc.update_clip_props(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/overlays/text", response_model=TimelineClip)
def add_text_overlay(
    project_id: str,
    timeline_id: str,
    body: AddTextOverlayRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Add a text overlay clip."""
    return cmd_svc.add_text_overlay(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/from-candidate", response_model=TimelineClip)
def add_candidate_clip(
    project_id: str,
    timeline_id: str,
    body: AddCandidateClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Add a discovered highlight candidate to the timeline sequence."""
    return cmd_svc.add_candidate_clip(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/from-candidates", response_model=List[TimelineClip])
def add_candidates_batch(
    project_id: str,
    timeline_id: str,
    body: AddCandidatesBatchRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[TimelineClip]:
    """Add multiple highlight candidates to the timeline sequence in batch."""
    return cmd_svc.add_candidates_batch(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/reorder", response_model=List[TimelineClip])
def reorder_clips(
    project_id: str,
    timeline_id: str,
    body: ReorderClipsRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[TimelineClip]:
    """Reorder clips sequentially on the primary track with ripple recalculation."""
    return cmd_svc.reorder_clips(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/link", response_model=List[TimelineClip])
def link_clips(
    project_id: str,
    timeline_id: str,
    body: LinkClipsRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[TimelineClip]:
    """Pair two clips to synchronize moves, splits, and trims."""
    c1, c2 = cmd_svc.link_clips(timeline_id, body, executed_by="user")
    return [c1, c2]


@router.post("/timelines/{timeline_id}/clips/unlink", response_model=TimelineClip)
def unlink_clip(
    project_id: str,
    timeline_id: str,
    body: UnlinkClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Sever the link between a clip and its partner."""
    return cmd_svc.unlink_clip(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/ripple-delete", response_model=List[TimelineClip])
def ripple_delete_clip(
    project_id: str,
    timeline_id: str,
    body: RippleDeleteClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[TimelineClip]:
    """Delete a clip and ripple subsequent clips left on unlocked tracks to close the gap."""
    return cmd_svc.ripple_delete_clip(timeline_id, body, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/ripple-trim", response_model=TimelineClip)
def ripple_trim_clip(
    project_id: str,
    timeline_id: str,
    body: RippleTrimClipRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Trim a clip boundary and shift subsequent clips on unlocked tracks."""
    return cmd_svc.ripple_trim_clip(timeline_id, body, executed_by="user")


@router.get("/timelines/{timeline_id}/validate", response_model=TimelineValidationResult)
@router.post("/timelines/{timeline_id}/validate", response_model=TimelineValidationResult)
def validate_sequence(
    project_id: str,
    timeline_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineValidationResult:
    """Pre-export sequence verification (media availability, bounds, gaps, durations)."""
    return cmd_svc.validate_sequence(timeline_id)


# ---------------------------------------------------------------------------
# Persistent History: Undo & Redo
# ---------------------------------------------------------------------------

@router.get("/timelines/{timeline_id}/history", response_model=TimelineHistoryResponse)
def get_history(
    project_id: str,
    timeline_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineHistoryResponse:
    """Inspect history log and undo/redo availability."""
    return cmd_svc.get_history(timeline_id)


@router.post("/timelines/{timeline_id}/history/undo", response_model=TimelineRecord)
def undo(
    project_id: str,
    timeline_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineRecord:
    """Revert the most recent operation."""
    return cmd_svc.undo(timeline_id)


@router.post("/timelines/{timeline_id}/history/redo", response_model=TimelineRecord)
def redo(
    project_id: str,
    timeline_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineRecord:
    """Reapply the next undone operation."""
    return cmd_svc.redo(timeline_id)


# ---------------------------------------------------------------------------
# AI Video Editor Assistant
# ---------------------------------------------------------------------------

@router.get("/timelines/{timeline_id}/ai/conversation", response_model=AIConversation)
def get_ai_conversation(
    project_id: str,
    timeline_id: str,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> AIConversation:
    """Retrieve active AI editing conversation and message history."""
    return ai_svc.get_or_create_conversation(project_id, timeline_id)


@router.post("/timelines/{timeline_id}/ai/messages", response_model=AIMessage)
def send_ai_message(
    project_id: str,
    timeline_id: str,
    body: SendAIMessageRequest,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> AIMessage:
    """Send natural language instruction to AI editor; returns answer or proposed plan."""
    conv = ai_svc.get_or_create_conversation(project_id, timeline_id)
    return ai_svc.send_message(conv.id, body)


@router.get("/timelines/{timeline_id}/ai/plans/{plan_id}", response_model=AIEditingPlan)
def get_plan(
    project_id: str,
    timeline_id: str,
    plan_id: str,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> AIEditingPlan:
    """Get AI editing plan details."""
    return ai_svc.get_plan(plan_id)


@router.post("/timelines/{timeline_id}/ai/plans/{plan_id}/approve", response_model=TimelineRecord)
def approve_plan(
    project_id: str,
    timeline_id: str,
    plan_id: str,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> TimelineRecord:
    """Approve and safely execute all operations in an AI editing plan."""
    return ai_svc.approve_and_execute_plan(plan_id)


@router.post("/timelines/{timeline_id}/ai/plans/{plan_id}/reject", response_model=AIEditingPlan)
def reject_plan(
    project_id: str,
    timeline_id: str,
    plan_id: str,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> AIEditingPlan:
    """Reject an AI editing plan."""
    return ai_svc.reject_plan(plan_id)


@router.get("/timelines/{timeline_id}/ai/plans", response_model=List[AIEditingPlan])
def list_plans(
    project_id: str,
    timeline_id: str,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> List[AIEditingPlan]:
    """List historical AI editing plans/revisions for timeline version tracking."""
    return ai_svc.list_plans(timeline_id)


@router.post("/timelines/{timeline_id}/ai/plans/{plan_id}/restore", response_model=TimelineRecord)
def restore_plan(
    project_id: str,
    timeline_id: str,
    plan_id: str,
    ai_svc: AIEditorService = Depends(get_ai_editor_service),
) -> TimelineRecord:
    """Restore and re-apply operations from an earlier AI editing plan revision."""
    return ai_svc.restore_plan(plan_id)


# ---------------------------------------------------------------------------
# Timeline Rendering Integration
# ---------------------------------------------------------------------------

@router.post("/timelines/{timeline_id}/render")
def render_timeline(
    project_id: str,
    timeline_id: str,
    body: TimelineRenderRequest,
    renderer: TimelineRenderer = Depends(get_timeline_renderer),
) -> Dict[str, Any]:
    """Render the timeline using the Milestone 8 FFmpeg export engine."""
    return renderer.submit_timeline_render(project_id, timeline_id, body)


# ---------------------------------------------------------------------------
# Audio Waveform Peak Extraction & Visualization
# ---------------------------------------------------------------------------

@router.get("/media/{media_asset_id}/audio/waveform", response_model=WaveformResponse)
def get_audio_waveform(
    project_id: str,
    media_asset_id: str,
    sample_rate: int = Query(default=100, ge=10, le=500),
    wf_svc: AudioWaveformService = Depends(get_waveform_service),
) -> WaveformResponse:
    """Retrieve cached audio amplitude waveform peaks for timeline canvas rendering."""
    return wf_svc.get_waveform(media_asset_id=media_asset_id, sample_rate=sample_rate, generate_if_missing=True)


@router.post("/media/{media_asset_id}/audio/waveform/generate", response_model=WaveformResponse)
def generate_audio_waveform(
    project_id: str,
    media_asset_id: str,
    sample_rate: int = Query(default=100, ge=10, le=500),
    wf_svc: AudioWaveformService = Depends(get_waveform_service),
) -> WaveformResponse:
    """Extract and cache audio amplitude peaks using FFmpeg PCM stream."""
    return wf_svc.generate_waveform(media_asset_id=media_asset_id, sample_rate=sample_rate)


@global_waveform_router.get("/{media_asset_id}/audio/waveform", response_model=WaveformResponse)
def get_global_audio_waveform(
    media_asset_id: str,
    sample_rate: int = Query(default=100, ge=10, le=500),
    wf_svc: AudioWaveformService = Depends(get_waveform_service),
) -> WaveformResponse:
    return wf_svc.get_waveform(media_asset_id=media_asset_id, sample_rate=sample_rate, generate_if_missing=True)


@global_waveform_router.post("/{media_asset_id}/audio/waveform/generate", response_model=WaveformResponse)
def generate_global_audio_waveform(
    media_asset_id: str,
    sample_rate: int = Query(default=100, ge=10, le=500),
    wf_svc: AudioWaveformService = Depends(get_waveform_service),
) -> WaveformResponse:
    return wf_svc.generate_waveform(media_asset_id=media_asset_id, sample_rate=sample_rate)


# ---------------------------------------------------------------------------
# Dynamic Karaoke Captions & Subtitle Styler Endpoints
# ---------------------------------------------------------------------------

@router.get("/timeline/captions/presets", response_model=List[CaptionPresetModel])
def list_caption_presets(
    project_id: str,
    caption_svc: CaptionService = Depends(get_caption_service),
) -> List[CaptionPresetModel]:
    """Retrieve available caption style presets."""
    return caption_svc.list_caption_presets()


@router.post("/timeline/{timeline_id}/captions/generate")
def generate_timeline_captions(
    project_id: str,
    timeline_id: str,
    body: GenerateCaptionsRequest,
    caption_svc: CaptionService = Depends(get_caption_service),
) -> Dict[str, Any]:
    """Generate speech-synchronized caption clips from media transcript onto a dedicated caption track."""
    track, clips = caption_svc.generate_caption_track_from_transcript(timeline_id, body)
    return {
        "track": track.model_dump(),
        "clips_count": len(clips),
        "clips": [c.model_dump() for c in clips[:10]],
    }


@router.post("/timeline/{timeline_id}/captions/merge", response_model=TimelineClip)
def merge_timeline_captions(
    project_id: str,
    timeline_id: str,
    body: Dict[str, List[str]],
    caption_svc: CaptionService = Depends(get_caption_service),
) -> TimelineClip:
    """Merge adjacent caption clips on the same track into a single block."""
    clip_ids = body.get("clip_ids", [])
    return caption_svc.merge_caption_clips(timeline_id, clip_ids)


@router.get("/timeline/{timeline_id}/captions/export")
def export_timeline_captions(
    project_id: str,
    timeline_id: str,
    format: str = Query(default="srt"),
    track_id: Optional[str] = Query(default=None),
    caption_svc: CaptionService = Depends(get_caption_service),
):
    """Export timeline captions directly as an SRT or WebVTT sidecar text file."""
    content = caption_svc.export_sidecar(timeline_id, format_type=format, track_id=track_id)
    media_type = "text/vtt" if format in ("vtt", "webvtt") else "application/x-subrip"
    from fastapi.responses import Response
    ext = "vtt" if format in ("vtt", "webvtt") else "srt"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="captions_{timeline_id[:8]}.{ext}"'},
    )


# ---------------------------------------------------------------------------
# P3.3 Video Effects, Color Grading & Transitions Endpoints
# ---------------------------------------------------------------------------

@router.get("/timelines/{timeline_id}/transitions", response_model=List[TimelineTransition])
def list_transitions(
    project_id: str,
    timeline_id: str,
    timeline_svc: TimelineService = Depends(get_timeline_service),
) -> List[TimelineTransition]:
    """Retrieve all video transitions configured on this timeline."""
    return timeline_svc.get_transitions(timeline_id)


@router.post("/timelines/{timeline_id}/transitions", response_model=TimelineTransition)
def create_transition(
    project_id: str,
    timeline_id: str,
    body: CreateTransitionRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineTransition:
    """Create a video transition between two adjacent clips on a video track."""
    return cmd_svc.create_transition(timeline_id, body, executed_by="user")


@router.patch("/timelines/{timeline_id}/transitions/{transition_id}", response_model=TimelineTransition)
def update_transition(
    project_id: str,
    timeline_id: str,
    transition_id: str,
    body: UpdateTransitionRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineTransition:
    """Update transition duration, type, or alignment."""
    return cmd_svc.update_transition(timeline_id, transition_id, body, executed_by="user")


@router.delete("/timelines/{timeline_id}/transitions/{transition_id}")
def delete_transition(
    project_id: str,
    timeline_id: str,
    transition_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> Dict[str, str]:
    """Remove a video transition between clips."""
    cmd_svc.delete_transition(timeline_id, transition_id, executed_by="user")
    return {"status": "deleted", "transition_id": transition_id}


@router.get("/timeline/effects/presets")
def get_video_effect_presets(project_id: str) -> List[Dict[str, Any]]:
    """Retrieve available stylistic video effect and color grading presets."""
    return VIDEO_EFFECT_PRESETS


@router.get("/timeline/transitions/presets")
def get_supported_transitions(project_id: str) -> List[Dict[str, Any]]:
    """Retrieve available video transition types, names, and default parameters."""
    return SUPPORTED_TRANSITIONS


# ---------------------------------------------------------------------------
# P3.4 Keyframe, Speed Ramping & Motion Graphics Endpoints
# ---------------------------------------------------------------------------

@router.post("/timelines/{timeline_id}/clips/{clip_id}/keyframes", response_model=TimelineClip)
def add_clip_keyframe(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    body: CreateKeyframeRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Add a spatial transform keyframe to a timeline clip."""
    return cmd_svc.add_keyframe(timeline_id, clip_id, body, executed_by="user")


@router.patch("/timelines/{timeline_id}/clips/{clip_id}/keyframes/{keyframe_id}", response_model=TimelineClip)
def update_clip_keyframe(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    keyframe_id: str,
    body: UpdateKeyframeRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Update a spatial transform keyframe on a clip."""
    return cmd_svc.update_keyframe(timeline_id, clip_id, keyframe_id, body, executed_by="user")


@router.delete("/timelines/{timeline_id}/clips/{clip_id}/keyframes/{keyframe_id}", response_model=TimelineClip)
def delete_clip_keyframe(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    keyframe_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Delete a spatial transform keyframe from a clip."""
    return cmd_svc.delete_keyframe(timeline_id, clip_id, keyframe_id, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/{clip_id}/speed-curve", response_model=TimelineClip)
def set_clip_speed_curve(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    body: SetSpeedCurveRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Set dynamic speed curve or piecewise ramp on a clip."""
    return cmd_svc.set_speed_curve(timeline_id, clip_id, body, executed_by="user")


@router.delete("/timelines/{timeline_id}/clips/{clip_id}/speed-curve", response_model=TimelineClip)
def clear_clip_speed_curve(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Reset dynamic speed curve to static playback speed."""
    return cmd_svc.clear_speed_curve(timeline_id, clip_id, executed_by="user")


@router.post("/timelines/{timeline_id}/clips/{clip_id}/motion-preset", response_model=TimelineClip)
def apply_clip_motion_preset(
    project_id: str,
    timeline_id: str,
    clip_id: str,
    body: ApplyMotionPresetRequest,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> TimelineClip:
    """Apply a motion graphics preset template (lower third, banner, title) to a clip."""
    return cmd_svc.apply_motion_preset(timeline_id, clip_id, body, executed_by="user")


@router.get("/timeline/motion/presets", response_model=List[MotionGraphicsPreset])
def list_motion_graphics_presets(
    project_id: str,
    category: Optional[str] = None,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[MotionGraphicsPreset]:
    """Retrieve available motion graphics presets."""
    return cmd_svc.list_motion_presets(category=category)


global_timeline_router = APIRouter(prefix="/timeline", tags=["timeline"])


@global_timeline_router.get("/effects/presets")
def get_global_video_effect_presets() -> List[Dict[str, Any]]:
    return VIDEO_EFFECT_PRESETS


@global_timeline_router.get("/transitions/presets")
def get_global_supported_transitions() -> List[Dict[str, Any]]:
    return SUPPORTED_TRANSITIONS


@global_timeline_router.get("/motion/presets", response_model=List[MotionGraphicsPreset])
def get_global_motion_graphics_presets(
    category: Optional[str] = None,
    cmd_svc: TimelineCommandService = Depends(get_command_service),
) -> List[MotionGraphicsPreset]:
    return cmd_svc.list_motion_presets(category=category)
