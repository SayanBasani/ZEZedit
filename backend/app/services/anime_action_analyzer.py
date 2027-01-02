"""CPU-safe anime impact-frame, flash, glow/lighting-burst, and edge-density analyzer (ZE-25.1).

Streams downscaled RGB24 frames through an FFmpeg pipe (never loading full video files into RAM)
using already-installed OpenCV (`cv2`) and NumPy. Designed specifically for anime fights, sakuga,
white/black/inverted impact frames, energy beams, lightning, and speed lines.
"""

from __future__ import annotations

import logging
import math
import subprocess
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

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
    fade_cut_timestamps: List[float] = field(default_factory=list)
    dissolve_timestamps: List[float] = field(default_factory=list)
    op_ed_windows: List[Dict[str, Any]] = field(default_factory=list)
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
            "fade_cut_timestamps": self.fade_cut_timestamps,
            "dissolve_timestamps": self.dissolve_timestamps,
            "op_ed_windows": self.op_ed_windows,
            "visual_energy_curve": self.visual_energy_curve,
        }


def _compute_edge_density(gray: "np.ndarray") -> float:
    """Fast normalized Sobel gradient density — strong proxy for anime speed lines & starbursts."""
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.sqrt(gx * gx + gy * gy)
    strong = float(np.mean(mag > 55.0))
    return round(min(1.0, strong * 2.5), 4)


def _compute_hsv_hist(hsv: "np.ndarray") -> "np.ndarray":
    """Compute normalized 16x16 HSV hue-saturation histogram for cut & dissolve tracking."""
    h = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(h, h)
    return h


def _compute_hist_corr(prev_hsv: "np.ndarray", cur_hsv: "np.ndarray") -> float:
    """HSV hue-saturation histogram correlation distinguishing real shot cuts from transient flashes."""
    h1 = _compute_hsv_hist(prev_hsv)
    h2 = _compute_hsv_hist(cur_hsv)
    return float(cv2.compareHist(h1, h2, cv2.HISTCMP_CORREL))


