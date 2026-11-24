r"""
P3.4 Automated Test Suite: Speed Ramping, Transform Keyframing & Motion Graphics
Milestone: P3.4 (Module F: Timeline Editor & Module I: Rendering & Export Integration)

Verifies:
1. Migration 0031: Schema integrity, columns, tables, and constraints.
2. Model validation: KeyframeEasing, TransformKeyframe, SpeedSegment, MotionProps,
   MotionGraphicsPreset, evaluate_transform, calculate_effective_duration.
3. Timeline Command Service:
   - add_keyframe, update_keyframe, delete_keyframe, undo/redo cycle.
   - set_speed_curve, clear_speed_curve, linked audio syncing, undo/redo.
   - split_clip with keyframe rebasing.
   - apply_motion_preset, list_motion_presets.
4. Timeline Renderer & FFmpeg compilation:
   - _build_piecewise_speed_expr (nested if(lt(T,...))) with fps timestamp stabilization.
   - _build_atempo_filter (chaining for speeds < 0.5 or > 2.0).
5. Caption Engine:
   - generate_timeline_ass_file with motion graphics lower third formatting.
6. REST API:
   - Keyframe CRUD endpoints.
   - Speed curve endpoints.
   - Motion preset list and apply endpoints.
"""

import pytest
import sqlite3
import json
import math
from typing import Dict, Any

from app.core.config import get_settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from pathlib import Path
from app.models.timeline import (
    KeyframeEasing,
    TransformKeyframe,
    SpeedInterpolation,
    SpeedSegment,
    MotionGraphicsPreset,
    MotionProps,
    TimelineClip,
    ClipType,
    InsertClipRequest,
    SplitClipRequest,
    LinkClipsRequest,
    CreateKeyframeRequest,
    UpdateKeyframeRequest,
    SetSpeedCurveRequest,
    ApplyMotionPresetRequest,
)
from app.services.timeline_service import TimelineService
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import (
    TimelineRenderer,
    _build_piecewise_speed_expr,
    _build_atempo_filter,
)
from app.services.caption_engine import CaptionEngine


@pytest.fixture
def test_db():
    settings = get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    with sqlite_session(layout.db_file) as conn:
        yield conn


@pytest.fixture
def setup_test_project_and_timeline(test_db):
    """Sets up a test project and default timeline with video and audio tracks."""
    cursor = test_db.cursor()
    cursor.execute("SELECT id FROM projects LIMIT 1")
    row = cursor.fetchone()
    if row:
        project_id = row[0]
    else:
        project_id = "test_p3_4_project"
        cursor.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at) VALUES (?, ?, 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (project_id, "P3.4 Test Project", project_id),
        )
        test_db.commit()

    tl_service = TimelineService()
    timeline = tl_service.get_or_create_default_timeline(project_id)
    cmd_service = TimelineCommandService()

    video_track = next((t for t in timeline.tracks if t.track_type == "video"), None)
    if not video_track:
        video_track = cmd_service.add_track(timeline.id, "video", "Main Video")

    audio_track = next((t for t in timeline.tracks if t.track_type == "audio"), None)
    if not audio_track:
        audio_track = cmd_service.add_track(timeline.id, "audio", "Main Audio")

    yield {
        "project_id": project_id,
        "timeline_id": timeline.id,
        "video_track_id": video_track.id,
        "audio_track_id": audio_track.id,
        "cmd_service": cmd_service,
        "tl_service": tl_service,
    }


def test_migration_0031_schema_integrity(test_db):
    """Verifies that migration 0031 created motion_graphics_presets and motion_props column."""
    cursor = test_db.cursor()

    # Check motion_props column on timeline_clips
    cursor.execute("PRAGMA table_info(timeline_clips)")
    cols = {row[1]: row for row in cursor.fetchall()}
    assert "motion_props" in cols, "motion_props column missing from timeline_clips"
    assert "TEXT" in cols["motion_props"][2].upper()

    # Check motion_graphics_presets table
    cursor.execute("PRAGMA table_info(motion_graphics_presets)")
    mg_cols = {row[1]: row for row in cursor.fetchall()}
    assert "id" in mg_cols
    assert "name" in mg_cols
    assert "category" in mg_cols
    assert "template_data_json" in mg_cols

    # Check seeded presets
    cursor.execute("SELECT COUNT(*) FROM motion_graphics_presets")
    count = cursor.fetchone()[0]
    assert count >= 4, f"Expected at least 4 seeded motion graphics presets, found {count}"


