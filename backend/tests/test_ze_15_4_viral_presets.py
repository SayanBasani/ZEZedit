"""Comprehensive tests for ZE-15.4: 8 New Viral Style Presets (25 -> 33 Styles)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.export import STANDARD_EXPORT_PRESETS
from app.models.timeline import TrackSubtype
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
)
from app.services.style_registry import StyleRegistry
from app.services.timeline_renderer import TimelineRenderer
from app.services.viral_style_planner import VIRAL_STYLE_IDS


def _make_source_mp4(path: Path, ffmpeg_path: str, duration: float = 12.0) -> None:
    cmd = [
        ffmpeg_path, "-y",
        "-f", "lavfi", "-i", f"testsrc2=duration={duration}:size=640x360:rate=24",
        "-f", "lavfi", "-i", f"sine=frequency=330:duration={duration}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        str(path), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)


def _seed_project_with_scenes(db_path: Path, media_paths: list[Path]) -> tuple[str, list[str]]:
    pid = "proj_ze154"
    now = "2026-12-26T00:00:00+00:00"
    mids: list[str] = []
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, "ZE-15.4 Viral Presets", "", now, now, pid),
        )
        for idx, mp in enumerate(media_paths):
            mid = f"med_v_{idx}"
            mids.append(mid)
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 0, 'video', ?, 12.0, 640, 360, 24.0, 'h264', 'aac', 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (mid, pid, mp.name, str(mp), mp.stat().st_size, now, now),
            )
            run_id = f"run_{idx}"
            conn.execute(
                "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, ?, ?, 'completed', ?, ?)",
                (run_id, pid, mid, now, now),
            )
            for s_idx in range(6):
                st = float(s_idx * 2.0)
                et = st + 1.9
                conn.execute(
                    """
                    INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (f"sc_{idx}_{s_idx}", run_id, mid, s_idx, st, et, st + 0.9, 0.85 - s_idx * 0.05, now),
                )
        conn.commit()
    return pid, mids


def test_registry_has_33_styles_and_all_subtitles_off():
    reg = StyleRegistry()
    styles = reg.list_styles()
    assert len(styles) == 33
    assert sorted(s.number for s in styles) == list(range(1, 34))
    ids = {s.id for s in styles}
    assert VIRAL_STYLE_IDS.issubset(ids)
    for spec in styles:
        assert spec.defaults.subtitles_enabled is False, f"{spec.id} must keep subtitles OFF by default"


