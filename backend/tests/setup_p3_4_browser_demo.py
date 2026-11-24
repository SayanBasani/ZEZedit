import sys
import uuid
from pathlib import Path
from datetime import datetime, timezone

REPO_ROOT = Path("D:/ZezEdit")
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.timeline_service import TimelineService
from app.services.timeline_command_service import TimelineCommandService
from app.models.timeline import (
    CreateTimelineRequest,
    InsertClipRequest,
    CreateTransitionRequest,
    CreateKeyframeRequest,
    SetSpeedCurveRequest,
    ApplyMotionPresetRequest,
    TransitionType,
    TransitionAlignment,
    VideoProps,
    ColorGradingProps,
    VideoEffectProps,
    ClipType,
    KeyframeEasing,
)

def setup():
    tl_service = TimelineService()
    cmd_service = TimelineCommandService()
    layout = tl_service.layout

    # 1. Create a clean active timeline for 'default'
    tl = tl_service.create_timeline(
        project_id="default",
        request=CreateTimelineRequest(
            name="P3.4 Acceptance - Speed Ramping, Keyframing & Motion Graphics",
            create_default_tracks=True,
            fps=30,
            canvas_width=1920,
            canvas_height=1080
        )
    )
    print(f"Created timeline: {tl.id} - {tl.name}")

    # Identify tracks
    v1_track = next(t for t in tl.tracks if t.name == "V1 - Main Video")
    ov1_track = next((t for t in tl.tracks if t.track_type == "overlay"), None)
    if not ov1_track:
        ov1_track = cmd_service.add_track(tl.id, "overlay", "OV1 - Motion Overlays")

    # Insert Clip 1 (0.0 to 6.0s)
    req1 = InsertClipRequest(
        track_id=v1_track.id,
        clip_type=ClipType.VIDEO,
        name="Visionquest Hero (Speed Ramped & Keyframed)",
        timeline_start=0.0,
        duration=6.0,
        source_in=10.0,
        source_media_id="med_290ccbe1f97d",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                brightness=5.0,
                contrast=15.0,
                saturation=10.0,
                temperature=20.0,
            ),
            effects=VideoEffectProps(
                sharpen=0.5,
                vignette=15.0,
            ),
            fade_in=0.5,
        ),
    )
    clip1 = cmd_service.insert_clip(tl.id, req1)
    print(f"Inserted clip 1: {clip1.id}")

    # Add spatial keyframes to Clip 1
    kf1 = cmd_service.add_keyframe(
        tl.id,
        clip1.id,
        CreateKeyframeRequest(time_offset=0.0, x=0.0, y=0.0, scale=1.0, rotation=0.0, easing=KeyframeEasing.EASE_IN_OUT),
    )
    kf2 = cmd_service.add_keyframe(
        tl.id,
        clip1.id,
        CreateKeyframeRequest(time_offset=2.5, x=45.0, y=-25.0, scale=1.25, rotation=3.0, easing=KeyframeEasing.EASE_IN_OUT),
    )
    kf3 = cmd_service.add_keyframe(
        tl.id,
        clip1.id,
        CreateKeyframeRequest(time_offset=5.5, x=80.0, y=-40.0, scale=1.35, rotation=0.0, easing=KeyframeEasing.EASE_OUT),
    )
    print(f"Added 3 transform keyframes to {clip1.id}")

    # Apply speed curve preset ("hero") to Clip 1
    cmd_service.set_speed_curve(
        tl.id,
        clip1.id,
        SetSpeedCurveRequest(preset_name="hero", sync_linked_audio=False),
    )
    print(f"Applied hero speed curve to {clip1.id}")

    # Re-fetch clip1 to get its actual timeline_end after speed ramping
    tl_updated = tl_service.get_timeline(tl.id)
    clip1_updated = next(c for t in tl_updated.tracks for c in t.clips if c.id == clip1.id)
    c1_end = clip1_updated.timeline_end

    # Insert Clip 2 (after clip1)
    req2 = InsertClipRequest(
        track_id=v1_track.id,
        clip_type=ClipType.VIDEO,
        name="Visionquest Noir B&W",
        timeline_start=c1_end,
        duration=5.0,
        source_in=30.0,
        source_media_id="med_290ccbe1f97d",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                contrast=25.0,
                saturation=-100.0,
            ),
            effects=VideoEffectProps(
                vignette=35.0,
                is_grayscale=True,
            ),
            fade_out=0.5,
        ),
    )
    clip2 = cmd_service.insert_clip(tl.id, req2)
    print(f"Inserted clip 2: {clip2.id}")

    # Create Dissolve Transition between Clip 1 and Clip 2
    trans_req = CreateTransitionRequest(
        track_id=v1_track.id,
        from_clip_id=clip1.id,
        to_clip_id=clip2.id,
        transition_type=TransitionType.DISSOLVE,
        duration=1.0,
        alignment=TransitionAlignment.CENTER,
    )
    trans = cmd_service.create_transition(tl.id, trans_req)
    print(f"Created transition: {trans.id} ({trans.transition_type})")

    # Insert Motion Graphics Lower Third on Overlay Track
    req_ov = InsertClipRequest(
        track_id=ov1_track.id,
        clip_type=ClipType.OVERLAY,
        name="Visionquest Lower Third",
        timeline_start=1.0,
        duration=4.5,
        source_in=0.0,
    )
    ov_clip = cmd_service.insert_clip(tl.id, req_ov)
    cmd_service.apply_motion_preset(
        tl.id,
        ov_clip.id,
        ApplyMotionPresetRequest(
            preset_id="mg_preset_lower_third_minimal",
            title_text="VISIONQUEST 2.0",
            subtitle_text="P3.4 Speed Ramping & Motion Graphics",
        ),
    )
    print(f"Created lower third clip: {ov_clip.id}")

    # Set this timeline as the active timeline for default
    with sqlite_session(layout.db_file) as conn:
        conn.execute("UPDATE timelines SET is_active = 0 WHERE project_id = 'default'")
        conn.execute("UPDATE timelines SET is_active = 1 WHERE id = ?", (tl.id,))
    print(f"Set timeline {tl.id} as active for default.")

if __name__ == "__main__":
    setup()
