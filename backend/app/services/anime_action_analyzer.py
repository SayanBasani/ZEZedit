"""CPU-safe anime impact-frame, flash, glow/lighting-burst, and edge-density analyzer (ZE-25.1).

Streams downscaled RGB24 frames through an FFmpeg pipe (never loading full video files into RAM)
using already-installed OpenCV (`cv2`) and NumPy. Designed specifically for anime fights, sakuga,
white/black/inverted impact frames, energy beams, lightning, and speed lines.
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    cv2 = None
    np = None

from app.core.config import get_settings

logger = logging.getLogger("zezedit.anime_action_analyzer")


@dataclass
class ImpactMarker:
    """Single detected flash / inverted impact frame / lighting spike suitable for montage hit-sync."""

    timestamp: float
    kind: str  # "white_flash" | "black_drop" | "impact_inversion" | "lighting_burst" | "speed_lines"
    intensity: float  # normalized [0.0, 1.0]
    luma_mean: float
    luma_delta: float
    sat_burst: float
    edge_density: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LightingBurstWindow:
    """Contiguous window of elevated glow/saturation/luminance energy (beams, explosions, aura)."""

    start_time: float
    end_time: float
    peak_timestamp: float
    peak_intensity: float
    mean_sat_burst: float
    mean_edge_density: float
    dominant_kind: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AnimeVisualTelemetry:
    """Per-video anime action/lighting scan output consumed by scene filtering & montage planners."""

    sample_fps: float
    width: int
    height: int
    duration_seconds: float
    frames_scanned: int
    impact_markers: List[ImpactMarker] = field(default_factory=list)
    lighting_bursts: List[LightingBurstWindow] = field(default_factory=list)
    flash_timestamps: List[float] = field(default_factory=list)
    visual_energy_curve: List[Dict[str, float]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sample_fps": self.sample_fps,
            "width": self.width,
            "height": self.height,
            "duration_seconds": self.duration_seconds,
            "frames_scanned": self.frames_scanned,
            "impact_markers": [m.to_dict() for m in self.impact_markers],
            "lighting_bursts": [w.to_dict() for w in self.lighting_bursts],
            "flash_timestamps": self.flash_timestamps,
            "visual_energy_curve": self.visual_energy_curve,
        }


def _compute_edge_density(gray: "np.ndarray") -> float:
    """Fast normalized Sobel gradient density — strong proxy for anime speed lines & starbursts."""
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.sqrt(gx * gx + gy * gy)
    strong = float(np.mean(mag > 55.0))
    return round(min(1.0, strong * 2.5), 4)


def _compute_hist_corr(prev_hsv: "np.ndarray", cur_hsv: "np.ndarray") -> float:
    """HSV hue-saturation histogram correlation distinguishing real shot cuts from transient flashes."""
    h1 = cv2.calcHist([prev_hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    h2 = cv2.calcHist([cur_hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(h1, h1)
    cv2.normalize(h2, h2)
    return float(cv2.compareHist(h1, h2, cv2.HISTCMP_CORREL))


def analyze_anime_visual_events(
    video_path: Path,
    *,
    sample_fps: float = 5.0,
    width: int = 128,
    height: int = 72,
    max_duration_seconds: Optional[float] = None,
    flash_luma_delta: float = 46.0,
    white_flash_luma: float = 205.0,
    black_drop_luma: float = 22.0,
    burst_threshold: float = 0.56,
    min_marker_gap_sec: float = 0.25,
) -> AnimeVisualTelemetry:
    """Stream downscaled frames via FFmpeg pipe to detect anime flashes, impact frames & lighting bursts.

    Returns compact, JSON-safe telemetry suitable for caching, false-cut filtering, and montage hit-sync.
    """
    if cv2 is None or np is None or not video_path.exists():
        return AnimeVisualTelemetry(
            sample_fps=sample_fps,
            width=width,
            height=height,
            duration_seconds=0.0,
            frames_scanned=0,
        )

    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    fps_val = max(1.0, min(12.0, float(sample_fps)))
    w = max(64, int(width))
    h = max(36, int(height))
    frame_bytes = w * h * 3

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(video_path),
    ]
    if max_duration_seconds is not None and max_duration_seconds > 0:
        cmd.extend(["-t", f"{max_duration_seconds:.3f}"])
    cmd.extend([
        "-vf", f"fps={fps_val:.3f},scale={w}:{h}:flags=area",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-",
    ])

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=frame_bytes * 4,
        )
    except Exception as exc:
        logger.warning("Failed to launch FFmpeg pipe for anime visual scan (%s): %s", video_path.name, exc)
        return AnimeVisualTelemetry(
            sample_fps=fps_val,
            width=w,
            height=h,
            duration_seconds=0.0,
            frames_scanned=0,
        )

    markers: List[ImpactMarker] = []
    flash_times: List[float] = []
    energy_curve: List[Dict[str, float]] = []
    prev_gray: Optional["np.ndarray"] = None
    prev_hsv: Optional["np.ndarray"] = None
    prev_luma: float = 0.0
    prev_sat: float = 0.0
    prev_edge: float = 0.0
    last_marker_ts: Dict[str, float] = {}
    frames_scanned = 0

    # Active lighting-burst window tracking
    burst_start: Optional[float] = None
    burst_peak_ts: float = 0.0
    burst_peak_val: float = 0.0
    burst_sats: List[float] = []
    burst_edges: List[float] = []
    burst_kinds: Dict[str, int] = {}
    burst_windows: List[LightingBurstWindow] = []

    def _emit_marker(marker: ImpactMarker) -> None:
        prev_t = last_marker_ts.get(marker.kind, -999.0)
        if marker.timestamp - prev_t >= min_marker_gap_sec:
            markers.append(marker)
            last_marker_ts[marker.kind] = marker.timestamp
            if marker.kind in ("white_flash", "black_drop", "impact_inversion"):
                flash_times.append(marker.timestamp)

    def _close_burst(end_ts: float) -> None:
        nonlocal burst_start, burst_peak_ts, burst_peak_val, burst_sats, burst_edges, burst_kinds
        if burst_start is None or not burst_sats:
            return
        dom = max(burst_kinds, key=burst_kinds.get) if burst_kinds else "lighting_burst"
        burst_windows.append(
            LightingBurstWindow(
                start_time=round(burst_start, 3),
                end_time=round(max(end_ts, burst_start + 1.0 / fps_val), 3),
                peak_timestamp=round(burst_peak_ts, 3),
                peak_intensity=round(burst_peak_val, 4),
                mean_sat_burst=round(sum(burst_sats) / len(burst_sats), 4),
                mean_edge_density=round(sum(burst_edges) / len(burst_edges), 4),
                dominant_kind=dom,
            )
        )
        burst_start = None
        burst_peak_val = 0.0
        burst_sats = []
        burst_edges = []
        burst_kinds = {}

    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            ts = round(frames_scanned / fps_val, 3)
            frames_scanned += 1

            rgb = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3))
            bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

            luma_mean = float(np.mean(gray))
            sat_mean = float(np.mean(hsv[:, :, 1])) / 255.0
            bright_frac = float(np.mean(gray > 220))
            edge_density = _compute_edge_density(gray)

            if prev_gray is None or prev_hsv is None:
                luma_delta = 0.0
                sat_delta = 0.0
                edge_delta = 0.0
                inv_corr = 1.0
                hist_corr = 1.0
            else:
                luma_delta = luma_mean - prev_luma
                sat_delta = sat_mean - prev_sat
                edge_delta = edge_density - prev_edge
                hist_corr = _compute_hist_corr(prev_hsv, hsv)

                # Pearson correlation between consecutive grayscale frames catches true B&W/inverted impact frames
                g1 = prev_gray.astype(np.float32).ravel()
                g2 = gray.astype(np.float32).ravel()
                g1 -= g1.mean()
                g2 -= g2.mean()
                denom = float(np.linalg.norm(g1) * np.linalg.norm(g2))
                inv_corr = float(np.dot(g1, g2) / denom) if denom > 1e-4 else 1.0

            sat_burst = max(0.0, min(1.0, sat_delta * 3.0 + (bright_frac * 0.65)))
            visual_energy = round(
                min(
                    1.0,
                    max(
                        0.0,
                        (abs(luma_delta) / 110.0) * 0.42
                        + sat_burst * 0.30
                        + edge_density * 0.28,
                    ),
                ),
                4,
            )

            energy_curve.append(
                {
                    "t": ts,
                    "luma": round(luma_mean, 1),
                    "sat_burst": round(sat_burst, 4),
                    "edge": edge_density,
                    "energy": visual_energy,
                }
            )

            # Classify specific anime impact/VFX events
            event_kind: Optional[str] = None
            if inv_corr < -0.25 and abs(luma_delta) >= 24.0:
                event_kind = "impact_inversion"
                intensity = min(1.0, max(0.55, abs(inv_corr) * 0.8 + abs(luma_delta) / 140.0))
                _emit_marker(
                    ImpactMarker(
                        timestamp=ts,
                        kind=event_kind,
                        intensity=round(intensity, 4),
                        luma_mean=round(luma_mean, 1),
                        luma_delta=round(luma_delta, 1),
                        sat_burst=round(sat_burst, 4),
                        edge_density=edge_density,
                    )
                )
            elif (luma_delta >= flash_luma_delta and luma_mean >= 145.0) or (
                luma_mean >= white_flash_luma and bright_frac >= 0.45 and luma_delta >= 22.0
            ):
                event_kind = "white_flash"
                intensity = min(1.0, max(0.5, (luma_delta / 115.0) * 0.7 + bright_frac * 0.4))
                _emit_marker(
                    ImpactMarker(
                        timestamp=ts,
                        kind=event_kind,
                        intensity=round(intensity, 4),
                        luma_mean=round(luma_mean, 1),
                        luma_delta=round(luma_delta, 1),
                        sat_burst=round(sat_burst, 4),
                        edge_density=edge_density,
                    )
                )
            elif luma_delta <= -flash_luma_delta and luma_mean <= black_drop_luma + 18.0:
                event_kind = "black_drop"
                intensity = min(1.0, max(0.45, abs(luma_delta) / 120.0))
                _emit_marker(
                    ImpactMarker(
                        timestamp=ts,
                        kind=event_kind,
                        intensity=round(intensity, 4),
                        luma_mean=round(luma_mean, 1),
                        luma_delta=round(luma_delta, 1),
                        sat_burst=round(sat_burst, 4),
                        edge_density=edge_density,
                    )
                )
            elif sat_burst >= 0.34 or (bright_frac >= 0.25 and sat_mean >= 0.42 and hist_corr > 0.35):
                event_kind = "lighting_burst"
                intensity = min(1.0, max(0.45, sat_burst * 0.85 + edge_density * 0.25))
                _emit_marker(
                    ImpactMarker(
                        timestamp=ts,
                        kind=event_kind,
                        intensity=round(intensity, 4),
                        luma_mean=round(luma_mean, 1),
                        luma_delta=round(luma_delta, 1),
                        sat_burst=round(sat_burst, 4),
                        edge_density=edge_density,
                    )
                )
            elif edge_density >= 0.62 and edge_delta >= 0.14:
                event_kind = "speed_lines"
                intensity = min(1.0, max(0.45, edge_density * 0.85 + edge_delta * 0.5))
                _emit_marker(
                    ImpactMarker(
                        timestamp=ts,
                        kind=event_kind,
                        intensity=round(intensity, 4),
                        luma_mean=round(luma_mean, 1),
                        luma_delta=round(luma_delta, 1),
                        sat_burst=round(sat_burst, 4),
                        edge_density=edge_density,
                    )
                )

            # Group sustained elevated energy into LightingBurstWindow entries
            if visual_energy >= burst_threshold or event_kind in ("lighting_burst", "white_flash", "impact_inversion"):
                if burst_start is None:
                    burst_start = ts
                    burst_peak_ts = ts
                    burst_peak_val = visual_energy
                elif visual_energy > burst_peak_val:
                    burst_peak_val = visual_energy
                    burst_peak_ts = ts
                burst_sats.append(sat_burst)
                burst_edges.append(edge_density)
                k = event_kind or "lighting_burst"
                burst_kinds[k] = burst_kinds.get(k, 0) + 1
            elif burst_start is not None:
                _close_burst(ts)

            prev_gray = gray
            prev_hsv = hsv
            prev_luma = luma_mean
            prev_sat = sat_mean
            prev_edge = edge_density

        if burst_start is not None:
            _close_burst(round(frames_scanned / fps_val, 3))
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()

    duration_est = round(frames_scanned / fps_val, 3)
    logger.info(
        "Anime visual scan on %s: %d frames (%.1fs), %d impact markers, %d lighting bursts",
        video_path.name,
        frames_scanned,
        duration_est,
        len(markers),
        len(burst_windows),
    )
    return AnimeVisualTelemetry(
        sample_fps=fps_val,
        width=w,
        height=h,
        duration_seconds=duration_est,
        frames_scanned=frames_scanned,
        impact_markers=markers,
        lighting_bursts=burst_windows,
        flash_timestamps=flash_times,
        visual_energy_curve=energy_curve,
    )


def filter_flash_false_cuts(
    cut_timestamps: List[float],
    flash_timestamps: List[float],
    tolerance_sec: float = 0.28,
) -> List[float]:
    """Remove scene-cut timestamps caused by transient white/black/inverted anime impact flashes.

    Preserves real shot cuts while turning impact flashes into montage hit-markers instead of broken scenes.
    """
    if not cut_timestamps or not flash_timestamps:
        return list(cut_timestamps)
    kept: List[float] = []
    for ct in cut_timestamps:
        if any(abs(ct - ft) <= tolerance_sec for ft in flash_timestamps):
            continue
        kept.append(ct)
    return kept


# ---------------------------------------------------------------------------
# ZE-25.2 — Dense Sakuga Motion Curve + Targeted Farneback Optical Flow
# ---------------------------------------------------------------------------


@dataclass
class SakugaActionWindow:
    """High-energy anime action window enriched by targeted Farneback dense optical flow."""

    start_time: float
    end_time: float
    peak_timestamp: float
    sakuga_motion_score: float  # [0.0, 1.0] — robust to anime animated on 2s/3s holds
    active_frame_ratio: float  # fraction of sampled frames showing real cel motion
    edge_energy: float  # speed-line / high-detail action proxy
    optical_flow_speed: float = 0.0  # [0.0, 1.0] normalized Farneback flow magnitude
    camera_shake_score: float = 0.0  # [0.0, 1.0] global direction reversal / jitter intensity
    directional_coherence: float = 0.0  # [0.0, 1.0] high=pan/dash/slash, low=explosion/chaos
    flow_refined: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SakugaMotionTelemetry:
    """Result of dense motion pass + targeted Farneback refinement over peak windows."""

    sample_fps: float
    width: int
    height: int
    frames_scanned: int
    duration_seconds: float
    motion_curve: List[Dict[str, float]] = field(default_factory=list)
    action_windows: List[SakugaActionWindow] = field(default_factory=list)
    optical_flow_windows_refined: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sample_fps": self.sample_fps,
            "width": self.width,
            "height": self.height,
            "frames_scanned": self.frames_scanned,
            "duration_seconds": self.duration_seconds,
            "motion_curve": self.motion_curve,
            "action_windows": [w.to_dict() for w in self.action_windows],
            "optical_flow_windows_refined": self.optical_flow_windows_refined,
        }


def _refine_single_window_optical_flow(
    video_path: Path,
    window: SakugaActionWindow,
    ffmpeg_bin: str,
    *,
    sample_fps: float = 6.0,
    width: int = 128,
    height: int = 72,
    max_window_seconds: float = 12.0,
) -> None:
    """Run CPU-fast Farneback dense optical flow strictly inside one candidate action window."""
    if cv2 is None or np is None:
        return
    dur = min(max_window_seconds, max(0.5, window.end_time - window.start_time))
    frame_bytes = width * height
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-ss", f"{max(0.0, window.start_time):.3f}",
        "-t", f"{dur:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={sample_fps:.3f},scale={width}:{height}:flags=area",
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "-",
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=frame_bytes * 4,
        )
    except Exception as exc:
        logger.debug("Optical flow FFmpeg pipe failed for window %.2f-%.2fs: %s", window.start_time, window.end_time, exc)
        return

    prev_gray: Optional["np.ndarray"] = None
    mags: List[float] = []
    coherences: List[float] = []
    mean_vecs: List["np.ndarray"] = []
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            gray = np.frombuffer(raw, dtype=np.uint8).reshape((height, width))
            if prev_gray is not None:
                # Skip exact duplicate held anime frames so 2s/3s animation doesn't zero out speed
                if float(np.mean(cv2.absdiff(gray, prev_gray))) >= 0.9:
                    flow = cv2.calcOpticalFlowFarneback(
                        prev_gray,
                        gray,
                        None,
                        pyr_scale=0.5,
                        levels=2,
                        winsize=9,
                        iterations=2,
                        poly_n=5,
                        poly_sigma=1.1,
                        flags=0,
                    )
                    fx = flow[..., 0]
                    fy = flow[..., 1]
                    mag = np.sqrt(fx * fx + fy * fy)
                    # Focus on top active motion energy (p90) so static backgrounds don't dilute fast strikes
                    p90 = float(np.percentile(mag, 90))
                    mean_mag = float(np.mean(mag))
                    mags.append(0.65 * p90 + 0.35 * mean_mag)

                    mean_dx = float(np.mean(fx))
                    mean_dy = float(np.mean(fy))
                    vec_norm = float(np.hypot(mean_dx, mean_dy))
                    coherence = vec_norm / max(mean_mag, 1e-3)
                    coherences.append(max(0.0, min(1.0, coherence)))
                    mean_vecs.append(np.array([mean_dx, mean_dy], dtype=np.float32))
            prev_gray = gray
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()

    if not mags:
        return

    avg_speed = sum(mags) / len(mags)
    # 6px/frame at 128x72 corresponds to strong pan/strike speed
    window.optical_flow_speed = round(min(1.0, max(0.0, avg_speed / 6.0)), 4)
    window.directional_coherence = round(sum(coherences) / len(coherences), 4)

    # Measure camera shake via frame-to-frame global flow direction flips
    if len(mean_vecs) >= 2:
        shake_accum = 0.0
        pairs = 0
        for i in range(1, len(mean_vecs)):
            v1 = mean_vecs[i - 1]
            v2 = mean_vecs[i]
            n1 = float(np.linalg.norm(v1))
            n2 = float(np.linalg.norm(v2))
            if n1 > 0.25 and n2 > 0.25:
                cos_sim = float(np.dot(v1, v2) / (n1 * n2))
                # Negative cosine = sharp reversal / impact shake
                flip = (1.0 - max(-1.0, min(1.0, cos_sim))) * 0.5
                shake_accum += flip * min(1.0, (n1 + n2) / 5.0)
                pairs += 1
        window.camera_shake_score = round(min(1.0, shake_accum / max(1, pairs)), 4)
    window.flow_refined = True


def analyze_sakuga_motion(
    video_path: Path,
    *,
    sample_fps: float = 6.0,
    width: int = 128,
    height: int = 72,
    max_duration_seconds: Optional[float] = None,
    action_threshold: float = 0.30,
    min_window_seconds: float = 0.5,
    merge_gap_seconds: float = 0.6,
    max_optical_flow_windows: int = 8,
    run_optical_flow: bool = True,
) -> SakugaMotionTelemetry:
    """Two-pass CPU-safe anime motion analyzer:
      Pass 1: Dense grayscale FFmpeg-pipe motion & edge curve robust to 2s/3s held frames.
      Pass 2: Targeted Farneback dense optical flow strictly on top action windows.
    """
    if cv2 is None or np is None or not video_path.exists():
        return SakugaMotionTelemetry(
            sample_fps=sample_fps,
            width=width,
            height=height,
            frames_scanned=0,
            duration_seconds=0.0,
        )

    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    fps_val = max(2.0, min(12.0, float(sample_fps)))
    w = max(64, int(width))
    h = max(36, int(height))
    frame_bytes = w * h

    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(video_path),
    ]
    if max_duration_seconds is not None and max_duration_seconds > 0:
        cmd.extend(["-t", f"{max_duration_seconds:.3f}"])
    cmd.extend([
        "-vf", f"fps={fps_val:.3f},scale={w}:{h}:flags=area",
        "-f", "rawvideo",
        "-pix_fmt", "gray",
        "-",
    ])

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=frame_bytes * 4,
        )
    except Exception as exc:
        logger.warning("Failed to launch FFmpeg pipe for sakuga motion scan (%s): %s", video_path.name, exc)
        return SakugaMotionTelemetry(
            sample_fps=fps_val,
            width=w,
            height=h,
            frames_scanned=0,
            duration_seconds=0.0,
        )

    curve: List[Dict[str, float]] = []
    prev_gray: Optional["np.ndarray"] = None
    frames_scanned = 0
    recent_deltas: List[float] = []
    window_len = max(2, int(round(fps_val * 1.0)))  # ~1s sliding window

    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            ts = round(frames_scanned / fps_val, 3)
            frames_scanned += 1
            gray = np.frombuffer(raw, dtype=np.uint8).reshape((h, w))
            edge = _compute_edge_density(gray)

            if prev_gray is None:
                raw_delta = 0.0
            else:
                raw_delta = float(np.mean(cv2.absdiff(gray, prev_gray)))

            recent_deltas.append(raw_delta)
            if len(recent_deltas) > window_len:
                recent_deltas.pop(0)

            # Separate true cel motion from duplicated held anime frames ("on 2s/3s")
            active = [d for d in recent_deltas if d >= 1.2]
            active_ratio = len(active) / max(1, len(recent_deltas))
            active_mean = (sum(active) / len(active)) if active else 0.0
            norm_active = min(1.0, active_mean / 28.0)
            norm_peak = min(1.0, max(recent_deltas) / 38.0) if recent_deltas else 0.0

            sakuga_score = round(
                min(
                    1.0,
                    max(
                        0.0,
                        norm_active * 0.45
                        + norm_peak * 0.30
                        + active_ratio * 0.15
                        + edge * 0.10,
                    ),
                ),
                4,
            )

            curve.append(
                {
                    "t": ts,
                    "delta": round(raw_delta, 2),
                    "active_ratio": round(active_ratio, 3),
                    "edge": edge,
                    "sakuga_score": sakuga_score,
                }
            )
            prev_gray = gray
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()

    # Build contiguous action windows above action_threshold, merging tiny gaps (held reaction pauses)
    raw_windows: List[SakugaActionWindow] = []
    cur_points: List[Dict[str, float]] = []
    last_active_t: Optional[float] = None

    def _flush_window() -> None:
        nonlocal cur_points, last_active_t
        if not cur_points:
            return
        start_t = cur_points[0]["t"]
        end_t = cur_points[-1]["t"] + (1.0 / fps_val)
        if end_t - start_t >= min_window_seconds:
            peak_pt = max(cur_points, key=lambda p: p["sakuga_score"])
            raw_windows.append(
                SakugaActionWindow(
                    start_time=round(start_t, 3),
                    end_time=round(end_t, 3),
                    peak_timestamp=round(peak_pt["t"], 3),
                    sakuga_motion_score=round(peak_pt["sakuga_score"], 4),
                    active_frame_ratio=round(
                        sum(p["active_ratio"] for p in cur_points) / len(cur_points), 4
                    ),
                    edge_energy=round(
                        sum(p["edge"] for p in cur_points) / len(cur_points), 4
                    ),
                )
            )
        cur_points = []
        last_active_t = None

    for pt in curve:
        if pt["sakuga_score"] >= action_threshold:
            cur_points.append(pt)
            last_active_t = pt["t"]
        elif cur_points and last_active_t is not None and (pt["t"] - last_active_t) > merge_gap_seconds:
            _flush_window()
    _flush_window()

    # Pass 2: Targeted Farneback optical flow strictly on top action windows
    refined_count = 0
    if run_optical_flow and raw_windows and max_optical_flow_windows > 0:
        top_windows = sorted(raw_windows, key=lambda item: item.sakuga_motion_score, reverse=True)[
            :max_optical_flow_windows
        ]
        for win in top_windows:
            _refine_single_window_optical_flow(
                video_path,
                win,
                ffmpeg_bin,
                sample_fps=fps_val,
                width=w,
                height=h,
            )
            if win.flow_refined:
                refined_count += 1

    raw_windows.sort(key=lambda item: item.start_time)
    duration_est = round(frames_scanned / fps_val, 3)
    logger.info(
        "Sakuga motion scan on %s: %d frames (%.1fs), %d action windows, %d optical-flow refined",
        video_path.name,
        frames_scanned,
        duration_est,
        len(raw_windows),
        refined_count,
    )
    return SakugaMotionTelemetry(
        sample_fps=fps_val,
        width=w,
        height=h,
        frames_scanned=frames_scanned,
        duration_seconds=duration_est,
        motion_curve=curve,
        action_windows=raw_windows,
        optical_flow_windows_refined=refined_count,
    )


# ---------------------------------------------------------------------------
# ZE-25.4 — Fuse Flash/Lighting + Sakuga/Optical Flow + 50ms Audio Weights
# ---------------------------------------------------------------------------


def compute_scene_action_weights(
    scenes: List[Any],
    visual_telemetry: Optional[AnimeVisualTelemetry] = None,
    sakuga_telemetry: Optional[SakugaMotionTelemetry] = None,
    audio_transients: Optional[Any] = None,
) -> Dict[int, float]:
    """Compute normalized [0.0, 1.0] per-scene action priority weights for strip allocation.

    Weights blend:
      - 0.35 * sakuga / optical-flow peak inside scene
      - 0.30 * anime flash / lighting-burst energy inside scene
      - 0.25 * 50ms audio transient / sub-bass hit intensity inside scene
      - 0.10 * base scene change_score
    """
    if not scenes:
        return {}

    weights: Dict[int, float] = {}
    visual_markers = visual_telemetry.impact_markers if visual_telemetry else []
    visual_bursts = visual_telemetry.lighting_bursts if visual_telemetry else []
    sakuga_windows = sakuga_telemetry.action_windows if sakuga_telemetry else []
    audio_markers = getattr(audio_transients, "impact_markers", []) if audio_transients else []

    for sc in scenes:
        s0 = float(sc.start_time)
        s1 = float(sc.end_time)
        span = max(0.5, s1 - s0)
        sc_idx = int(sc.scene_index)

        # 1. Sakuga + Optical flow component
        sakuga_score = 0.0
        for w in sakuga_windows:
            if w.end_time >= s0 and w.start_time <= s1:
                combined = (
                    0.55 * float(w.sakuga_motion_score)
                    + 0.30 * float(w.optical_flow_speed)
                    + 0.15 * float(w.camera_shake_score)
                )
                if combined > sakuga_score:
                    sakuga_score = combined

        # 2. Flash / lighting burst component
        light_hits = [m for m in visual_markers if s0 <= m.timestamp <= s1]
        burst_peak = max(
            (b.peak_intensity for b in visual_bursts if b.end_time >= s0 and b.start_time <= s1),
            default=0.0,
        )
        hit_density = min(1.0, len(light_hits) / max(1.0, span * 0.6))
        light_score = max(burst_peak, hit_density)

        # 3. 50ms audio transient / bass-drop component
        aud_hits = [m for m in audio_markers if s0 <= float(m.timestamp) <= s1]
        aud_peak = max((float(m.intensity) for m in aud_hits), default=0.0)
        aud_density = min(1.0, len(aud_hits) / max(1.0, span * 0.8))
        aud_score = 0.6 * aud_peak + 0.4 * aud_density

        # 4. Existing scene change_score
        base_score = max(0.0, min(1.0, float(getattr(sc, "change_score", 0.0) or 0.0)))

        fused = 0.35 * sakuga_score + 0.30 * light_score + 0.25 * aud_score + 0.10 * base_score
        weights[sc_idx] = round(min(1.0, max(0.0, fused)), 4)

    return weights
