"""
P3.3 Real Video Acceptance Test on D:\\videos\\Visionquest.mkv
Milestone: P3.3 — Transitions, Video Effects & Color Grading

Executes an end-to-end acceptance render with:
- Multi-clip sequence from Visionquest.mkv
- In-clip fade in (0.5s) and fade out (0.75s)
- Color grading: Cinematic Warm (Clip 1), Noir B&W (Clip 2), Cyber Neon (Clip 3)
- Effects: Vignette, Sharpen, Grayscale
- Visual Transitions: Dissolve (Clip 1 -> Clip 2, 1.0s), Wipe Left (Clip 2 -> Clip 3, 1.0s)
- Audio Synchronization: acrossfade=d=1.0:c1=tri:c2=tri
- Output verification: FFprobe topology, duration, null-sink decode test, keyframe PNG extractions, source SHA-256 protection.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# Set up paths
REPO_ROOT = Path("D:/ZezEdit")
SOURCE_VIDEO = Path("D:/videos/Visionquest.mkv")
OUTPUT_DIR = REPO_ROOT / "storage" / "exports"
EVIDENCE_DIR = REPO_ROOT / "docs" / "reports" / "priority_3" / "p3_3_evidence"
OUTPUT_VIDEO = OUTPUT_DIR / "p3_3_visionquest_acceptance.mp4"

EXPECTED_SHA256 = "3d8cd506f5dc15d05c4372fe510192c4c652c365a8a9749b9f1b833c8c5c828a"

def compute_sha256(file_path: Path) -> str:
    print(f"[*] Computing SHA-256 for {file_path}...")
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(16 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()

def main():
    print("=" * 70)
    print("ZEZEDIT 2.0 — P3.3 REAL VIDEO ACCEPTANCE TEST")
    print("Milestone: P3.3 — Transitions, Video Effects & Color Grading")
    print("=" * 70)

    # 1. Verify Source Media Integrity Before Render
    if not SOURCE_VIDEO.exists():
        print(f"[!] ERROR: Source video not found at {SOURCE_VIDEO}")
        sys.exit(1)

    file_size = SOURCE_VIDEO.stat().st_size
    print(f"[+] Source file found: {SOURCE_VIDEO} ({file_size:,} bytes)")
    
    sha_pre = compute_sha256(SOURCE_VIDEO)
    print(f"[+] Source SHA-256 (pre-render): {sha_pre}")
    assert sha_pre == EXPECTED_SHA256, f"Source SHA-256 mismatch! Expected {EXPECTED_SHA256}, got {sha_pre}"

    # Ensure output and evidence directories exist
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    # 2. Build the Timeline Models and Render via TimelineRenderer
    sys.path.insert(0, str(REPO_ROOT / "backend"))
    from app.models.timeline import (
        TimelineRecord,
        TimelineTrack,
        TimelineClip,
        TimelineTransition,
        TransitionType,
        TransitionAlignment,
        VideoProps,
        ColorGradingProps,
        VideoEffectProps,
        AudioProps,
        ClipType,
    )
    from app.services.timeline_renderer import TimelineRenderer

    clip1 = TimelineClip(
        id="clip_vq_1",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_video_main",
        source_media_id=str(SOURCE_VIDEO),
        clip_type=ClipType.VIDEO,
        name="Visionquest Part 1 (Warm)",
        timeline_start=0.0,
        timeline_end=3.0,
        source_in=10.0,
        source_out=13.0,
        speed=1.0,
        volume=1.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                brightness=0.05,
                contrast=1.2,
                saturation=1.1,
                gamma=1.05,
                temperature=0.25,
                tint=0.05,
            ),
            effects=VideoEffectProps(
                blur=0.0,
                sharpen=1.0,
                vignette=0.25,
                is_grayscale=False,
                preset_id="cinematic_warm",
            ),
            fade_in=0.5,
            fade_out=0.0,
        ),
        audio_props=AudioProps(fade_in=0.5, fade_out=0.0),
    )

    clip2 = TimelineClip(
        id="clip_vq_2",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_video_main",
        source_media_id=str(SOURCE_VIDEO),
        clip_type=ClipType.VIDEO,
        name="Visionquest Part 2 (Noir B&W)",
        timeline_start=3.0,
        timeline_end=6.0,
        source_in=25.0,
        source_out=28.0,
        speed=1.0,
        volume=1.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                brightness=0.0,
                contrast=1.3,
                saturation=0.0,
                gamma=1.0,
                temperature=0.0,
                tint=0.0,
            ),
            effects=VideoEffectProps(
                blur=0.0,
                sharpen=1.2,
                vignette=0.35,
                is_grayscale=True,
                preset_id="noir_bw",
            ),
            fade_in=0.0,
            fade_out=0.0,
        ),
        audio_props=AudioProps(fade_in=0.0, fade_out=0.0),
    )

    clip3 = TimelineClip(
        id="clip_vq_3",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_video_main",
        source_media_id=str(SOURCE_VIDEO),
        clip_type=ClipType.VIDEO,
        name="Visionquest Part 3 (Cyber Neon)",
        timeline_start=6.0,
        timeline_end=9.0,
        source_in=40.0,
        source_out=43.0,
        speed=1.0,
        volume=1.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        video_props=VideoProps(
            color_grading=ColorGradingProps(
                brightness=0.05,
                contrast=1.25,
                saturation=1.4,
                gamma=1.1,
                temperature=-0.2,
                tint=0.2,
            ),
            effects=VideoEffectProps(
                blur=0.0,
                sharpen=1.5,
                vignette=0.2,
                is_grayscale=False,
                preset_id="cyber_neon",
            ),
            fade_in=0.0,
            fade_out=0.75,
        ),
        audio_props=AudioProps(fade_in=0.0, fade_out=0.75),
    )

    # Audio clips synchronized with video clips
    audio1 = TimelineClip(
        id="clip_aud_1",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_audio_main",
        source_media_id=str(SOURCE_VIDEO),
        clip_type=ClipType.AUDIO,
        name="Audio 1",
        timeline_start=0.0,
        timeline_end=3.0,
        source_in=10.0,
        source_out=13.0,
        speed=1.0,
        volume=1.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        audio_props=AudioProps(fade_in=0.5, fade_out=0.0),
    )

    audio2 = TimelineClip(
        id="clip_aud_2",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_audio_main",
        source_media_id=str(SOURCE_VIDEO),
        clip_type=ClipType.AUDIO,
        name="Audio 2",
        timeline_start=3.0,
        timeline_end=6.0,
        source_in=25.0,
        source_out=28.0,
        speed=1.0,
        volume=1.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
    )

    audio3 = TimelineClip(
        id="clip_aud_3",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_audio_main",
        source_media_id=str(SOURCE_VIDEO),
        clip_type=ClipType.AUDIO,
        name="Audio 3",
        timeline_start=6.0,
        timeline_end=9.0,
        source_in=40.0,
        source_out=43.0,
        speed=1.0,
        volume=1.0,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        audio_props=AudioProps(fade_in=0.0, fade_out=0.75),
    )

    # Transitions
    trans1 = TimelineTransition(
        id="trans_1",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_video_main",
        from_clip_id="clip_vq_1",
        to_clip_id="clip_vq_2",
        transition_type=TransitionType.DISSOLVE,
        duration_seconds=1.0,
        alignment=TransitionAlignment.CENTER,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
    )

    trans2 = TimelineTransition(
        id="trans_2",
        timeline_id="tl_p3_3_acceptance",
        track_id="tr_video_main",
        from_clip_id="clip_vq_2",
        to_clip_id="clip_vq_3",
        transition_type=TransitionType.WIPE_LEFT,
        duration_seconds=1.0,
        alignment=TransitionAlignment.CENTER,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
    )

    timeline = TimelineRecord(
        id="tl_p3_3_acceptance",
        project_id="proj_p3_3_acceptance",
        name="P3.3 Visionquest Acceptance Sequence",
        fps=30,
        width=1920,
        height=1080,
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
        tracks=[
            TimelineTrack(
                id="tr_video_main",
                timeline_id="tl_p3_3_acceptance",
                track_type="video",
                name="Main Video",
                rank=0,
                is_muted=False,
                is_locked=False,
                is_visible=True,
                created_at="2026-11-22T00:00:00Z",
                updated_at="2026-11-22T00:00:00Z",
                clips=[clip1, clip2, clip3],
            ),
            TimelineTrack(
                id="tr_audio_main",
                timeline_id="tl_p3_3_acceptance",
                track_type="audio",
                name="Main Audio",
                rank=1,
                is_muted=False,
                is_locked=False,
                is_visible=True,
                volume=1.0,
                pan=0.0,
                created_at="2026-11-22T00:00:00Z",
                updated_at="2026-11-22T00:00:00Z",
                clips=[audio1, audio2, audio3],
            ),
        ],
        transitions=[trans1, trans2],
    )

    # 3. Render Sequence
    print("[*] Initiating timeline render with FFmpeg...")
    renderer = TimelineRenderer()
    t_start = time.time()
    
    # We pass media_paths mapping so source_media_id resolves directly to SOURCE_VIDEO
    media_paths = {
        str(SOURCE_VIDEO): SOURCE_VIDEO,
        clip1.id: SOURCE_VIDEO,
        clip2.id: SOURCE_VIDEO,
        clip3.id: SOURCE_VIDEO,
        audio1.id: SOURCE_VIDEO,
        audio2.id: SOURCE_VIDEO,
        audio3.id: SOURCE_VIDEO,
    }

    from app.models.export import STANDARD_EXPORT_PRESETS

    preset = STANDARD_EXPORT_PRESETS["landscape_16_9"]
    cmd, dur = renderer._compile_ffmpeg_command(
        timeline=timeline,
        media_paths=media_paths,
        preset=preset,
        output_path=OUTPUT_VIDEO,
    )
    print(f"[*] Executing FFmpeg command ({len(cmd)} args)...")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[!] Render failed with exit code {res.returncode}")
        print("STDERR:\n", res.stderr[-2000:])
        sys.exit(1)

    t_render = time.time() - t_start
    print(f"[+] Render completed successfully in {t_render:.2f}s!")
    print(f"[+] Output written to: {OUTPUT_VIDEO} ({OUTPUT_VIDEO.stat().st_size:,} bytes)")

    # 4. FFprobe Stream Topology and Format Validation
    probe_cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(OUTPUT_VIDEO)
    ]
    probe_res = subprocess.run(probe_cmd, capture_output=True, text=True)
    assert probe_res.returncode == 0, "ffprobe inspection failed"
    probe_data = json.loads(probe_res.stdout)

    v_stream = next((s for s in probe_data["streams"] if s["codec_type"] == "video"), None)
    a_stream = next((s for s in probe_data["streams"] if s["codec_type"] == "audio"), None)

    assert v_stream is not None, "Video stream missing from output!"
    assert a_stream is not None, "Audio stream missing from output!"
    assert v_stream["codec_name"] == "h264", f"Unexpected video codec: {v_stream['codec_name']}"
    assert a_stream["codec_name"] == "aac", f"Unexpected audio codec: {a_stream['codec_name']}"
    assert int(v_stream["width"]) == 1920, f"Unexpected width: {v_stream['width']}"
    assert int(v_stream["height"]) == 1080, f"Unexpected height: {v_stream['height']}"

    duration = float(probe_data["format"]["duration"])
    # 3 clips of 3.0s each with two 1.0s transitions = 3 + 3 + 3 - 1 - 1 = 7.0s
    print(f"[+] Verified output duration: {duration:.2f}s (expected ~7.0s)")
    assert 6.5 <= duration <= 7.5, f"Unexpected duration {duration}s"

    # 5. Full Null-Sink Decode Verification
    print("[*] Performing full null-sink decode verification...")
    decode_cmd = ["ffmpeg", "-v", "error", "-i", str(OUTPUT_VIDEO), "-f", "null", "-"]
    decode_res = subprocess.run(decode_cmd, capture_output=True, text=True)
    assert decode_res.returncode == 0, f"Null-sink decode failed: {decode_res.stderr}"
    assert len(decode_res.stderr.strip()) == 0, f"Null-sink decode errors: {decode_res.stderr}"
    print("[+] Null-sink decode passed with ZERO errors!")

    # 6. Extract Representative Keyframes
    print("[*] Extracting keyframe evidence...")
    keyframes = [
        ("frame_1_cinematic_warm.png", 1.0, "Clip 1: Cinematic Warm Color Grading + Fade In"),
        ("frame_2_dissolve_transition.png", 2.5, "Transition 1: Cross Dissolve between Clip 1 and Clip 2"),
        ("frame_3_wipeleft_transition.png", 4.5, "Transition 2: Wipe Left from Clip 2 to Clip 3"),
        ("frame_4_cyber_neon_fadeout.png", 6.5, "Clip 3: Cyber Neon Color Grading + Fade Out"),
    ]

    for filename, pts, desc in keyframes:
        out_frame = EVIDENCE_DIR / filename
        extract_cmd = [
            "ffmpeg", "-y", "-ss", str(pts), "-i", str(OUTPUT_VIDEO),
            "-vframes", "1", "-q:v", "2", str(out_frame)
        ]
        ex_res = subprocess.run(extract_cmd, capture_output=True)
        assert ex_res.returncode == 0, f"Failed to extract frame at {pts}s"
        assert out_frame.exists() and out_frame.stat().st_size > 0
        print(f"[+] Extracted: {out_frame.name} ({out_frame.stat().st_size:,} bytes) — {desc}")

    # 7. Protect Baseline & Verify Source SHA-256 Immutability
    sha_post = compute_sha256(SOURCE_VIDEO)
    print(f"[+] Source SHA-256 (post-render): {sha_post}")
    assert sha_post == EXPECTED_SHA256, f"Source was altered during testing! {sha_post} != {EXPECTED_SHA256}"
    print("[+] Source media D:/videos/Visionquest.mkv is 100% UNCHANGED and byte-identical!")

    print("\n" + "=" * 70)
    print("ALL P3.3 REAL VIDEO ACCEPTANCE CHECKS PASSED PERFECTLY!")
    print("=" * 70)

if __name__ == "__main__":
    main()