def test_motion_props_evaluate_transform():
    """Verifies spatial keyframe evaluation with linear, ease_in, ease_out, ease_in_out."""
    kfs = [
        TransformKeyframe(id="kf1", time_offset=0.0, x=0.0, y=0.0, scale=1.0, rotation=0.0, easing=KeyframeEasing.LINEAR),
        TransformKeyframe(id="kf2", time_offset=2.0, x=100.0, y=50.0, scale=2.0, rotation=90.0, easing=KeyframeEasing.EASE_IN_OUT),
        TransformKeyframe(id="kf3", time_offset=4.0, x=200.0, y=100.0, scale=1.0, rotation=0.0, easing=KeyframeEasing.EASE_OUT),
    ]
    props = MotionProps(keyframes=kfs)

    # At start
    t0 = props.evaluate_transform(0.0)
    assert t0["x"] == 0.0
    assert t0["y"] == 0.0
    assert t0["scale"] == 1.0
    assert t0["rotation"] == 0.0
    assert t0["opacity"] == 1.0

    # Linear midpoint between 0.0 and 2.0 (t=1.0)
    t1 = props.evaluate_transform(1.0)
    assert math.isclose(t1["x"], 50.0, rel_tol=1e-3)
    assert math.isclose(t1["y"], 25.0, rel_tol=1e-3)
    assert math.isclose(t1["scale"], 1.5, rel_tol=1e-3)
    assert math.isclose(t1["rotation"], 45.0, rel_tol=1e-3)

    # At kf2 (t=2.0)
    t2 = props.evaluate_transform(2.0)
    assert math.isclose(t2["x"], 100.0, rel_tol=1e-3)
    assert math.isclose(t2["scale"], 2.0, rel_tol=1e-3)

    # Ease-in-out midpoint between 2.0 and 4.0 (t=3.0) -> p=0.5
    # For ease_in_out, at p=0.5, 0.5 * (1 - cos(pi/2)) = 0.5
    t3 = props.evaluate_transform(3.0)
    assert math.isclose(t3["x"], 150.0, rel_tol=1e-3)
    assert math.isclose(t3["scale"], 1.5, rel_tol=1e-3)

    # Past end clamps to last
    t_past = props.evaluate_transform(5.0)
    assert t_past["x"] == 200.0
    assert t_past["y"] == 100.0
    assert t_past["scale"] == 1.0
    assert t_past["rotation"] == 0.0


def test_motion_props_calculate_effective_duration():
    """Verifies effective duration calculation for piecewise speed segments."""
    # Constant 1.0x for 2s, 0.5x slow-mo for 2s source (takes 4s), 2.0x fast for 2s source (takes 1s)
    # Total source = 6s. Effective = 2/1.0 + 2/0.5 + 2/2.0 = 2 + 4 + 1 = 7.0s
    segs = [
        SpeedSegment(start_offset=0.0, end_offset=2.0, speed=1.0, interpolation=SpeedInterpolation.CONSTANT),
        SpeedSegment(start_offset=2.0, end_offset=4.0, speed=0.5, interpolation=SpeedInterpolation.SMOOTH),
        SpeedSegment(start_offset=4.0, end_offset=6.0, speed=2.0, interpolation=SpeedInterpolation.SMOOTH),
    ]
    props = MotionProps(speed_segments=segs)
    eff_dur = props.calculate_effective_duration(source_duration=6.0, fallback_speed=1.0)
    assert math.isclose(eff_dur, 7.0, rel_tol=1e-3)


def _find_clip(tl_svc: TimelineService, timeline_id: str, clip_id: str):
    tl = tl_svc.get_timeline(timeline_id)
    for track in tl.tracks:
        for c in track.clips:
            if c.id == clip_id:
                return c
    return None


