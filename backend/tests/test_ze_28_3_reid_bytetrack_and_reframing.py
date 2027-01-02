"""Comprehensive verification suite for ZE-28.3:
Cached YuNet + Lighting-Invariant Lab a*b* Re-ID + Pass-2 Agglomerative Clustering & Cannot-Link,
Pure-NumPy Kalman + Hungarian + ByteTrack Two-Stage Tracking + Global Camera Shift Compensation,
Pure-NumPy Acoustic Speaker Clustering (3+ Speakers) + Lip-Region Articulation Binding,
CharacterService Batched Extraction + Neural Re-ID Clustering + Honest Methodology Labels,
FramingEngine Y-Velocity Clamping + Wide Two-Person Speaker Cutover & 2-Up Split Boxes,
ReframingRenderer Per-Keyframe Dynamic Zoom (`scale=eval=frame`) + Real FFmpeg Render,
and TimelineRenderer Multi-Point Focus Path Rendering.
"""

from __future__ import annotations

import math
import sqlite3
import struct
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from app.core.config import PROJECT_ROOT, Settings
from app.core.storage import StorageLayout
from app.db.migrator import run_migrations
from app.models.character import ExtractionJobConfig
from app.models.reframing import CropKeyframe, DetectedSubject, SubjectTrack
from app.services.character_reid import (
    CharacterDetection,
    CharacterReIDEngine,
    _compute_lip_region_motion,
    _pair_similarity_and_threshold,
)
from app.services.character_service import CharacterService
from app.services.framing_engine import FramingEngine
from app.services.neural_person_detector import _YUNET_DET_CACHE, detect_faces_neural
from app.services.reframing_renderer import ReframingRenderer, _simplify_keyframes, build_crop_filter_expression
from app.services.speech_segmentation import SpeechTurn, assign_acoustic_speakers
from app.services.subject_tracker import SubjectTracker, _BoxKalmanFilter, _hungarian_assignment


