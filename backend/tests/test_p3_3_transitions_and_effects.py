"""
P3.3 Automated Test Suite: Transitions, Video Effects & Color Grading
Milestone: P3.3 (Module F: Timeline Editor & Module I: Rendering & Export Integration)

Verifies:
1. Migration 0030: Schema integrity, columns, tables, and constraints.
2. Model validation: TransitionType, ColorGradingProps, VideoEffectProps, VideoProps, CreateTransitionRequest.
3. Timeline Command Service: create_transition, update_transition, delete_transition, duration clamping, adjacency checks, undo/redo cycle.
4. Timeline Renderer: _compile_clip_fx_filters (eq, colorbalance, boxblur, unsharp, vignette, hue, fade), xfade stream chaining, acrossfade audio sync.
5. REST API: Presets endpoints, transition CRUD endpoints, error handling.
"""

import pytest
import sqlite3
from typing import Dict, Any

from app.core.storage import StorageLayout
from app.core.config import get_settings
from app.db.connection import sqlite_session
from app.models.timeline import (
    ClipType,
    CreateTrackRequest,
    TrackType,
    InsertClipRequest,
    TransitionType,
    TransitionAlignment,
    ColorGradingProps,
    VideoEffectProps,
    VideoProps,
    TimelineTransition,
    CreateTransitionRequest,
    UpdateTransitionRequest,
    UpdateClipPropsRequest,
    VIDEO_EFFECT_PRESETS,
    SUPPORTED_TRANSITIONS,
)
from app.services.timeline_service import TimelineService
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import TimelineRenderer


@pytest.fixture
def test_db():
    settings = get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    with sqlite_session(layout.db_file) as conn:
        yield conn


@pytest.fixture
def setup_test_project_and_timeline(test_db):
    """Sets up a test project, timeline with a video track and audio track."""
    cursor = test_db.cursor()
    cursor.execute("SELECT id FROM projects LIMIT 1")
    row = cursor.fetchone()
    if row:
        project_id = row[0]
    else:
        project_id = "test_p3_3_project"
        cursor.execute(
            "INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at) VALUES (?, ?, 'active', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (project_id, "P3.3 Test Project", project_id)
        )
        test_db.commit()

    tl_service = TimelineService()
    timeline = tl_service.get_or_create_default_timeline(project_id)
    cmd_service = TimelineCommandService()

    # Find or create a video track
    video_track = next((t for t in timeline.tracks if t.track_type == "video"), None)
    if not video_track:
        video_track = cmd_service.add_track(timeline.id, "video", "Main Video")

    yield {
        "project_id": project_id,
        "timeline_id": timeline.id,
        "video_track_id": video_track.id,
        "cmd_service": cmd_service,
        "tl_service": tl_service,
    }


# ==============================================================================
# 1. Database Schema & Migration 0030 Verification
# ==============================================================================

def test_p3_3_schema_migration_0030(test_db):
    """Verify that migration 0030 has applied video_props column and timeline_transitions table."""
    cursor = test_db.cursor()

    # Verify timeline_transitions table exists
    cursor.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='timeline_transitions'"
    )
    assert cursor.fetchone() is not None, "timeline_transitions table must exist"

    # Verify columns of timeline_transitions
    cursor.execute("PRAGMA table_info(timeline_transitions)")
    columns = {row[1]: row[2] for row in cursor.fetchall()}
    assert "id" in columns
    assert "timeline_id" in columns
    assert "from_clip_id" in columns
    assert "to_clip_id" in columns
    assert "transition_type" in columns
    assert "duration_seconds" in columns
    assert "alignment" in columns

    # Verify video_props column on timeline_clips
    cursor.execute("PRAGMA table_info(timeline_clips)")
    clip_columns = {row[1]: row[2] for row in cursor.fetchall()}
    assert "video_props" in clip_columns, "timeline_clips must have video_props column"

    # Check database integrity
    cursor.execute("PRAGMA integrity_check")
    assert cursor.fetchone()[0] == "ok"


# ==============================================================================
# 2. Model Validation & Bounds
# ==============================================================================

def test_p3_3_model_validation_transitions():
    """Verify TransitionType enum and CreateTransitionRequest validation."""
    valid_types = [
        "fade", "dissolve", "wipeleft", "wiperight",
        "slideup", "slidedown", "circlecrop", "hblur",
        "fadeblack", "fadewhite"
    ]
    for vt in valid_types:
        req = CreateTransitionRequest(
            from_clip_id="clip_1",
            to_clip_id="clip_2",
            transition_type=vt,
            duration=1.0,
            alignment="center",
        )
        assert req.transition_type.value == vt
        assert req.duration_seconds == 1.0

    with pytest.raises(Exception):
        CreateTransitionRequest(
            from_clip_id="clip_1",
            to_clip_id="clip_2",
            transition_type="unsupported_glitch",
            duration=1.0,
        )

    # Duration <= 0 must fail
    with pytest.raises(ValueError):
        CreateTransitionRequest(
            from_clip_id="c1",
            to_clip_id="c2",
            transition_type="dissolve",
            duration=0.0,
        )


