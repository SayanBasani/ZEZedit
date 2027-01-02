"""Hardware capability detection, probe service, and telemetry foundation (P4.1 Phase 1).

Provides non-blocking GPU discovery, synthetic 1-frame FFmpeg encoder probing,
persistent caching in SQLite, thread-safe in-memory caching with TTL, and
telemetry aggregation from the exports table.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, Iterator, List, Optional, Set, Union

from app.core.binaries import probe_media_binary
from app.core.config import get_settings
from app.core.errors import ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.schemas.health import (
    EncoderProbeResult,
    GPUInfo,
    HardwareAccelerationDiagnostics,
)

logger = logging.getLogger("zezedit.hardware_acceleration")


@dataclass(frozen=True)
class ResolvedEncoder:
    """Resolved encoder specification and FFmpeg output parameters."""

    encoder_name: str
    codec: str  # "h264" or "hevc"
    family: str  # "cpu", "qsv", "nvenc", "amf"
    acceleration_mode: str  # "software_cpu", "qsv_hybrid", "nvenc_hybrid", "amf_hybrid", "fallback_cpu"
    requested_mode: str  # "auto", "cpu", "qsv", "nvenc", "amf"
    pixel_fmt: str  # "nv12", "p010le", "yuv420p", "yuv420p10le"
    filter_format: str  # "format=nv12", "format=p010le", "format=yuv420p", "format=yuv420p10le"
    output_args: List[str]
    is_fallback: bool = False
    fallback_reason: Optional[str] = None


# Catalog of known encoder candidate configurations
KNOWN_ENCODER_CATALOG: List[Dict[str, str]] = [
    {
        "encoder_name": "libx264",
        "codec": "h264",
        "family": "cpu",
        "desc": "Baseline CPU software H.264 encoder",
    },
    {
        "encoder_name": "libx265",
        "codec": "hevc",
        "family": "cpu",
        "desc": "Baseline CPU software HEVC encoder",
    },
    {
        "encoder_name": "h264_qsv",
        "codec": "h264",
        "family": "qsv",
        "desc": "Intel QuickSync Video H.264 hardware encoder",
    },
    {
        "encoder_name": "hevc_qsv",
        "codec": "hevc",
        "family": "qsv",
        "desc": "Intel QuickSync Video HEVC hardware encoder",
    },
    {
        "encoder_name": "av1_qsv",
        "codec": "av1",
        "family": "qsv",
        "desc": "Intel QuickSync Video AV1 hardware encoder",
    },
    {
        "encoder_name": "h264_nvenc",
        "codec": "h264",
        "family": "nvenc",
        "desc": "NVIDIA NVENC H.264 hardware encoder",
    },
    {
        "encoder_name": "hevc_nvenc",
        "codec": "hevc",
        "family": "nvenc",
        "desc": "NVIDIA NVENC HEVC hardware encoder",
    },
    {
        "encoder_name": "h264_amf",
        "codec": "h264",
        "family": "amf",
        "desc": "AMD AMF H.264 hardware encoder",
    },
    {
        "encoder_name": "hevc_amf",
        "codec": "hevc",
        "family": "amf",
        "desc": "AMD AMF HEVC hardware encoder",
    },
]


# Global bounded worker semaphore shared across ALL render pipelines (ExportService & TimelineRenderer)
_GLOBAL_RENDER_SEMAPHORE = threading.Semaphore(2)
_FC_FLAG_CACHE: Dict[str, str] = {}
_FC_FLAG_LOCK = threading.Lock()


@contextmanager
def render_worker_slot() -> Iterator[None]:
    """Acquire one bounded FFmpeg render slot (max 2 concurrent renders globally)."""
    _GLOBAL_RENDER_SEMAPHORE.acquire()
    try:
        yield
    finally:
        _GLOBAL_RENDER_SEMAPHORE.release()


def detect_filter_complex_script_flag(ffmpeg_bin: Optional[str] = None) -> str:
    """Auto-select '-/filter_complex' (FFmpeg >= 7, required in 9.x) vs '-filter_complex_script' (FFmpeg < 7)."""
    resolved = (ffmpeg_bin or "").strip() or shutil.which("ffmpeg") or "ffmpeg"
    with _FC_FLAG_LOCK:
        cached = _FC_FLAG_CACHE.get(resolved)
        if cached:
            return cached

    chosen = "-/filter_complex"
    try:
        proc = subprocess.run(
            [resolved, "-hide_banner", "-version"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        first_line = (proc.stdout or proc.stderr or "").splitlines()[0] if (proc.stdout or proc.stderr) else ""
        m = re.search(r"ffmpeg\s+version\s+n?(\d+)\.", first_line, flags=re.IGNORECASE)
        if m:
            major = int(m.group(1))
            chosen = "-/filter_complex" if major >= 7 else "-filter_complex_script"
        else:
            # Git/nightly builds without major version prefix: probe help output
            h_proc = subprocess.run(
                [resolved, "-hide_banner", "-h", "long"],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            help_txt = (h_proc.stdout or "") + "\n" + (h_proc.stderr or "")
            if "-filter_complex_script" in help_txt and "-/filter_complex" not in help_txt:
                chosen = "-filter_complex_script"
    except Exception:
        chosen = "-/filter_complex"

    with _FC_FLAG_LOCK:
        _FC_FLAG_CACHE[resolved] = chosen
    return chosen


def extract_video_color_meta(meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Extract normalized VFR, bit-depth, and color/HDR metadata from top-level or raw ffprobe streams."""
    raw = meta if isinstance(meta, dict) else {}
    v_stream: Dict[str, Any] = {}
    streams = raw.get("streams")
    if isinstance(streams, list):
        v_stream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"), {})

    pix_fmt = str(raw.get("pix_fmt") or v_stream.get("pix_fmt") or "")
    color_space = raw.get("color_space") or v_stream.get("color_space")
    color_transfer = raw.get("color_transfer") or v_stream.get("color_transfer")
    color_primaries = raw.get("color_primaries") or v_stream.get("color_primaries")
    color_range = raw.get("color_range") or v_stream.get("color_range")
    avg_fr = raw.get("avg_frame_rate") or v_stream.get("avg_frame_rate")
    r_fr = raw.get("r_frame_rate") or v_stream.get("r_frame_rate")

    bit_depth = raw.get("bit_depth")
    if bit_depth is None:
        pf_low = pix_fmt.lower()
        if any(t in pf_low for t in ("12le", "12be", "p012")):
            bit_depth = 12
        elif any(t in pf_low for t in ("10le", "10be", "p010")):
            bit_depth = 10
        else:
            bit_depth = 8
    is_10bit = int(bit_depth) >= 10 or ("10" in pix_fmt.lower() or "p010" in pix_fmt.lower())

    trc_low = str(color_transfer or "").strip().lower()
    prim_low = str(color_primaries or "").strip().lower()
    is_hdr = bool(raw.get("is_hdr")) or trc_low in {"smpte2084", "arib-std-b67", "smpte428"} or prim_low == "bt2020"

    is_vfr = bool(raw.get("is_vfr"))
    if not is_vfr and avg_fr and r_fr and "/" in str(avg_fr) and "/" in str(r_fr):
        try:
            an, ad = str(avg_fr).split("/", 1)
            rn, rd = str(r_fr).split("/", 1)
            af = float(an) / float(ad) if float(ad) else 0.0
            rf = float(rn) / float(rd) if float(rd) else 0.0
            if af > 0 and rf > 0:
                is_vfr = (abs(af - rf) / max(af, rf)) > 0.02
        except (ValueError, ZeroDivisionError):
            pass

    return {
        "pix_fmt": pix_fmt,
        "bit_depth": int(bit_depth),
        "is_10bit": is_10bit,
        "is_vfr": is_vfr,
        "avg_frame_rate": avg_fr,
        "r_frame_rate": r_fr,
        "color_space": str(color_space) if color_space else None,
        "color_transfer": str(color_transfer) if color_transfer else None,
        "color_primaries": str(color_primaries) if color_primaries else None,
        "color_range": str(color_range) if color_range else None,
        "is_hdr": is_hdr,
    }