def test_yunet_detector_is_cached_across_frames() -> None:
    alex_p = Path(__file__).resolve().parents[1] / "app" / "voice_studio" / "assets" / "presenters" / "alex_studio.png"
    if not alex_p.exists():
        return
    img = cv2.imread(str(alex_p))
    _YUNET_DET_CACHE.clear()
    orig_create = cv2.FaceDetectorYN_create
    create_calls = {"n": 0}

    def counting_create(*args, **kwargs):
        create_calls["n"] += 1
        return orig_create(*args, **kwargs)

    with patch("app.services.neural_person_detector.cv2.FaceDetectorYN_create", side_effect=counting_create):
        d1 = detect_faces_neural(img, allow_structural_fallback=False)
        d2 = detect_faces_neural(img, allow_structural_fallback=False)
        # Second image with different shape should reuse cached instance via setInputSize
        small = cv2.resize(img, (img.shape[1] // 2, img.shape[0] // 2))
        detect_faces_neural(small, allow_structural_fallback=False)

    assert len(d1) >= 1 and len(d2) >= 1
    assert create_calls["n"] == 1, f"Expected cached FaceDetectorYN created once, got {create_calls['n']}"


def test_reid_modality_thresholds_and_agglomerative_cannot_link() -> None:
    # Build two 192-D descriptors with identical SFace [0:128] (sim ~0.72) but different outfits [128:192]
    rng = np.random.default_rng(7)
    base_sf = rng.normal(size=128).astype(np.float64)
    base_sf /= np.linalg.norm(base_sf)
    noise_sf = rng.normal(size=128).astype(np.float64)
    noise_sf /= np.linalg.norm(noise_sf)
    sf_b = 0.72 * base_sf + 0.69 * noise_sf
    sf_b /= np.linalg.norm(sf_b)

    app_a = np.zeros(64, dtype=np.float64)
    app_a[0] = 1.0
    app_b = np.zeros(64, dtype=np.float64)
    app_b[32] = 1.0

    vec_a = np.concatenate([base_sf, app_a]).tolist()
    vec_b = np.concatenate([sf_b, app_b]).tolist()
    sim_sf, th_sf = _pair_similarity_and_threshold(vec_a, True, vec_b, True)
    assert th_sf == 0.60 and sim_sf < 0.74

    # Appearance-only pair uses stricter >= 0.78 threshold
    app_only_a = ([0.0] * 128) + app_a.tolist()
    app_only_b = ([0.0] * 128) + app_b.tolist()
    sim_app, th_app = _pair_similarity_and_threshold(app_only_a, False, app_only_b, False)
    assert th_app >= 0.78 and sim_app == 0.0

    # Same-frame cannot-link: even IDENTICAL descriptors visible in same frame (scene 0, t=1.0) NEVER merge!
    det1 = CharacterDetection(0, 1.0, "f1.jpg", (20, 20, 50, 50), 0.9, list(app_only_a), has_sface=False)
    det2 = CharacterDetection(0, 1.0, "f1.jpg", (200, 20, 50, 50), 0.9, list(app_only_a), has_sface=False)
    # Third detection in Scene 2 shares descriptor -> merges with one of them (total clusters = 2, NOT 1)
    det3 = CharacterDetection(2, 12.0, "f2.jpg", (100, 20, 50, 50), 0.9, list(app_only_a), has_sface=False)
    engine = CharacterReIDEngine()
    chars, scene_map = engine.cluster_and_link([det1, det2, det3])
    assert len(chars) == 2
    assert len(set(scene_map[0]["character_ids"])) == 2
    assert scene_map[2]["character_ids"][0] in scene_map[0]["character_ids"]


def test_hungarian_kalman_and_bytetrack_two_stage_rescue(tmp_path: Path) -> None:
    # Hungarian exact minimum-cost bipartite matching
    cost = np.array([[0.9, 0.1], [0.2, 0.8]])
    assert sorted(_hungarian_assignment(cost)) == [(0, 1), (1, 0)]

    # Kalman tracks velocity + compensates global camera pan shift
    kf = _BoxKalmanFilter((100.0, 50.0, 40.0, 80.0))
    kf.update((110.0, 50.0, 40.0, 80.0))
    pred = kf.predict(dt_scale=1.0, shift_xy=(15.0, 0.0))
    assert pred[0] > 120.0  # shifted right by velocity + camera pan

    # ByteTrack Stage-2 rescues occluded/blurred low-conf detection (0.32) without spawning ghost track (0.30)
    f0 = tmp_path / "f0.jpg"
    f1 = tmp_path / "f1.jpg"
    f2 = tmp_path / "f2.jpg"
    for p in (f0, f1, f2):
        cv2.imwrite(str(p), np.full((180, 320, 3), 20, dtype=np.uint8))

    tracker = SubjectTracker(sample_fps=2.0, gap_tolerance_seconds=1.5)
    seq_dets = [
        [DetectedSubject(0.0, 80.0, 40.0, 50.0, 80.0, 0.92, "face")],
        # Frame 1: real subject blurred (conf 0.32 -> Stage 2 rescue!), plus stray low-conf noise far away (0.28 -> ignored!)
        [
            DetectedSubject(0.5, 84.0, 41.0, 50.0, 80.0, 0.32, "face"),
            DetectedSubject(0.5, 250.0, 10.0, 30.0, 30.0, 0.28, "object"),
        ],
        [DetectedSubject(1.0, 88.0, 42.0, 50.0, 80.0, 0.90, "face")],
    ]
    call_idx = {"i": 0}

    def fake_detect(*args, **kwargs):
        out = seq_dets[call_idx["i"]]
        call_idx["i"] += 1
        return out

    with patch.object(tracker, "detect_subjects_in_frame", side_effect=fake_detect):
        tracks = tracker.track_subjects_across_samples([(0.0, f0), (0.5, f1), (1.0, f2)], 320, 180)

    assert len(tracks) == 1, f"Expected 1 rescued track (no ghost track from low-conf noise), got {len(tracks)}"
    assert len(tracks[0].detections) == 3
    assert tracks[0].detections[1].confidence == 0.32  # rescued directly!


def test_acoustic_speaker_clustering_three_speakers_and_lip_motion(tmp_path: Path) -> None:
    wav_path = tmp_path / "three_speakers.wav"
    sr = 16000
    # Synthesize 3 distinct voice timbre profiles across 5 turns: S1, S2, S3, S1, S2
    profiles = [
        (125.0, (1.0, 0.6, 0.15)),  # deep male-like harmonics
        (215.0, (0.5, 1.0, 0.45)),  # mid timbre
        (305.0, (0.2, 0.5, 1.0)),   # bright higher timbre
    ]
    order = [0, 1, 2, 0, 1]
    samples: list[int] = []
    for p_idx in order:
        f0, amps = profiles[p_idx]
        for i in range(sr):  # 1.0s each
            t = i / float(sr)
            val = (
                amps[0] * math.sin(2 * math.pi * f0 * t)
                + amps[1] * math.sin(2 * math.pi * f0 * 2.0 * t)
                + amps[2] * math.sin(2 * math.pi * f0 * 4.0 * t)
            )
            samples.append(int(max(-32000, min(32000, val * 10000))))

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    turns = [
        SpeechTurn(float(i), float(i + 1), "Speaker 1", f"Line {i}", [i], "statement")
        for i in range(5)
    ]
    clustered = assign_acoustic_speakers(turns, wav_path, similarity_threshold=0.88)
    labels = [t.speaker_label for t in clustered]
    assert len(set(labels)) == 3, labels
    assert labels[3] == labels[0], labels
    assert labels[4] == labels[1], labels

    # Lip-region motion: speaking face moves ONLY mouth ROI; silent nodding face shifts forehead+mouth equally
    base = np.full((120, 120), 120, dtype=np.uint8)
    cv2.rectangle(base, (30, 20), (90, 42), 200, -1)  # forehead pattern
    cv2.rectangle(base, (40, 72), (80, 96), 40, -1)   # mouth dark ROI

    speak_next = base.copy()
    cv2.rectangle(speak_next, (40, 72), (80, 96), 220, -1)  # strong lip articulation only

    nod_next = np.roll(base, 4, axis=0)  # rigid head nod shifts forehead & mouth identically
    lip_speaking = _compute_lip_region_motion(base, speak_next, (15, 10, 90, 100))
    lip_nodding = _compute_lip_region_motion(base, nod_next, (15, 10, 90, 100))
    assert lip_speaking > lip_nodding, f"Speaking lip ({lip_speaking}) must beat rigid head nod ({lip_nodding})"


def test_character_service_uses_neural_reid_and_batched_extraction(tmp_path: Path) -> None:
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)
    settings = Settings(storage_root=storage_root, environment="testing")

    vid = layout.media / "char_vid.mp4"
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x180:rate=10",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ],
        check=True,
        capture_output=True,
    )
    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('pc', 'Char', 'pc', datetime('now'), datetime('now'))"
        )
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, is_external, file_size_bytes, duration_seconds, width, height, fps, created_at, updated_at) "
            "VALUES ('mc', 'pc', 'char_vid.mp4', ?, 0, 1000, 3.0, 320, 180, 10.0, datetime('now'), datetime('now'))",
            (str(vid),),
        )

    svc = CharacterService(settings=settings, db_path=layout.db_file)
    status = svc.run_extraction_job("pc", ExtractionJobConfig(media_asset_id="mc", sample_interval_sec=1.0, max_frames=5))
    assert status.status == "completed"
    assert status.frames_sampled >= 2
    with sqlite3.connect(layout.db_file) as conn:
        meths = {r[0] for r in conn.execute("SELECT detection_methodology FROM character_candidates WHERE job_id = ?", (status.id,)).fetchall()}
    assert "opencv_haar_spatial_temporal" not in meths
    assert "neural_yunet_anime_reid" in meths


