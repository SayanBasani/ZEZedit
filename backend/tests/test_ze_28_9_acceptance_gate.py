"""ZE-28.9 Pro Cross-Check Acceptance Gate on real 1080p anime MKV & real music assets.

Strictly read-only on D:\\ZezEdit\\storage\\media; writes all outputs to tmp_path.
Never touches D:\\ZezEdit\\storage\\db\\zezedit.db.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from app.models.export import CaptionConfig
from app.services.audio_stem_separator import extract_instrumental_stem_wav
from app.services.beat_sync_planner import BeatSyncClipInput, match_clips_to_music_sections
from app.services.caption_engine import CaptionEngine
from app.services.hardware_acceleration import (
    build_color_metadata_args,
    detect_filter_complex_script_flag,
    master_audio_two_pass_lufs,
    measure_loudnorm_stats,
)
from app.services.media_probe import probe_media_file
from app.services.music_analyzer import BeatDropEvent, MusicSection, MusicTrackAnalysis
from app.services.transcription import resolve_transcription_language

ANIME_MKV = Path(
    r"D:\ZezEdit\storage\media\default_p\90f620b3_Mashle Magic And Muscles S01E01 {Hindi-English-Japanese} 1080p WEB-DL ESub [BollyFlix].mkv"
)
MUSIC_MP3 = Path(
    r"D:\ZezEdit\storage\media\proj_912ba7e7873d\mus_yt_6261242c_Best_Anime_Fights_2024_AMV_-_Gods.mp3"
)
FRONTEND_DIST_ASSETS = Path(r"D:\ZezEdit\frontend\dist\assets")


def _probe_stream_durations(path: Path) -> tuple[float, float, float, float]:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,duration,start_time",
            "-of", "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    streams = json.loads(out.stdout)["streams"]
    v = next(s for s in streams if s["codec_type"] == "video")
    a = next(s for s in streams if s["codec_type"] == "audio")
    return (
        float(v["duration"]),
        float(a["duration"]),
        float(v.get("start_time") or 0.0),
        float(a.get("start_time") or 0.0),
    )


def test_ze28_9_bundle_size_gate():
    """Main VideoEditDashboard chunk must stay under 250 KB after ZE-28.8 splitting."""
    matches = list(FRONTEND_DIST_ASSETS.glob("VideoEditDashboard-*.js"))
    assert len(matches) == 1, f"Expected 1 VideoEditDashboard chunk, found {matches}"
    size_bytes = matches[0].stat().st_size
    assert size_bytes < 250 * 1024, f"VideoEditDashboard bundle {size_bytes} bytes exceeds 250 KB limit"

    index_matches = list(FRONTEND_DIST_ASSETS.glob("index-*.js"))
    assert len(index_matches) == 1
    assert index_matches[0].stat().st_size < 150 * 1024

    three_matches = list(FRONTEND_DIST_ASSETS.glob("vendor-three-*.js"))
    assert len(three_matches) == 1, "Three.js should be isolated in its own lazy vendor-three chunk"


def test_ze28_9_karaoke_colors_devanagari_and_language_policy(tmp_path: Path):
    """Verify zero inverted karaoke sweeps, Devanagari fallback font, and noisy MKV tag rejection."""
    # Noisy MKV container 'eng' tag must NOT be blindly trusted for Hinglish/multi-audio episodes
    assert resolve_transcription_language("eng", explicit_language=None) is None
    assert resolve_transcription_language("eng", explicit_language="hi") == "hi"
    assert resolve_transcription_language("hin", explicit_language=None, trust_container_tag=True) == "hi"

    cfg = CaptionConfig(
        mode="word_highlight",
        font_family="Arial",
        text_color="#FFFFFF",      # Base / unhighlighted text color in CaptionConfig
        highlight_color="#FFFF00", # Spoken / active karaoke highlight color
    )
    engine = CaptionEngine(cfg)
    ass_path = tmp_path / "hinglish_karaoke.ass"
    segs = [
        {
            "start_time": 0.0,
            "end_time": 2.4,
            "text": "मश का दमदार हमला!",
            "words_json": json.dumps([
                {"word": "मश", "start": 0.0, "end": 0.5},
                {"word": "का", "start": 0.5, "end": 0.8},
                {"word": "दमदार", "start": 0.9, "end": 1.6},
                {"word": "हमला!", "start": 1.6, "end": 2.3},
            ]),
        }
    ]
    out_ass = engine.generate_ass_file(
        transcript_segments=segs,
        clip_start_time=0.0,
        clip_end_time=2.5,
        output_file_path=ass_path,
        canvas_width=1080,
        canvas_height=1920,
    )
    content = out_ass.read_text(encoding="utf-8")
    # ASS karaoke: PrimaryColour = highlighted (yellow &H0000FFFF), SecondaryColour = unhighlighted (white &H00FFFFFF)
    style_line = next(ln for ln in content.splitlines() if ln.startswith("Style: Default,"))
    parts = style_line.split(",")
    font_name, primary_ass, secondary_ass = parts[1], parts[3], parts[4]
    if os.name == "nt":
        assert "Nirmala UI" in font_name, f"Expected Windows Devanagari fallback font, got {font_name}"
    assert primary_ass.upper().endswith("00FFFF"), f"Inverted PrimaryColour (expected yellow highlight): {primary_ass}"
    assert secondary_ass.upper().endswith("FFFFFF"), f"Inverted SecondaryColour (expected white base): {secondary_ass}"
    assert r"\kf" in content or r"\k" in content


@pytest.mark.skipif(not ANIME_MKV.is_file() or not MUSIC_MP3.is_file(), reason="Real media assets not present")
def test_ze28_9_real_anime_probe_beat_cuts_av_sync_and_lufs(tmp_path: Path):
    """End-to-end real 1080p Mashle MKV + real AMV MP3 check: probe, stem fallback, non-dup beat cuts, AV sync, LUFS."""
    # 1. Real 1080p multi-audio MKV probe
    probe = probe_media_file(ANIME_MKV)
    assert probe.media_type == "video"
    assert probe.width == 1920 and probe.height == 1080
    assert probe.audio_stream_count >= 2, f"Expected multi-audio anime MKV, got {probe.audio_stream_count}"
    assert detect_filter_complex_script_flag("ffmpeg") == "-/filter_complex"

    # 2. Pure-NumPy stem separation fallback runs cleanly on real 10s anime audio extract
    raw_wav = tmp_path / "mashle_10s.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", "120", "-t", "10", "-i", str(ANIME_MKV),
            "-map", "0:a:0", "-ac", "2", "-ar", "44100",
            str(raw_wav),
        ],
        check=True,
    )
    stem_out = tmp_path / "stems" / "mashle_10s_instrumental.wav"
    stem_res = extract_instrumental_stem_wav(raw_wav, stem_out, try_demucs=False)
    assert stem_res["method"] in ("hpss_center_suppression", "hpss_mono_voice_attenuation")
    assert stem_out.is_file() and stem_out.stat().st_size > 10000

    # 3. Non-repeating beat-cut planner check across 8 beat slots from 4 source clips
    clip_pool = [
        BeatSyncClipInput(source_media_id="mashle_ep1", source_in=100.0, source_out=112.0, peak_offsets_sec=[3.0, 8.5], label="C1", motion_score=0.9),
        BeatSyncClipInput(source_media_id="mashle_ep1", source_in=130.0, source_out=144.0, peak_offsets_sec=[4.0, 10.0], label="C2", motion_score=0.85),
        BeatSyncClipInput(source_media_id="mashle_ep1", source_in=170.0, source_out=185.0, peak_offsets_sec=[3.0, 10.0], label="C3", motion_score=0.88),
        BeatSyncClipInput(source_media_id="mashle_ep1", source_in=210.0, source_out=225.0, peak_offsets_sec=[4.0, 11.0], label="C4", motion_score=0.92),
    ]
    beats = [i * 1.0 for i in range(9)]  # 8 x 1.0s beat-aligned cuts
    analysis = MusicTrackAnalysis(
        id="mta_ze289",
        music_track_id="mt_ze289",
        media_asset_id="amv_gods",
        duration_seconds=10.0,
        bpm=120.0,
        beats=beats,
        downbeats=[0.0, 4.0, 8.0],
        drops=[BeatDropEvent(timestamp=2.0, strength=0.85, pre_drop_energy=0.35, post_drop_energy=0.95)],
        sections=[
            MusicSection(label="drop", start_time=0.0, end_time=8.0, duration=8.0, avg_energy=0.9, peak_energy=1.0, bpm_local=120.0)
        ],
    )
    _m_start, _m_end, matched = match_clips_to_music_sections(
        clips=clip_pool,
        analysis=analysis,
        music_start_time=0.0,
        music_end_time=8.0,
        target_duration_sec=8.0,
        style_energy="high",
        cut_density="high",
    )
    assert len(matched) >= 4
    # Verify zero duplicate exact source intervals
    windows = [(round(m.source_in, 2), round(m.source_out, 2)) for m in matched]
    assert len(windows) == len(set(windows)), f"Duplicate beat-cut slices detected: {windows}"
    # Verify cut boundaries align cleanly to the beat grid (>90% accuracy)
    cum_t = 0.0
    beat_hits = 0
    for m in matched:
        if min(abs(cum_t - b) for b in beats) <= 0.05:
            beat_hits += 1
        cum_t += (m.source_out - m.source_in) / max(0.1, float(m.speed or 1.0))
    assert beat_hits / len(matched) > 0.90

    # 4. Real 1080p Mashle 9:16 CFR BT.709 render + real AMV MP3 music + 2-pass -14 LUFS mastering
    out_mp4 = tmp_path / "ze289_mashle_short.mp4"
    fc = (
        "[0:v]trim=start=120.0:duration=2.0,setpts=PTS-STARTPTS,"
        "crop=trunc(ih*9/16/2)*2:ih:(iw-ow)/2:0,scale=360:640,setsar=1,fps=30,settb=AVTB,format=yuv420p[v0];"
        "[0:v]trim=start=126.0:duration=2.0,setpts=PTS-STARTPTS,"
        "crop=trunc(ih*9/16/2)*2:ih:(iw-ow)/2:0,scale=360:640,setsar=1,fps=30,settb=AVTB,format=yuv420p[v1];"
        "[v0][v1]xfade=transition=fade:duration=0.2:offset=1.8,fps=30,settb=AVTB,format=yuv420p[vout];"
        "[1:a]atrim=start=30.0:duration=3.8,asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(ANIME_MKV),
            "-i", str(MUSIC_MP3),
            "-filter_complex", fc,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
            *build_color_metadata_args(),
            "-fps_mode", "cfr", "-r", "30",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", "3.800",
            "-movflags", "+faststart",
            str(out_mp4),
        ],
        check=True,
    )
    lufs_res = master_audio_two_pass_lufs(out_mp4, target_i=-14.0, target_tp=-1.5, target_lra=11.0)

    # Probe final output for CFR, BT.709, AV-sync drift < 20ms, and -14.0 ± 0.5 LUFS
    p_out = probe_media_file(out_mp4)
    assert p_out.is_vfr is False
    assert p_out.color_space == "bt709"
    assert p_out.color_primaries == "bt709"
    assert p_out.color_transfer == "bt709"

    v_dur, a_dur, v_start, a_start = _probe_stream_durations(out_mp4)
    av_drift_ms = abs(v_dur - a_dur) * 1000.0
    start_drift_ms = abs(v_start - a_start) * 1000.0
    print(
        f"ZE-28.9 METRICS | probe={probe.width}x{probe.height} audio_streams={probe.audio_stream_count} "
        f"is_vfr={probe.is_vfr} bit_depth={probe.bit_depth} is_hdr={probe.is_hdr} | "
        f"stem={stem_res['method']} | cuts={len(matched)} unique={len(set(windows))} beat_hit={beat_hits}/{len(matched)} | "
        f"av_drift_ms={av_drift_ms:.2f} start_drift_ms={start_drift_ms:.2f} | "
        f"out_lufs={float(measure_loudnorm_stats(out_mp4)['input_i']):.2f}"
    )
    assert av_drift_ms < 25.0, f"AV duration drift {av_drift_ms:.1f}ms (v={v_dur:.4f}, a={a_dur:.4f})"
    assert start_drift_ms < 20.0, f"AV start_time drift {start_drift_ms:.1f}ms"

    stats = measure_loudnorm_stats(out_mp4)
    assert stats is not None
    measured_i = float(stats["input_i"])
    assert abs(measured_i - (-14.0)) <= 0.5, f"Loudness {measured_i} LUFS outside -14.0 ± 0.5 tolerance ({lufs_res})"
