"""Integration and unit tests for P3.2 Caption Service & API Endpoints."""

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.timeline import (
    CaptionAnimationPreset,
    ClipType,
    CreateTimelineRequest,
    GenerateCaptionsRequest,
    SplitClipRequest,
    TrackSubtype,
    TrackType,
)
from app.services.caption_service import CaptionService
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_service import TimelineService


@pytest.fixture
def test_env(tmp_path: Path):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()

    settings = Settings(
        storage_root=storage_root,
        environment="testing",
        log_level="DEBUG",
    )

    run_migrations(
        db_path=layout.db_file,
        migrations_dir=settings.migrations_dir,
        backup_dir=layout.backups,
    )

    now = "2026-11-22T00:00:00Z"
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at)
            VALUES ('proj_1', 'P3.2 Test Project', 'active', 'proj_1', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, file_size_bytes, duration_seconds,
                media_type, availability_status, created_at, updated_at
            ) VALUES ('med_1', 'proj_1', 'dialogue.mp4', 'storage/media/dialogue.mp4', 5000000, 30.0, 'video', 'ready', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO analysis_runs (
                id, project_id, media_asset_id, status, error_message, created_at, updated_at
            ) VALUES ('run_1', 'proj_1', 'med_1', 'completed', NULL, ?, ?)
            """,
            (now, now),
        )
        # Seed transcript segment with zero-duration and sub-threshold words to verify conditioning
        words_data = [
            {"word": "Vijan", "start": 1.18, "end": 1.86, "probability": 0.9},
            {"word": "Quest", "start": 1.86, "end": 2.24, "probability": 0.95},
            {"word": "program", "start": 2.24, "end": 2.78, "probability": 0.8},
            {"word": "ke", "start": 2.78, "end": 2.78, "probability": 0.5},  # 0-duration word!
            {"word": "pichli", "start": 2.78, "end": 3.20, "probability": 0.7},
            {"word": "files.", "start": 3.20, "end": 3.80, "probability": 0.9},
        ]
        conn.execute(
            """
            INSERT INTO transcript_segments (
                id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, words_json, created_at
            ) VALUES ('seg_1', 'run_1', 'med_1', 1.18, 3.80, 'Vijan Quest program ke pichli files.', 'hi', 0.85, ?, ?)
            """,
            (json.dumps(words_data), now),
        )

    tl_svc = TimelineService(settings=settings)
    tl = tl_svc.create_timeline("proj_1", CreateTimelineRequest(name="Sequence 1"))

    # Add a main video track and clip to establish source_media_id in timeline
    cmd_svc = TimelineCommandService(settings=settings)
    v_track = tl.tracks[0]
    from app.models.timeline import InsertClipRequest
    cmd_svc.insert_clip(
        timeline_id=tl.id,
        request=InsertClipRequest(
            track_id=v_track.id,
            source_media_id="med_1",
            clip_type=ClipType.VIDEO,
            name="Main Video",
            timeline_start=0.0,
            duration=30.0,
            source_in=0.0,
        ),
    )

    cap_svc = CaptionService(settings=settings)
    app = create_app(settings)
    client = TestClient(app)

    return {
        "settings": settings,
        "db_path": layout.db_file,
        "cap_svc": cap_svc,
        "cmd_svc": cmd_svc,
        "tl_svc": tl_svc,
        "timeline_id": tl.id,
        "client": client,
    }


def test_list_and_get_caption_presets(test_env):
    """Verify listing and retrieving authoritative caption style presets from database."""
    cap_svc = test_env["cap_svc"]
    presets = cap_svc.list_caption_presets()

    assert len(presets) >= 4
    preset_names = [p.name for p in presets]
    assert "TikTok Gold" in preset_names
    assert "Clean White" in preset_names
    assert "Cyber Neon" in preset_names

    tt = cap_svc.get_caption_preset("preset_tiktok_gold")
    assert tt.highlight_color == "#FFD700"
    assert tt.animation_preset == "karaoke_highlight"


def test_generate_caption_track_from_transcript(test_env):
    """Verify generating a dedicated caption track from transcript with word timing conditioning."""
    cap_svc = test_env["cap_svc"]
    tl_id = test_env["timeline_id"]

    req = GenerateCaptionsRequest(
        source_media_id="med_1",
        preset_id="preset_tiktok_gold",
        animation_preset=CaptionAnimationPreset.KARAOKE_HIGHLIGHT,
        max_words_per_line=6,
        track_name="Subtitles Track",
    )
    track, clips = cap_svc.generate_caption_track_from_transcript(tl_id, req)

    assert track.track_type == TrackType.OVERLAY
    assert track.track_subtype == TrackSubtype.CAPTION
    assert len(clips) >= 1

    first_clip = clips[0]
    assert first_clip.clip_type == ClipType.CAPTION
    assert len(first_clip.content_props.words) == 6
    # Verify zero-duration word 'ke' was repaired to positive duration
    ke_word = next(w for w in first_clip.content_props.words if w.word == "ke")
    assert ke_word.end > ke_word.start
    assert ke_word.is_estimated is True
    assert first_clip.content_props.highlight_color == "#FFD700"


def test_split_caption_clip_partitions_words(test_env):
    """Verify that splitting a caption clip at time T cleanly partitions words and text."""
    cap_svc = test_env["cap_svc"]
    cmd_svc = test_env["cmd_svc"]
    tl_id = test_env["timeline_id"]

    req = GenerateCaptionsRequest(source_media_id="med_1", max_words_per_line=6)
    track, clips = cap_svc.generate_caption_track_from_transcript(tl_id, req)
    cap_clip = clips[0]

    # Split clip at 2.5s (between 'program' [2.24-2.78] and 'ke')
    split_req = SplitClipRequest(clip_id=cap_clip.id, split_time=2.50)
    left_clip, right_clip = cmd_svc.split_clip(tl_id, split_req)

    assert left_clip.timeline_end == 2.50
    assert right_clip.timeline_start == 2.50

    # Words before 2.5s
    left_words = [w.word for w in left_clip.content_props.words]
    right_words = [w.word for w in right_clip.content_props.words]

    assert "Vijan" in left_words
    assert "program" in left_words
    assert "pichli" in right_words
    assert "files." in right_words


def test_merge_caption_clips(test_env):
    """Verify that merging adjacent caption clips produces a single unified block with combined words."""
    cap_svc = test_env["cap_svc"]
    cmd_svc = test_env["cmd_svc"]
    tl_id = test_env["timeline_id"]

    req = GenerateCaptionsRequest(source_media_id="med_1", max_words_per_line=6)
    track, clips = cap_svc.generate_caption_track_from_transcript(tl_id, req)
    cap_clip = clips[0]

    # First split
    left, right = cmd_svc.split_clip(tl_id, SplitClipRequest(clip_id=cap_clip.id, split_time=2.50))

    # Then merge them back
    merged = cap_svc.merge_caption_clips(tl_id, [left.id, right.id])

    assert merged.timeline_start == left.timeline_start
    assert merged.timeline_end == right.timeline_end
    assert len(merged.content_props.words) == 6
    assert "Vijan Quest program ke pichli files." in merged.content_props.text


def test_api_caption_endpoints(test_env):
    """Verify REST API routes for presets, generate, merge, and export sidecars."""
    client = test_env["client"]
    tl_id = test_env["timeline_id"]

    # 1. Presets endpoint
    res = client.get("/api/v1/projects/proj_1/timeline/captions/presets")
    assert res.status_code == 200
    presets = res.json()
    assert len(presets) >= 4

    # 2. Generate captions endpoint
    res = client.post(
        f"/api/v1/projects/proj_1/timeline/{tl_id}/captions/generate",
        json={"source_media_id": "med_1", "preset_id": "preset_tiktok_gold", "max_words_per_line": 6},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["track"]["track_subtype"] == "caption"
    assert data["clips_count"] >= 1

    # 3. Export SRT sidecar endpoint
    res_srt = client.get(f"/api/v1/projects/proj_1/timeline/{tl_id}/captions/export?format=srt")
    assert res_srt.status_code == 200
    assert "-->" in res_srt.text
    assert "Vijan Quest" in res_srt.text

    # 4. Export WebVTT sidecar endpoint
    res_vtt = client.get(f"/api/v1/projects/proj_1/timeline/{tl_id}/captions/export?format=vtt")
    assert res_vtt.status_code == 200
    assert res_vtt.text.startswith("WEBVTT")
    assert "<" in res_vtt.text  # Word-level timing tokens present