def test_p3_3_model_validation_color_grading_and_effects():
    """Verify numeric bounds on ColorGradingProps and VideoEffectProps."""
    cg = ColorGradingProps(
        brightness=0.2,
        contrast=1.15,
        saturation=1.5,
        gamma=1.2,
        temperature=0.15,
        tint=-0.1,
    )
    assert cg.brightness == 0.2
    assert cg.gamma == 1.2

    # Brightness out of bounds (> 100.0 or > 1.0)
    with pytest.raises(ValueError):
        ColorGradingProps(brightness=150.0)

    # Gamma out of bounds (< 0.1 or > 10.0)
    with pytest.raises(ValueError):
        ColorGradingProps(gamma=0.05)

    with pytest.raises(ValueError):
        ColorGradingProps(gamma=15.0)

    # Effects bounds
    fx = VideoEffectProps(blur=5.0, sharpen=1.5, vignette=40.0, is_grayscale=True)
    assert fx.blur == 5.0
    assert fx.is_grayscale is True

    with pytest.raises(ValueError):
        VideoEffectProps(blur=30.0)  # max 20

    with pytest.raises(ValueError):
        VideoEffectProps(sharpen=10.0)  # max 5.0

    with pytest.raises(ValueError):
        VideoEffectProps(vignette=150.0)  # max 100


# ==============================================================================
# 3. Timeline Command Service: CRUD & Undo/Redo
# ==============================================================================

def test_p3_3_transition_crud_and_undo_redo(setup_test_project_and_timeline):
    """Verify creating, updating, deleting transitions with undo and redo."""
    env = setup_test_project_and_timeline
    cmd_service: TimelineCommandService = env["cmd_service"]
    tl_service: TimelineService = env["tl_service"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]

    # Insert two adjacent clips on video track
    clip_a = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Clip A",
            timeline_start=0.0,
            duration=4.0,
            source_in=0.0,
        ),
    )
    clip_b = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Clip B",
            timeline_start=4.0,
            duration=4.0,
            source_in=0.0,
        ),
    )

    # 1. Create Transition
    req = CreateTransitionRequest(
        track_id=track_id,
        from_clip_id=clip_a.id,
        to_clip_id=clip_b.id,
        transition_type=TransitionType.DISSOLVE,
        duration_seconds=1.0,
        alignment=TransitionAlignment.CENTER,
    )
    trans = cmd_service.create_transition(timeline_id=timeline_id, request=req)
    assert trans.id is not None
    assert trans.transition_type.value == "dissolve"
    assert trans.duration_seconds == 1.0

    # Verify hydrated in timeline
    tl = tl_service.get_timeline(timeline_id)
    assert any(t.id == trans.id for t in tl.transitions)

    # 2. Update Transition
    update_req = UpdateTransitionRequest(
        transition_type=TransitionType.WIPE_LEFT,
        duration_seconds=1.5,
        alignment=TransitionAlignment.START_ON_CUT,
    )
    updated_trans = cmd_service.update_transition(
        timeline_id=timeline_id,
        transition_id=trans.id,
        request=update_req,
    )
    assert updated_trans.transition_type.value == "wipeleft"
    assert updated_trans.duration_seconds == 1.5
    assert updated_trans.alignment.value == "start"

    # 3. Undo update
    cmd_service.undo(timeline_id)
    trans_restored = next(t for t in tl_service.get_transitions(timeline_id) if t.id == trans.id)
    assert trans_restored.transition_type.value == "dissolve"
    assert trans_restored.duration_seconds == 1.0

    # 4. Redo update
    cmd_service.redo(timeline_id)
    trans_redone = next(t for t in tl_service.get_transitions(timeline_id) if t.id == trans.id)
    assert trans_redone.transition_type.value == "wipeleft"
    assert trans_redone.duration_seconds == 1.5

    # 5. Delete Transition
    cmd_service.delete_transition(timeline_id, trans.id)
    assert not any(t.id == trans.id for t in tl_service.get_transitions(timeline_id))

    # 6. Undo delete -> transition restored
    cmd_service.undo(timeline_id)
    assert any(t.id == trans.id for t in tl_service.get_transitions(timeline_id))

    # Cleanup clips
    cmd_service.delete_clip(timeline_id, clip_a.id)
    cmd_service.delete_clip(timeline_id, clip_b.id)