def test_framing_y_velocity_clamp_wide_two_person_and_split_boxes() -> None:
    engine = FramingEngine(target_aspect_ratio="9:16", max_pan_velocity_pct=0.25, smoothing_window_seconds=0.3)
    cw, ch = engine.calculate_crop_dimensions(1920, 1080, zoom=1.4)
    # Huge vertical jump from y=150 to y=900 across 0.25s must be clamped on Y!
    kfs = [
        CropKeyframe(0.0, 600, 10, cw, ch, target_center_x=800.0, target_center_y=150.0),
        CropKeyframe(0.25, 600, 10, cw, ch, target_center_x=800.0, target_center_y=150.0),
        CropKeyframe(0.50, 600, 400, cw, ch, target_center_x=800.0, target_center_y=900.0),
        CropKeyframe(0.75, 600, 400, cw, ch, target_center_x=800.0, target_center_y=900.0),
    ]
    smoothed = engine.smooth_crop_trajectory(kfs, 1920, 1080)
    # At max_pan_velocity=0.25 * 1080 * 0.25 = 67.5px per step, Y cannot teleport 750px!
    dy_step = abs((smoothed[2].crop_y + smoothed[2].crop_h / 2) - (smoothed[1].crop_y + smoothed[1].crop_h / 2))
    assert dy_step <= 80.0, f"Expected Y pan velocity clamped, got jump {dy_step:.1f}px"

    # Wide two-person shot: spread_x=1400 > crop_w=606 -> active_speaker_id cuts cleanly to Speaker 2 (right)
    left_p = DetectedSubject(1.0, 120.0, 300.0, 120.0, 160.0, 0.90, "face", subject_id="sub_left")
    right_p = DetectedSubject(1.0, 1400.0, 300.0, 120.0, 160.0, 0.88, "face", subject_id="sub_right")
    t_l = SubjectTrack("sub_left", "face", [left_p])
    t_r = SubjectTrack("sub_right", "face", [right_p])

    tx, _, strat, _, warns = engine.select_framing_target(
        [t_l, t_r], 1.0, 1920, 1080, preferred_strategy="two_person", active_speaker_id="sub_right"
    )
    assert strat == "two_person"
    assert tx == right_p.center_x
    assert any("two_person_speaker_cutover" in w for w in warns)

    # Without active_speaker_id, retains joint midpoint and recommends 2-up split
    tx_auto, _, _, _, warns_auto = engine.select_framing_target(
        [t_l, t_r], 1.0, 1920, 1080, preferred_strategy="two_person"
    )
    assert abs(tx_auto - ((120.0 + 1520.0) / 2.0)) <= 1.0
    assert any("two_person_split_2up" in w for w in warns_auto)

    split = FramingEngine.build_two_person_split_boxes(1920, 1080, left_p, right_p, output_w=1080, output_h=1920)
    assert split["top"]["out_h"] == 960 and split["bottom"]["out_h"] == 960
    assert split["top"]["crop_x"] < split["bottom"]["crop_x"]
    for pane in split.values():
        assert pane["crop_w"] % 2 == 0 and pane["crop_h"] % 2 == 0
        assert 0 <= pane["crop_x"] <= 1920 - pane["crop_w"]