class _VisualEventAccumulator:
    """Per-frame stateful tracker for flashes, inversions, sustained fades, dissolves, lighting bursts & speed lines."""

    def __init__(
        self,
        *,
        fps_val: float,
        width: int,
        height: int,
        flash_luma_delta: float = 46.0,
        white_flash_luma: float = 205.0,
        black_drop_luma: float = 22.0,
        burst_threshold: float = 0.56,
        min_marker_gap_sec: float = 0.25,
        fade_luma_threshold: float = 16.0,
        min_fade_dark_sec: float = 0.35,
    ) -> None:
        self.fps_val = fps_val
        self.width = width
        self.height = height
        self.flash_luma_delta = flash_luma_delta
        self.white_flash_luma = white_flash_luma
        self.black_drop_luma = black_drop_luma
        self.burst_threshold = burst_threshold
        self.min_marker_gap_sec = min_marker_gap_sec
        self.fade_luma_threshold = fade_luma_threshold
        self.min_fade_dark_sec = min_fade_dark_sec

        self.markers: List[ImpactMarker] = []
        self.flash_times: List[float] = []
        self.fade_cut_times: List[float] = []
        self.dissolve_times: List[float] = []
        self.energy_curve: List[Dict[str, float]] = []
        self.prev_gray: Optional["np.ndarray"] = None
        self.prev_hsv: Optional["np.ndarray"] = None
        self.prev_hist: Optional["np.ndarray"] = None
        self.prev_luma: float = 0.0
        self.prev_sat: float = 0.0
        self.prev_edge: float = 0.0
        self.last_marker_ts: Dict[str, float] = {}
        self.frames_scanned: int = 0

        # Sustained dark fade-to/from-black state
        self.dark_start_ts: Optional[float] = None
        self.dark_last_ts: float = 0.0

        # Sliding dissolve detector buffer: (ts, hsv_hist, tiny_gray_f32, luma_mean, step_gray_diff, abs_luma_delta)
        hist_cap = max(8, int(round(fps_val * 2.4)))
        self._dissolve_buf: deque[Tuple[float, "np.ndarray", "np.ndarray", float, float, float]] = deque(maxlen=hist_cap)
        self._last_dissolve_ts: float = -999.0
        self._last_dissolve_err: float = 999.0

        self.burst_start: Optional[float] = None
        self.burst_peak_ts: float = 0.0
        self.burst_peak_val: float = 0.0
        self.burst_sats: List[float] = []
        self.burst_edges: List[float] = []
        self.burst_kinds: Dict[str, int] = {}
        self.burst_windows: List[LightingBurstWindow] = []

    def _close_dark_interval(self) -> None:
        if self.dark_start_ts is None:
            return
        dark_start = self.dark_start_ts
        dark_end = self.dark_last_ts
        dark_dur = (dark_end - dark_start) + (1.0 / self.fps_val)
        self.dark_start_ts = None
        if dark_dur >= self.min_fade_dark_sec:
            # Sustained darkness is a real scene fade/eyecatch, NOT a transient flash cut suppressor
            self.flash_times = [
                ft for ft in self.flash_times
                if not (dark_start - 0.15 <= ft <= dark_end + 0.15)
            ]
            if dark_start > 0.25:
                cut_ts = round((dark_start + dark_end) * 0.5, 3)
                if not self.fade_cut_times or abs(cut_ts - self.fade_cut_times[-1]) >= 0.4:
                    self.fade_cut_times.append(cut_ts)
            else:
                exit_ts = round(dark_end + (1.0 / self.fps_val), 3)
                if not self.fade_cut_times or abs(exit_ts - self.fade_cut_times[-1]) >= 0.4:
                    self.fade_cut_times.append(exit_ts)

    def _check_dissolve(self, ts: float, hsv_hist: "np.ndarray", tiny_gray: "np.ndarray", luma_mean: float, abs_luma_delta: float) -> None:
        step_g_diff = (
            float(np.mean(np.abs(tiny_gray - self._dissolve_buf[-1][2])))
            if self._dissolve_buf
            else 0.0
        )
        self._dissolve_buf.append((ts, hsv_hist, tiny_gray, luma_mean, step_g_diff, abs_luma_delta))
        n = len(self._dissolve_buf)
        min_span_frames = max(4, int(round(self.fps_val * 0.6)))
        if n < min_span_frames or self.dark_start_ts is not None:
            return
        if abs_luma_delta >= 35.0 or step_g_diff >= 22.0:
            return

        # Look back ~0.8s–1.6s for a smooth cross-dissolve span
        lookbacks = []
        for target_sec in (0.8, 1.2, 1.6):
            idx = n - 1 - max(2, int(round(self.fps_val * target_sec)))
            if 0 <= idx < n - 3 and idx not in lookbacks:
                lookbacks.append(idx)
        if not lookbacks:
            lookbacks = [0]

        for i0 in lookbacks:
            t0, h0, g0, _l0, _, _ = self._dissolve_buf[i0]
            span = ts - t0
            if not (0.45 <= span <= 2.2):
                continue

            corr_02 = float(cv2.compareHist(h0, hsv_hist, cv2.HISTCMP_CORREL))
            dist_02 = float(np.mean(np.abs(tiny_gray - g0)))
            if corr_02 > 0.52 or dist_02 < 20.0:
                continue

            # Ensure every intermediate frame stepped gradually (rejects abrupt hard cuts & flashes)
            # Cel-shaded anime HSV histograms shift abruptly even on 10% RGB blends, so check grayscale step smoothness!
            max_step = min(22.0, dist_02 * 0.48)
            smooth = True
            for k in range(i0 + 1, n):
                if self._dissolve_buf[k][4] > max_step or self._dissolve_buf[k][5] >= 35.0:
                    smooth = False
                    break
            if not smooth:
                continue

            im = (i0 + (n - 1)) // 2
            tm, _hm, gm, _lm, _, _ = self._dissolve_buf[im]
            alpha = (tm - t0) / max(span, 1e-4)
            expected_mid = (1.0 - alpha) * g0 + alpha * tiny_gray
            blend_err = float(np.mean(np.abs(gm - expected_mid)))
            dist_0m = float(np.mean(np.abs(gm - g0)))
            dist_m2 = float(np.mean(np.abs(tiny_gray - gm)))
            rel_err = blend_err / max(dist_02, 1e-4)

            # Linear blend check rejects camera pans & random motion while catching real cross-dissolves
            if rel_err <= 0.35 and dist_0m >= 0.22 * dist_02 and dist_m2 >= 0.22 * dist_02:
                gm_c = (gm - float(np.mean(gm))).ravel()
                em_c = (expected_mid - float(np.mean(expected_mid))).ravel()
                denom = float(np.linalg.norm(gm_c) * np.linalg.norm(em_c))
                mid_corr = float(np.dot(gm_c, em_c) / denom) if denom > 1e-4 else 1.0
                if mid_corr >= 0.72:
                    if (tm - self._last_dissolve_ts) >= 1.2:
                        self.dissolve_times.append(round(tm, 3))
                        self._last_dissolve_ts = tm
                        self._last_dissolve_err = rel_err
                    elif rel_err < self._last_dissolve_err and self.dissolve_times:
                        self.dissolve_times[-1] = round(tm, 3)
                        self._last_dissolve_ts = tm
                        self._last_dissolve_err = rel_err
                    return

    def _emit_marker(self, marker: ImpactMarker) -> None:
        prev_t = self.last_marker_ts.get(marker.kind, -999.0)
        if marker.timestamp - prev_t >= self.min_marker_gap_sec:
            self.markers.append(marker)
            self.last_marker_ts[marker.kind] = marker.timestamp
            if marker.kind in ("white_flash", "black_drop", "impact_inversion"):
                self.flash_times.append(marker.timestamp)

    def _close_burst(self, end_ts: float) -> None:
        if self.burst_start is None or not self.burst_sats:
            return
        dom = max(self.burst_kinds, key=self.burst_kinds.get) if self.burst_kinds else "lighting_burst"
        self.burst_windows.append(
            LightingBurstWindow(
                start_time=round(self.burst_start, 3),
                end_time=round(max(end_ts, self.burst_start + 1.0 / self.fps_val), 3),
                peak_timestamp=round(self.burst_peak_ts, 3),
                peak_intensity=round(self.burst_peak_val, 4),
                mean_sat_burst=round(sum(self.burst_sats) / len(self.burst_sats), 4),
                mean_edge_density=round(sum(self.burst_edges) / len(self.burst_edges), 4),
                dominant_kind=dom,
            )
        )
        self.burst_start = None
        self.burst_peak_val = 0.0
        self.burst_sats = []
        self.burst_edges = []
        self.burst_kinds = {}

    def step(self, rgb: "np.ndarray") -> Tuple[float, "np.ndarray", float]:
        """Process one RGB frame and return (ts, gray, edge_density) for reuse by sakuga pass."""
        ts = round(self.frames_scanned / self.fps_val, 3)
        self.frames_scanned += 1

        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

        luma_mean = float(np.mean(gray))
        sat_mean = float(np.mean(hsv[:, :, 1])) / 255.0
        bright_frac = float(np.mean(gray > 220))
        edge_density = _compute_edge_density(gray)
        hsv_hist = _compute_hsv_hist(hsv)
        tiny_gray = cv2.resize(gray, (32, 18), interpolation=cv2.INTER_AREA).astype(np.float32)

        if self.prev_gray is None or self.prev_hist is None:
            luma_delta = 0.0
            sat_delta = 0.0
            edge_delta = 0.0
            inv_corr = 1.0
            hist_corr = 1.0
        else:
            luma_delta = luma_mean - self.prev_luma
            sat_delta = sat_mean - self.prev_sat
            edge_delta = edge_density - self.prev_edge
            hist_corr = float(cv2.compareHist(self.prev_hist, hsv_hist, cv2.HISTCMP_CORREL))

            g1 = self.prev_gray.astype(np.float32).ravel()
            g2 = gray.astype(np.float32).ravel()
            g1 -= g1.mean()
            g2 -= g2.mean()
            denom = float(np.linalg.norm(g1) * np.linalg.norm(g2))
            inv_corr = float(np.dot(g1, g2) / denom) if denom > 1e-4 else 1.0

        # Track sustained dark intervals (fade-to/from-black vs transient 1-2 frame impact drop)
        if luma_mean <= self.fade_luma_threshold:
            if self.dark_start_ts is None:
                self.dark_start_ts = ts
            self.dark_last_ts = ts
        elif self.dark_start_ts is not None and luma_mean > self.fade_luma_threshold + 6.0:
            self._close_dark_interval()

        self._check_dissolve(ts, hsv_hist, tiny_gray, luma_mean, abs(luma_delta))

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

        self.energy_curve.append(
            {
                "t": ts,
                "luma": round(luma_mean, 1),
                "sat_burst": round(sat_burst, 4),
                "edge": edge_density,
                "energy": visual_energy,
            }
        )

        event_kind: Optional[str] = None
        if inv_corr < -0.25 and abs(luma_delta) >= 24.0:
            event_kind = "impact_inversion"
            intensity = min(1.0, max(0.55, abs(inv_corr) * 0.8 + abs(luma_delta) / 140.0))
            self._emit_marker(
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
        elif (luma_delta >= self.flash_luma_delta and luma_mean >= 145.0) or (
            luma_mean >= self.white_flash_luma and bright_frac >= 0.45 and luma_delta >= 22.0
        ):
            event_kind = "white_flash"
            intensity = min(1.0, max(0.5, (luma_delta / 115.0) * 0.7 + bright_frac * 0.4))
            self._emit_marker(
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
        elif luma_delta <= -self.flash_luma_delta and luma_mean <= self.black_drop_luma + 18.0:
            event_kind = "black_drop"
            intensity = min(1.0, max(0.45, abs(luma_delta) / 120.0))
            self._emit_marker(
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
            self._emit_marker(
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
            self._emit_marker(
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

        if visual_energy >= self.burst_threshold or event_kind in ("lighting_burst", "white_flash", "impact_inversion"):
            if self.burst_start is None:
                self.burst_start = ts
                self.burst_peak_ts = ts
                self.burst_peak_val = visual_energy
            elif visual_energy > self.burst_peak_val:
                self.burst_peak_val = visual_energy
                self.burst_peak_ts = ts
            self.burst_sats.append(sat_burst)
            self.burst_edges.append(edge_density)
            k = event_kind or "lighting_burst"
            self.burst_kinds[k] = self.burst_kinds.get(k, 0) + 1
        elif self.burst_start is not None:
            self._close_burst(ts)

        self.prev_gray = gray
        self.prev_hsv = hsv
        self.prev_hist = hsv_hist
        self.prev_luma = luma_mean
        self.prev_sat = sat_mean
        self.prev_edge = edge_density
        return ts, gray, edge_density

    def finalize(self) -> AnimeVisualTelemetry:
        if self.dark_start_ts is not None:
            self._close_dark_interval()
        if self.burst_start is not None:
            self._close_burst(round(self.frames_scanned / self.fps_val, 3))
        duration_est = round(self.frames_scanned / self.fps_val, 3)
        return AnimeVisualTelemetry(
            sample_fps=self.fps_val,
            width=self.width,
            height=self.height,
            duration_seconds=duration_est,
            frames_scanned=self.frames_scanned,
            impact_markers=self.markers,
            lighting_bursts=self.burst_windows,
            flash_timestamps=self.flash_times,
            fade_cut_timestamps=self.fade_cut_times,
            dissolve_timestamps=self.dissolve_times,
            visual_energy_curve=self.energy_curve,
        )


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

    tracker = _VisualEventAccumulator(
        fps_val=fps_val,
        width=w,
        height=h,
        flash_luma_delta=flash_luma_delta,
        white_flash_luma=white_flash_luma,
        black_drop_luma=black_drop_luma,
        burst_threshold=burst_threshold,
        min_marker_gap_sec=min_marker_gap_sec,
    )
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            rgb = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3))
            tracker.step(rgb)
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()

    res = tracker.finalize()
    logger.info(
        "Anime visual scan on %s: %d frames (%.1fs), %d impact markers, %d lighting bursts",
        video_path.name,
        res.frames_scanned,
        res.duration_seconds,
        len(res.impact_markers),
        len(res.lighting_bursts),
    )
    return res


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
    camera_pan_ratio: float = 0.0  # [0.0, 1.0] fraction of frames dominated by global affine pan
    is_global_pan: bool = False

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
    pyr_levels: int = 2,
    win_size: int = 9,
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
                        levels=max(1, int(pyr_levels)),
                        winsize=max(5, int(win_size)),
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

    # Scale speed back to canonical 128px reference width so 96x54 and 128x72 remain comparable
    width_scale = 128.0 / max(1.0, float(width))
    avg_speed = (sum(mags) / len(mags)) * width_scale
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
    window.is_global_pan = bool(
        (window.camera_pan_ratio >= 0.70 and window.camera_shake_score < 0.08)
        or (window.directional_coherence >= 0.85 and window.camera_shake_score < 0.08)
    )


def _estimate_residual_motion(
    prev_gray: "np.ndarray",
    cur_gray: "np.ndarray",
    prev_global_vec: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float, float, float, Tuple[float, float], bool]:
    """Estimate global affine camera motion and subtract smooth pans while preserving impact shakes.

    Returns:
      (raw_delta, effective_residual_delta, global_shift, inlier_ratio, (tx, ty), is_pan_frame)
    """
    raw_delta = float(np.mean(cv2.absdiff(cur_gray, prev_gray)))
    if raw_delta < 1.2:
        return raw_delta, raw_delta, 0.0, 0.0, (0.0, 0.0), False

    pts0 = cv2.goodFeaturesToTrack(
        prev_gray,
        maxCorners=48,
        qualityLevel=0.02,
        minDistance=6,
        blockSize=5,
    )
    if pts0 is None or len(pts0) < 6:
        return raw_delta, raw_delta, 0.0, 0.0, (0.0, 0.0), False

    pts1, status, _ = cv2.calcOpticalFlowPyrLK(
        prev_gray,
        cur_gray,
        pts0,
        None,
        winSize=(15, 15),
        maxLevel=2,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 0.03),
    )
    if pts1 is None or status is None:
        return raw_delta, raw_delta, 0.0, 0.0, (0.0, 0.0), False

    ok_mask = status.ravel() == 1
    good0 = pts0[ok_mask]
    good1 = pts1[ok_mask]
    if len(good0) < 6:
        return raw_delta, raw_delta, 0.0, 0.0, (0.0, 0.0), False

    mat, inliers = cv2.estimateAffinePartial2D(
        good0,
        good1,
        method=cv2.RANSAC,
        ransacReprojThreshold=2.5,
        maxIters=100,
        confidence=0.95,
    )
    if mat is None or inliers is None:
        return raw_delta, raw_delta, 0.0, 0.0, (0.0, 0.0), False

    inlier_ratio = float(np.mean(inliers))
    tx = float(mat[0, 2])
    ty = float(mat[1, 2])
    global_shift = float(math.hypot(tx, ty))

    if inlier_ratio < 0.65 or global_shift < 0.8:
        return raw_delta, raw_delta, global_shift, inlier_ratio, (tx, ty), False

    # Preserve violent direction-reversing impact camera shake rather than erasing it as a pan
    is_shake_reversal = False
    if prev_global_vec is not None:
        px, py = prev_global_vec
        pn = math.hypot(px, py)
        if pn >= 1.5 and global_shift >= 1.5:
            cos_sim = (px * tx + py * ty) / max(pn * global_shift, 1e-4)
            if cos_sim < 0.15:
                is_shake_reversal = True

    h, w = cur_gray.shape[:2]
    ones = np.ones((h, w), dtype=np.uint8)
    valid_mask = cv2.warpAffine(ones, mat, (w, h), flags=cv2.INTER_NEAREST)
    if int(np.sum(valid_mask)) < int(0.35 * w * h):
        return raw_delta, raw_delta, global_shift, inlier_ratio, (tx, ty), False

    warped_prev = cv2.warpAffine(prev_gray, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    diff = cv2.absdiff(cur_gray, warped_prev)
    residual_delta = min(raw_delta, float(np.mean(diff[valid_mask > 0])))

    is_pan_frame = bool(not is_shake_reversal and inlier_ratio >= 0.70 and global_shift >= 1.0 and residual_delta < raw_delta * 0.65)
    if is_shake_reversal:
        effective = max(residual_delta, raw_delta * 0.78)
    elif is_pan_frame:
        effective = residual_delta
    else:
        effective = min(raw_delta, max(residual_delta, raw_delta * 0.85))
    return raw_delta, effective, global_shift, inlier_ratio, (tx, ty), is_pan_frame


class _SakugaCurveAccumulator:
    """Stateful dense motion curve builder robust to anime 2s/3s holds & global camera pans."""

    def __init__(
        self,
        *,
        fps_val: float,
        width: int,
        height: int,
        action_threshold: float = 0.30,
        min_window_seconds: float = 0.5,
        merge_gap_seconds: float = 0.6,
    ) -> None:
        self.fps_val = fps_val
        self.width = width
        self.height = height
        self.action_threshold = action_threshold
        self.min_window_seconds = min_window_seconds
        self.merge_gap_seconds = merge_gap_seconds
        self.window_len = max(2, int(round(fps_val * 1.0)))

        self.curve: List[Dict[str, float]] = []
        self.prev_gray: Optional["np.ndarray"] = None
        self.prev_global_vec: Optional[Tuple[float, float]] = None
        self.frames_scanned: int = 0
        self.recent_deltas: List[float] = []

    def step(self, gray: "np.ndarray", edge: Optional[float] = None) -> None:
        ts = round(self.frames_scanned / self.fps_val, 3)
        self.frames_scanned += 1
        if edge is None:
            edge = _compute_edge_density(gray)

        if self.prev_gray is None:
            raw_delta = 0.0
            eff_delta = 0.0
            global_shift = 0.0
            is_pan_frame = False
        else:
            raw_delta, eff_delta, global_shift, _inliers, gvec, is_pan_frame = _estimate_residual_motion(
                self.prev_gray,
                gray,
                prev_global_vec=self.prev_global_vec,
            )
            if global_shift >= 0.8:
                self.prev_global_vec = gvec
            elif raw_delta >= 1.2:
                self.prev_global_vec = None

        self.recent_deltas.append(eff_delta)
        if len(self.recent_deltas) > self.window_len:
            self.recent_deltas.pop(0)

        active = [d for d in self.recent_deltas if d >= 1.2]
        active_ratio = len(active) / max(1, len(self.recent_deltas))
        active_mean = (sum(active) / len(active)) if active else 0.0
        norm_active = min(1.0, active_mean / 28.0)
        norm_peak = min(1.0, max(self.recent_deltas) / 38.0) if self.recent_deltas else 0.0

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

        self.curve.append(
            {
                "t": ts,
                "delta": round(eff_delta, 2),
                "raw_delta": round(raw_delta, 2),
                "global_shift": round(global_shift, 2),
                "is_pan": 1.0 if is_pan_frame else 0.0,
                "active_ratio": round(active_ratio, 3),
                "edge": edge,
                "sakuga_score": sakuga_score,
            }
        )
        self.prev_gray = gray

    def finalize_windows(
        self,
        video_path: Path,
        ffmpeg_bin: str,
        *,
        max_optical_flow_windows: Optional[int] = None,
        run_optical_flow: bool = True,
    ) -> SakugaMotionTelemetry:
        raw_windows: List[SakugaActionWindow] = []
        cur_points: List[Dict[str, float]] = []
        last_active_t: Optional[float] = None

        def _flush_window() -> None:
            nonlocal cur_points, last_active_t
            if not cur_points:
                return
            start_t = cur_points[0]["t"]
            end_t = cur_points[-1]["t"] + (1.0 / self.fps_val)
            if end_t - start_t >= self.min_window_seconds:
                peak_pt = max(cur_points, key=lambda p: p["sakuga_score"])
                pan_ratio = sum(float(p.get("is_pan", 0.0)) for p in cur_points) / len(cur_points)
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
                        camera_pan_ratio=round(pan_ratio, 4),
                        is_global_pan=bool(pan_ratio >= 0.70),
                    )
                )
            cur_points = []
            last_active_t = None

        for pt in self.curve:
            if pt["sakuga_score"] >= self.action_threshold:
                cur_points.append(pt)
                last_active_t = pt["t"]
            elif cur_points and last_active_t is not None and (pt["t"] - last_active_t) > self.merge_gap_seconds:
                _flush_window()
        _flush_window()

        refined_count = 0
        # Safety cap prevents pathological 3-hour noisy sources from blocking CPU indefinitely while refining all normal episode windows
        cap = 60 if max_optical_flow_windows is None else int(max_optical_flow_windows)
        if run_optical_flow and raw_windows and cap > 0:
            ranked = sorted(raw_windows, key=lambda item: item.sakuga_motion_score, reverse=True)
            targets = ranked[:cap]
            # Use lighter 96x54 1-level Farneback when refining many action windows across a full episode
            use_fast_grid = len(targets) > 8
            flow_w = 96 if use_fast_grid else self.width
            flow_h = 54 if use_fast_grid else self.height
            flow_levels = 1 if use_fast_grid else 2
            flow_win = 7 if use_fast_grid else 9
            for win in targets:
                _refine_single_window_optical_flow(
                    video_path,
                    win,
                    ffmpeg_bin,
                    sample_fps=self.fps_val,
                    width=flow_w,
                    height=flow_h,
                    pyr_levels=flow_levels,
                    win_size=flow_win,
                )
                if win.flow_refined:
                    refined_count += 1

        raw_windows.sort(key=lambda item: item.start_time)
        duration_est = round(self.frames_scanned / self.fps_val, 3)
        return SakugaMotionTelemetry(
            sample_fps=self.fps_val,
            width=self.width,
            height=self.height,
            frames_scanned=self.frames_scanned,
            duration_seconds=duration_est,
            motion_curve=self.curve,
            action_windows=raw_windows,
            optical_flow_windows_refined=refined_count,
        )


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
    max_optical_flow_windows: Optional[int] = None,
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

    sakuga_tracker = _SakugaCurveAccumulator(
        fps_val=fps_val,
        width=w,
        height=h,
        action_threshold=action_threshold,
        min_window_seconds=min_window_seconds,
        merge_gap_seconds=merge_gap_seconds,
    )
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            gray = np.frombuffer(raw, dtype=np.uint8).reshape((h, w))
            sakuga_tracker.step(gray)
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()

    res = sakuga_tracker.finalize_windows(
        video_path,
        ffmpeg_bin,
        max_optical_flow_windows=max_optical_flow_windows,
        run_optical_flow=run_optical_flow,
    )
    logger.info(
        "Sakuga motion scan on %s: %d frames (%.1fs), %d action windows, %d optical-flow refined",
        video_path.name,
        res.frames_scanned,
        res.duration_seconds,
        len(res.action_windows),
        res.optical_flow_windows_refined,
    )
    return res


def analyze_anime_visual_and_sakuga(
    video_path: Path,
    *,
    sample_fps: float = 5.0,
    width: int = 128,
    height: int = 72,
    max_duration_seconds: Optional[float] = None,
    max_optical_flow_windows: Optional[int] = None,
    run_optical_flow: bool = True,
) -> Tuple[AnimeVisualTelemetry, SakugaMotionTelemetry]:
    """ZE-26.2: Single-pass combined FFmpeg pipe computing visual events + sakuga curve in one decode."""
    if cv2 is None or np is None or not video_path.exists():
        return (
            AnimeVisualTelemetry(sample_fps=sample_fps, width=width, height=height, duration_seconds=0.0, frames_scanned=0),
            SakugaMotionTelemetry(sample_fps=sample_fps, width=width, height=height, frames_scanned=0, duration_seconds=0.0),
        )

    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    fps_val = max(2.0, min(12.0, float(sample_fps)))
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
        logger.warning("Failed to launch single-pass anime+sakuga pipe (%s): %s", video_path.name, exc)
        return (
            AnimeVisualTelemetry(sample_fps=fps_val, width=w, height=h, duration_seconds=0.0, frames_scanned=0),
            SakugaMotionTelemetry(sample_fps=fps_val, width=w, height=h, frames_scanned=0, duration_seconds=0.0),
        )

    visual_tracker = _VisualEventAccumulator(fps_val=fps_val, width=w, height=h)
    sakuga_tracker = _SakugaCurveAccumulator(fps_val=fps_val, width=w, height=h)
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            rgb = np.frombuffer(raw, dtype=np.uint8).reshape((h, w, 3))
            _, gray, edge_density = visual_tracker.step(rgb)
            sakuga_tracker.step(gray, edge=edge_density)
    finally:
        if proc.stdout is not None:
            proc.stdout.close()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()

    vis_res = visual_tracker.finalize()
    sak_res = sakuga_tracker.finalize_windows(
        video_path,
        ffmpeg_bin,
        max_optical_flow_windows=max_optical_flow_windows,
        run_optical_flow=run_optical_flow,
    )
    logger.info(
        "Single-pass anime+sakuga scan on %s: %d frames (%.1fs), %d impact markers, %d action windows (%d flow-refined)",
        video_path.name,
        vis_res.frames_scanned,
        vis_res.duration_seconds,
        len(vis_res.impact_markers),
        len(sak_res.action_windows),
        sak_res.optical_flow_windows_refined,
    )
    return vis_res, sak_res


# ---------------------------------------------------------------------------
# ZE-25.4 — Fuse Flash/Lighting + Sakuga/Optical Flow + 50ms Audio Weights
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# ZE-28.2 — OP/ED & Credits Window Classifier
# ---------------------------------------------------------------------------


def _probe_credits_text_band_ratio(video_path: Path, start_t: float, end_t: float, ffmpeg_bin: str) -> float:
    """Estimate horizontal title/credits edge density in top & bottom 22% bands via 3 quick frame probes."""
    if cv2 is None or np is None or not video_path.exists():
        return 0.0
    span = max(0.5, end_t - start_t)
    sample_ts = [start_t + span * 0.25, start_t + span * 0.50, start_t + span * 0.75]
    scores: List[float] = []
    w, h = 192, 108
    frame_bytes = w * h
    for ts in sample_ts:
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel", "error",
            "-ss", f"{max(0.0, ts):.2f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", f"scale={w}:{h}:flags=area",
            "-f", "rawvideo",
            "-pix_fmt", "gray",
            "-",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, check=False, timeout=5.0)
            if len(proc.stdout) < frame_bytes:
                continue
            gray = np.frombuffer(proc.stdout[:frame_bytes], dtype=np.uint8).reshape((h, w))
            band = max(12, int(h * 0.22))
            gx = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3))
            top_b = float(np.mean(gx[:band, :] > 65.0))
            bot_b = float(np.mean(gx[h - band :, :] > 65.0))
            mid_b = float(np.mean(gx[band : h - band, :] > 65.0))
            # Credits often place crisp vertical-stroke text over dark or quieter top/bottom bars
            raw_edge = max(top_b, bot_b)
            contrast_bonus = max(0.0, raw_edge - mid_b * 0.45)
            scores.append(min(1.0, (raw_edge * 2.2) + (contrast_bonus * 1.5)))
        except Exception:
            continue
    return round(sum(scores) / len(scores), 4) if scores else 0.0