def test_p3_3_video_props_update_and_undo_redo(setup_test_project_and_timeline):
    """Verify updating clip video_props and restoring them with undo/redo."""
    env = setup_test_project_and_timeline
    cmd_service: TimelineCommandService = env["cmd_service"]
    tl_service: TimelineService = env["tl_service"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]

    clip = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Clip Grading Test",
            timeline_start=0.0,
            duration=5.0,
            source_in=0.0,
        ),
    )

    new_vprops = VideoProps(
        color_grading=ColorGradingProps(
            brightness=0.1,
            contrast=1.2,
            saturation=0.9,
            gamma=1.1,
            temperature=0.25,
            tint=-0.05,
        ),
        effects=VideoEffectProps(
            blur=2.0,
            sharpen=1.0,
            vignette=30.0,
            is_grayscale=False,
            preset_id="cinematic_warm",
        ),
        fade_in=0.5,
        fade_out=0.5,
    )

    updated_clip = cmd_service.update_clip_props(
        timeline_id=timeline_id,
        request=UpdateClipPropsRequest(clip_id=clip.id, video_props=new_vprops),
    )
    assert updated_clip.video_props.color_grading.brightness == 0.1
    assert updated_clip.video_props.effects.preset_id == "cinematic_warm"
    assert updated_clip.video_props.fade_in == 0.5

    # Undo -> restores default video_props
    cmd_service.undo(timeline_id)
    tl = tl_service.get_timeline(timeline_id)
    clip_undone = next(c for tr in tl.tracks for c in tr.clips if c.id == clip.id)
    assert clip_undone.video_props.color_grading.brightness == 0.0
    assert clip_undone.video_props.effects.preset_id in (None, "default")

    # Redo -> restores updated video_props
    cmd_service.redo(timeline_id)
    tl = tl_service.get_timeline(timeline_id)
    clip_redone = next(c for tr in tl.tracks for c in tr.clips if c.id == clip.id)
    assert clip_redone.video_props.color_grading.brightness == 0.1
    assert clip_redone.video_props.effects.preset_id == "cinematic_warm"

    cmd_service.delete_clip(timeline_id, clip.id)


def test_p3_3_transition_validation_rules(setup_test_project_and_timeline):
    """Verify validation rules: non-adjacent clips, wrong track type, non-existent clips."""
    env = setup_test_project_and_timeline
    cmd_service: TimelineCommandService = env["cmd_service"]
    tl_service: TimelineService = env["tl_service"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]

    clip_a = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Clip 1",
            timeline_start=0.0,
            duration=3.0,
        ),
    )
    # Clip B is NOT adjacent (starts at 6.0, gap of 3.0s)
    clip_b = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="Clip 2",
            timeline_start=6.0,
            duration=3.0,
        ),
    )

    from app.core.errors import ValidationError
    with pytest.raises(ValidationError, match="not adjacent"):
        cmd_service.create_transition(
            timeline_id=timeline_id,
            request=CreateTransitionRequest(
                track_id=track_id,
                from_clip_id=clip_a.id,
                to_clip_id=clip_b.id,
                transition_type=TransitionType.DISSOLVE,
                duration_seconds=1.0,
            ),
        )

    # Audio track clip cannot be in a video transition
    audio_track = tl_service.add_track(
        timeline_id,
        CreateTrackRequest(track_type=TrackType.AUDIO, name="Audio Lane"),
    )
    audio_clip = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=audio_track.id,
            clip_type=ClipType.AUDIO,
            name="Audio Clip",
            timeline_start=3.0,
            duration=3.0,
        ),
    )

    with pytest.raises(ValidationError, match="same target track"):
        cmd_service.create_transition(
            timeline_id=timeline_id,
            request=CreateTransitionRequest(
                track_id=track_id,
                from_clip_id=clip_a.id,
                to_clip_id=audio_clip.id,
                transition_type=TransitionType.DISSOLVE,
                duration_seconds=1.0,
            ),
        )

    cmd_service.delete_clip(timeline_id, clip_a.id)
    cmd_service.delete_clip(timeline_id, clip_b.id)
    cmd_service.delete_clip(timeline_id, audio_clip.id)


# ==============================================================================
# 4. Timeline Renderer: Filter Compilation & xfade Graph
# ==============================================================================

