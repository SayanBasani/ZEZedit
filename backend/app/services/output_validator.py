"""Post-render output validation gate using FFprobe and test frame decoding."""

import json
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.models.export import ValidationDetails

logger = logging.getLogger("zezedit.output.validator")


class OutputValidator:
    """Validates rendered video files against requested duration, resolution, codecs, and decodability."""

    def __init__(
        self,
        ffprobe_path: str = "ffprobe",
        ffmpeg_path: str = "ffmpeg",
    ) -> None:
        self.ffprobe_path = shutil.which(ffprobe_path) or "ffprobe"
        self.ffmpeg_path = shutil.which(ffmpeg_path) or "ffmpeg"

    def validate_export(
        self,
        file_path: Path,
        expected_duration: float,
        expected_width: int,
        expected_height: int,
        expected_video_codec: str = "h264",
        expected_audio_codec: Optional[str] = "aac",
        duration_tolerance_seconds: float = 0.5,
    ) -> ValidationDetails:
        """Thoroughly inspect rendered video and return detailed validation result."""
        details = ValidationDetails()

        # 1. Existence and size check
        if not file_path.exists():
            details.errors.append(f"Export output file does not exist: {file_path}")
            return details

        file_size = file_path.stat().st_size
        details.file_size_bytes = file_size
        if file_size < 1024:
            details.errors.append(f"Export file size ({file_size} bytes) is suspiciously small or empty")
            return details

        # 2. Run FFprobe to inspect streams and container
        cmd = [
            self.ffprobe_path,
            "-v", "error",
            "-show_format",
            "-show_streams",
            "-of", "json",
            str(file_path),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            if res.returncode != 0:
                details.errors.append(f"FFprobe inspection failed: {res.stderr.strip()[:200]}")
                return details

            probe_data = json.loads(res.stdout)
        except Exception as exc:
            details.errors.append(f"Failed to parse FFprobe probe data: {exc}")
            return details

        format_info = probe_data.get("format", {})
        streams = probe_data.get("streams", [])

        # Find video stream
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        if not video_stream:
            details.errors.append("No video stream found in rendered container")
            return details

        # Parse duration
        duration_val = float(format_info.get("duration") or video_stream.get("duration") or 0.0)
        details.duration = round(duration_val, 3)

        # Parse dimensions
        details.width = int(video_stream.get("width") or 0)
        details.height = int(video_stream.get("height") or 0)
        details.video_codec = video_stream.get("codec_name", "")
        details.pixel_fmt = video_stream.get("pix_fmt", "")

        # Find audio stream
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if audio_stream:
            details.audio_codec = audio_stream.get("codec_name", "")

        # Compute stream topology
        fps_val = 0.0
        r_fps = video_stream.get("r_frame_rate") or video_stream.get("avg_frame_rate")
        if r_fps and "/" in str(r_fps):
            try:
                num, den = str(r_fps).split("/")
                fps_val = round(float(num) / float(den), 2) if float(den) > 0 else 0.0
            except Exception:
                fps_val = 0.0

        audio_sr = int(audio_stream.get("sample_rate") or 0) if audio_stream else None
        audio_ch = int(audio_stream.get("channels") or 0) if audio_stream else None
        audio_layout = audio_stream.get("channel_layout") if audio_stream else None
        bitrate_val = int(format_info.get("bit_rate") or video_stream.get("bit_rate") or 0) // 1000 if (format_info.get("bit_rate") or video_stream.get("bit_rate")) else None

        topology = {
            "video_stream_present": video_stream is not None,
            "audio_stream_present": audio_stream is not None,
            "video_codec": details.video_codec,
            "audio_codec": details.audio_codec,
            "width": details.width,
            "height": details.height,
            "fps": fps_val,
            "pixel_fmt": details.pixel_fmt,
            "duration_seconds": details.duration,
            "file_size_bytes": file_size,
            "bitrate_kbps": bitrate_val,
            "audio_sample_rate": audio_sr,
            "audio_channels": audio_ch,
            "audio_channel_layout": audio_layout,
        }
        details.stream_topology = topology

        # Even dimensions check
        if details.width % 2 != 0 or details.height % 2 != 0:
            details.even_dimensions = False
            details.errors.append(f"Dimensions must be even integers for codec compatibility: {details.width}x{details.height}")
        else:
            details.even_dimensions = True

        # Aspect ratio accuracy check
        if expected_width > 0 and expected_height > 0 and details.height > 0:
            exp_ratio = expected_width / expected_height
            act_ratio = details.width / details.height
            if abs(act_ratio - exp_ratio) / exp_ratio > 0.02:
                details.aspect_ratio_accuracy = False
                details.errors.append(f"Aspect ratio geometry mismatch: expected ratio {exp_ratio:.3f}, got {act_ratio:.3f}")
            else:
                details.aspect_ratio_accuracy = True

        # Verify resolution
        if details.width != expected_width or details.height != expected_height:
            details.errors.append(
                f"Resolution mismatch: expected {expected_width}x{expected_height}, got {details.width}x{details.height}"
            )

        # Verify duration
        if abs(details.duration - expected_duration) > duration_tolerance_seconds:
            details.errors.append(
                f"Duration mismatch: expected {expected_duration:.2f}s, got {details.duration:.2f}s (tolerance +/-{duration_tolerance_seconds}s)"
            )

        # Verify video codec
        if expected_video_codec:
            h264_aliases = {"h264", "libx264", "x264", "avc", "avc1", "h264_qsv", "h264_nvenc", "h264_amf"}
            h265_aliases = {"h265", "libx265", "x265", "hevc", "hev1", "hevc_qsv", "hevc_nvenc", "hevc_amf"}
            exp = expected_video_codec.lower().strip()
            act = details.video_codec.lower().strip()
            is_match = (
                exp == act
                or (exp in h264_aliases and act in h264_aliases)
                or (exp in h265_aliases and act in h265_aliases)
                or exp in act
                or act in exp
            )
            if not is_match:
                details.errors.append(
                    f"Video codec mismatch: expected '{expected_video_codec}', got '{details.video_codec}'"
                )

        # Verify audio codec if expected
        if expected_audio_codec and (not details.audio_codec or expected_audio_codec.lower() not in details.audio_codec.lower()):
            details.errors.append(
                f"Audio codec mismatch: expected '{expected_audio_codec}', got '{details.audio_codec or 'none'}'"
            )

        # 3. Decode test: attempt complete bitstream decoding to null-muxer to confirm stream integrity and decodability
        decode_cmd = [
            self.ffmpeg_path,
            "-v", "error",
            "-i", str(file_path),
            "-f", "null",
            "-",
        ]
        try:
            dec_res = subprocess.run(decode_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            if dec_res.returncode == 0:
                details.playable = True
                details.full_decode_success = True
            else:
                details.playable = False
                details.full_decode_success = False
                details.errors.append(f"Bitstream decode test failed: {dec_res.stderr.strip()[:200]}")
        except Exception as exc:
            details.playable = False
            details.full_decode_success = False
            details.errors.append(f"Decode execution failed: {exc}")

        details.is_valid = len(details.errors) == 0 and details.playable
        if details.is_valid:
            logger.info("Export validation PASSED for %s (%dx%d, %.2fs)", file_path.name, details.width, details.height, details.duration)
        else:
            logger.warning("Export validation FAILED for %s: %s", file_path.name, "; ".join(details.errors))

        return details

    def validate_subtitle_sidecar(
        self,
        file_path: Path,
        format_type: str = "srt",
        min_cues: int = 1,
    ) -> ValidationDetails:
        """Thoroughly inspect an SRT or WebVTT sidecar file for syntax, timing monotonicity, and encoding."""
        import re
        details = ValidationDetails()
        if not file_path.exists():
            details.errors.append(f"Subtitle sidecar file does not exist: {file_path}")
            return details

        file_size = file_path.stat().st_size
        details.file_size_bytes = file_size
        if file_size < 10:
            details.errors.append(f"Subtitle sidecar file size ({file_size} bytes) is suspiciously small or empty")
            return details

        try:
            content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            details.errors.append(f"Subtitle sidecar encoding is not valid UTF-8: {exc}")
            return details

        lines = [l.strip() for l in content.split("\n")]
        fmt = format_type.lower()
        cue_count = 0
        timestamp_pattern = re.compile(r"(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})")

        if fmt in ("vtt", "webvtt"):
            if not lines or not lines[0].startswith("WEBVTT"):
                details.errors.append("WebVTT file missing initial 'WEBVTT' header signature")

        for line in lines:
            m = timestamp_pattern.search(line)
            if m:
                cue_count += 1
                st_str, et_str = m.group(1), m.group(2)

                def _to_sec(ts: str) -> float:
                    ts = ts.replace(",", ".")
                    parts = ts.split(":")
                    return float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])

                st_sec = _to_sec(st_str)
                et_sec = _to_sec(et_str)
                if et_sec <= st_sec:
                    details.errors.append(f"Cue end timestamp ({et_str}) must be strictly greater than start ({st_str})")

        if cue_count < min_cues:
            details.errors.append(f"Found {cue_count} valid subtitle cues, expected at least {min_cues}")

        details.is_valid = len(details.errors) == 0
        details.playable = details.is_valid
        return details

    def verify_hardburned_frame_content(
        self,
        video_path: Path,
        sample_timestamp: float = 1.0,
        output_frame_path: Optional[Path] = None,
    ) -> bool:
        """Extract a frame from a hardburned video to confirm decodability and non-empty image content."""
        if not video_path.exists():
            return False

        out_png = output_frame_path or (video_path.parent / f"frame_{sample_timestamp:.2f}.png")
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-ss", f"{sample_timestamp:.3f}",
            "-i", str(video_path),
            "-vframes", "1",
            "-q:v", "2",
            str(out_png),
        ]
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
            if res.returncode == 0 and out_png.exists() and out_png.stat().st_size > 1024:
                return True
        except Exception:
            return False
        return False