def detect_op_ed_windows(
    duration_seconds: float,
    *,
    visual_telemetry: Optional[AnimeVisualTelemetry] = None,
    sakuga_telemetry: Optional[SakugaMotionTelemetry] = None,
    transcript_segments: Optional[Sequence[Any]] = None,
    audio_prosody: Optional[Sequence[Dict[str, Any]]] = None,
    video_path: Optional[Path] = None,
    min_episode_duration: float = 180.0,
) -> List[Dict[str, Any]]:
    """Detect probable anime Opening (OP) / Ending (ED) & credits windows to suppress highlight hijack.

    Signals fused per sliding window inside the first/last 20% of the episode:
      - Structural episode position (first/last ~4 min)
      - Low/absent spoken dialogue ratio from Whisper transcript
      - Sustained music/visual energy (cuts, energy curve, prosody)
      - Optional horizontal credit-text edge density in top/bottom bands
    """
    dur = float(duration_seconds or 0.0)
    if dur < min_episode_duration:
        return []

    settings = get_settings()
    ffmpeg_bin = settings.ffmpeg_path or "ffmpeg"
    segs = list(transcript_segments or [])
    vis_curve = visual_telemetry.visual_energy_curve if visual_telemetry else []
    prosody = list(audio_prosody or [])
    sak_curve = sakuga_telemetry.motion_curve if sakuga_telemetry else []

    band_len = min(dur * 0.22, 240.0)
    win_len = min(85.0, max(35.0, band_len * 0.65))
    step = 15.0

    search_zones = [
        ("op", 0.0, band_len),
        ("ed", max(band_len, dur - band_len), dur),
    ]

    candidates: List[Dict[str, Any]] = []
    for kind, z_start, z_end in search_zones:
        if z_end - z_start < 30.0:
            continue
        t = z_start
        best_for_zone: List[Dict[str, Any]] = []
        while t + min(35.0, win_len) <= z_end + 1e-3:
            w_end = min(z_end, t + win_len)
            w_dur = max(1.0, w_end - t)

            # 1. Dialogue coverage ratio (OP/ED typically has little/no conversational Whisper speech)
            spoken = 0.0
            for sg in segs:
                s0 = float(getattr(sg, "start_time", sg.get("start_time", 0.0) if isinstance(sg, dict) else 0.0))
                s1 = float(getattr(sg, "end_time", sg.get("end_time", 0.0) if isinstance(sg, dict) else 0.0))
                ov = min(w_end, s1) - max(t, s0)
                if ov > 0.0:
                    spoken += ov
            speech_ratio = min(1.0, spoken / w_dur)
            # Heavy conversational dialogue disqualifies OP/ED candidate
            if speech_ratio >= 0.45:
                t += step
                continue

            # 2. Visual energy & motion activity
            vis_pts = [float(p.get("energy", 0.0)) for p in vis_curve if t <= float(p.get("t", -1.0)) <= w_end]
            vis_mean = (sum(vis_pts) / len(vis_pts)) if vis_pts else 0.0
            vis_active = (sum(1 for e in vis_pts if e >= 0.14) / len(vis_pts)) if vis_pts else 0.0
            sak_pts = [float(p.get("sakuga_score", 0.0)) for p in sak_curve if t <= float(p.get("t", -1.0)) <= w_end]
            sak_mean = (sum(sak_pts) / len(sak_pts)) if sak_pts else 0.0

            # 3. Audio energy from prosody windows
            aud_pts = [
                float(pw.get("rms_db", -60.0))
                for pw in prosody
                if isinstance(pw, dict) and float(pw.get("end_time", 0.0)) >= t and float(pw.get("start_time", 0.0)) <= w_end
            ]
            aud_energy = 0.0
            if aud_pts:
                mean_db = sum(aud_pts) / len(aud_pts)
                aud_energy = max(0.0, min(1.0, (mean_db + 42.0) / 28.0))

            low_speech_score = max(0.0, 1.0 - (speech_ratio / 0.45))
            sustained_energy = min(1.0, max(vis_active * 0.8 + vis_mean * 0.7, sak_mean * 1.1, aud_energy * 0.9))

            base_score = 0.28 + (0.37 * low_speech_score) + (0.25 * sustained_energy)
            text_score = 0.0
            if video_path is not None and video_path.exists() and base_score >= 0.56:
                text_score = _probe_credits_text_band_ratio(video_path, t, w_end, ffmpeg_bin)
                conf = min(1.0, base_score * 0.88 + text_score * 0.22)
            else:
                # Without credit-band image probe, require stronger low-speech + music/energy consensus
                conf = min(1.0, base_score + (0.10 if (speech_ratio <= 0.12 and sustained_energy >= 0.35) else 0.0))

            if conf >= 0.68 and sustained_energy >= 0.22:
                best_for_zone.append(
                    {
                        "start_time": round(t, 2),
                        "end_time": round(w_end, 2),
                        "kind": kind,
                        "confidence": round(conf, 4),
                        "speech_ratio": round(speech_ratio, 3),
                        "text_band_score": round(text_score, 3),
                    }
                )
            t += step

        if best_for_zone:
            # Pick the highest-confidence coherent span (keep at most 1 OP and 1 ED per episode)
            winner = max(best_for_zone, key=lambda item: (item["confidence"], -item["speech_ratio"]))
            candidates.append(winner)

    return candidates


