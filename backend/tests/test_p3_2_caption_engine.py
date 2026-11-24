"""Unit tests for P3.2 Caption Engine: ASS Karaoke, SRT, WebVTT, and Injection Safety."""

from pathlib import Path
from app.models.export import CaptionConfig
from app.models.timeline import CaptionAnimationPreset, ClipType, ContentProps, TimelineClip, WordTiming
from app.services.caption_engine import (
    CaptionEngine,
    format_ass_timestamp,
    format_srt_timestamp,
    format_vtt_timestamp,
    hex_to_ass_color,
    sanitize_ass_text,
)


def test_sanitize_ass_text_prevents_injection():
    """Verify that curly braces and backslashes are sanitized to prevent ASS override exploits."""
    malicious = r"Normal {\b1\c&H0000FF&}Hacked Text \N with \evil"
    cleaned = sanitize_ass_text(malicious)

    assert "{" not in cleaned
    assert "}" not in cleaned
    assert r"\b1" not in cleaned
    assert "｛b1c&H0000FF&｝" in cleaned
    assert "\\N" in cleaned  # Safe newline tag preserved


def test_color_and_timestamp_conversions():
    """Verify hex to ASS BGR conversion and timestamp formatting."""
    # #RRGGBB -> &HAABBGGRR
    # White #FFFFFF -> &H00FFFFFF
    assert hex_to_ass_color("#FFFFFF") == "&H00FFFFFF"
    # Red #FF0000 -> &H000000FF
    assert hex_to_ass_color("#FF0000") == "&H000000FF"
    # Yellow #FFFF00 -> &H0000FFFF
    assert hex_to_ass_color("#FFFF00") == "&H0000FFFF"

    # ASS timestamp: H:MM:SS.cs
    assert format_ass_timestamp(0.0) == "0:00:00.00"
    assert format_ass_timestamp(65.456) == "0:01:05.46"

    # SRT timestamp: HH:MM:SS,mmm
    assert format_srt_timestamp(65.456) == "00:01:05,456"

    # VTT timestamp: HH:MM:SS.mmm
    assert format_vtt_timestamp(65.456) == "00:01:05.456"


def test_generate_ass_file_with_true_karaoke(tmp_path: Path):
    """Verify generation of valid .ass file with true \\k tags."""
    engine = CaptionEngine(CaptionConfig(mode="karaoke_highlight", text_color="#FFFFFF", highlight_color="#FFD700"))
    segments = [
        {
            "start_time": 1.0,
            "end_time": 3.0,
            "text": "Hello world karaoke test",
            "words": [
                {"word": "Hello", "start": 1.0, "end": 1.4},
                {"word": "world", "start": 1.4, "end": 1.8},
                {"word": "karaoke", "start": 1.8, "end": 2.4},
                {"word": "test", "start": 2.4, "end": 3.0},
            ],
        }
    ]

    out_file = tmp_path / "test_captions.ass"
    res = engine.generate_ass_file(segments, clip_start_time=0.0, clip_end_time=5.0, output_file_path=out_file)

    assert res is not None
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")

    assert "[Script Info]" in content
    assert "[V4+ Styles]" in content
    assert "PlayResX: 1080" in content
    assert "PlayResY: 1920" in content
    assert r"{\k" in content
    # Zero duration check: \k0 must not be present
    assert r"{\k0}" not in content
    assert "Hello" in content
    assert "world" in content


def test_generate_ass_from_timeline_clips(tmp_path: Path):
    """Verify generation of ASS file directly from TimelineClip objects with animation presets."""
    engine = CaptionEngine()
    clips = [
        TimelineClip(
            id="cl_cap1",
            timeline_id="tl_1",
            track_id="tr_cap",
            clip_type=ClipType.CAPTION,
            name="Caption 1",
            timeline_start=1.0,
            timeline_end=3.5,
            content_props=ContentProps(
                text="Vijan Quest program ke",
                color="#FFFFFF",
                highlight_color="#FFD700",
                animation_preset=CaptionAnimationPreset.BOUNCE,
                words=[
                    WordTiming(word="Vijan", start=1.0, end=1.5),
                    WordTiming(word="Quest", start=1.5, end=2.0),
                    WordTiming(word="program", start=2.0, end=2.8),
                    WordTiming(word="ke", start=2.8, end=3.5),
                ],
            ),
            created_at="2026-11-22T00:00:00Z",
            updated_at="2026-11-22T00:00:00Z",
        )
    ]

    out_file = tmp_path / "timeline_captions.ass"
    res = engine.generate_ass_file_from_timeline_clips(clips, output_file_path=out_file)

    assert res is not None
    content = out_file.read_text(encoding="utf-8")
    assert r"\fscx120\fscy120" in content  # Bounce transform present
    assert r"\k" in content
    assert "Vijan" in content


def test_generate_srt_and_webvtt_sidecars():
    """Verify generation of valid SRT and WebVTT sidecar strings from TimelineClips."""
    engine = CaptionEngine()
    clips = [
        TimelineClip(
            id="cl_1",
            timeline_id="tl_1",
            track_id="tr_1",
            clip_type=ClipType.CAPTION,
            name="Block 1",
            timeline_start=1.2,
            timeline_end=3.4,
            content_props=ContentProps(
                text="First caption block",
                words=[
                    WordTiming(word="First", start=1.2, end=1.8),
                    WordTiming(word="caption", start=1.8, end=2.5),
                    WordTiming(word="block", start=2.5, end=3.4),
                ],
            ),
            created_at="2026-11-22T00:00:00Z",
            updated_at="2026-11-22T00:00:00Z",
        ),
        TimelineClip(
            id="cl_2",
            timeline_id="tl_1",
            track_id="tr_1",
            clip_type=ClipType.CAPTION,
            name="Block 2",
            timeline_start=4.0,
            timeline_end=6.0,
            content_props=ContentProps(text="Second caption block"),
            created_at="2026-11-22T00:00:00Z",
            updated_at="2026-11-22T00:00:00Z",
        ),
    ]

    # SRT verification
    srt = engine.generate_srt_from_timeline_clips(clips)
    assert "1\n00:00:01,200 --> 00:00:03,400\nFirst caption block" in srt
    assert "2\n00:00:04,000 --> 00:00:06,000\nSecond caption block" in srt

    # WebVTT verification
    vtt = engine.generate_webvtt_from_timeline_clips(clips, word_level=True)
    assert vtt.startswith("WEBVTT\n")
    assert "00:00:01.200 --> 00:00:03.400" in vtt
    assert "<00:00:01.200>First <00:00:01.800>caption <00:00:02.500>block" in vtt
    assert "00:00:04.000 --> 00:00:06.000\nSecond caption block" in vtt