def test_keyframe_crud_and_undo_redo(setup_test_project_and_timeline):
    """Verifies add_keyframe, update_keyframe, delete_keyframe with full undo/redo."""
    env = setup_test_project_and_timeline
    cmd_svc: TimelineCommandService = env["cmd_service"]
    tl_svc: TimelineService = env["tl_service"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]

    # Insert video clip
    clip = cmd_svc.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Keyframe Test Clip",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
        ),
    )

    # 1. Add keyframe
    req = CreateKeyframeRequest(time_offset=2.5, x=40.0, y=-30.0, scale=1.2, rotation=15.0, easing=KeyframeEasing.EASE_IN)
    clip_after_kf = cmd_svc.add_keyframe(timeline_id, clip.id, req)
    assert len(clip_after_kf.motion_props.keyframes) == 1
    kf = clip_after_kf.motion_props.keyframes[0]
    assert math.isclose(kf.time_offset, 2.5)
    assert kf.x == 40.0
    assert kf.easing == KeyframeEasing.EASE_IN

    # Undo add keyframe
    cmd_svc.undo(timeline_id)
    clip_undone = _find_clip(tl_svc, timeline_id, clip.id)
    assert len(clip_undone.motion_props.keyframes) == 0

    # Redo add keyframe
    cmd_svc.redo(timeline_id)
    clip_redone = _find_clip(tl_svc, timeline_id, clip.id)
    assert len(clip_redone.motion_props.keyframes) == 1
    kf_id = clip_redone.motion_props.keyframes[0].id

    # 2. Update keyframe
    up_req = UpdateKeyframeRequest(x=80.0, scale=1.5, easing=KeyframeEasing.EASE_OUT)
    clip_updated = cmd_svc.update_keyframe(timeline_id, clip.id, kf_id, up_req)
    assert clip_updated.motion_props.keyframes[0].x == 80.0
    assert clip_updated.motion_props.keyframes[0].scale == 1.5
    assert clip_updated.motion_props.keyframes[0].easing == KeyframeEasing.EASE_OUT

    # Undo update
    cmd_svc.undo(timeline_id)
    clip_u_undone = _find_clip(tl_svc, timeline_id, clip.id)
    assert clip_u_undone.motion_props.keyframes[0].x == 40.0

    # Redo update
    cmd_svc.redo(timeline_id)
    clip_u_redone = _find_clip(tl_svc, timeline_id, clip.id)
    assert clip_u_redone.motion_props.keyframes[0].x == 80.0

    # 3. Delete keyframe
    clip_deleted = cmd_svc.delete_keyframe(timeline_id, clip.id, kf_id)
    assert len(clip_deleted.motion_props.keyframes) == 0

    # Undo delete
    cmd_svc.undo(timeline_id)
    clip_d_undone = _find_clip(tl_svc, timeline_id, clip.id)
    assert len(clip_d_undone.motion_props.keyframes) == 1


def test_speed_curve_preset_and_audio_sync(setup_test_project_and_timeline):
    """Verifies applying a speed ramp curve, effective timeline duration update, and linked audio sync."""
    env = setup_test_project_and_timeline
    cmd_svc: TimelineCommandService = env["cmd_service"]
    tl_svc: TimelineService = env["tl_service"]
    timeline_id = env["timeline_id"]
    v_track_id = env["video_track_id"]
    a_track_id = env["audio_track_id"]

    # Insert linked video and audio clip
    v_clip = cmd_svc.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=v_track_id,
            clip_type=ClipType.VIDEO,
            name="Speed Ramp Video",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
        ),
    )
    a_clip = cmd_svc.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=a_track_id,
            clip_type=ClipType.AUDIO,
            name="Speed Ramp Audio",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
        ),
    )
    cmd_svc.link_clips(timeline_id, LinkClipsRequest(clip_a_id=v_clip.id, clip_b_id=a_clip.id))

    # Apply "hero" preset (1.0 -> 0.5 -> 1.5)
    req = SetSpeedCurveRequest(preset_name="hero", sync_linked_audio=True)
    v_updated = cmd_svc.set_speed_curve(timeline_id, v_clip.id, req)

    # Verify segments created
    assert len(v_updated.motion_props.speed_segments) == 3
    # Verify effective duration changed from 10.0
    expected_dur = v_updated.motion_props.calculate_effective_duration(10.0, 1.0)
    assert math.isclose(v_updated.timeline_end - v_updated.timeline_start, expected_dur, rel_tol=1e-3)

    # Verify linked audio clip was also updated in duration
    a_updated = _find_clip(tl_svc, timeline_id, a_clip.id)
    assert math.isclose(a_updated.timeline_end - a_updated.timeline_start, expected_dur, rel_tol=1e-3)
    assert len(a_updated.motion_props.speed_segments) == 3

    # Undo speed curve
    cmd_svc.undo(timeline_id)
    v_undone = _find_clip(tl_svc, timeline_id, v_clip.id)
    assert len(v_undone.motion_props.speed_segments) == 0
    assert math.isclose(v_undone.timeline_end, 10.0)

    # Redo speed curve
    cmd_svc.redo(timeline_id)
    v_redone = _find_clip(tl_svc, timeline_id, v_clip.id)
    assert len(v_redone.motion_props.speed_segments) == 3
    assert math.isclose(v_redone.timeline_end, expected_dur)