def test_reframing_renderer_preserves_dynamic_manual_zoom_and_renders(tmp_path: Path) -> None:
    vid = tmp_path / "zoom_src.mp4"
    ffmpeg_bin = Settings().ffmpeg_path or "ffmpeg"
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=15",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(vid),
        ],
        check=True,
        capture_output=True,
    )
    # Manual zoom changes crop_w/crop_h while keeping crop_x/y near center
    kfs = [
        CropKeyframe(0.0, 218, 0, 202, 360, zoom=1.0, is_manual_override=True),
        CropKeyframe(1.0, 250, 50, 140, 248, zoom=1.45, is_manual_override=True),
        CropKeyframe(2.0, 218, 0, 202, 360, zoom=1.0, is_manual_override=True),
        CropKeyframe(3.0, 218, 0, 202, 360, zoom=1.0, is_manual_override=False),
    ]
    simp = _simplify_keyframes(kfs)
    assert any(k.crop_w == 140 for k in simp), "Zoom keyframe must be preserved!"

    expr, cw, ch = build_crop_filter_expression(kfs, 0.0, 3.0, 640, 360, 360, 640)
    assert "eval=frame" in expr, f"Expected dynamic scale=eval=frame expression for varying zoom, got: {expr}"
    assert cw == 202 and ch == 360

    out_mp4 = tmp_path / "zoom_out.mp4"
    res = ReframingRenderer(ffmpeg_path=ffmpeg_bin, threads=2).render_reframed_clip(
        vid, 0.0, 3.0, kfs, out_mp4, 640, 360, 360, 640
    )
    assert out_mp4.is_file() and res["file_size_bytes"] > 1000


def test_timeline_renderer_focus_path_compiles_cleanly(tmp_path: Path) -> None:
    vid = tmp_path / "pan_src.mp4"
    ffmpeg_bin = Settings().ffmpeg_path or "ffmpeg"
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=12",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
        ],
        check=True,
        capture_output=True,
    )
    from app.models.export import STANDARD_EXPORT_PRESETS
    from app.models.timeline import ClipType, TimelineClip, TimelineRecord, TimelineTrack, TrackType
    from app.services.timeline_renderer import TimelineRenderer

    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)
    settings = Settings(storage_root=storage_root, environment="testing")

    tl = TimelineRecord(
        id="tl_fp", project_id="p1", name="FocusPath", duration=3.0,
        tracks=[
            TimelineTrack(
                id="tr_v", timeline_id="tl_fp", track_type=TrackType.VIDEO, name="V1", order_index=0,
                created_at="2026-12-28T00:00:00Z", updated_at="2026-12-28T00:00:00Z",
                clips=[
                    TimelineClip(
                        id="c1", timeline_id="tl_fp", track_id="tr_v", clip_type=ClipType.VIDEO,
                        name="FocusPathClip",
                        source_media_id="m1", source_in=0.0, source_out=3.0,
                        timeline_start=0.0, timeline_end=3.0,
                        crop_reference="focus:0.500:0.450:path=0.00,0.200,0.450|1.50,0.500,0.450|3.00,0.800,0.450",
                        created_at="2026-12-28T00:00:00Z", updated_at="2026-12-28T00:00:00Z",
                    )
                ],
            )
        ],
        created_at="2026-12-28T00:00:00Z", updated_at="2026-12-28T00:00:00Z",
    )
    renderer = TimelineRenderer(settings=settings, db_path=layout.db_file)
    preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
        update={"target_width": 360, "target_height": 640, "fps": 12.0}
    )
    out_mp4 = tmp_path / "focus_path_9_16.mp4"
    cmd_res = renderer._compile_ffmpeg_command(
        timeline=tl,
        media_paths={"m1": vid},
        media_info={"m1": {"width": 640, "height": 360, "audio_streams": 0, "has_audio": False}},
        preset=preset,
        output_path=out_mp4,
        job_temp_dir=tmp_path / "tmp_fp",
        include_audio=False,
    )
    cmd = cmd_res[0] if isinstance(cmd_res, tuple) else cmd_res
    ff_res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    assert ff_res.returncode == 0, ff_res.stderr[-800:]
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
