"""Unit & real-FFmpeg tests for ZE-15.2: song-energy classifier, micro_pacing cutter & action-impact peak extractor."""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from app.core.config import Settings
from app.services.beat_sync_planner import BeatSyncClipInput, match_clips_to_music_sections
from app.services.music_analyzer import (
    BeatDropEvent,
    MusicSection,
    MusicTrackAnalysis,
    classify_song_energy,
)
from app.services.universal_moment_index import find_action_impact_peak


def test_classify_song_energy_archetypes():
    phonk = classify_song_energy(bpm=111.0, bass_energy_ratio=0.67, zcr=0.10, silence_ratio=0.0, rms_db=-10.0)
    assert phonk.profile_id == "slowed_phonk"
    assert phonk.recommended_cut_density == "micro"
    assert "aura_sigma_freeze" in phonk.recommended_styles

    funk = classify_song_energy(bpm=155.0, bass_energy_ratio=0.42, zcr=0.11, silence_ratio=0.0, rms_db=-6.5)
    assert funk.profile_id == "fast_funk"
    assert funk.recommended_cut_density == "micro"

    pop_sfx = classify_song_energy(bpm=140.0, bass_energy_ratio=0.33, zcr=0.17, silence_ratio=0.01, rms_db=-10.0)
    assert pop_sfx.profile_id == "pop_sfx"
    assert pop_sfx.recommended_cut_density == "micro"

    ambient = classify_song_energy(bpm=110.0, bass_energy_ratio=0.34, zcr=0.047, silence_ratio=0.10, rms_db=-14.0)
    assert ambient.profile_id == "ambient_aesthetic"
    assert ambient.recommended_cut_density == "high"

    review = classify_song_energy(bpm=111.0, bass_energy_ratio=0.30, zcr=0.09, silence_ratio=0.01, rms_db=-12.0)
    assert review.profile_id == "dialogue_review"
    assert review.recommended_cut_density == "medium"


def test_micro_pacing_sub_second_beat_locked_cuts_and_peak_centering():
    # Simulate 110 BPM slowed phonk track (beat every ~0.545s) with drop at 2.18s
    beats = [round(i * 0.545, 3) for i in range(18)]
    analysis = MusicTrackAnalysis(
        id="ma_micro",
        music_track_id="mt_1",
        media_asset_id="aud_1",
        duration_seconds=10.0,
        bpm=110.0,
        beats=beats,
        downbeats=beats[::4],
        drops=[BeatDropEvent(timestamp=2.18, strength=0.92, pre_drop_energy=0.3, post_drop_energy=0.95)],
        energy_curve=[0.4, 0.4, 0.5, 0.6, 0.95, 0.9, 0.85, 0.9, 0.88, 0.82] * 2,
        sections=[
            MusicSection(label="buildup", start_time=0.0, end_time=2.18, duration=2.18, avg_energy=0.45, peak_energy=0.6),
            MusicSection(label="drop", start_time=2.18, end_time=10.0, duration=7.82, avg_energy=0.88, peak_energy=0.95),
        ],
    )
    clips = [
        BeatSyncClipInput(source_media_id="v1", source_in=10.0, source_out=15.0, label="C1", motion_score=0.9, peak_offset_sec=3.0),
        BeatSyncClipInput(source_media_id="v1", source_in=20.0, source_out=25.0, label="C2", motion_score=0.8),
        BeatSyncClipInput(source_media_id="v1", source_in=30.0, source_out=35.0, label="C3", motion_score=0.85),
    ]
    _ms, _me, segs = match_clips_to_music_sections(
        clips,
        analysis,
        music_start_time=0.0,
        music_end_time=6.0,
        target_duration_sec=6.0,
        style_energy="explosive",
        beat_sensitivity=0.9,
        cut_density="micro",
    )
    assert len(segs) >= 7
    durs = [s.timeline_duration for s in segs]
    median_dur = float(np.median(durs))
    assert 0.35 <= median_dur <= 0.85, f"Expected viral sub-second median cut, got {median_dur}"
    beat_locked_ratio = sum(1 for s in segs if s.metadata.get("beat_locked")) / len(segs)
    assert beat_locked_ratio >= 0.70
    assert any(s.metadata.get("should_flash") for s in segs)

    # Verify peak_offset_sec shifted clip C1 away from boring start (10.0) into peak neighborhood (~12.8s)
    c1_seg = next(s for s in segs if s.label == "C1")
    assert c1_seg.source_in > 12.0, f"Expected peak-centered start > 12.0s, got {c1_seg.source_in}"


def test_find_action_impact_peak_locates_flash_spike(tmp_path: Path):
    settings = Settings(storage_root=str(tmp_path / "st"))
    src = tmp_path / "spike.mp4"
    # Black for 2.5s, bright white flash spike at 2.5-2.8s, black until 4.0s
    cmd = [
        settings.ffmpeg_path, "-y",
        "-f", "lavfi",
        "-i", "color=c=black:s=320x180:r=20:d=4.0,eq=brightness=0.95:enable='between(t,2.5,2.8)'",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(src), "-loglevel", "error",
    ]
    subprocess.run(cmd, check=True)

    best_in, best_out, peak_off = find_action_impact_peak(
        src,
        start_time=0.0,
        end_time=4.0,
        window_sec=0.8,
        sample_fps=10.0,
        ffmpeg_path=settings.ffmpeg_path,
    )
    assert 2.2 <= peak_off <= 3.0, f"Expected flash peak near 2.5-2.8s, got {peak_off}"
    assert best_in <= 2.5 <= best_out
    assert abs((best_out - best_in) - 0.8) <= 0.05
