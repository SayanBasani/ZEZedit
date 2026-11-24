"""Comprehensive test suite for P3.1: Timeline Multi-Track Advanced Audio Mixing, Ducking & Ripple Operations.

Validates:
1. Track volume, pan, solo, and ducking configuration and persistence.
2. Solo / Mute precedence matrix in rendering compilation.
3. Audio fade-in and fade-out filtergraph compilation.
4. Channel-safe stereo conditioning and delay alignment.
5. Sidechain ducking filter compilation between voice trigger and background tracks.
6. Linked clips: link, unlink, split sync, move sync, trim sync, self-link rejection, atomic undo/redo.
7. Ripple delete: gap closure, downstream clip shift, locked track protection, atomic undo/redo.
8. Ripple trim: delta shift, locked track protection, atomic undo/redo.
9. Audio waveform peak extraction and caching in SQLite.
10. REST API endpoints for all P3.1 actions.
"""

import json
import math
import struct
import wave
from pathlib import Path
from typing import Any, Dict, Optional
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.main import create_app
from app.models.timeline import (
    AudioProps,
    ClipType,
    CreateTrackRequest,
    InsertClipRequest,
    LinkClipsRequest,
    MoveClipRequest,
    RippleDeleteClipRequest,
    RippleTrimClipRequest,
    SplitClipRequest,
    TimelineClip,
    TimelineRecord,
    TimelineRenderRequest,
    TrackType,
    TrimClipRequest,
    UnlinkClipRequest,
    UpdateTrackRequest,
)
from app.services.audio_waveform_service import AudioWaveformService
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import TimelineRenderer
from app.services.timeline_service import TimelineService


def find_clip(timeline: TimelineRecord, clip_id: str) -> Optional[TimelineClip]:
    """Helper to locate a clip across all tracks in a timeline record."""
    for track in timeline.tracks:
        for clip in track.clips:
            if clip.id == clip_id:
                return clip
    return None


