"""ZE-28.4 Verification: Audio Stem Separation on video_extract, 33/33 Style Music Matching,
Normalized Drop Comparison, Post-Filter Mood Inference, Exact Hook Bounds & Short-Hook aloop.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
import subprocess
import wave
from pathlib import Path

import numpy as np

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.timeline import (
    AudioProps,
    ClipType,
    CreateTimelineRequest,
    CreateTrackRequest,
    InsertClipRequest,
    TrackSubtype,
    TrackType,
)
from app.services.audio_stem_separator import (
    extract_instrumental_stem_wav,
    resolve_stem_cache_path,
    separate_instrumental_percussion_pcm,
)
from app.services.creative_style_planner import CoreStylePlannerService
from app.services.universal_moment_index import MomentIndexEntry
from app.services.editing_plan_compiler import (
    CreativeEditingPlan,
    EditingPlanCompiler,
    EditingPlanSegment,
)
from app.services.music_analyzer import (
    BeatDropEvent,
    MusicAnalyzerService,
    MusicTrackAnalysis,
    analyze_pcm_signal,
)
from app.services.music_import_service import MusicImportFromLibraryRequest, MusicImportService
from app.services.music_metadata import SUPPORTED_MUSIC_MOODS
from app.services.style_registry import StyleRegistry, StyleResolutionRequest
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_renderer import TimelineRenderer
from app.services.timeline_service import TimelineService
from app.services.viral_assets_service import (
    _STYLE_AUDIO_TARGETS,
    _STYLE_DEFAULT_MOODS,
    _select_best_hook_window,
)


def _setup_env(tmp_path: Path) -> tuple[Settings, Path, StorageLayout]:
    storage = tmp_path / "storage"
    settings = Settings(storage_root=storage)
    layout = StorageLayout.from_root(storage)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parents[1] / "migrations", layout.backups)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("p_ze284", "ZE-28.4 Test", "p_ze284", now, now),
        )
        conn.commit()
    (layout.media / "p_ze284").mkdir(parents=True, exist_ok=True)
    return settings, layout.db_file, layout


def _write_wav(path: Path, samples: np.ndarray, sr: int = 22050) -> None:
    arr = np.asarray(samples, dtype=np.float32)
    ch = 2 if arr.ndim == 2 else 1
    pcm16 = np.clip(arr * 32767.0, -32768.0, 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm16.tobytes())


def _band_energy(sig: np.ndarray, sr: int, lo_hz: float, hi_hz: float) -> float:
    spec = np.abs(np.fft.rfft(sig)) ** 2
    freqs = np.fft.rfftfreq(sig.size, d=1.0 / sr)
    mask = (freqs >= lo_hz) & (freqs <= hi_hz)
    return float(np.sum(spec[mask]))


def test_stem_separation_suppresses_center_dialogue_and_preserves_bass_and_stereo_music():
    sr = 22050
    dur = 4.0
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)

    # Center-panned sustained vocal/dialogue formant (1000 Hz, L == R)
    vocal_center = 0.35 * np.sin(2.0 * np.pi * 1000.0 * t)
    # Center-panned kick/sub-bass pulse at 120 BPM (60 Hz)
    kick_env = np.zeros_like(t)
    for k in range(int(dur * 2)):
        idx = int(k * 0.5 * sr)
        span = min(int(0.08 * sr), kick_env.size - idx)
        kick_env[idx : idx + span] = np.exp(-np.linspace(0.0, 6.0, span))
    kick_bass = 0.45 * kick_env * np.sin(2.0 * np.pi * 65.0 * t)
    # Stereo wide instrumental chord pad (hard-panned difference at 330 Hz)
    side_music = 0.25 * np.sin(2.0 * np.pi * 330.0 * t)

    left = vocal_center + kick_bass + side_music
    right = vocal_center + kick_bass - side_music
    stereo = np.stack([left, right], axis=1)

    clean, stats = separate_instrumental_percussion_pcm(stereo, sample_rate=sr)
    assert stats["method"] == "hpss_center_suppression"
    assert stats["input_channels"] == 2
    assert stats["mid_suppressed_ratio"] > 0.3
    assert clean.shape == (int(sr * dur),)

    mid_raw = 0.5 * (left + right)
    # Vocal band (950-1050 Hz) must be strongly attenuated relative to raw center mix
    voc_raw_e = _band_energy(mid_raw, sr, 950.0, 1050.0)
    voc_clean_e = _band_energy(clean, sr, 950.0, 1050.0)
    assert voc_clean_e < voc_raw_e * 0.25

    # Sub-bass kick (50-85 Hz) and stereo music (310-350 Hz) must be strongly preserved
    bass_raw_e = _band_energy(mid_raw, sr, 50.0, 85.0)
    bass_clean_e = _band_energy(clean, sr, 50.0, 85.0)
    assert bass_clean_e > bass_raw_e * 0.65

    side_clean_e = _band_energy(clean, sr, 310.0, 350.0)
    side_ref_e = _band_energy(side_music, sr, 310.0, 350.0)
    assert side_clean_e > side_ref_e * 0.40


def test_video_extract_triggers_stem_separation_in_import_and_analyzer(tmp_path: Path):
    settings, db_path, layout = _setup_env(tmp_path)
    sr = 22050
    dur = 4.0
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    vocal = 0.35 * np.sin(2.0 * np.pi * 1100.0 * t)
    pad = 0.25 * np.sin(2.0 * np.pi * 350.0 * t)
    kick = 0.40 * np.sin(2.0 * np.pi * 70.0 * t) * ((np.mod(t, 0.5) < 0.08).astype(np.float32))
    wav_in = tmp_path / "stereo_mix.wav"
    _write_wav(wav_in, np.stack([vocal + kick + pad, vocal + kick - pad], axis=1), sr=sr)

    vid_path = layout.media / "p_ze284" / "clip_with_dialogue.mp4"
    subprocess.run(
        [
            settings.ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=navy:s=320x240:r=24:d={dur}",
            "-i", str(wav_in),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(vid_path),
        ],
        check=True,
    )

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 'video', ?, ?, 320, 240, 24.0, 'h264', 'aac', 'available', 'extracted', 'none', ?, ?)
            """,
            ("vid_src", "p_ze284", vid_path.name, str(vid_path), vid_path.stat().st_size, dur, now, now),
        )
        conn.commit()

    importer = MusicImportService(settings=settings, db_path=db_path)
    track = importer.register_from_library_asset(
        "p_ze284",
        MusicImportFromLibraryRequest(media_asset_id="vid_src", title="Extracted Anime Score"),
    )
    assert track.source_type == "video_extract"

    # Verify cached instrumental stem WAV was created automatically
    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT storage_path FROM media_assets WHERE id = ?", (track.media_asset_id,)).fetchone()
    extracted_mp3 = Path(row["storage_path"])
    stem_wav = resolve_stem_cache_path(extracted_mp3)
    assert stem_wav.is_file() and stem_wav.stat().st_size > 1000

    # Analyzer must reuse the separated instrumental stem on video_extract tracks (fresh & cached)
    analyzer = MusicAnalyzerService(settings=settings, db_path=db_path)
    a1 = analyzer.analyze_track(track.id, window_duration=3.0)
    assert a1.stem_separation_used == "hpss_center_suppression"
    assert a1.stem_audio_path == str(stem_wav)
    assert a1.is_cached is False

    a2 = analyzer.analyze_track(track.id, window_duration=3.0)
    assert a2.is_cached is True
    assert a2.stem_separation_used == "hpss_center_suppression"


