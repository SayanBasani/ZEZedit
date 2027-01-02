"""Comprehensive verification suite for ZE-28.2:
Pro Scene Boundaries (fade/dissolve/max_scene_duration/batch thumbs),
Global Motion Subtraction & Uncapped Optical Flow,
OP/ED Classifier & Weight Suppression,
Aspect-Preserving Strips & 4-Frame Long Strips,
VLM JSON Repair, Cooldown Recovery & Pan Gating,
Word-Boundary Taxonomy Regexes,
Unicode Narrative Graph Tokens & Pairwise Thread Coherence,
and Full-Scene Metadata Backfill + Honest Coverage Counting in Analysis Pipeline.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import cv2
import httpx
import numpy as np

from app.core.config import PROJECT_ROOT, Settings
from app.core.storage import StorageLayout
from app.db.migrator import run_migrations
from app.services.anime_action_analyzer import (
    AnimeVisualTelemetry,
    ImpactMarker,
    LightingBurstWindow,
    SakugaActionWindow,
    SakugaMotionTelemetry,
    _SakugaCurveAccumulator,
    _VisualEventAccumulator,
    analyze_sakuga_motion,
    compute_scene_action_weights,
    detect_op_ed_windows,
)
from app.services.analysis_pipeline import VideoAnalysisPipeline
from app.services.frame_sampler import _scene_strip_timestamps, build_scene_contact_strip
from app.services.narrative_graph import NarrativeGraphEngine, build_narrative_node, extract_content_tokens
from app.services.narrative_taxonomy import classify_text_signals
from app.services.scene_detector import DetectedScene, detect_scenes_ffmpeg, generate_scene_thumbnails
from app.services.visual_understanding import OllamaVisionAnalyzer, _try_repair_json_dict


def _encode_frames_to_mp4(frames: list[np.ndarray], out_path: Path, fps: int = 10) -> Path:
    h, w = frames[0].shape[:2]
    ffmpeg_bin = Settings().ffmpeg_path or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{w}x{h}",
        "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", "ultrafast",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    for fr in frames:
        proc.stdin.write(fr.tobytes())
    proc.stdin.close()
    stderr = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
    proc.wait(timeout=30.0)
    assert proc.returncode == 0, f"FFmpeg encode failed: {stderr}"
    return out_path


def _make_textured_scene_a(w: int = 128, h: int = 72) -> np.ndarray:
    img = np.full((h, w, 3), (180, 90, 40), dtype=np.uint8)
    for y in range(0, h, 12):
        cv2.rectangle(img, (8, y), (48, y + 6), (240, 200, 120), -1)
    cv2.circle(img, (92, 36), 18, (255, 220, 80), -1)
    return img


def _make_textured_scene_b(w: int = 128, h: int = 72) -> np.ndarray:
    img = np.full((h, w, 3), (40, 50, 175), dtype=np.uint8)
    for x in range(0, w, 16):
        cv2.line(img, (x, 0), (x, h), (100, 230, 255), 2)
    cv2.rectangle(img, (40, 20), (88, 56), (255, 80, 120), -1)
    return img


def test_sustained_fade_to_black_is_cut_not_flash_and_dissolve_detected() -> None:
    acc = _VisualEventAccumulator(fps_val=10.0, width=128, height=72)
    a = _make_textured_scene_a()
    b = _make_textured_scene_b()
    black = np.full((72, 128, 3), 4, dtype=np.uint8)

    # 0.0-1.0s: scene A
    for _ in range(10):
        acc.step(cv2.cvtColor(a, cv2.COLOR_BGR2RGB))
    # 1.0-1.2s: transient 2-frame black impact drop (0.2s < 0.35s) -> stays flash suppressor
    for _ in range(2):
        acc.step(cv2.cvtColor(black, cv2.COLOR_BGR2RGB))
    for _ in range(10):
        acc.step(cv2.cvtColor(a, cv2.COLOR_BGR2RGB))
    # 2.2-2.8s: sustained fade-to-black (0.6s >= 0.35s) -> promoted to fade_cut_timestamps, removed from flash_timestamps
    for _ in range(6):
        acc.step(cv2.cvtColor(black, cv2.COLOR_BGR2RGB))
    # 2.8-3.8s: scene A again
    for _ in range(10):
        acc.step(cv2.cvtColor(a, cv2.COLOR_BGR2RGB))
    # 3.8-4.8s: smooth 1.0s linear cross-dissolve A -> B
    for i in range(1, 11):
        alpha = i / 10.0
        blended = cv2.addWeighted(a, 1.0 - alpha, b, alpha, 0.0)
        acc.step(cv2.cvtColor(blended, cv2.COLOR_BGR2RGB))
    # 4.8-5.8s: scene B
    for _ in range(10):
        acc.step(cv2.cvtColor(b, cv2.COLOR_BGR2RGB))

    tel = acc.finalize()
    assert len(tel.fade_cut_timestamps) >= 1, "Sustained 0.6s dark interval must emit fade_cut_timestamps"
    assert any(2.2 <= ts <= 2.8 for ts in tel.fade_cut_timestamps), tel.fade_cut_timestamps
    assert all(not (2.1 <= ft <= 2.9) for ft in tel.flash_timestamps), (
        f"Sustained fade must be removed from flash_timestamps: {tel.flash_timestamps}"
    )
    assert any(0.9 <= ft <= 1.3 for ft in tel.flash_timestamps), (
        f"Transient 0.2s black_drop impact must stay in flash_timestamps: {tel.flash_timestamps}"
    )
    assert any(3.7 <= dt <= 4.9 for dt in tel.dissolve_timestamps), (
        f"Expected cross-dissolve midpoint near ~4.3s, got {tel.dissolve_timestamps}"
    )


def test_scene_detector_merges_fade_dissolve_max_duration_and_batches_thumbnails(tmp_path: Path) -> None:
    # 28s solid clip so max_scene_duration=10.0 forces balanced splits + fade/dissolve merges
    frames = [np.full((90, 160, 3), (60, 70, 90), dtype=np.uint8) for _ in range(280)]
    for i in range(280):
        x = (i * 3) % 130
        cv2.rectangle(frames[i], (x, 20), (x + 22, 70), (220, 190, 100), -1)
    vid = _encode_frames_to_mp4(frames, tmp_path / "long_take.mp4", fps=10)

    thumbs_dir = tmp_path / "thumbs"
    scenes = detect_scenes_ffmpeg(
        vid,
        duration_seconds=28.0,
        threshold=0.95,  # suppress auto hard-cuts to isolate merge + split behavior
        min_scene_duration=1.0,
        fade_cut_timestamps=[6.0],
        dissolve_timestamps=[14.0],
        max_scene_duration=10.0,
        thumbnails_dir=thumbs_dir,
    )
    assert len(scenes) >= 4
    assert all((s.end_time - s.start_time) <= 10.05 for s in scenes), [
        round(s.end_time - s.start_time, 2) for s in scenes
    ]
    btypes = {s.boundary_type for s in scenes}
    assert "fade_to_black" in btypes
    assert "dissolve" in btypes

    # Verify batch thumbnail extraction directly across >= 6 scenes
    batch_scenes = [
        DetectedScene(i, float(i * 2), float(i * 2 + 2), float(i * 2 + 1.0))
        for i in range(8)
    ]
    generate_scene_thumbnails(vid, batch_scenes, tmp_path / "batch_thumbs", batch_size=6)
    assert all(sc.thumbnail_path and Path(sc.thumbnail_path).stat().st_size > 0 for sc in batch_scenes)


def test_global_camera_pan_subtraction_suppresses_smooth_pan_keeps_combat() -> None:
    rng = np.random.default_rng(42)
    # Textured wide canvas simulating a panning room background
    big = rng.integers(40, 200, size=(72, 320), dtype=np.uint8)
    big = cv2.GaussianBlur(big, (3, 3), 0)
    for x in range(10, 310, 24):
        cv2.rectangle(big, (x, 12), (x + 10, 60), (230 if (x // 24) % 2 == 0 else 20), -1)

    pan_acc = _SakugaCurveAccumulator(fps_val=5.0, width=128, height=72)
    for i in range(12):
        ox = i * 4  # pure uniform horizontal camera pan
        pan_acc.step(big[:, ox : ox + 128].copy())

    fight_acc = _SakugaCurveAccumulator(fps_val=5.0, width=128, height=72)
    base_bg = big[:, :128].copy()
    for i in range(12):
        fr = base_bg.copy()
        fx = (i * 14) % 90
        cv2.rectangle(fr, (fx, 10), (fx + 32, 62), 255, -1)
        cv2.line(fr, (0, 15 + (i % 5) * 9), (127, 15 + (i % 5) * 9), 15, 2)
        fight_acc.step(fr)

    pan_mean = sum(p["sakuga_score"] for p in pan_acc.curve[2:]) / len(pan_acc.curve[2:])
    fight_mean = sum(p["sakuga_score"] for p in fight_acc.curve[2:]) / len(fight_acc.curve[2:])
    pan_flags = sum(1 for p in pan_acc.curve[2:] if p["is_pan"] == 1.0)
    assert pan_flags >= 6, f"Expected smooth pan frames flagged, got {pan_flags}"
    assert fight_mean > pan_mean + 0.12, f"Expected combat ({fight_mean:.3f}) >> smooth pan ({pan_mean:.3f})"


def test_uncapped_optical_flow_refines_more_than_8_windows(tmp_path: Path) -> None:
    # Build a 30s clip with 10 distinct 1s action bursts separated by 2s calm gaps (> 1s sliding window + merge_gap)
    fps = 6
    frames: list[np.ndarray] = []
    for burst_idx in range(10):
        # 2s calm
        calm = np.full((72, 128, 3), (30, 34, 40), dtype=np.uint8)
        for _ in range(fps * 2):
            frames.append(calm)
        # 1s strong foreground action
        for f in range(fps):
            act = np.full((72, 128, 3), (30, 34, 40), dtype=np.uint8)
            x = 8 + f * 18
            cv2.rectangle(act, (x, 8), (x + 28, 64), (245, 235, 200), -1)
            cv2.line(act, (0, 14 + f * 6), (127, 20 + f * 6), (255, 255, 255), 2)
            frames.append(act)
    vid = _encode_frames_to_mp4(frames, tmp_path / "ten_bursts.mp4", fps=fps)

    sak = analyze_sakuga_motion(
        vid,
        sample_fps=6.0,
        action_threshold=0.22,
        min_window_seconds=0.5,
        merge_gap_seconds=0.35,
        max_optical_flow_windows=None,
        run_optical_flow=True,
    )
    assert len(sak.action_windows) >= 9, f"Expected >=9 bursts, got {len(sak.action_windows)}"
    assert sak.optical_flow_windows_refined > 8, (
        f"Expected >8 windows refined (no hard 8-window cap), got {sak.optical_flow_windows_refined}"
    )


def test_op_ed_classifier_and_weight_suppression() -> None:
    # 300s episode: OP [0..85s] no speech + high energy; mid [90..210s] dialogue + fight; ED [215..300s] no speech + high energy
    vis_curve = [
        {"t": float(t), "luma": 120.0, "sat_burst": 0.4, "edge": 0.6, "energy": 0.45 if (t < 85 or t >= 215 or 140 <= t <= 160) else 0.12}
        for t in range(300)
    ]
    vis_tel = AnimeVisualTelemetry(5.0, 128, 72, 300.0, 300, visual_energy_curve=vis_curve)
    transcript = [
        {"start_time": float(t), "end_time": float(t + 4), "text": "dialogue line"}
        for t in range(95, 210, 5)
    ]
    prosody = [
        {"start_time": float(t), "end_time": float(t + 10), "rms_db": -12.0 if (t < 85 or t >= 215) else -28.0}
        for t in range(0, 300, 10)
    ]
    oped = detect_op_ed_windows(
        300.0,
        visual_telemetry=vis_tel,
        transcript_segments=transcript,
        audio_prosody=prosody,
    )
    kinds = {w["kind"] for w in oped}
    assert "op" in kinds and "ed" in kinds, oped

    scenes = [
        DetectedScene(0, 10.0, 20.0, 15.0, change_score=0.5),    # inside OP
        DetectedScene(1, 145.0, 155.0, 150.0, change_score=0.5), # mid-episode fight
    ]
    sak = SakugaMotionTelemetry(
        5.0, 128, 72, 100, 300.0,
        action_windows=[
            SakugaActionWindow(10.0, 20.0, 15.0, 0.9, 0.9, 0.8, 0.8, 0.3, 0.4, True),
            SakugaActionWindow(145.0, 155.0, 150.0, 0.9, 0.9, 0.8, 0.8, 0.3, 0.4, True),
        ],
    )
    weights = compute_scene_action_weights(scenes, vis_tel, sak, op_ed_windows=oped)
    assert weights[1] > weights[0] * 2.5, f"Fight ({weights[1]}) must decisively beat OP ({weights[0]})"


def test_frame_sampler_letterbox_and_4_frame_long_strip(tmp_path: Path) -> None:
    sc_long = DetectedScene(0, 0.0, 6.0, 3.0)
    ts_long = _scene_strip_timestamps(sc_long, 6.0)
    assert len(ts_long) == 4, ts_long

    # Portrait 9:16 bright magenta image must preserve dark letterbox margins on left & right
    portrait = np.full((320, 180, 3), (255, 0, 255), dtype=np.uint8)
    p_path = tmp_path / "portrait.jpg"
    cv2.imwrite(str(p_path), portrait)
    strip_out = tmp_path / "strip_lb.jpg"
    built = build_scene_contact_strip([str(p_path)], [1.5], strip_out, tile_width=320)
    assert built is not None and built.exists()
    img = cv2.imread(str(built))
    assert img is not None
    # Below banner (y=100), far left pixel (x=10) must be dark letterbox, center pixel bright magenta-ish
    assert int(np.mean(img[100, 10])) < 35
    assert int(np.mean(img[100, img.shape[1] // 2])) > 120


def test_vlm_json_repair_cooldown_recovery_and_pan_gating(tmp_path: Path) -> None:
    truncated = '{"setting": "dojo", "camera_shot": "wide", "character_count": 2, "emotions": ["anger"], "movement_progression": "sword clash'
    repaired = _try_repair_json_dict(truncated)
    assert repaired is not None
    assert repaired["setting"] == "dojo"
    assert repaired["character_count"] == 2

    strip = tmp_path / "s.jpg"
    strip.write_bytes(b"\xff\xd8\xff\xe0dummy")
    analyzer = OllamaVisionAnalyzer(timeout_seconds=5.0, max_consecutive_failures=2, cooldown_strips=2)

    # Pan-suspect strips must NOT invent physical_action_combat even with motion_score=0.90
    pan_obs = analyzer._parse_strip_json_response(
        '{"setting": "office", "camera_shot": "wide", "character_count": 2, "characters_summary": "two talking"}',
        timestamp=5.0,
        frame_id="strip_0",
        motion_score=0.90,
        camera_pan_suspect=True,
    )
    assert "physical_action_combat" not in pan_obs[0].taxonomy_signals["actions"]
    assert "camera_pan" in pan_obs[0].taxonomy_signals["actions"]

    fb_pan = analyzer._strip_heuristic_fallback(
        strip_path=strip,
        timestamp=5.0,
        frame_id="strip_0",
        motion_score=0.90,
        camera_pan_suspect=True,
    )
    assert "physical_action_combat" not in fb_pan[0].taxonomy_signals["actions"]
    assert fb_pan[0].taxonomy_signals["primary_action"] == "camera_pan"

    # Cooldown recovery: 2 HTTP 500s open a 2-strip cooldown (not permanent _disabled), then probe recovers!
    seen_num_predict: list[int] = []
    calls = {"n": 0}
    resp_500 = MagicMock(status_code=500)
    resp_ok = MagicMock(status_code=200)
    resp_ok.json.return_value = {"response": '{"setting": "roof", "emotions": ["anger"], "actions": ["physical_action_combat"]}'}

    async def fake_post(url, json=None):
        calls["n"] += 1
        seen_num_predict.append((json or {}).get("options", {}).get("num_predict"))
        return resp_500 if calls["n"] <= 2 else resp_ok

    mock_client = AsyncMock()
    mock_client.post.side_effect = fake_post
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with patch("app.services.visual_understanding.httpx.AsyncClient", return_value=mock_client):
        # 2 failures trigger cooldown_strips=2
        asyncio.run(analyzer.analyze_scene_strip(strip, 0.0, 2.0))
        asyncio.run(analyzer.analyze_scene_strip(strip, 2.0, 4.0))
        assert analyzer._disabled is False
        assert analyzer._cooldown_remaining == 2
        # Next 2 strips skip Ollama cleanly
        asyncio.run(analyzer.analyze_scene_strip(strip, 4.0, 6.0))
        asyncio.run(analyzer.analyze_scene_strip(strip, 6.0, 8.0))
        assert calls["n"] == 2
        # 5th strip retries Ollama automatically and succeeds!
        recovered = asyncio.run(analyzer.analyze_scene_strip(strip, 8.0, 10.0))
        assert calls["n"] == 3
        assert any(o.provider_model == "qwen3-vl:4b-instruct" for o in recovered)
        assert all(np_val == 420 for np_val in seen_num_predict)


def test_taxonomy_word_boundaries_and_new_labels() -> None:
    tricky = "The white window in winter showed care; she made a crystal glove inside the trunk."
    sig = classify_text_signals(tricky)
    assert "physical_action_combat" not in sig.actions  # no "white" -> "hit"
    assert "celebration_triumph" not in sig.actions     # no "window"/"winter" -> "win"
    assert "vehicle_motion" not in sig.actions          # no "care" -> "car"
    assert "chase_motion" not in sig.actions            # no "trunk" -> "run"
    assert "anger" not in sig.emotions                  # no "made" -> "mad"
    assert "sadness" not in sig.emotions                # no "crystal" -> "cry"
    assert "romance" not in sig.emotions                # no "glove" -> "love"
    assert "triumph" not in sig.emotions                # no "window"/"winter" -> "win"

    empty = classify_text_signals("")
    assert empty.primary_emotion == "neutral_calm"
    assert empty.primary_action == "unclassified"
    assert empty.primary_genre == "general"

    special = classify_text_signals("Opening theme credits fade to black during slow camera pan.")
    assert "op_ed_credits" in special.actions
    assert "fade_transition" in special.actions
    assert "camera_pan" in special.actions


def test_narrative_graph_unicode_tokens_setup_gating_and_pairwise_edges() -> None:
    tokens = extract_content_tokens("लड़ाई में जीत बहुत मुश्किल है 戦闘開始 dragon")
    assert "लड़ाई" in tokens and "जीत" in tokens and "戦闘開始" in tokens and "dragon" in tokens
    assert "में" not in tokens and "है" not in tokens

    graph = NarrativeGraphEngine(min_edge_coherence=0.40)
    # Disjoint question & exclamation 90s apart with zero shared chars/topic must NOT get +0.38 causal bonus
    q_node = build_narrative_node(
        node_id="q", scene_index=0, start_time=0.0, end_time=5.0,
        text="Why did the bicycle tire deflate?",
        character_ids=["c1"], base_score=80.0,
    )
    e_node = build_narrative_node(
        node_id="e", scene_index=8, start_time=95.0, end_time=100.0,
        text="Amazing volcano lava erupted!",
        character_ids=["c2"], base_score=80.0,
    )
    edge_qe = graph.score_pair(q_node, e_node)
    assert "setup -> payoff progression" not in edge_qe.relation_reason
    assert edge_qe.is_coherent is False

    # 3 coherent scenes must yield ALL 3 pairwise edges (1 + 2 = 3), not just 2
    n1 = build_narrative_node(
        node_id="n1", scene_index=0, start_time=0.0, end_time=4.0,
        text="Hero blade clash energy aura fight!", character_ids=["hero"],
        signals_dict={"emotions": {"anger": 0.9}, "actions": {"physical_action_combat": 0.9}, "genres": {"action": 0.9}},
        base_score=90.0,
    )
    n2 = build_narrative_node(
        node_id="n2", scene_index=1, start_time=6.0, end_time=10.0,
        text="Hero strike blade clash aura battle!", character_ids=["hero"],
        signals_dict={"emotions": {"anger": 0.9}, "actions": {"physical_action_combat": 0.9}, "genres": {"action": 0.9}},
        base_score=88.0,
    )
    n3 = build_narrative_node(
        node_id="n3", scene_index=2, start_time=12.0, end_time=16.0,
        text="Hero aura explosion final blade clash!", character_ids=["hero"],
        signals_dict={"emotions": {"anger": 0.9}, "actions": {"physical_action_combat": 0.9}, "genres": {"action": 0.9}},
        base_score=87.0,
    )
    threads = graph.select_coherent_montage_threads([n1, n2, n3], target_count=1, min_duration=10.0, max_duration=30.0)
    assert len(threads) == 1
    chosen, _coh, edges = threads[0]
    assert len(chosen) == 3
    assert len(edges) == 3, f"Expected all 3 pairwise edges for 3 nodes, got {len(edges)}"


def test_analysis_pipeline_backfills_all_scenes_and_counts_unique_vision_strips(tmp_path: Path) -> None:
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    run_migrations(layout.db_file, PROJECT_ROOT / "backend" / "migrations", layout.backups)
    settings = Settings(app_name="ZezEditZE28_2", environment="testing", storage_root=storage_root)

    # 3 distinct 2.5s textured scenes = 7.5s video (hard scene cuts without uniform flash suppression)
    frames = []
    for s_idx in range(3):
        for i in range(25):
            if s_idx == 0:
                fr = np.full((90, 160, 3), (30, 50, 95), dtype=np.uint8)
                cv2.rectangle(fr, (10 + i * 3, 12), (55 + i * 3, 78), (220, 200, 120), -1)
            elif s_idx == 1:
                fr = np.full((90, 160, 3), (40, 110, 45), dtype=np.uint8)
                for x in range(0, 160, 18):
                    cv2.line(fr, (x, 0), (x, 90), (240, 240, 90), 3)
                cv2.circle(fr, (30 + i * 4, 45), 14, (255, 255, 255), -1)
            else:
                fr = np.full((90, 160, 3), (120, 35, 35), dtype=np.uint8)
                cv2.rectangle(fr, (20, 10), (140, 80), (90, 170, 250), 4)
                cv2.circle(fr, (130 - i * 4, 45), 14, (255, 220, 180), -1)
            frames.append(fr)
    vid = _encode_frames_to_mp4(frames, layout.media / "three_scenes.mp4", fps=10)

    with sqlite3.connect(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('p282', 'ZE282', 'p282', datetime('now'), datetime('now'))"
        )
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, duration_seconds, width, height, fps, availability_status, created_at, updated_at) "
            "VALUES ('a282', 'p282', 'three_scenes.mp4', ?, 'video', 7.5, 160, 90, 10.0, 'available', datetime('now'), datetime('now'))",
            (str(vid),),
        )

    pipeline = VideoAnalysisPipeline(settings=settings, db_path=layout.db_file)
    # Force only 1 strip to be sent to VLM while all 3 scenes exist -> backfill must fill scenes 1 & 2!
    orig_sample = __import__("app.services.frame_sampler", fromlist=["sample_shot_aware_strips"]).sample_shot_aware_strips

    def limited_sample(*args, **kwargs):
        kwargs["max_strips"] = 1
        return orig_sample(*args, **kwargs)

    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = {
        "response": json.dumps({
            "setting": "arena",
            "camera_shot": "wide",
            "character_count": 2,
            "characters_summary": "two fighters",
            "emotions": ["anger"],
            "actions": ["physical_action_combat"],
            "genres": ["action"],
            "movement_progression": "fast clash",
            "narrative_role_hint": "climax",
            "on_screen_text": "",
        })
    }
    mock_client = AsyncMock()
    mock_client.post.return_value = ok_resp
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None

    with (
        patch("app.services.analysis_pipeline.sample_shot_aware_strips", side_effect=limited_sample),
        patch("app.services.visual_understanding.httpx.AsyncClient", return_value=mock_client),
    ):
        run_id = pipeline.create_analysis_run("a282", project_id="p282", profile="fast")
        res = asyncio.run(pipeline.execute_analysis(run_id))

    assert res["status"] == "completed"
    with sqlite3.connect(layout.db_file) as conn:
        scene_cnt = conn.execute("SELECT COUNT(*) FROM video_scenes WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
        nar_cnt = conn.execute("SELECT COUNT(*) FROM scene_narrative_metadata WHERE analysis_run_id = ?", (run_id,)).fetchone()[0]
        stage_raw = conn.execute("SELECT stage_details_json FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()[0]
    stage = json.loads(stage_raw)
    assert scene_cnt >= 3
    assert nar_cnt == scene_cnt, f"Expected 100% metadata backfill ({scene_cnt}), got {nar_cnt}"
    # Multi-observation JSON strip (setting + subjects + movement = 3 rows per strip) must count unique strips, not raw rows!
    expected_strips = stage["coverage"]["vision_model_analyzed_frames_count"]
    assert 1 <= expected_strips < scene_cnt
    assert stage["coverage"]["deep_vision_model_analyzed_frames_count"] == expected_strips
    tel = stage["anime_action_telemetry"]
    assert "fade_cut_timestamps" in tel
    assert "dissolve_timestamps" in tel
    assert "op_ed_windows" in tel