def test_all_8_viral_presets_plan_compile_and_render(tmp_path: Path):
    storage_root = tmp_path / "st_154"
    storage_root.mkdir()
    settings = Settings(storage_root=str(storage_root))
    src_a = tmp_path / "src_a.mp4"
    src_b = tmp_path / "src_b.mp4"
    _make_source_mp4(src_a, settings.ffmpeg_path, duration=12.0)
    _make_source_mp4(src_b, settings.ffmpeg_path, duration=12.0)

    app = create_app(settings_override=settings)
    with TestClient(app):
        db_path = Path(settings.storage_root) / "db" / "zezedit.db"
        pid, mids = _seed_project_with_scenes(db_path, [src_a, src_b])
        planner = CoreStylePlannerService(settings=settings, db_path=db_path)
        renderer = TimelineRenderer(settings=settings, db_path=db_path)

        # Build media lookup map for rendering compiled timelines
        def _build_media_maps() -> tuple[dict, dict]:
            mp_map: dict[str, Path] = {}
            mi_map: dict[str, dict] = {}
            with sqlite3.connect(db_path) as conn:
                conn.row_factory = sqlite3.Row
                for r in conn.execute("SELECT id, storage_path, width, height, audio_codec FROM media_assets").fetchall():
                    p = Path(str(r["storage_path"]))
                    if p.exists():
                        mp_map[str(r["id"])] = p
                        mi_map[str(r["id"])] = {
                            "width": int(r["width"] or 640),
                            "height": int(r["height"] or 360),
                            "has_audio": bool(r["audio_codec"]),
                        }
            return mp_map, mi_map

        def _render_check(name: str, tl, out_w: int = 360, out_h: int = 640) -> str:
            mp_map, mi_map = _build_media_maps()
            out = tmp_path / f"out_{name}.mp4"
            job_tmp = tmp_path / f"tmp_{name}"
            job_tmp.mkdir(parents=True, exist_ok=True)
            preset = STANDARD_EXPORT_PRESETS["shorts_reels_9_16"].model_copy(
                update={"target_width": out_w, "target_height": out_h, "fps": 24.0}
            )
            cmd_out = renderer._compile_ffmpeg_command(
                timeline=tl,
                media_paths=mp_map,
                media_info=mi_map,
                preset=preset,
                output_path=out,
                job_temp_dir=job_tmp,
                include_audio=False,
            )
            cmd = cmd_out[0] if isinstance(cmd_out, tuple) else cmd_out
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=str(job_tmp))
            assert res.returncode == 0, f"FFmpeg failed for {name}:\n{res.stderr[-1200:]}"
            assert out.exists() and out.stat().st_size > 2000
            probe = subprocess.run(
                [settings.ffprobe_path, "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json", str(out)],
                capture_output=True, text=True, check=True,
            )
            vs = next(s for s in json.loads(probe.stdout)["streams"] if s["codec_type"] == "video")
            assert (vs["width"], vs["height"]) == (out_w, out_h)
            joined = " ".join(cmd)
            if "-/filter_complex" in cmd:
                fc_idx = cmd.index("-/filter_complex")
                if fc_idx + 1 < len(cmd) and Path(cmd[fc_idx + 1]).exists():
                    joined += "\n" + Path(cmd[fc_idx + 1]).read_text(encoding="utf-8")
            return joined

        # 1. aura_sigma_freeze: micro cuts + B&W freeze outro
        r1 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="aura_sigma_freeze",
            target_duration_sec=5.0, hook_text="AURA", avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r1.timeline is not None and len(r1.plan.segments) >= 3
        assert r1.plan.segments[-1].effects_override.get("bw_freeze_hold_sec", 0) > 0
        cmd1 = _render_check("aura", r1.timeline)
        assert "tpad=stop_mode=clone" in cmd1 and "hue=s=0:enable=" in cmd1

        # 2. sfx_amv_flash: micro cuts + auto SFX track + impact flashes/RGB split
        r2 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="sfx_amv_flash",
            target_duration_sec=3.0, sfx_intensity=0.8, avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r2.timeline is not None and len(r2.plan.segments) >= 4
        assert len(r2.plan.sfx_events) >= 1
        cmd2 = _render_check("sfx_amv", r2.timeline)
        assert "rgbashift=" in cmd2

        # 3. vs_crossover_blur: blur_stack + A VS B banner + crossover interleaving
        r3 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=mids, primary_style_id="vs_crossover_blur",
            character_key="Hero", opponent_character_key="Rival",
            target_duration_sec=3.5, avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r3.timeline is not None and r3.plan.layout_template == "blur_stack_vs"
        assert any("HERO VS RIVAL" in ov.text for ov in r3.plan.text_overlays)
        cmd3 = _render_check("vs_blur", r3.timeline)
        assert "boxblur=luma_radius=18" in cmd3

        # 4. season_round_progression: 1:1 square + ROUND 1/2/3 + WIN badge
        r4 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="season_round_progression",
            target_duration_sec=4.0, avoid_prior_segments=False,
            canvas_width=360, canvas_height=360, fps=24,
        ))
        assert r4.timeline is not None and r4.plan.layout_template == "square_1x1"
        ov_texts = [ov.text for ov in r4.plan.text_overlays]
        assert any("ROUND 1" in t for t in ov_texts) and any("WIN" in t for t in ov_texts)
        _render_check("season_round", r4.timeline, out_w=360, out_h=360)

        # 5. meme_card_comedy: meme_card + caption + B&W freeze ending
        r5 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="meme_card_comedy",
            target_duration_sec=5.0, hook_text="WAIT FOR IT", avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r5.timeline is not None and r5.plan.layout_template == "meme_card"
        assert r5.plan.segments[-1].effects_override.get("bw_freeze_hold_sec", 0) > 0
        cmd5 = _render_check("meme_card", r5.timeline)
        assert "0x0f1117@0.96" in cmd5

        # 6. twixtor_scenic_aesthetic: rotate 90° + glow
        r6 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="twixtor_scenic_aesthetic",
            target_duration_sec=3.0, avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r6.timeline is not None and r6.plan.layout_template == "rotate_90_scenic"
        cmd6 = _render_check("twixtor", r6.timeline)
        assert "transpose=1" in cmd6 and "blend=all_mode=screen" in cmd6

        # 7. two_phase_narrative_drop: Phase 1 blur_stack setup -> Phase 2 full-bleed micro-cuts
        r7 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="two_phase_narrative_drop",
            target_duration_sec=6.0, avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r7.timeline is not None
        assert any(s.layout_box == "blur_stack" for s in r7.plan.segments)
        assert any(s.layout_box is None and s.effects_override for s in r7.plan.segments)
        cmd7 = _render_check("two_phase", r7.timeline)
        assert "boxblur=luma_radius=18" in cmd7 and "rgbashift=" in cmd7

        # 8. split_commentary_presenter with explicit split_50_50 layout: top B-roll + bottom presenter
        r8 = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="split_commentary_presenter",
            presenter_layout="split_50_50",
            script_text="Here is a quick breakdown of this awesome scene.",
            target_duration_sec=6.0, avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r8.timeline is not None and r8.plan.layout_template == "split_50_50"
        main_tr = next(t for t in r8.timeline.tracks if t.track_subtype == TrackSubtype.MAIN_VIDEO)
        sec_tr = next(t for t in r8.timeline.tracks if t.track_subtype == TrackSubtype.SECONDARY_VIDEO)
        assert main_tr.clips[0].transform_props.crop_reference == "box:360:320:0:0"
        assert sec_tr.clips[0].transform_props.crop_reference == "box:360:320:0:320"
        _render_check("split_pres", r8.timeline)

        # 9. Music-attached viral preset regression (catches tuple unpack in match_clips_to_music_sections)
        mus_mp3 = tmp_path / "beat.mp3"
        subprocess.run(
            [
                settings.ffmpeg_path, "-y",
                "-f", "lavfi", "-i", "sine=frequency=75:duration=10.0",
                "-af", "tremolo=f=1.87:d=0.92",
                "-c:a", "libmp3lame", "-q:a", "4",
                str(mus_mp3), "-loglevel", "error",
            ],
            check=True,
        )
        from app.services.media_probe import probe_media_file
        mus_info = probe_media_file(mus_mp3, ffprobe_path=settings.ffprobe_path)
        mus_asset_id = "mus_asset_154"
        now_m = "2026-12-26T00:00:00+00:00"
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, ?, 'beat.mp3', ?, 0, 'audio', ?, ?, 'mp3', 'available', 'extracted', '{}', 'none', ?, ?)
                """,
                (mus_asset_id, pid, str(mus_mp3), mus_mp3.stat().st_size, float(mus_info.duration_seconds or 10.0), now_m, now_m),
            )
            conn.execute(
                """
                INSERT INTO music_tracks (
                    id, project_id, media_asset_id, title, source_type, duration_seconds, created_at
                ) VALUES ('mtrk_154', ?, ?, 'Test Beat', 'upload', ?, ?)
                """,
                (pid, mus_asset_id, float(mus_info.duration_seconds or 10.0), now_m),
            )
            conn.commit()
        r_mus = planner.generate(CreativeGenerateRequest(
            project_id=pid, media_asset_ids=[mids[0]], primary_style_id="aura_sigma_freeze",
            music_track_id="mtrk_154", target_duration_sec=6.0, avoid_prior_segments=False,
            canvas_width=360, canvas_height=640, fps=24,
        ))
        assert r_mus.timeline is not None and r_mus.music_analysis is not None
        assert len(r_mus.plan.segments) >= 3