def test_all_33_styles_have_audio_targets_and_default_moods():
    registry = StyleRegistry()
    styles = registry.list_styles()
    assert len(styles) == 33
    valid_moods = set(SUPPORTED_MUSIC_MOODS)
    valid_profiles = {"slowed_phonk", "fast_funk", "pop_sfx", "ambient_aesthetic", "dialogue_review"}

    missing_targets = [s.id for s in styles if s.id not in _STYLE_AUDIO_TARGETS]
    missing_moods = [s.id for s in styles if s.id not in _STYLE_DEFAULT_MOODS]
    assert missing_targets == [], f"Missing _STYLE_AUDIO_TARGETS: {missing_targets}"
    assert missing_moods == [], f"Missing _STYLE_DEFAULT_MOODS: {missing_moods}"

    for s in styles:
        profiles, bpm, bass = _STYLE_AUDIO_TARGETS[s.id]
        assert len(profiles) >= 1
        assert all(p in valid_profiles for p in profiles)
        assert 65.0 <= bpm <= 195.0
        assert 0.0 <= bass <= 1.0
        assert _STYLE_DEFAULT_MOODS[s.id] in valid_moods


def test_normalized_drop_comparator_keeps_strongest_normalized_drop():
    sr = 22050
    dur = 12.0
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    # 0-4s quiet, 4-5.5s medium jump (0.55), 5.5-7s silence dip, 7-12s peak jump (1.0)
    env = np.full_like(t, 0.08)
    env[(t >= 4.0) & (t < 5.5)] = 0.55
    env[(t >= 5.5) & (t < 7.0)] = 0.05
    env[t >= 7.0] = 0.98
    pulse = np.sin(2.0 * np.pi * 65.0 * t) + 0.3 * np.sin(2.0 * np.pi * 130.0 * t)
    res = analyze_pcm_signal(env * pulse, sample_rate=sr)
    drops = res["drops"]
    assert len(drops) >= 1
    # All strengths must be normalized [0, 1]
    assert all(0.0 <= d["strength"] <= 1.0 for d in drops)
    strongest = max(drops, key=lambda d: d["strength"])
    # Strongest drop must lock onto the ~7.0s peak rather than the weaker ~4.0s bump
    assert 6.0 <= strongest["timestamp"] <= 8.0


