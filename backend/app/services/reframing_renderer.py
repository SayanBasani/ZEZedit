"""Authoritative FFmpeg renderer for dynamic portrait reframing with exact keyframe parity."""

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.models.reframing import CropKeyframe

logger = logging.getLogger("zezedit.reframing.renderer")


def _simplify_keyframes(keyframes: List[CropKeyframe], min_delta_x: float = 6.0, max_budget: int = 32) -> List[CropKeyframe]:
    """Reduce keyframe count by pruning redundant collinear frames while preserving zoom, boundaries & scene cuts."""
    if len(keyframes) <= 3:
        return keyframes

    simplified: List[CropKeyframe] = [keyframes[0]]

    for i in range(1, len(keyframes) - 1):
        prev_k = simplified[-1]
        cur_k = keyframes[i]
        next_k = keyframes[i + 1]

        # Always keep scene cut boundaries or manual overrides
        if cur_k.is_scene_boundary or cur_k.is_manual_override or next_k.is_scene_boundary:
            simplified.append(cur_k)
            continue

        # Keep if significant position OR manual zoom/dimension change occurs
        if (
            abs(cur_k.crop_x - prev_k.crop_x) >= min_delta_x
            or abs(cur_k.crop_y - prev_k.crop_y) >= min_delta_x
            or abs(cur_k.crop_w - prev_k.crop_w) >= 4
            or abs(cur_k.crop_h - prev_k.crop_h) >= 4
        ):
            simplified.append(cur_k)

    simplified.append(keyframes[-1])

    # If keyframe count exceeds budget, downsample non-boundary frames
    if len(simplified) > max_budget:
        essential = [k for k in simplified if k.is_scene_boundary or k.is_manual_override]
        step = max(1, len(simplified) // max_budget)
        subsampled = [simplified[idx] for idx in range(0, len(simplified), step)]
        if simplified[-1] not in subsampled:
            subsampled.append(simplified[-1])
        combined = {k.timestamp: k for k in (subsampled + essential)}
        simplified = sorted(combined.values(), key=lambda k: k.timestamp)

    return simplified


def _build_piecewise_expr(points: List[Tuple[float, float, bool]]) -> str:
    """Build nested FFmpeg piecewise-linear if(lt(t,...)) expression snapping cleanly across scene cuts."""
    if not points:
        return "0"
    if len(points) == 1 or all(abs(p[1] - points[0][1]) < 1e-4 for p in points):
        return f"{points[0][1]:.4f}".rstrip("0").rstrip(".") or "0"
    expr = f"{points[-1][1]:.4f}".rstrip("0").rstrip(".") or "0"
    for i in range(len(points) - 2, -1, -1):
        t0, v0, _ = points[i]
        t1, v1, is_cut = points[i + 1]
        dt = max(0.001, t1 - t0)
        s0 = f"{v0:.4f}".rstrip("0").rstrip(".") or "0"
        if is_cut or abs(v1 - v0) < 1e-4:
            seg = s0
        else:
            dv = v1 - v0
            sdv = f"{dv:.4f}".rstrip("0").rstrip(".") or "0"
            seg = f"({s0}+({sdv})*(t-{t0:.3f})/{dt:.3f})"
        expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"
    return expr


def build_crop_filter_expression(
    keyframes: List[CropKeyframe],
    start_time: float,
    end_time: float,
    source_w: int,
    source_h: int,
    output_w: int = 1080,
    output_h: int = 1920,
) -> Tuple[str, int, int]:
    """Generate dynamic FFmpeg filtergraph string preserving per-keyframe pan AND manual zoom dimensions.

    When crop_w/crop_h vary (manual zoom keyframes), uses FFmpeg `scale=eval=frame` + fixed crop
    window so zoom interpolates smoothly per frame instead of getting frozen at init time.
    """
    if not keyframes:
        cw = int(source_h * (output_w / output_h) // 2) * 2
        ch = source_h
        cx = max(0, (source_w - cw) // 2)
        cy = 0
        return f"crop={cw}:{ch}:{cx}:{cy},scale={output_w}:{output_h}", cw, ch

    simplified = _simplify_keyframes(keyframes)
    ref_cw = max(2, int(max(k.crop_w for k in simplified) // 2) * 2)
    ref_ch = max(2, int(max(k.crop_h for k in simplified) // 2) * 2)

    if len(simplified) == 1:
        k = simplified[0]
        return f"crop={k.crop_w}:{k.crop_h}:{k.crop_x}:{k.crop_y},scale={output_w}:{output_h}", k.crop_w, k.crop_h

    dims_vary = any(abs(k.crop_w - ref_cw) >= 2 or abs(k.crop_h - ref_ch) >= 2 for k in simplified)
    if not dims_vary:
        x_pts = [(round(k.timestamp - start_time, 3), float(k.crop_x), k.is_scene_boundary) for k in simplified]
        y_pts = [(round(k.timestamp - start_time, 3), float(k.crop_y), k.is_scene_boundary) for k in simplified]
        expr_x = _build_piecewise_expr(x_pts)
        expr_y = _build_piecewise_expr(y_pts)
        filter_graph = f"crop=w={ref_cw}:h={ref_ch}:x='{expr_x}':y='{expr_y}',scale={output_w}:{output_h}"
        return filter_graph, ref_cw, ref_ch

    # Dynamic zoom path: scale source up per frame by zoom_k = ref_cw / k.crop_w, then crop fixed (ref_cw, ref_ch)
    z_pts: List[Tuple[float, float, bool]] = []
    sx_pts: List[Tuple[float, float, bool]] = []
    sy_pts: List[Tuple[float, float, bool]] = []
    for k in simplified:
        rt = round(k.timestamp - start_time, 3)
        z_k = max(1.0, ref_cw / float(max(2, k.crop_w)))
        z_pts.append((rt, round(z_k, 4), k.is_scene_boundary))
        sx_pts.append((rt, round(k.crop_x * z_k, 2), k.is_scene_boundary))
        sy_pts.append((rt, round(k.crop_y * z_k, 2), k.is_scene_boundary))

    expr_z = _build_piecewise_expr(z_pts)
    expr_sx = _build_piecewise_expr(sx_pts)
    expr_sy = _build_piecewise_expr(sy_pts)
    filter_graph = (
        f"scale=w='max({ref_cw},trunc({source_w}*({expr_z})/2)*2)':"
        f"h='max({ref_ch},trunc({source_h}*({expr_z})/2)*2)':eval=frame,"
        f"crop=w={ref_cw}:h={ref_ch}:"
        f"x='max(0,min(iw-ow,{expr_sx}))':"
        f"y='max(0,min(ih-oh,{expr_sy}))',"
        f"scale={output_w}:{output_h}"
    )
    return filter_graph, ref_cw, ref_ch


class ReframingRenderer:
    """Renders authoritative reframed video files with audio synchronization via FFmpeg."""

    def __init__(
        self,
        ffmpeg_path: str = "ffmpeg",
        threads: int = 4,
    ) -> None:
        self.ffmpeg_path = shutil.which(ffmpeg_path) or "ffmpeg"
        self.threads = max(1, min(8, threads))

    def render_reframed_clip(
        self,
        source_media_path: Path,
        start_time: float,
        end_time: float,
        keyframes: List[CropKeyframe],
        output_path: Path,
        source_w: int,
        source_h: int,
        output_w: int = 1080,
        output_h: int = 1920,
    ) -> Dict[str, Any]:
        """Render the reframed vertical 9:16 clip to a real video file."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        duration = max(0.5, end_time - start_time)

        filter_graph, cw, ch = build_crop_filter_expression(
            keyframes=keyframes,
            start_time=start_time,
            end_time=end_time,
            source_w=source_w,
            source_h=source_h,
            output_w=output_w,
            output_h=output_h,
        )

        cmd = [
            self.ffmpeg_path,
            "-y",
            "-ss", f"{start_time:.3f}",
            "-t", f"{duration:.3f}",
            "-i", str(source_media_path),
            "-vf", filter_graph,
            "-c:v", "libx264",
            "-preset", "faster",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ac", "2",
            "-ar", "44100",
            "-movflags", "+faststart",
            "-threads", str(self.threads),
            str(output_path),
        ]

        logger.info("Executing reframing render: %s -> %s", source_media_path.name, output_path.name)
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )

        if result.returncode != 0:
            logger.error("FFmpeg reframing render failed (exit=%d): %s", result.returncode, result.stderr)
            raise RuntimeError(f"FFmpeg render failed: {result.stderr[-400:] if result.stderr else 'Unknown error'}")

        if not output_path.exists() or output_path.stat().st_size == 0:
            raise RuntimeError("Reframing renderer completed but output file is empty or missing")

        file_size = output_path.stat().st_size
        return {
            "output_path": str(output_path),
            "output_width": output_w,
            "output_height": output_h,
            "duration": duration,
            "file_size_bytes": file_size,
            "crop_w": cw,
            "crop_h": ch,
            "keyframes_count": len(keyframes),
        }