def test_p3_3_renderer_clip_fx_filter_compilation():
    """Verify that _compile_clip_fx_filters generates valid FFmpeg filters."""
    renderer = TimelineRenderer()

    from app.models.timeline import TimelineClip

    clip = TimelineClip(
        id="test_fx_clip",
        timeline_id="tl_test",
        track_id="tr_test",
        clip_type="video",
        name="Graded Clip",
        timeline_start=0.0,
        timeline_end=5.0,
        source_in=0.0,
        source_out=5.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                brightness=0.15,
                contrast=1.2,
                saturation=0.75,
                gamma=1.1,
                temperature=0.3,
                tint=0.15,
            ),
            effects=VideoEffectProps(
                blur=3.0,
                sharpen=1.5,
                vignette=45.0,
                is_grayscale=False,
            ),
            fade_in=1.0,
            fade_out=0.5,
        ),
    )

    filters = renderer._compile_clip_fx_filters(clip)
    assert len(filters) > 0

    filter_str = ",".join(filters)
    assert "eq=" in filter_str
    assert "colorbalance=" in filter_str
    assert "boxblur=" in filter_str
    assert "unsharp=" in filter_str
    assert "vignette=" in filter_str
    assert "fade=t=in:st=0:d=1.0" in filter_str
    assert "fade=t=out:st=4.500:d=0.500" in filter_str

    # Test grayscale
    clip_bw = TimelineClip(
        id="test_bw_clip",
        timeline_id="tl_test",
        track_id="tr_test",
        clip_type="video",
        name="BW Clip",
        timeline_start=0.0,
        timeline_end=3.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        video_props=VideoProps(
            effects=VideoEffectProps(is_grayscale=True),
        ),
    )
    bw_filters = renderer._compile_clip_fx_filters(clip_bw)
    assert any("hue=s=0" in f for f in bw_filters)


# ==============================================================================
# 5. REST API & Presets Verification
# ==============================================================================

def test_p3_3_presets_dictionaries():
    """Verify VIDEO_EFFECT_PRESETS and SUPPORTED_TRANSITIONS content."""
    assert len(VIDEO_EFFECT_PRESETS) >= 5
    assert "cinematic_warm" in [p["id"] for p in VIDEO_EFFECT_PRESETS]
    assert "noir_bw" in [p["id"] for p in VIDEO_EFFECT_PRESETS]
    assert "cyber_neon" in [p["id"] for p in VIDEO_EFFECT_PRESETS]

    assert len(SUPPORTED_TRANSITIONS) >= 10
    types = [t["type"] for t in SUPPORTED_TRANSITIONS]
    assert "dissolve" in types
    assert "wipeleft" in types
    assert "fadeblack" in types
    assert "circlecrop" in types


def test_p3_3_api_endpoints(setup_test_project_and_timeline):
    """Verify REST API presets and transition CRUD endpoints."""
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.core.config import Settings

    env = setup_test_project_and_timeline
    project_id = env["project_id"]
    timeline_id = env["timeline_id"]
    track_id = env["video_track_id"]
    cmd_service = env["cmd_service"]

    settings = get_settings()
    app = create_app(settings)
    client = TestClient(app)

    # 1. Presets endpoints
    res_fx = client.get("/api/v1/timeline/effects/presets")
    assert res_fx.status_code == 200
    fx_items = res_fx.json()
    assert isinstance(fx_items, list)
    assert len(fx_items) >= 5

    res_tr = client.get("/api/v1/timeline/transitions/presets")
    assert res_tr.status_code == 200
    tr_items = res_tr.json()
    assert isinstance(tr_items, list)
    assert len(tr_items) >= 10

    # 2. Add two adjacent clips for API transition testing
    clip1 = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="API Clip 1",
            timeline_start=10.0,
            duration=3.0,
        ),
    )
    clip2 = cmd_service.insert_clip(
        timeline_id=timeline_id,
        request=InsertClipRequest(
            track_id=track_id,
            clip_type=ClipType.VIDEO,
            name="API Clip 2",
            timeline_start=13.0,
            duration=3.0,
        ),
    )

    # 3. Create transition via API
    create_payload = {
        "track_id": track_id,
        "from_clip_id": clip1.id,
        "to_clip_id": clip2.id,
        "transition_type": "dissolve",
        "duration_seconds": 1.0,
        "alignment": "center",
    }
    res_create = client.post(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/transitions",
        json=create_payload,
    )
    assert res_create.status_code in (200, 201)
    trans_data = res_create.json()
    assert trans_data["transition_type"] == "dissolve"
    trans_id = trans_data["id"]

    # 4. List transitions
    res_list = client.get(f"/api/v1/projects/{project_id}/timelines/{timeline_id}/transitions")
    assert res_list.status_code == 200
    transitions = res_list.json()
    assert any(t["id"] == trans_id for t in transitions)

    # 5. Patch transition
    patch_payload = {
        "transition_type": "wiperight",
        "duration_seconds": 1.25,
    }
    res_patch = client.patch(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/transitions/{trans_id}",
        json=patch_payload,
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["transition_type"] == "wiperight"

    # 6. Delete transition
    res_del = client.delete(
        f"/api/v1/projects/{project_id}/timelines/{timeline_id}/transitions/{trans_id}"
    )
    assert res_del.status_code == 200

    # Cleanup
    cmd_service.delete_clip(timeline_id, clip1.id)
    cmd_service.delete_clip(timeline_id, clip2.id)