def test_exact_hook_bounds_preserved_and_short_hook_loops_via_aloop(tmp_path: Path):
    settings, db_path, layout = _setup_env(tmp_path)

    class _FakeHook:
        id = "hk_pin"
        start_time = 2.0
        end_time = 4.5  # 2.5s tight pinned hook
        mood_tag = "action"
        source = "manual"
        is_pinned = True
        prompt_note = "drop hook"
        label = "Drop 2.5s"
        energy_score = 0.9

    fake_analysis = MusicTrackAnalysis(
        id="ma_fake",
        music_track_id="mus_fake",
        media_asset_id="med_fake",
        duration_seconds=30.0,
        bpm=128.0,
        recommendations={},
    )
    hs, he, *_ = _select_best_hook_window(
        hooks=[_FakeHook()],
        analysis=fake_analysis,
        target_mood="action",
        target_duration_sec=20.0,  # Expand continuously across target_duration_sec instead of repeating 2.5s
        rec_key="high",
        context_tokens={"drop"},
    )
    assert abs(hs - 2.0) < 0.01
    assert abs(he - 22.0) < 0.01

    # Real FFmpeg end-to-end compile + render: 2.0s hook over 6.0s video must loop smoothly via aloop
    vid_path = layout.media / "p_ze284" / "v_loop.mp4"
    aud_path = layout.media / "p_ze284" / "hook_song.wav"
    subprocess.run(
        [
            settings.ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=320x240:r=24:d=6.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(vid_path),
        ],
        check=True,
    )
    sr = 22050
    t = np.linspace(0.0, 2.0, sr * 2, endpoint=False, dtype=np.float32)
    # Full audio FILE is only 2.0s long -> must seamlessly loop via aloop across the 6.0s video
    tone = 0.6 * np.sin(2.0 * np.pi * 440.0 * t)
    _write_wav(aud_path, tone, sr=sr)

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, is_external, media_type,
                file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                availability_status, metadata_status, proxy_status, created_at, updated_at
            ) VALUES
            ('v_loop', 'p_ze284', 'v_loop.mp4', ?, 0, 'video', ?, 6.0, 320, 240, 24.0, 'h264', NULL, 'available', 'extracted', 'none', ?, ?),
            ('m_hook', 'p_ze284', 'hook_song.wav', ?, 0, 'audio', ?, 2.0, NULL, NULL, NULL, NULL, 'pcm_s16le', 'available', 'extracted', 'none', ?, ?)
            """,
            (str(vid_path), vid_path.stat().st_size, now, now, str(aud_path), aud_path.stat().st_size, now, now),
        )
        conn.commit()

    registry = StyleRegistry()
    style_cfg = registry.resolve(StyleResolutionRequest(primary_style_id="beat_sync"))
    plan = CreativeEditingPlan(
        id="plan_loop",
        project_id="p_ze284",
        media_asset_id="v_loop",
        title="Short Hook Loop",
        style=style_cfg,
        segments=[
            EditingPlanSegment(
                source_media_id="v_loop",
                source_in=0.0,
                source_out=6.0,
                label="Main Video",
            )
        ],
        music_media_id="m_hook",
        music_start_time=0.0,
        music_end_time=2.0,
        music_volume=0.8,
        canvas_width=320,
        canvas_height=240,
        fps=24,
        total_duration_seconds=6.0,
    )
    compiler = EditingPlanCompiler(settings=settings, db_path=db_path)
    _, timeline = compiler.compile_to_timeline(plan, save_plan=False)

    bgm_tracks = [t_obj for t_obj in timeline.tracks if t_obj.track_subtype == TrackSubtype.BGM]
    assert len(bgm_tracks) == 1
    bgm_clip = bgm_tracks[0].clips[0]
    assert abs(bgm_clip.source_in - 0.0) < 0.05
    assert abs(bgm_clip.source_out - 2.0) < 0.05
    assert abs(bgm_clip.duration - 6.0) < 0.05

    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    out_mp4 = tmp_path / "rendered_loop.mp4"
    job_tmp = tmp_path / "job_tmp"
    job_tmp.mkdir(parents=True, exist_ok=True)
    media_info = {
        "v_loop": {"has_audio": False, "width": 320, "height": 240, "duration_seconds": 6.0},
        "m_hook": {"has_audio": True, "audio_codec": "pcm_s16le", "duration_seconds": 10.0},
    }
    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths={"v_loop": vid_path, "m_hook": aud_path},
        media_info=media_info,
        output_path=out_mp4,
        job_temp_dir=job_tmp,
        include_audio=True,
    )
    cmd_str = " ".join(str(x) for x in cmd)
    assert "aloop=loop=2" in cmd_str

    # Execute FFmpeg for real and verify the 4.5s–5.5s window carries looped 440 Hz audio (not silence!)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, f"FFmpeg render failed: {proc.stderr[-600:]}"
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    dec = subprocess.run(
        [
            settings.ffmpeg_path, "-hide_banner", "-loglevel", "error",
            "-i", str(out_mp4), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=True,
    )
    rendered_pcm = np.frombuffer(dec.stdout, dtype=np.float32)
    tail_slice = rendered_pcm[int(4.4 * sr) : int(5.4 * sr)]
    assert tail_slice.size > sr // 2
    tail_rms = float(np.sqrt(np.mean(tail_slice * tail_slice)))
    assert tail_rms > 0.05, f"Expected looped audio in 4.4s–5.4s, got RMS={tail_rms:.5f}"


def test_filter_pool_for_style_mood_prioritizes_style_relevant_moments(tmp_path: Path):
    settings, db_path, _ = _setup_env(tmp_path)
    planner = CoreStylePlannerService(settings=settings, db_path=db_path)
    registry = StyleRegistry()

    calm_dialogue = MomentIndexEntry(
        id="m1",
        media_asset_id="v1",
        analysis_run_id="r1",
        scene_index=0,
        start_time=0.0,
        end_time=4.0,
        duration=4.0,
        motion_score=0.08,
        camera_shot="medium",
        character_count=1,
        interaction_mode="monologue",
        emotions={"sadness": 0.9},
        summary_text="quiet sad talk",
    )
    fight_scene = MomentIndexEntry(
        id="m2",
        media_asset_id="v1",
        analysis_run_id="r1",
        scene_index=1,
        start_time=10.0,
        end_time=14.0,
        duration=4.0,
        motion_score=0.88,
        camera_shot="wide",
        character_count=2,
        interaction_mode="combat",
        actions={"physical_action_combat": 0.95},
        emotions={"confidence_attitude": 0.8},
        summary_text="epic sword clash",
    )
    style_action = registry.resolve(StyleResolutionRequest(primary_style_id="action_music_sync"))
    filtered_action = planner._filter_pool_for_style_mood([calm_dialogue, fight_scene], style_action)
    assert filtered_action == [fight_scene]

    style_emo = registry.resolve(StyleResolutionRequest(primary_style_id="emotional_montage"))
    filtered_emo = planner._filter_pool_for_style_mood([calm_dialogue, fight_scene], style_emo)
    assert filtered_emo == [calm_dialogue]
