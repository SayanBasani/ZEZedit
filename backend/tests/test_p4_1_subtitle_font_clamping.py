"""Regression test suite for STAB-LOW-02: Subtitle Font-Size Boundary Clamping.

Verifies:
1. Minimum valid size (12).
2. Maximum valid size (72).
3. Below-minimum values are safely clamped to 12.
4. Above-maximum values are safely clamped to 72.
5. Null and missing values resolve to default (48 for timeline clips / 24 for export config).
6. Malformed input (strings, invalid types) resolves safely to default.
7. Existing saved subtitle styles are safely clamped when instantiated.
8. ASS generation produces valid Style headers with font sizes strictly clamped in range.
9. AddTextOverlayRequest, CaptionConfig, and CaptionPresetModel enforce clamping.
"""

from pathlib import Path
import pytest
from app.models.export import CaptionConfig
from app.models.timeline import (
    AddTextOverlayRequest,
    CaptionPresetModel,
    ContentProps,
    MIN_SUBTITLE_FONT_SIZE,
    MAX_SUBTITLE_FONT_SIZE,
    DEFAULT_SUBTITLE_FONT_SIZE,
    clamp_font_size,
    TimelineClip,
    CaptionAnimationPreset,
)
from app.services.caption_engine import CaptionEngine


def test_clamp_font_size_helper():
    """Unit tests for clamp_font_size utility function."""
    # In-bounds values
    assert clamp_font_size(12) == 12
    assert clamp_font_size(24) == 24
    assert clamp_font_size(48) == 48
    assert clamp_font_size(72) == 72

    # Below minimum
    assert clamp_font_size(0) == 12
    assert clamp_font_size(5) == 12
    assert clamp_font_size(-20) == 12
    assert clamp_font_size(11.9) == 12

    # Above maximum
    assert clamp_font_size(73) == 72
    assert clamp_font_size(150) == 72
    assert clamp_font_size(9999) == 72

    # Null, missing, empty
    assert clamp_font_size(None) == DEFAULT_SUBTITLE_FONT_SIZE
    assert clamp_font_size("") == DEFAULT_SUBTITLE_FONT_SIZE

    # Malformed strings / types
    assert clamp_font_size("invalid") == DEFAULT_SUBTITLE_FONT_SIZE
    assert clamp_font_size([]) == DEFAULT_SUBTITLE_FONT_SIZE
    assert clamp_font_size("36") == 36
    assert clamp_font_size("5.2") == 12


def test_content_props_boundary_clamping():
    """ContentProps automatically clamps font_size upon instantiation."""
    # In range
    p1 = ContentProps(font_size=32)
    assert p1.font_size == 32

    # Below minimum
    p2 = ContentProps(font_size=4)
    assert p2.font_size == 12

    # Above maximum
    p3 = ContentProps(font_size=200)
    assert p3.font_size == 72

    # Null / None
    p4 = ContentProps(font_size=None)
    assert p4.font_size == 48

    # String input
    p5 = ContentProps(font_size="60")
    assert p5.font_size == 60


def test_caption_config_boundary_clamping():
    """CaptionConfig enforces [12, 72] clamping with default 24."""
    # In range
    c1 = CaptionConfig(font_size=28)
    assert c1.font_size == 28

    # Below minimum
    c2 = CaptionConfig(font_size=6)
    assert c2.font_size == 12

    # Above maximum
    c3 = CaptionConfig(font_size=120)
    assert c3.font_size == 72

    # None
    c4 = CaptionConfig(font_size=None)
    assert c4.font_size == 24


def test_add_text_overlay_request_clamping():
    """AddTextOverlayRequest clamps font_size."""
    req_low = AddTextOverlayRequest(text="Hello", timeline_start=0.0, font_size=2)
    assert req_low.font_size == 12

    req_high = AddTextOverlayRequest(text="Hello", timeline_start=0.0, font_size=500)
    assert req_high.font_size == 72


def test_caption_preset_model_clamping():
    """CaptionPresetModel clamps font_size."""
    preset = CaptionPresetModel(
        id="preset_test",
        name="Test Preset",
        font_size=150,
    )
    assert preset.font_size == 72


def test_ass_generation_with_extreme_values(tmp_path: Path):
    """CaptionEngine.generate_ass_file generates valid styles with clamped sizes even if unvalidated input is passed."""
    out_ass = tmp_path / "clamped_captions.ass"

    # 1. Config with extreme font size
    cfg = CaptionConfig(mode="standard", font_size=999)
    engine = CaptionEngine(cfg)

    segments = [
        {
            "id": "s1",
            "start_time": 0.0,
            "end_time": 2.0,
            "text": "Clamped test subtitle",
            "words": [{"word": "Clamped", "start": 0.0, "end": 1.0}],
        }
    ]

    res = engine.generate_ass_file(
        transcript_segments=segments,
        clip_start_time=0.0,
        clip_end_time=2.0,
        output_file_path=out_ass,
        canvas_width=1080,
        canvas_height=1920,
    )
    assert res.exists()
    content = res.read_text(encoding="utf-8")
    assert "Style: Default" in content

    # Extract fontsize from Style: Default line
    # Format: Name, Fontname, Fontsize, ...
    style_line = [l for l in content.splitlines() if l.startswith("Style: Default")][0]
    parts = style_line.split(",")
    font_size_in_ass = int(parts[2])
    assert 12 <= font_size_in_ass <= 72


def test_timeline_ass_generation_with_extreme_values(tmp_path: Path):
    """Timeline-based ASS generation clamps clip font sizes."""
    out_ass = tmp_path / "timeline_clamped.ass"
    engine = CaptionEngine(CaptionConfig(mode="none"))

    clip_huge = TimelineClip(
        id="cl_huge",
        timeline_id="tl1",
        track_id="tr1",
        clip_type="caption",
        name="Huge Text",
        timeline_start=0.0,
        timeline_end=2.0,
        source_in=0.0,
        source_out=2.0,
        content_props=ContentProps(text="Huge font", font_size=500),
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
    )

    clip_tiny = TimelineClip(
        id="cl_tiny",
        timeline_id="tl1",
        track_id="tr1",
        clip_type="caption",
        name="Tiny Text",
        timeline_start=2.0,
        timeline_end=4.0,
        source_in=0.0,
        source_out=2.0,
        content_props=ContentProps(text="Tiny font", font_size=2),
        created_at="2026-11-22T00:00:00Z",
        updated_at="2026-11-22T00:00:00Z",
    )

    res = engine.generate_ass_file_from_timeline_clips(
        clips=[clip_huge, clip_tiny],
        output_file_path=out_ass,
        canvas_width=1080,
        canvas_height=1920,
    )
    assert res.exists()
    content = res.read_text(encoding="utf-8")

    # Check Style_0 (huge clamped to 72) and Style_1 (tiny clamped to 12)
    style_0 = [l for l in content.splitlines() if l.startswith("Style: Style_0")][0]
    style_1 = [l for l in content.splitlines() if l.startswith("Style: Style_1")][0]

    assert int(style_0.split(",")[2]) == 72
    assert int(style_1.split(",")[2]) == 12