def test_split_clip_keyframe_rebasing(setup_test_project_and_timeline):
    """Verifies that splitting a clip rebases keyframe relative times across both halves."""
    env = setup_test_project_and_timeline
    cmd_svc: TimelineCommandService = env["cmd_service"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]

    clip = cmd_svc.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Clip to Split",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
        ),
    )

    # Add keyframes at 2.0s, 4.0s, 7.0s, 9.0s
    cmd_svc.add_keyframe(timeline_id, clip.id, CreateKeyframeRequest(time_offset=2.0, x=10.0))
    cmd_svc.add_keyframe(timeline_id, clip.id, CreateKeyframeRequest(time_offset=4.0, x=20.0))
    cmd_svc.add_keyframe(timeline_id, clip.id, CreateKeyframeRequest(time_offset=7.0, x=30.0))
    cmd_svc.add_keyframe(timeline_id, clip.id, CreateKeyframeRequest(time_offset=9.0, x=40.0))

    # Split at timeline time 5.0s
    left_clip, right_clip = cmd_svc.split_clip(timeline_id, SplitClipRequest(clip_id=clip.id, split_time=5.0))

    # Left clip has keyframes at 2.0 and 4.0
    assert len(left_clip.motion_props.keyframes) == 2
    assert math.isclose(left_clip.motion_props.keyframes[0].time_offset, 2.0)
    assert math.isclose(left_clip.motion_props.keyframes[1].time_offset, 4.0)

    # Right clip has keyframes rebased: 7.0 - 5.0 = 2.0s, 9.0 - 5.0 = 4.0s
    assert len(right_clip.motion_props.keyframes) == 2
    assert math.isclose(right_clip.motion_props.keyframes[0].time_offset, 2.0)
    assert math.isclose(right_clip.motion_props.keyframes[1].time_offset, 4.0)


def test_motion_graphics_preset_and_ass_compilation(setup_test_project_and_timeline):
    """Verifies applying motion graphics preset and generating libass dialogue styling."""
    env = setup_test_project_and_timeline
    cmd_svc: TimelineCommandService = env["cmd_service"]
    tl_svc: TimelineService = env["tl_service"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]

    clip = cmd_svc.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.OVERLAY,
            name="Lower Third Clip",
            timeline_start=1.0,
            duration=4.0,
            source_in=0.0,
        ),
    )

    req = ApplyMotionPresetRequest(
        preset_id="mg_preset_lower_third_minimal",
        title_text="Alice Vance",
        subtitle_text="Lead Engineer",
    )
    updated = cmd_svc.apply_motion_preset(timeline_id, clip.id, req)
    assert updated.motion_props.motion_graphics_preset_id == "mg_preset_lower_third_minimal"
    assert updated.motion_props.title_text == "Alice Vance"
    assert updated.motion_props.subtitle_text == "Lead Engineer"

    # Compile ASS file with CaptionEngine
    caption_engine = CaptionEngine()
    out_file = Path("storage/temp/test_motion_test.ass")
    ass_path = caption_engine.generate_ass_file_from_timeline_clips(
        clips=[updated],
        output_file_path=out_file,
        canvas_width=1920,
        canvas_height=1080,
    )
    assert ass_path is not None and ass_path.exists()
    with open(ass_path, "r", encoding="utf-8") as f:
        ass_content = f.read()

    assert "Alice Vance" in ass_content
    assert "Lead Engineer" in ass_content
    assert "\\move" in ass_content or "\\pos" in ass_content