def build_hdr_to_bt709_filter(
    color_meta: Optional[Dict[str, Any]] = None,
    output_pix_fmt: str = "yuv420p",
) -> str:
    """Build a zscale + tonemap=hable HDR-to-BT.709 SDR filter chain validated on FFmpeg 9.1."""
    cm = color_meta or {}
    trc_raw = str(cm.get("color_transfer") or "").strip().lower()
    prim_raw = str(cm.get("color_primaries") or "").strip().lower()
    mat_raw = str(cm.get("color_space") or "").strip().lower()
    rng_raw = str(cm.get("color_range") or "").strip().lower()

    tin = trc_raw if trc_raw in {"smpte2084", "arib-std-b67", "smpte428"} else "smpte2084"
    pin = prim_raw if prim_raw in {"bt2020", "bt709"} else "bt2020"
    min_c = mat_raw if mat_raw in {"bt2020nc", "bt2020c", "bt709"} else "bt2020nc"
    rin = rng_raw if rng_raw in {"tv", "pc"} else "tv"

    return (
        f"zscale=tin={tin}:pin={pin}:min={min_c}:rin={rin}:t=linear:npl=100:m={min_c}:p={pin},"
        "format=gbrpf32le,"
        "zscale=p=bt709,"
        "tonemap=tonemap=hable:desat=0,"
        f"zscale=t=bt709:m=bt709:r=tv,format={output_pix_fmt}"
    )


def build_color_metadata_args(
    color_space: str = "bt709",
    color_primaries: str = "bt709",
    color_trc: str = "bt709",
    color_range: str = "tv",
) -> List[str]:
    """Return FFmpeg output color metadata flags for broadcast-compliant BT.709 tagging."""
    return [
        "-colorspace", color_space,
        "-color_primaries", color_primaries,
        "-color_trc", color_trc,
        "-color_range", color_range,
    ]


def _parse_loudnorm_json(stderr_text: str) -> Optional[Dict[str, str]]:
    """Extract FFmpeg loudnorm JSON measurement payload from stderr."""
    if not stderr_text:
        return None
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr_text, flags=re.DOTALL)
    if not matches:
        return None
    try:
        data = json.loads(matches[-1])
        required = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        if not all(k in data for k in required):
            return None
        for k in required:
            val = float(data[k])
            if not math.isfinite(val):
                return None
        return {k: str(data[k]) for k in required}
    except Exception:
        return None


