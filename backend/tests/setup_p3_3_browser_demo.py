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
    UpdateClipPropsRequest,
    TransitionType,
    TransitionAlignment,
    VideoProps,
    ColorGradingProps,
    VideoEffectProps,
    ClipType,
)

def setup():
    tl_service = TimelineService()
    cmd_service = TimelineCommandService()
    layout = tl_service.layout
    
    # 1. Create a clean active timeline for 'default'
    tl = tl_service.create_timeline(
        project_id="default",
        request=CreateTimelineRequest(
            name="P3.3 Acceptance - Transitions & Video Effects",
            create_default_tracks=True,
            fps=30,
            canvas_width=1920,
            canvas_height=1080
        )
    )
    print(f"Created timeline: {tl.id} - {tl.name}")
    
    # Identify V1 Main Video track
    v1_track = next(t for t in tl.tracks if t.name == "V1 - Main Video")
    
    # Insert Clip 1 (0.0 to 4.0s)
    req1 = InsertClipRequest(
        track_id=v1_track.id,
        clip_type=ClipType.VIDEO,
        name="Visionquest Part 1 (Cinematic)",
        timeline_start=0.0,
        duration=4.0,
        source_in=10.0,
        source_media_id="med_290ccbe1f97d",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                brightness=5.0,
                contrast=20.0,
                saturation=10.0,
                temperature=25.0,
                tint=5.0
            ),
            effects=VideoEffectProps(
                sharpen=0.5,
                vignette=15.0
            ),
            fade_in=0.5
        )
    )
    clip1 = cmd_service.insert_clip(tl.id, req1)
    print(f"Inserted clip 1: {clip1.id}")
    
    # Insert Clip 2 (4.0 to 8.0s)
    req2 = InsertClipRequest(
        track_id=v1_track.id,
        clip_type=ClipType.VIDEO,
        name="Visionquest Part 2 (Noir)",
        timeline_start=4.0,
        duration=4.0,
        source_in=20.0,
        source_media_id="med_290ccbe1f97d",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                contrast=30.0,
                saturation=-100.0
            ),
            effects=VideoEffectProps(
                vignette=40.0,
                is_grayscale=True
            ),
            fade_out=0.75
        )
    )
    clip2 = cmd_service.insert_clip(tl.id, req2)
    print(f"Inserted clip 2: {clip2.id}")
    
    # Create Transition between Clip 1 and Clip 2
    trans_req = CreateTransitionRequest(
        track_id=v1_track.id,
        from_clip_id=clip1.id,
        to_clip_id=clip2.id,
        transition_type=TransitionType.DISSOLVE,
        duration=1.0,
        alignment=TransitionAlignment.CENTER
    )
    trans = cmd_service.create_transition(tl.id, trans_req)
    print(f"Created transition: {trans.id} ({trans.transition_type})")
    
    # Set this timeline as the active timeline for default
    with sqlite_session(layout.db_file) as conn:
        conn.execute("UPDATE timelines SET is_active = 0 WHERE project_id = 'default'")
        conn.execute("UPDATE timelines SET is_active = 1 WHERE id = ?", (tl.id,))
    print(f"Set timeline {tl.id} as active for default.")

if __name__ == "__main__":
    setup()