def compute_scene_action_weights(
    scenes: List[Any],
    visual_telemetry: Optional[AnimeVisualTelemetry] = None,
    sakuga_telemetry: Optional[SakugaMotionTelemetry] = None,
    audio_transients: Optional[Any] = None,
    op_ed_windows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[int, float]:
    """Compute normalized [0.0, 1.0] per-scene action priority weights for strip allocation.

    Weights blend:
      - 0.35 * sakuga / optical-flow peak inside scene (global pans damped)
      - 0.30 * anime flash / lighting-burst energy inside scene
      - 0.25 * 50ms audio transient / sub-bass hit intensity inside scene
      - 0.10 * base scene change_score
    Scenes overlapping detected OP/ED/credits windows (>=50%) are damped by 0.25x so story fights win.
    """
    if not scenes:
        return {}

    weights: Dict[int, float] = {}
    visual_markers = visual_telemetry.impact_markers if visual_telemetry else []
    visual_bursts = visual_telemetry.lighting_bursts if visual_telemetry else []
    sakuga_windows = sakuga_telemetry.action_windows if sakuga_telemetry else []
    audio_markers = getattr(audio_transients, "impact_markers", []) if audio_transients else []
    oped_list = op_ed_windows if op_ed_windows is not None else (
        getattr(visual_telemetry, "op_ed_windows", []) if visual_telemetry else []
    )

    for sc in scenes:
        s0 = float(sc.start_time)
        s1 = float(sc.end_time)
        span = max(0.5, s1 - s0)
        sc_idx = int(sc.scene_index)

        # 1. Sakuga + Optical flow component (damp pure global camera pans)
        sakuga_score = 0.0
        for w in sakuga_windows:
            if w.end_time >= s0 and w.start_time <= s1:
                combined = (
                    0.55 * float(w.sakuga_motion_score)
                    + 0.30 * float(w.optical_flow_speed)
                    + 0.15 * float(w.camera_shake_score)
                )
                if getattr(w, "is_global_pan", False):
                    combined *= 0.35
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
        # Damp scenes inside detected OP/ED/credits windows
        if oped_list:
            for ow in oped_list:
                o0 = float(ow.get("start_time", 0.0) or 0.0)
                o1 = float(ow.get("end_time", 0.0) or 0.0)
                ov = min(s1, o1) - max(s0, o0)
                if ov > 0.0 and (ov / max(0.1, s1 - s0)) >= 0.50:
                    fused *= 0.25
                    break
        weights[sc_idx] = round(min(1.0, max(0.0, fused)), 4)

    return weights