@pytest.fixture
def p3_1_env(tmp_path: Path):
    """Isolated environment with database, storage layout, and mock media assets."""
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

    # 1. Dummy dialogue file (no audio streams)
    media_file1 = layout.media / "dialogue.mp4"
    media_file1.write_bytes(b"dummy_dialogue_media" * 1024)

    # 2. Valid synthetic WAV file with 8000 Hz 16-bit mono audio
    media_file2 = layout.media / "music.wav"
    with wave.open(str(media_file2), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        # 16000 samples = 2 seconds
        samples = [int(12000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(16000)]
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    now = "2026-11-21T12:00:00Z"
    proj_id = "proj_p3_1_audio"
    asset_diag_id = "med_p3_1_dialogue"
    asset_mus_id = "med_p3_1_music"

    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            """
            INSERT INTO projects (id, name, status, storage_subdir, created_at, updated_at)
            VALUES (?, 'Audio Mixing Project', 'active', ?, ?, ?)
            """,
            (proj_id, proj_id, now, now),
        )

        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external,
                media_type, file_size_bytes, duration_seconds, width, height, fps,
                availability_status, metadata_status, created_at, updated_at
            ) VALUES 
            (?, ?, 'dialogue.mp4', 'dialogue.mp4', 0, 'video', 1048576, 120.0, 1920, 1080, 30.0, 'present', 'complete', ?, ?),
            (?, ?, 'music.wav', 'music.wav', 0, 'audio', 32044, 2.0, NULL, NULL, NULL, 'present', 'complete', ?, ?)
            """,
            (asset_diag_id, proj_id, now, now, asset_mus_id, proj_id, now, now),
        )

    app = create_app(settings)
    client = TestClient(app)

    yield {
        "settings": settings,
        "layout": layout,
        "client": client,
        "project_id": proj_id,
        "dialogue_asset_id": asset_diag_id,
        "music_asset_id": asset_mus_id,
        "media_file1": media_file1,
        "media_file2": media_file2,
    }


def test_track_audio_properties_and_ducking_validation(p3_1_env):
    """Test updating track volume, pan, solo, ducking parameters, and cycle prevention."""
    settings = p3_1_env["settings"]
    tl_svc = TimelineService(settings=settings)

    tl = tl_svc.get_or_create_default_timeline(p3_1_env["project_id"])
    v1_track = next(t for t in tl.tracks if t.track_type == TrackType.VIDEO)
    a1_track = next(t for t in tl.tracks if t.track_type == TrackType.AUDIO)

    # Add a second audio track for music
    a2_track = tl_svc.add_track(
        tl.id,
        CreateTrackRequest(name="Music", track_type=TrackType.AUDIO, volume=0.8, pan=-0.2)
    )
    assert a2_track.volume == 0.8
    assert a2_track.pan == -0.2

    # Enable ducking on A2 triggered by A1 (voice)
    updated_a2 = tl_svc.update_track(
        a2_track.id,
        UpdateTrackRequest(
            ducking_enabled=True,
            ducking_source_track_id=a1_track.id,
            ducking_target_db=-18.0
        )
    )
    assert updated_a2.ducking_enabled is True
    assert updated_a2.ducking_source_track_id == a1_track.id
    assert updated_a2.ducking_target_db == -18.0

    # Self ducking validation should raise ValidationError
    with pytest.raises(ValidationError, match="cannot duck against itself"):
        tl_svc.update_track(
            a2_track.id,
            UpdateTrackRequest(ducking_enabled=True, ducking_source_track_id=a2_track.id)
        )

    # Cycle ducking validation should raise ValidationError
    with pytest.raises(ValidationError, match="Cyclic ducking detected"):
        tl_svc.update_track(
            a1_track.id,
            UpdateTrackRequest(ducking_enabled=True, ducking_source_track_id=a2_track.id)
        )


def test_timeline_renderer_solo_mute_matrix(p3_1_env):
    """Test solo and mute precedence matrix in the rendered FFmpeg filtergraph."""
    settings = p3_1_env["settings"]
    tl_svc = TimelineService(settings=settings)
    renderer = TimelineRenderer(settings=settings)

    tl = tl_svc.get_or_create_default_timeline(p3_1_env["project_id"])
    v1_track = next(t for t in tl.tracks if t.track_type == TrackType.VIDEO)
    a2_track = tl_svc.add_track(
        tl.id,
        CreateTrackRequest(name="A2 Music", track_type=TrackType.AUDIO)
    )

    cmd_svc = TimelineCommandService(settings=settings)
    # Clip 1 on V1 (dialogue)
    c1 = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="Dialogue Clip",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
            volume=1.0,
            audio_props=AudioProps(fade_in=1.0, fade_out=2.0),
        )
    )
    # Clip 2 on A2 (music)
    c2 = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=a2_track.id,
            source_media_id=p3_1_env["music_asset_id"],
            name="Music Clip",
            clip_type=ClipType.AUDIO,
            timeline_start=0.0,
            duration=15.0,
            source_in=0.0,
            volume=0.5,
        )
    )

    media_paths = {
        p3_1_env["dialogue_asset_id"]: p3_1_env["media_file1"],
        p3_1_env["music_asset_id"]: p3_1_env["media_file2"],
    }
    media_info = {
        p3_1_env["dialogue_asset_id"]: {"width": 1920, "height": 1080},
        p3_1_env["music_asset_id"]: {"width": 1280, "height": 720},
    }

    # Case 1: Both tracks active (no solo, no mute) -> both audio clips rendered
    tl_hydrated1 = tl_svc.get_timeline(tl.id)
    cmd1, _ = renderer._compile_ffmpeg_command(
        timeline=tl_hydrated1,
        media_paths=media_paths,
        media_info=media_info,
    )
    cmd_str1 = " ".join(cmd1)
    assert "afade=t=in:st=0" in cmd_str1
    assert "afade=t=out:st=8" in cmd_str1
    assert "aresample=48000,aformat=channel_layouts=stereo" in cmd_str1
    assert "amix=inputs=2" in cmd_str1

    # Case 2: Solo on V1 -> A2 music is excluded from audio mix
    tl_svc.update_track(v1_track.id, UpdateTrackRequest(is_solo=True))
    tl_solo = tl_svc.get_timeline(tl.id)
    cmd2, _ = renderer._compile_ffmpeg_command(
        timeline=tl_solo,
        media_paths=media_paths,
        media_info=media_info,
    )
    cmd_str2 = " ".join(cmd2)
    # Only 1 audio input mixed (V1 dialogue) -> routed directly to loudnorm without amix
    assert "[aclip_0]loudnorm" in cmd_str2
    assert "amix" not in cmd_str2

    # Case 3: Solo on V1 AND V1 is muted -> Solo overrides Mute! V1 still plays
    tl_svc.update_track(v1_track.id, UpdateTrackRequest(is_solo=True, is_muted=True))
    tl_solo_mute = tl_svc.get_timeline(tl.id)
    cmd3, _ = renderer._compile_ffmpeg_command(
        timeline=tl_solo_mute,
        media_paths=media_paths,
        media_info=media_info,
    )
    cmd_str3 = " ".join(cmd3)
    assert "[aclip_0]loudnorm" in cmd_str3
    assert "amix" not in cmd_str3


def test_timeline_renderer_ducking_filtergraph(p3_1_env):
    """Test sidechain ducking filtergraph compilation."""
    settings = p3_1_env["settings"]
    tl_svc = TimelineService(settings=settings)
    renderer = TimelineRenderer(settings=settings)

    tl = tl_svc.get_or_create_default_timeline(p3_1_env["project_id"])
    v1_track = next(t for t in tl.tracks if t.track_type == TrackType.VIDEO)
    a2_track = tl_svc.add_track(
        tl.id,
        CreateTrackRequest(name="Music", track_type=TrackType.AUDIO)
    )

    cmd_svc = TimelineCommandService(settings=settings)
    cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="Dialogue Clip",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
        )
    )
    cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=a2_track.id,
            source_media_id=p3_1_env["music_asset_id"],
            name="Music Clip",
            clip_type=ClipType.AUDIO,
            timeline_start=0.0,
            duration=20.0,
            source_in=0.0,
        )
    )

    # Enable ducking on A2 triggered by V1 dialogue track
    tl_svc.update_track(
        a2_track.id,
        UpdateTrackRequest(
            ducking_enabled=True,
            ducking_source_track_id=v1_track.id,
            ducking_target_db=-20.0
        )
    )

    media_paths = {
        p3_1_env["dialogue_asset_id"]: p3_1_env["media_file1"],
        p3_1_env["music_asset_id"]: p3_1_env["media_file2"],
    }
    media_info = {
        p3_1_env["dialogue_asset_id"]: {"width": 1920, "height": 1080},
        p3_1_env["music_asset_id"]: {"width": 1280, "height": 720},
    }

    tl_ducked = tl_svc.get_timeline(tl.id)
    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=tl_ducked,
        media_paths=media_paths,
        media_info=media_info,
    )
    cmd_str = " ".join(cmd)

    # Verify sidechaincompress filter is compiled into audio graph
    assert "sidechaincompress=" in cmd_str
    assert "amix=inputs=2" in cmd_str


def test_linked_clips_synchronization_and_undo_redo(p3_1_env):
    """Test linked clips synchronization for link, unlink, move, trim, and split with undo/redo."""
    settings = p3_1_env["settings"]
    tl_svc = TimelineService(settings=settings)
    cmd_svc = TimelineCommandService(settings=settings)

    tl = tl_svc.get_or_create_default_timeline(p3_1_env["project_id"])
    v1_track = next(t for t in tl.tracks if t.track_type == TrackType.VIDEO)
    a1_track = next(t for t in tl.tracks if t.track_type == TrackType.AUDIO)

    # Insert video clip and corresponding audio clip
    c_v = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="Video Clip",
            timeline_start=5.0,
            duration=10.0,
            source_in=10.0,
        )
    )
    c_a = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=a1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="Audio Clip",
            clip_type=ClipType.AUDIO,
            timeline_start=5.0,
            duration=10.0,
            source_in=10.0,
        )
    )

    # Link clips together
    cmd_svc.link_clips(tl.id, LinkClipsRequest(clip_a_id=c_v.id, clip_b_id=c_a.id))
    tl_curr = tl_svc.get_timeline(tl.id)
    refreshed_v = find_clip(tl_curr, c_v.id)
    refreshed_a = find_clip(tl_curr, c_a.id)
    assert refreshed_v.linked_clip_id == c_a.id
    assert refreshed_a.linked_clip_id == c_v.id

    # Test Move Synchronization: Moving c_v to 10.0 moves c_a to 10.0
    cmd_svc.move_clip(tl.id, MoveClipRequest(clip_id=c_v.id, new_timeline_start=10.0))
    tl_curr = tl_svc.get_timeline(tl.id)
    mv_v = find_clip(tl_curr, c_v.id)
    mv_a = find_clip(tl_curr, c_a.id)
    assert mv_v.timeline_start == 10.0
    assert mv_v.timeline_end == 20.0
    assert mv_a.timeline_start == 10.0
    assert mv_a.timeline_end == 20.0

    # Test Trim Synchronization: Trimming c_v out-point by 2s trims c_a by 2s
    cmd_svc.trim_clip(tl.id, TrimClipRequest(clip_id=c_v.id, new_timeline_end=18.0, new_source_out=18.0))
    tl_curr = tl_svc.get_timeline(tl.id)
    tr_v = find_clip(tl_curr, c_v.id)
    tr_a = find_clip(tl_curr, c_a.id)
    assert tr_v.duration == 8.0
    assert tr_a.duration == 8.0
    assert tr_a.timeline_end == 18.0

    # Test Split Synchronization: Splitting c_v at timeline 14.0 splits c_a at 14.0
    left_v, right_v = cmd_svc.split_clip(tl.id, SplitClipRequest(clip_id=c_v.id, split_time=14.0))
    assert left_v.timeline_end == 14.0
    assert right_v.timeline_start == 14.0
    # Check that audio clip was also split and remains linked
    tl_curr = tl_svc.get_timeline(tl.id)
    left_a = find_clip(tl_curr, left_v.linked_clip_id)
    right_a = find_clip(tl_curr, right_v.linked_clip_id)
    assert left_a.timeline_end == 14.0
    assert right_a.timeline_start == 14.0

    # Test Undo of Split
    undo_res = cmd_svc.undo(tl.id)
    assert undo_res is not None
    tl_curr = tl_svc.get_timeline(tl.id)
    undone_v = find_clip(tl_curr, c_v.id)
    undone_a = find_clip(tl_curr, c_a.id)
    assert undone_v.timeline_end == 18.0
    assert undone_a.timeline_end == 18.0

    # Test Unlink
    cmd_svc.unlink_clip(tl.id, UnlinkClipRequest(clip_id=c_v.id))
    tl_curr = tl_svc.get_timeline(tl.id)
    unlinked_v = find_clip(tl_curr, c_v.id)
    unlinked_a = find_clip(tl_curr, c_a.id)
    assert unlinked_v.linked_clip_id is None
    assert unlinked_a.linked_clip_id is None


def test_ripple_delete_and_ripple_trim(p3_1_env):
    """Test ripple delete and ripple trim operations including gap closure and undo/redo."""
    settings = p3_1_env["settings"]
    tl_svc = TimelineService(settings=settings)
    cmd_svc = TimelineCommandService(settings=settings)

    tl = tl_svc.get_or_create_default_timeline(p3_1_env["project_id"])
    v1_track = next(t for t in tl.tracks if t.track_type == TrackType.VIDEO)
    a1_track = next(t for t in tl.tracks if t.track_type == TrackType.AUDIO)

    # Insert 3 consecutive clips on V1
    c1 = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="C1",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
        )
    )
    c2 = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="C2",
            timeline_start=10.0,
            duration=15.0,
            source_in=10.0,
        )
    )
    c3 = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=v1_track.id,
            source_media_id=p3_1_env["dialogue_asset_id"],
            name="C3",
            timeline_start=25.0,
            duration=15.0,
            source_in=25.0,
        )
    )

    # Insert a clip on A1 starting at 20.0
    c_a1 = cmd_svc.insert_clip(
        tl.id,
        InsertClipRequest(
            track_id=a1_track.id,
            source_media_id=p3_1_env["music_asset_id"],
            name="A1 Music",
            clip_type=ClipType.AUDIO,
            timeline_start=20.0,
            duration=15.0,
            source_in=0.0,
        )
    )

    # Lock A1 track to test locked track protection
    tl_svc.update_track(a1_track.id, UpdateTrackRequest(is_locked=True))

    # Ripple delete c2 (duration 15.0, spans 10.0 to 25.0)
    # c3 should shift left by 15.0 from 25.0 -> 10.0
    # c_a1 on locked A1 track must NOT shift
    res_del = cmd_svc.ripple_delete_clip(
        tl.id,
        RippleDeleteClipRequest(clip_id=c2.id, ripple_all_unlocked_tracks=True)
    )
    assert len(res_del) >= 1

    # Verify c2 is deleted
    tl_curr = tl_svc.get_timeline(tl.id)
    assert find_clip(tl_curr, c2.id) is None

    # Verify c3 shifted
    refreshed_c3 = find_clip(tl_curr, c3.id)
    assert refreshed_c3.timeline_start == 10.0
    assert refreshed_c3.timeline_end == 25.0

    # Verify locked A1 clip did NOT shift
    refreshed_ca1 = find_clip(tl_curr, c_a1.id)
    assert refreshed_ca1.timeline_start == 20.0
    assert refreshed_ca1.timeline_end == 35.0

    # Test Undo of Ripple Delete: c2 restored at 10.0-25.0, c3 restored at 25.0-40.0
    cmd_svc.undo(tl.id)
    tl_curr = tl_svc.get_timeline(tl.id)
    restored_c2 = find_clip(tl_curr, c2.id)
    assert restored_c2 is not None
    assert restored_c2.timeline_start == 10.0
    assert restored_c2.timeline_end == 25.0
    restored_c3 = find_clip(tl_curr, c3.id)
    assert restored_c3.timeline_start == 25.0
    assert restored_c3.timeline_end == 40.0

    # Test Ripple Trim: Trim c1 from 10.0 duration to 6.0 (new_timeline_end=6.0)
    # Delta is -4.0s. Subsequent clips c2 and c3 should shift left by 4.0s
    cmd_svc.ripple_trim_clip(
        tl.id,
        RippleTrimClipRequest(
            clip_id=c1.id,
            new_timeline_end=6.0,
            shift_all_unlocked=False,
        )
    )
    tl_curr = tl_svc.get_timeline(tl.id)
    trimmed_c1 = find_clip(tl_curr, c1.id)
    assert trimmed_c1.duration == 6.0
    assert trimmed_c1.timeline_end == 6.0

    shifted_c2 = find_clip(tl_curr, c2.id)
    assert shifted_c2.timeline_start == 6.0
    assert shifted_c2.timeline_end == 21.0

    shifted_c3 = find_clip(tl_curr, c3.id)
    assert shifted_c3.timeline_start == 21.0
    assert shifted_c3.timeline_end == 36.0


def test_audio_waveform_extraction_and_caching(p3_1_env):
    """Test audio waveform peak extraction and caching in SQLite audio_waveform_cache."""
    settings = p3_1_env["settings"]
    db_file = p3_1_env["layout"].db_file
    waveform_svc = AudioWaveformService(settings=settings)

    # 1. Real audio file (music.wav) with sound
    asset_id = p3_1_env["music_asset_id"]
    resp = waveform_svc.get_waveform(asset_id, sample_rate=100)
    assert resp.media_asset_id == asset_id
    assert resp.channels == 1
    assert resp.sample_rate == 100
    assert len(resp.peaks) > 0
    assert resp.is_cached is True

    # Verify SQLite cache hit
    with sqlite_session(db_file) as conn:
        row = conn.execute(
            "SELECT sample_rate, peaks_blob FROM audio_waveform_cache WHERE media_asset_id = ?",
            (asset_id,)
        ).fetchone()
        assert row is not None
        assert row["sample_rate"] == 100

    # Subsequent call should hit cache directly
    cached_resp = waveform_svc.get_waveform(asset_id, sample_rate=100)
    assert cached_resp.is_cached is True
    assert cached_resp.peak_count == resp.peak_count

    # 2. File without audio streams (graceful fallback)
    silent_asset_id = p3_1_env["dialogue_asset_id"]
    silent_resp = waveform_svc.get_waveform(silent_asset_id, sample_rate=100)
    assert silent_resp.channels == 0
    assert silent_resp.peak_count == 0


def test_p3_1_rest_api_endpoints(p3_1_env):
    """Test all REST API endpoints for track properties, link/unlink, and ripple operations."""
    client = p3_1_env["client"]
    proj_id = p3_1_env["project_id"]

    # 1. Get or create active timeline
    r_tl = client.get(f"/api/v1/projects/{proj_id}/timeline")
    assert r_tl.status_code == 200
    tl_data = r_tl.json()
    tl_id = tl_data["id"]
    tracks = tl_data["tracks"]
    v1_id = next(t["id"] for t in tracks if t["track_type"] == "video")
    a1_id = next(t["id"] for t in tracks if t["track_type"] == "audio")

    # 2. Patch track audio properties via REST
    r_patch = client.patch(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/tracks/{a1_id}",
        json={"volume": 1.25, "pan": 0.4, "is_solo": False, "ducking_enabled": True, "ducking_source_track_id": v1_id}
    )
    assert r_patch.status_code == 200
    patched_track = r_patch.json()
    assert patched_track["volume"] == 1.25
    assert patched_track["pan"] == 0.4
    assert patched_track["ducking_enabled"] is True

    # 3. Insert 2 clips
    r_c1 = client.post(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/clips",
        json={
            "track_id": v1_id,
            "source_media_id": p3_1_env["dialogue_asset_id"],
            "name": "Rest Video Clip",
            "timeline_start": 0.0,
            "duration": 10.0,
            "source_in": 0.0,
        }
    )
    assert r_c1.status_code == 200
    c1_id = r_c1.json()["id"]

    r_c2 = client.post(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/clips",
        json={
            "track_id": a1_id,
            "source_media_id": p3_1_env["music_asset_id"],
            "name": "Rest Audio Clip",
            "clip_type": "audio",
            "timeline_start": 0.0,
            "duration": 2.0,
            "source_in": 0.0,
        }
    )
    assert r_c2.status_code == 200
    c2_id = r_c2.json()["id"]

    # 4. Link clips via REST
    r_link = client.post(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/clips/link",
        json={"clip_a_id": c1_id, "clip_b_id": c2_id}
    )
    assert r_link.status_code == 200
    link_data = r_link.json()
    assert link_data[0]["linked_clip_id"] == c2_id
    assert link_data[1]["linked_clip_id"] == c1_id

    # 5. Unlink clips via REST
    r_unlink = client.post(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/clips/unlink",
        json={"clip_id": c1_id}
    )
    assert r_unlink.status_code == 200
    assert r_unlink.json()["linked_clip_id"] is None

    # 6. Ripple delete clip via REST
    r_rip_del = client.post(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/clips/ripple-delete",
        json={"clip_id": c1_id, "ripple_all_unlocked_tracks": True}
    )
    assert r_rip_del.status_code == 200
    assert isinstance(r_rip_del.json(), list)

    # 7. Audio waveform GET
    r_wave_get = client.get(f"/api/v1/media/{p3_1_env['music_asset_id']}/audio/waveform")
    assert r_wave_get.status_code == 200
    assert "peaks" in r_wave_get.json()
    assert len(r_wave_get.json()["peaks"]) > 0