def test_renderer_speed_expr_and_atempo_builder():
    """Verifies FFmpeg piecewise speed expression and chained atempo filter builders."""
    # 1. Piecewise speed expression
    segs = [
        SpeedSegment(start_offset=0.0, end_offset=2.0, speed=1.0, interpolation=SpeedInterpolation.CONSTANT),
        SpeedSegment(start_offset=2.0, end_offset=4.0, speed=0.5, interpolation=SpeedInterpolation.SMOOTH),
        SpeedSegment(start_offset=4.0, end_offset=6.0, speed=2.0, interpolation=SpeedInterpolation.SMOOTH),
    ]
    expr = _build_piecewise_speed_expr(segs)
    assert "if(lt(T" in expr

    # 2. Atempo filter builder chaining
    # Normal speed 1.5x -> single atempo
    f1 = _build_atempo_filter(1.5)
    assert f1 == "atempo=1.5000"

    # Extreme slow-mo 0.25x -> chained atempo=0.5,atempo=0.5
    f2 = _build_atempo_filter(0.25)
    assert "atempo=0.5" in f2

    # Fast speed 4.0x -> chained atempo=2.0,atempo=2.0
    f3 = _build_atempo_filter(4.0)
    assert "atempo=2.0" in f3


def test_rest_api_motion_and_speed_endpoints(setup_test_project_and_timeline):
    """Verifies REST API endpoints via FastAPI TestClient."""
    from fastapi.testclient import TestClient
    from app.main import app

    env = setup_test_project_and_timeline
    project_id = env["project_id"]
    timeline_id = env["timeline_id"]
    v_track_id = env["video_track_id"]
    client = TestClient(app)

    # 1. Get motion presets
    res = client.get(f"/api/v1/projects/{project_id}/timeline/motion/presets")
    assert res.status_code == 200
    presets = res.json()
    assert len(presets) >= 4

    # 2. Add clip
    res_clip = client.post(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/clips",
        json={
            "track_id": v_track_id,
            "name": "API Motion Clip",
            "clip_type": "video",
            "timeline_start": 0.0,
            "duration": 8.0,
            "source_in": 0.0,
        },
    )
    assert res_clip.status_code == 200
    clip_id = res_clip.json()["id"]

    # 3. Add keyframe
    res_kf = client.post(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/clips/{clip_id}/keyframes",
        json={"time_offset": 3.0, "x": 25.0, "y": -10.0, "scale": 1.15, "rotation": 4.0, "easing": "ease_in_out"},
    )
    assert res_kf.status_code == 200
    kf_data = res_kf.json()
    assert len(kf_data["motion_props"]["keyframes"]) == 1
    kf_id = kf_data["motion_props"]["keyframes"][0]["id"]

    # 4. Update keyframe
    res_up_kf = client.patch(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/clips/{clip_id}/keyframes/{kf_id}",
        json={"x": 50.0, "scale": 1.3},
    )
    assert res_up_kf.status_code == 200
    assert res_up_kf.json()["motion_props"]["keyframes"][0]["x"] == 50.0

    # 5. Apply speed curve
    res_sc = client.post(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/clips/{clip_id}/speed-curve",
        json={"preset_name": "hero", "sync_linked_audio": False},
    )
    assert res_sc.status_code == 200
    assert len(res_sc.json()["motion_props"]["speed_segments"]) == 3

    # 6. Apply motion preset
    res_mg = client.post(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/clips/{clip_id}/motion-preset",
        json={
            "preset_id": "mg_preset_lower_third_minimal",
            "title_text": "API Tester",
            "subtitle_text": "QA Lead",
        },
    )
    assert res_mg.status_code == 200
    assert res_mg.json()["motion_props"]["motion_graphics_preset_id"] == "mg_preset_lower_third_minimal"

    # 7. Delete keyframe
    res_del_kf = client.delete(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/clips/{clip_id}/keyframes/{kf_id}"
    )
    assert res_del_kf.status_code == 200
    assert len(res_del_kf.json()["motion_props"]["keyframes"]) == 0
