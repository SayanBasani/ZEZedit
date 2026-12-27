"""Canvas Layout & Branded Frame Templates (ZE-15.3).

Defines reusable, CPU-safe FFmpeg layout templates grounded directly in the
17-video viral reference audit (`D:/videos/Raw video/AI_STYLE_ANALYSIS_REFERENCE.md`):
- full_bleed: standard vertical/square/landscape fill (default, unchanged)
- square_1x1: 1080x1080 square master (preserves wide framing for anime/fights)
- blur_stack_vs: 3-zone blurred duplicate background + sharp centered wide clip + top title slot
- white_top_banner: crisp white top header bar + centered clip below
- split_50_50: top half B-roll + bottom half Presenter / Avatar
- meme_card: blurred wallpaper backdrop + dark card plate + uncropped 16:9 clip inside
- rotate_90_scenic: rotates wide 16:9 scenic footage 90 deg CW for uncropped 9:16 fill
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class CanvasLayoutSpec:
    layout_id: str
    label: str
    description: str
    recommended_width: int
    recommended_height: int
    main_crop_ref: Optional[str] = None
    secondary_crop_ref: Optional[str] = None
    rotation_deg: float = 0.0
    title_y_ratio: float = 0.08


CANVAS_LAYOUT_IDS = (
    "full_bleed",
    "square_1x1",
    "blur_stack_vs",
    "white_top_banner",
    "split_50_50",
    "meme_card",
    "rotate_90_scenic",
)


def resolve_layout_geometry(
    layout_id: Optional[str],
    canvas_w: int,
    canvas_h: int,
) -> CanvasLayoutSpec:
    """Resolve concrete crop_reference strings and rotation for a target canvas size."""
    lid = (layout_id or "full_bleed").strip().lower()
    w = max(64, int(canvas_w) // 2 * 2)
    h = max(64, int(canvas_h) // 2 * 2)
    half_h = (h // 2) // 2 * 2

    specs: Dict[str, CanvasLayoutSpec] = {
        "full_bleed": CanvasLayoutSpec(
            layout_id="full_bleed",
            label="Full Bleed",
            description="Standard full-frame fill with centered subject crop.",
            recommended_width=w,
            recommended_height=h,
            main_crop_ref=None,
        ),
        "square_1x1": CanvasLayoutSpec(
            layout_id="square_1x1",
            label="1:1 Square Master",
            description="Square canvas keeping wide anime shots large without side cropping.",
            recommended_width=1080,
            recommended_height=1080,
            main_crop_ref=None,
        ),
        "blur_stack_vs": CanvasLayoutSpec(
            layout_id="blur_stack_vs",
            label="3-Zone Blur Stack (VS)",
            description="Blurred full-bleed background + sharp wide center clip + top title zone.",
            recommended_width=1080,
            recommended_height=1920,
            main_crop_ref="blur_stack",
            title_y_ratio=0.10,
        ),
        "white_top_banner": CanvasLayoutSpec(
            layout_id="white_top_banner",
            label="White Top Header Bar",
            description="Clean white top title bar over centered main clip.",
            recommended_width=1080,
            recommended_height=1920,
            main_crop_ref="white_banner",
            title_y_ratio=0.06,
        ),
        "split_50_50": CanvasLayoutSpec(
            layout_id="split_50_50",
            label="50/50 Split (B-Roll + Presenter)",
            description="Top half B-roll clips paired with bottom half Presenter/Avatar.",
            recommended_width=1080,
            recommended_height=1920,
            main_crop_ref=f"box:{w}:{half_h}:0:0",
            secondary_crop_ref=f"box:{w}:{h - half_h}:0:{half_h}",
            title_y_ratio=0.04,
        ),
        "meme_card": CanvasLayoutSpec(
            layout_id="meme_card",
            label="Branded Meme Card",
            description="Dark card plate over blurred backdrop framing an uncropped clip.",
            recommended_width=1080,
            recommended_height=1920,
            main_crop_ref="meme_card",
            title_y_ratio=0.22,
        ),
        "rotate_90_scenic": CanvasLayoutSpec(
            layout_id="rotate_90_scenic",
            label="Rotate 90° Scenic",
            description="Rotates wide 16:9 scenic footage 90° vertical for uncropped 9:16 fill.",
            recommended_width=1080,
            recommended_height=1920,
            main_crop_ref=None,
            rotation_deg=90.0,
        ),
    }
    return specs.get(lid, specs["full_bleed"])