def measure_loudnorm_stats(
    file_path: Path,
    ffmpeg_bin: Optional[str] = None,
    *,
    target_i: float = -14.0,
    target_tp: float = -1.5,
    target_lra: float = 11.0,
    timeout: float = 120.0,
) -> Optional[Dict[str, str]]:
    """Run FFmpeg loudnorm Pass 1 (audio-only analysis) and return measured EBU R128 stats."""
    resolved = (ffmpeg_bin or "").strip() or shutil.which("ffmpeg") or "ffmpeg"
    if not Path(file_path).is_file():
        return None
    cmd = [
        resolved,
        "-hide_banner",
        "-i", str(file_path),
        "-vn",
        "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json",
        "-f", "null",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            return None
        return _parse_loudnorm_json((proc.stderr or "") + "\n" + (proc.stdout or ""))
    except Exception as exc:
        logger.debug("loudnorm pass-1 measurement skipped for %s: %s", file_path, exc)
        return None


def master_audio_two_pass_lufs(
    file_path: Path,
    ffmpeg_bin: Optional[str] = None,
    *,
    target_i: float = -14.0,
    target_tp: float = -1.5,
    target_lra: float = 11.0,
    audio_codec: str = "aac",
    audio_bitrate: str = "192k",
    sample_rate: int = 48000,
    channels: int = 2,
    timeout: float = 180.0,
) -> Dict[str, Any]:
    """Apply lossless-video (-c:v copy) 2-pass linear -14 LUFS audio mastering in place.

    Returns a telemetry dict describing measured loudness and whether pass 2 ran.
    """
    src = Path(file_path)
    resolved = (ffmpeg_bin or "").strip() or shutil.which("ffmpeg") or "ffmpeg"
    stats = measure_loudnorm_stats(
        src,
        resolved,
        target_i=target_i,
        target_tp=target_tp,
        target_lra=target_lra,
        timeout=min(timeout, 120.0),
    )
    if not stats:
        return {"applied": False, "reason": "unmeasurable_or_silent"}

    measured_i = float(stats["input_i"])
    measured_tp = float(stats["input_tp"])
    if abs(measured_i - target_i) <= 0.35 and measured_tp <= target_tp + 0.15:
        return {
            "applied": False,
            "reason": "already_within_tolerance",
            "measured_i": measured_i,
            "measured_tp": measured_tp,
        }

    tmp_out = src.with_name(f".lufs2p_{src.name}")
    ln_filter = (
        f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:"
        f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
        f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
        f"offset={stats['target_offset']}:linear=true:print_format=summary"
    )
    cmd = [
        resolved,
        "-y",
        "-hide_banner",
        "-i", str(src),
        "-c:v", "copy",
        "-af", ln_filter,
        "-c:a", audio_codec,
        "-b:a", audio_bitrate,
        "-ar", str(sample_rate),
        "-ac", str(channels),
        "-movflags", "+faststart",
        str(tmp_out),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size >= 1024:
            shutil.move(str(tmp_out), str(src))
            return {
                "applied": True,
                "reason": "pass2_linear_mastered",
                "measured_i_before": measured_i,
                "measured_tp_before": measured_tp,
                "target_i": target_i,
            }
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        return {"applied": False, "reason": f"pass2_failed_code_{proc.returncode}"}
    except Exception as exc:
        if tmp_out.exists():
            try:
                tmp_out.unlink(missing_ok=True)
            except Exception:
                pass
        return {"applied": False, "reason": f"pass2_exception:{exc}"}


def sanitize_diagnostic_message(msg: str, *, max_len: int = 240, keep_tail: bool = False) -> str:
    """Sanitize error messages so memory addresses, credentials, and full system paths are masked."""
    if not msg:
        return ""
    # Strip memory pointers like 0x000001f467494180 or 000001f467494180
    cleaned = re.sub(r"(?:0x|0000)[0-9a-fA-F]{8,}", "[addr]", msg)
    # Strip internal drive paths (e.g. C:\Users\... or /home/...)
    cleaned = re.sub(r"[A-Za-z]:\\[\w\s\\.\-]+", "[path]", cleaned)
    cleaned = re.sub(r"/(?:home|Users|var|tmp|etc)/[\w\s/.\-]+", "[path]", cleaned)
    # Condense multiple whitespaces/newlines
    cleaned = " ".join(cleaned.split())
    if len(cleaned) <= max_len:
        return cleaned
    return f"…{cleaned[-(max_len - 1):]}" if keep_tail else cleaned[:max_len]


class HardwareAccelerationService:
    """Service managing GPU detection, encoder probing, and acceleration telemetry."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        cache_ttl_seconds: float = 3600.0,
    ) -> None:
        if db_path is not None:
            self.db_path = Path(db_path)
        else:
            try:
                settings = get_settings()
                layout = StorageLayout.from_root(settings.storage_root)
                self.db_path = layout.db_file
            except Exception:
                from app.core.config import PROJECT_ROOT
                self.db_path = PROJECT_ROOT / "storage" / "db" / "zezedit.db"
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache_lock = threading.Lock()
        self._probe_lock = threading.Lock()
        self._cached_diag: Optional[HardwareAccelerationDiagnostics] = None
        self._cached_time: Optional[float] = None

    def invalidate_cache(self) -> None:
        """Invalidate the in-memory diagnostics cache."""
        with self._cache_lock:
            self._cached_diag = None
            self._cached_time = None

    def discover_gpus(self) -> List[GPUInfo]:
        """Detect installed GPU display controllers via WMI/CIM on Windows."""
        gpus: List[GPUInfo] = []
        try:
            # Query Win32_VideoController via PowerShell JSON serialization
            ps_cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object Name, VideoProcessor, DriverVersion, PNPDeviceID | ConvertTo-Json",
            ]
            proc = subprocess.run(
                ps_cmd,
                capture_output=True,
                text=True,
                timeout=4.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                try:
                    data = json.loads(proc.stdout)
                    items = [data] if isinstance(data, dict) else data
                    for item in items:
                        name = item.get("Name") or item.get("VideoProcessor") or "Unknown GPU"
                        driver = item.get("DriverVersion")
                        pnp_id = item.get("PNPDeviceID") or ""

                        # Vendor heuristics
                        vendor = "Unknown"
                        pnp_upper = pnp_id.upper()
                        name_upper = name.upper()
                        if "VEN_8086" in pnp_upper or "INTEL" in name_upper:
                            vendor = "Intel"
                        elif "VEN_10DE" in pnp_upper or "NVIDIA" in name_upper:
                            vendor = "NVIDIA"
                        elif "VEN_1002" in pnp_upper or "AMD" in name_upper or "ATI" in name_upper or "RADEON" in name_upper:
                            vendor = "AMD"

                        gpus.append(
                            GPUInfo(
                                name=name,
                                vendor=vendor,
                                driver_version=driver,
                                pnp_device_id=pnp_id or None,
                            )
                        )
                except Exception as parse_err:
                    logger.warning("Failed to parse GPU CIM JSON: %s", parse_err)
        except Exception as exc:
            logger.warning("GPU discovery query failed: %s", exc)

        if not gpus:
            # Fallback when GPU cannot be enumerated
            gpus.append(
                GPUInfo(
                    name="Generic Display Adapter / Undetected",
                    vendor="Unknown",
                    driver_version=None,
                    pnp_device_id=None,
                )
            )

        return gpus

    def get_compiled_encoders(self, ffmpeg_bin: Optional[str] = None) -> Set[str]:
        """Parse available encoders directly from ffmpeg -encoders."""
        if not ffmpeg_bin:
            status = probe_media_binary("ffmpeg")
            if not status.available or not status.path:
                return set()
            ffmpeg_bin = status.path

        try:
            proc = subprocess.run(
                [ffmpeg_bin, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            compiled: Set[str] = set()
            for line in proc.stdout.splitlines():
                line = line.strip()
                if line.startswith("V") and len(line.split()) >= 2:
                    parts = line.split()
                    encoder_name = parts[1]
                    compiled.add(encoder_name)
            return compiled
        except Exception as exc:
            logger.warning("Failed to query ffmpeg -encoders: %s", exc)
            return set()

    def probe_encoder(
        self,
        encoder_name: str,
        codec: str,
        family: str,
        ffmpeg_bin: Optional[str] = None,
        compiled_encoders: Optional[Set[str]] = None,
        timeout: float = 3.0,
    ) -> EncoderProbeResult:
        """Run a safe, fast 1-frame synthetic probe for a specific video encoder."""
        now_iso = datetime.now(timezone.utc).isoformat()

        if not ffmpeg_bin:
            status = probe_media_binary("ffmpeg")
            if not status.available or not status.path:
                return EncoderProbeResult(
                    encoder_name=encoder_name,
                    codec=codec,
                    family=family,
                    status="failed",
                    probe_duration_seconds=0.0,
                    diagnostic_reason="FFmpeg executable unavailable or not on PATH",
                    last_checked_at=now_iso,
                )
            ffmpeg_bin = status.path

        # Check if compiled into ffmpeg
        if compiled_encoders is not None and encoder_name not in compiled_encoders:
            return EncoderProbeResult(
                encoder_name=encoder_name,
                codec=codec,
                family=family,
                status="unsupported",
                probe_duration_seconds=0.0,
                diagnostic_reason=f"Encoder '{encoder_name}' not compiled in FFmpeg binary",
                last_checked_at=now_iso,
            )

        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel", "error",
            "-f", "lavfi",
            "-i", "testsrc=size=64x64:rate=30:duration=0.04",
            "-pix_fmt", "nv12",
            "-c:v", encoder_name,
            "-f", "null",
            "-",
        ]

        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            duration = round(time.perf_counter() - t0, 4)
            err_raw = (proc.stderr or "").strip()

            if proc.returncode == 0:
                return EncoderProbeResult(
                    encoder_name=encoder_name,
                    codec=codec,
                    family=family,
                    status="verified",
                    probe_duration_seconds=duration,
                    diagnostic_reason=f"Operational; synthetic 1-frame probe verified in {duration:.3f}s",
                    last_checked_at=now_iso,
                )

            # Analyze failure cause
            sanitized_err = sanitize_diagnostic_message(err_raw)
            lower_err = err_raw.lower()

            if "unsupported" in lower_err or "not supported" in lower_err or "function not implemented" in lower_err:
                status_str = "unsupported"
                reason = "Codec unsupported by installed hardware ASIC"
            elif "nvcuda.dll" in err_raw or "cuda" in lower_err:
                status_str = "unsupported"
                reason = "NVIDIA CUDA driver library not available"
            elif "amfrt64.dll" in err_raw or "amf" in lower_err:
                status_str = "unsupported"
                reason = "AMD AMF runtime library not available"
            elif "device creation failed" in lower_err or "mfx" in lower_err or "error initializing" in lower_err:
                status_str = "unsupported"
                reason = "Hardware acceleration device initialization failed"
            else:
                status_str = "failed"
                reason = f"Encoder probe exited with code {proc.returncode}"
                if sanitized_err:
                    reason += f": {sanitized_err[:80]}"

            return EncoderProbeResult(
                encoder_name=encoder_name,
                codec=codec,
                family=family,
                status=status_str,
                probe_duration_seconds=duration,
                diagnostic_reason=reason,
                last_checked_at=now_iso,
            )

        except subprocess.TimeoutExpired:
            duration = round(time.perf_counter() - t0, 4)
            return EncoderProbeResult(
                encoder_name=encoder_name,
                codec=codec,
                family=family,
                status="failed",
                probe_duration_seconds=duration,
                diagnostic_reason=f"Encoder probe timed out after {timeout:.1f}s",
                last_checked_at=now_iso,
            )
        except Exception as exc:
            duration = round(time.perf_counter() - t0, 4)
            return EncoderProbeResult(
                encoder_name=encoder_name,
                codec=codec,
                family=family,
                status="failed",
                probe_duration_seconds=duration,
                diagnostic_reason=sanitize_diagnostic_message(f"Probe execution error: {exc}"),
                last_checked_at=now_iso,
            )

    def load_cached_probes_from_db(self) -> List[EncoderProbeResult]:
        """Read existing probe results from hardware_encoder_probes table."""
        if not self.db_path.exists():
            return []
        try:
            with sqlite_session(self.db_path) as conn:
                rows = conn.execute(
                    """
                    SELECT encoder_name, codec, family, status, probe_duration_seconds, diagnostic_reason, last_checked_at
                    FROM hardware_encoder_probes
                    ORDER BY encoder_name
                    """
                ).fetchall()
                results = []
                for r in rows:
                    results.append(
                        EncoderProbeResult(
                            encoder_name=r["encoder_name"],
                            codec=r["codec"],
                            family=r["family"],
                            status=r["status"],
                            probe_duration_seconds=r["probe_duration_seconds"],
                            diagnostic_reason=r["diagnostic_reason"],
                            last_checked_at=r["last_checked_at"],
                        )
                    )
                return results
        except Exception as exc:
            logger.warning("Could not read hardware_encoder_probes from DB: %s", exc)
            return []

    def save_probe_results_to_db(self, probes: List[EncoderProbeResult]) -> None:
        """Upsert probe results into hardware_encoder_probes table."""
        if not self.db_path.exists():
            return
        try:
            with sqlite_session(self.db_path) as conn:
                for p in probes:
                    conn.execute(
                        """
                        INSERT INTO hardware_encoder_probes (
                            encoder_name, codec, family, status, probe_duration_seconds, diagnostic_reason, last_checked_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(encoder_name) DO UPDATE SET
                            codec=excluded.codec,
                            family=excluded.family,
                            status=excluded.status,
                            probe_duration_seconds=excluded.probe_duration_seconds,
                            diagnostic_reason=excluded.diagnostic_reason,
                            last_checked_at=excluded.last_checked_at
                        """,
                        (
                            p.encoder_name,
                            p.codec,
                            p.family,
                            p.status,
                            p.probe_duration_seconds,
                            p.diagnostic_reason,
                            p.last_checked_at,
                        ),
                    )
        except Exception as exc:
            logger.warning("Could not write hardware_encoder_probes to DB: %s", exc)

    def get_telemetry_summary(self) -> Dict[str, Any]:
        """Aggregate export telemetry metrics from exports table."""
        summary: Dict[str, Any] = {
            "total_exports": 0,
            "hardware_exports": 0,
            "software_exports": 0,
            "fallback_exports": 0,
            "avg_hw_fps": None,
            "avg_sw_fps": None,
        }
        if not self.db_path.exists():
            return summary

        try:
            with sqlite_session(self.db_path) as conn:
                cols = [r["name"] for r in conn.execute("PRAGMA table_info(exports)").fetchall()]
                if "acceleration_mode" not in cols:
                    return summary

                row = conn.execute(
                    """
                    SELECT 
                        COUNT(*) as total,
                        SUM(CASE WHEN acceleration_mode IN ('qsv_hybrid', 'nvenc_hybrid', 'amf_hybrid') THEN 1 ELSE 0 END) as hw_count,
                        SUM(CASE WHEN acceleration_mode = 'software_cpu' THEN 1 ELSE 0 END) as sw_count,
                        SUM(CASE WHEN acceleration_mode = 'fallback_cpu' THEN 1 ELSE 0 END) as fallback_count,
                        AVG(CASE WHEN acceleration_mode IN ('qsv_hybrid', 'nvenc_hybrid', 'amf_hybrid') AND encode_fps IS NOT NULL THEN encode_fps ELSE NULL END) as avg_hw_fps,
                        AVG(CASE WHEN acceleration_mode = 'software_cpu' AND encode_fps IS NOT NULL THEN encode_fps ELSE NULL END) as avg_sw_fps
                    FROM exports
                    """
                ).fetchone()

                if row:
                    summary["total_exports"] = row["total"] or 0
                    summary["hardware_exports"] = row["hw_count"] or 0
                    summary["software_exports"] = row["sw_count"] or 0
                    summary["fallback_exports"] = row["fallback_count"] or 0
                    summary["avg_hw_fps"] = round(row["avg_hw_fps"], 2) if row["avg_hw_fps"] is not None else None
                    summary["avg_sw_fps"] = round(row["avg_sw_fps"], 2) if row["avg_sw_fps"] is not None else None
        except Exception as exc:
            logger.warning("Could not compute export telemetry summary: %s", exc)

        return summary

    def get_diagnostics(self, force_refresh: bool = False) -> HardwareAccelerationDiagnostics:
        """
        Get complete hardware acceleration diagnostics.
        Fast and non-blocking: uses in-memory TTL cache or DB cache unless force_refresh=True
        or initial state is not_tested.
        """
        now = time.time()
        with self._cache_lock:
            if not force_refresh and self._cached_diag is not None:
                if self._cached_time and (now - self._cached_time) < self.cache_ttl_seconds:
                    return self._cached_diag

        # Check DB cached probes if in-memory cache is empty
        if not force_refresh:
            db_probes = self.load_cached_probes_from_db()
            # If DB has tested probes (any verified or failed/unsupported), use them
            tested = [p for p in db_probes if p.status != "not_tested"]
            if tested and len(tested) >= len(KNOWN_ENCODER_CATALOG):
                gpus = self.discover_gpus()
                active_fam = self._determine_active_family(db_probes)
                telemetry = self.get_telemetry_summary()
                diag = HardwareAccelerationDiagnostics(
                    gpu_detected=any(g.vendor != "Unknown" for g in gpus),
                    gpus=gpus,
                    active_hardware_family=active_fam,
                    probes=db_probes,
                    last_probe_timestamp=db_probes[0].last_checked_at if db_probes else None,
                    telemetry_summary=telemetry,
                )
                with self._cache_lock:
                    self._cached_diag = diag
                    self._cached_time = now
                return diag

        # Run synthetic probes under execution lock to avoid duplicate concurrent probing
        with self._probe_lock:
            # Double check in case another thread refreshed while waiting
            with self._cache_lock:
                if not force_refresh and self._cached_diag is not None:
                    if self._cached_time and (time.time() - self._cached_time) < self.cache_ttl_seconds:
                        return self._cached_diag

            gpus = self.discover_gpus()
            ff_status = probe_media_binary("ffmpeg")
            ff_bin = ff_status.path if (ff_status.available and ff_status.path) else None
            compiled_encs = self.get_compiled_encoders(ff_bin) if ff_bin else set()

            probes: List[EncoderProbeResult] = []
            for item in KNOWN_ENCODER_CATALOG:
                res = self.probe_encoder(
                    encoder_name=item["encoder_name"],
                    codec=item["codec"],
                    family=item["family"],
                    ffmpeg_bin=ff_bin,
                    compiled_encoders=compiled_encs,
                )
                probes.append(res)

            self.save_probe_results_to_db(probes)
            active_fam = self._determine_active_family(probes)
            telemetry = self.get_telemetry_summary()

            diag = HardwareAccelerationDiagnostics(
                gpu_detected=any(g.vendor != "Unknown" for g in gpus),
                gpus=gpus,
                active_hardware_family=active_fam,
                probes=probes,
                last_probe_timestamp=datetime.now(timezone.utc).isoformat(),
                telemetry_summary=telemetry,
            )

            with self._cache_lock:
                self._cached_diag = diag
                self._cached_time = time.time()

            return diag

    def resolve_encoder(
        self,
        requested_mode: Optional[str] = None,
        target_codec: str = "h264",
        quality_crf: int = 22,
        is_10bit: bool = False,
        is_preview: bool = False,
    ) -> ResolvedEncoder:
        """
        Centralized encoder-selection mechanism (P4.1 Phase 2).
        Resolves requested mode ('auto', 'cpu', 'qsv', 'nvenc', 'amf') to a validated
        ResolvedEncoder containing encoder name, rate-control arguments, and pixel format filters.
        """
        codec_lower = (target_codec or "h264").lower().strip()
        is_hevc = codec_lower in ("hevc", "h265", "libx265", "hevc_qsv", "hevc_nvenc", "hevc_amf")
        norm_codec = "hevc" if is_hevc else "h264"

        raw_mode = (requested_mode or "").strip().lower()
        if not raw_mode:
            try:
                from app.services.settings_service import SettingsService
                settings_svc = SettingsService(settings=get_settings(), db_path=self.db_path)
                app_s = settings_svc.get_settings()
                raw_mode = (app_s.default_export_preferences.get("acceleration_mode") or "").strip().lower()
            except Exception:
                pass
        if not raw_mode:
            try:
                raw_mode = get_settings().default_acceleration_mode.lower()
            except Exception:
                raw_mode = "cpu"

        if raw_mode not in ("auto", "cpu", "qsv", "nvenc", "amf"):
            raise ValidationError(
                f"Unsupported acceleration mode '{requested_mode}'. Supported: 'auto', 'cpu', 'qsv', 'nvenc', 'amf'."
            )

        # 1. Explicit CPU mode
        if raw_mode == "cpu":
            if norm_codec == "h264":
                return ResolvedEncoder(
                    encoder_name="libx264",
                    codec="h264",
                    family="cpu",
                    acceleration_mode="software_cpu",
                    requested_mode=raw_mode,
                    pixel_fmt="yuv420p",
                    filter_format="format=yuv420p",
                    output_args=[
                        "-c:v", "libx264",
                        "-preset", "faster" if not is_preview else "ultrafast",
                        "-crf", str(quality_crf),
                        "-pix_fmt", "yuv420p",
                    ],
                )
            else:
                cpu_pix_fmt = "yuv420p10le" if is_10bit else "yuv420p"
                return ResolvedEncoder(
                    encoder_name="libx265",
                    codec="hevc",
                    family="cpu",
                    acceleration_mode="software_cpu",
                    requested_mode=raw_mode,
                    pixel_fmt=cpu_pix_fmt,
                    filter_format=f"format={cpu_pix_fmt}",
                    output_args=[
                        "-c:v", "libx265",
                        "-preset", "faster" if not is_preview else "ultrafast",
                        "-crf", str(quality_crf),
                        "-pix_fmt", cpu_pix_fmt,
                    ],
                )

        # 2. Query capability diagnostics for hardware candidate verification
        diag = self.get_diagnostics(force_refresh=False)
        verified_encoders = {p.encoder_name for p in diag.probes if p.status == "verified"}

        chosen_family = "cpu"

        if raw_mode == "auto":
            if norm_codec == "h264":
                if "h264_qsv" in verified_encoders:
                    chosen_family = "qsv"
                elif "h264_nvenc" in verified_encoders:
                    chosen_family = "nvenc"
                elif "h264_amf" in verified_encoders:
                    chosen_family = "amf"
                else:
                    chosen_family = "cpu"
            else:
                if "hevc_qsv" in verified_encoders:
                    chosen_family = "qsv"
                elif "hevc_nvenc" in verified_encoders:
                    chosen_family = "nvenc"
                elif "hevc_amf" in verified_encoders:
                    chosen_family = "amf"
                else:
                    chosen_family = "cpu"
        else:
            # Explicit hardware mode requested: 'qsv', 'nvenc', 'amf'
            chosen_family = raw_mode
            candidate_name = f"{norm_codec}_{chosen_family}"
            if candidate_name not in verified_encoders:
                raise ProcessingError(
                    f"Hardware acceleration mode '{raw_mode}' requested, but '{candidate_name}' is not verified or operational on this system."
                )

        # 3. Build verified encoder configuration
        if chosen_family == "cpu":
            if norm_codec == "h264":
                return ResolvedEncoder(
                    encoder_name="libx264",
                    codec="h264",
                    family="cpu",
                    acceleration_mode="software_cpu",
                    requested_mode=raw_mode,
                    pixel_fmt="yuv420p",
                    filter_format="format=yuv420p",
                    output_args=[
                        "-c:v", "libx264",
                        "-preset", "faster" if not is_preview else "ultrafast",
                        "-crf", str(quality_crf),
                        "-pix_fmt", "yuv420p",
                    ],
                )
            else:
                cpu_pix_fmt = "yuv420p10le" if is_10bit else "yuv420p"
                return ResolvedEncoder(
                    encoder_name="libx265",
                    codec="hevc",
                    family="cpu",
                    acceleration_mode="software_cpu",
                    requested_mode=raw_mode,
                    pixel_fmt=cpu_pix_fmt,
                    filter_format=f"format={cpu_pix_fmt}",
                    output_args=[
                        "-c:v", "libx265",
                        "-preset", "faster" if not is_preview else "ultrafast",
                        "-crf", str(quality_crf),
                        "-pix_fmt", cpu_pix_fmt,
                    ],
                )

        if chosen_family == "qsv":
            mapped_q = max(1, min(51, quality_crf))
            if norm_codec == "h264":
                return ResolvedEncoder(
                    encoder_name="h264_qsv",
                    codec="h264",
                    family="qsv",
                    acceleration_mode="qsv_hybrid",
                    requested_mode=raw_mode,
                    pixel_fmt="nv12",
                    filter_format="format=nv12",
                    output_args=[
                        "-c:v", "h264_qsv",
                        "-preset", "faster" if not is_preview else "veryfast",
                        "-global_quality", str(mapped_q),
                        "-pix_fmt", "nv12",
                    ],
                )
            else:
                qsv_pix_fmt = "p010le" if is_10bit else "nv12"
                return ResolvedEncoder(
                    encoder_name="hevc_qsv",
                    codec="hevc",
                    family="qsv",
                    acceleration_mode="qsv_hybrid",
                    requested_mode=raw_mode,
                    pixel_fmt=qsv_pix_fmt,
                    filter_format=f"format={qsv_pix_fmt}",
                    output_args=[
                        "-c:v", "hevc_qsv",
                        "-preset", "faster" if not is_preview else "veryfast",
                        "-global_quality", str(mapped_q),
                        "-pix_fmt", qsv_pix_fmt,
                    ],
                )

        if chosen_family == "nvenc":
            nv_pix_fmt = "p010le" if is_10bit and norm_codec == "hevc" else "nv12"
            enc_name = f"{norm_codec}_nvenc"
            return ResolvedEncoder(
                encoder_name=enc_name,
                codec=norm_codec,
                family="nvenc",
                acceleration_mode="nvenc_hybrid",
                requested_mode=raw_mode,
                pixel_fmt=nv_pix_fmt,
                filter_format=f"format={nv_pix_fmt}",
                output_args=[
                    "-c:v", enc_name,
                    "-preset", "p4",
                    "-cq", str(quality_crf),
                    "-pix_fmt", nv_pix_fmt,
                ],
            )

        if chosen_family == "amf":
            amf_pix_fmt = "p010le" if is_10bit and norm_codec == "hevc" else "nv12"
            enc_name = f"{norm_codec}_amf"
            return ResolvedEncoder(
                encoder_name=enc_name,
                codec=norm_codec,
                family="amf",
                acceleration_mode="amf_hybrid",
                requested_mode=raw_mode,
                pixel_fmt=amf_pix_fmt,
                filter_format=f"format={amf_pix_fmt}",
                output_args=[
                    "-c:v", enc_name,
                    "-quality", "speed",
                    "-rc", "cqp",
                    "-qp_i", str(quality_crf),
                    "-qp_p", str(quality_crf),
                    "-pix_fmt", amf_pix_fmt,
                ],
            )

        # Fallback safeguard
        return ResolvedEncoder(
            encoder_name="libx264",
            codec="h264",
            family="cpu",
            acceleration_mode="software_cpu",
            requested_mode=raw_mode,
            pixel_fmt="yuv420p",
            filter_format="format=yuv420p",
            output_args=[
                "-c:v", "libx264",
                "-preset", "faster",
                "-crf", str(quality_crf),
                "-pix_fmt", "yuv420p",
            ],
        )

    def resolve_cpu_fallback(
        self,
        failed_encoder: Union[ResolvedEncoder, str],
        quality_crf: int = 22,
        is_preview: bool = False,
        fallback_reason: Optional[str] = None,
    ) -> ResolvedEncoder:
        """Create a whole-export CPU fallback configuration from a failed hardware encoder configuration."""
        if isinstance(failed_encoder, str):
            codec = "hevc" if ("hevc" in failed_encoder or "265" in failed_encoder) else "h264"
            req_mode = "auto"
            is_10bit = "10" in failed_encoder or "p010" in failed_encoder
        else:
            codec = failed_encoder.codec
            req_mode = failed_encoder.requested_mode
            is_10bit = "10" in failed_encoder.pixel_fmt

        if codec == "hevc":
            cpu_pix_fmt = "yuv420p10le" if is_10bit else "yuv420p"
            return ResolvedEncoder(
                encoder_name="libx265",
                codec="hevc",
                family="cpu",
                acceleration_mode="fallback_cpu",
                requested_mode=req_mode,
                pixel_fmt=cpu_pix_fmt,
                filter_format=f"format={cpu_pix_fmt}",
                output_args=[
                    "-c:v", "libx265",
                    "-preset", "faster" if not is_preview else "ultrafast",
                    "-crf", str(quality_crf),
                    "-pix_fmt", cpu_pix_fmt,
                ],
                is_fallback=True,
                fallback_reason=fallback_reason,
            )
        else:
            return ResolvedEncoder(
                encoder_name="libx264",
                codec="h264",
                family="cpu",
                acceleration_mode="fallback_cpu",
                requested_mode=req_mode,
                pixel_fmt="yuv420p",
                filter_format="format=yuv420p",
                output_args=[
                    "-c:v", "libx264",
                    "-preset", "faster" if not is_preview else "ultrafast",
                    "-crf", str(quality_crf),
                    "-pix_fmt", "yuv420p",
                ],
                is_fallback=True,
                fallback_reason=fallback_reason,
            )

    def _determine_active_family(self, probes: List[EncoderProbeResult]) -> Optional[str]:
        """Determine primary available hardware acceleration family."""
        verified_names = {p.encoder_name for p in probes if p.status == "verified"}
        if "h264_qsv" in verified_names:
            return "qsv"
        if "h264_nvenc" in verified_names:
            return "nvenc"
        if "h264_amf" in verified_names:
            return "amf"
        return "cpu"


# Singleton instance helper
_service_instance: Optional[HardwareAccelerationService] = None
_service_lock = threading.Lock()


def get_hardware_acceleration_service(db_path: Optional[Path] = None) -> HardwareAccelerationService:
    global _service_instance
    with _service_lock:
        if _service_instance is None:
            _service_instance = HardwareAccelerationService(db_path=db_path)
        return _service_instance
