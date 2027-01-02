"""Public service entry points for the isolated Modular 3D Avatar Engine (ZE-21.1)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.voice_studio.avatar_3d.renderer_cpu3d import (
    AVATAR_3D_PRESETS,
    _make_background,
    render_3d_avatar_frame,
)
from app.voice_studio.avatar_3d.viseme_timeline import (
    compute_viseme_and_gesture_timeline,
)


class Avatar3DCapability(BaseModel):
    enabled: bool = True
    provider_id: str = "cpu_3d_rig"
    display_name: str = "Modular 3D Avatar Engine"
    removable_module: bool = True
    webgl_preview_ready: bool = True
    offline_cpu_render_ready: bool = True
    supports_visemes: bool = True
    supports_hand_gestures: bool = True
    supports_silent_observer: bool = True
    presets_count: int = len(AVATAR_3D_PRESETS)


class Avatar3DRenderRequest(BaseModel):
    project_id: str
    audio_path: str
    preset_id: str = "neo_3d"
    mood: str = "neutral"  # "neutral" | "smile" | "serious" | "excited"
    silent_observer: bool = False
    width: int = Field(default=320, ge=96, le=1080)
    height: int = Field(default=320, ge=96, le=1080)
    fps: float = Field(default=24.0, ge=15.0, le=60.0)
    output_path: Optional[str] = None


class Avatar3DRenderResult(BaseModel):
    video_path: str
    duration_seconds: float
    frame_count: int
    width: int
    height: int
    preset_id: str
    silent_observer: bool
    provider_id: str = "cpu_3d_rig"


def get_avatar_3d_capability() -> Avatar3DCapability:
    return Avatar3DCapability()


def list_3d_presets() -> List[Dict[str, Any]]:
    return [
        {
            "preset_id": k,
            "name": v["name"],
            "role": v["role"],
            "gender": v["gender"],
            "default_kokoro_voice": v["default_kokoro_voice"],
            "is_3d": True,
        }
        for k, v in AVATAR_3D_PRESETS.items()
    ]


def _assert_contained_path(path_obj: Path, allowed_roots: List[Path], label: str) -> Path:
    """Reject path-traversal or arbitrary host paths outside managed storage/temp roots."""
    resolved = path_obj.resolve()
    for root in allowed_roots:
        try:
            if resolved.is_relative_to(root.resolve()):
                return resolved
        except (ValueError, OSError):
            continue
    raise ValidationError(f"{label} escapes allowed managed storage/temp directories: {path_obj.name}")


def render_3d_avatar_video(
    req: Avatar3DRenderRequest,
    settings: Optional[Settings] = None,
) -> Avatar3DRenderResult:
    """Render an H.264/AAC MP4 of an articulated 3D avatar synced to audio (or silent observer)."""
    cfg = settings or get_settings()
    allowed_roots = [Path(cfg.storage_root).resolve(), Path(tempfile.gettempdir()).resolve()]
    raw_wav = Path(req.audio_path)
    if ".." in raw_wav.parts:
        raise ValidationError("Audio file path cannot contain parent traversal ('..').")
    wav_path = _assert_contained_path(raw_wav, allowed_roots, "audio_path")
    if not wav_path.is_file():
        raise ValidationError(f"Audio file not found: {wav_path}")

    ffmpeg = shutil.which(cfg.ffmpeg_path) or cfg.ffmpeg_path
    if not Path(ffmpeg).is_file() and not shutil.which(ffmpeg):
        raise ProcessingError("FFmpeg is required to encode 3D avatar videos.")

    # Even dimensions required by yuv420p
    w = req.width if req.width % 2 == 0 else req.width - 1
    h = req.height if req.height % 2 == 0 else req.height - 1

    states, dur = compute_viseme_and_gesture_timeline(
        wav_path=wav_path,
        fps=req.fps,
        mood=req.mood,
        silent_observer=req.silent_observer,
    )

    if req.output_path:
        raw_out = Path(req.output_path)
        if ".." in raw_out.parts:
            raise ValidationError("Output path cannot contain parent traversal ('..').")
        out_path = _assert_contained_path(raw_out, allowed_roots, "output_path")
        out_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        layout = StorageLayout.from_root(cfg.storage_root)
        out_dir = layout.media / req.project_id / "_presenter"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = _assert_contained_path(out_dir / f"avatar3d_{uuid.uuid4().hex[:10]}.mp4", allowed_roots, "output_path")

    preset = AVATAR_3D_PRESETS.get(req.preset_id, AVATAR_3D_PRESETS["neo_3d"])
    base_bg = _make_background(w, h, preset["bg_top_bgr"], preset["bg_bot_bgr"], preset["accent_bgr"])

    cmd = [
        ffmpeg,
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{w}x{h}",
        "-r", f"{req.fps:.2f}",
        "-i", "-",
        "-i", str(wav_path),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        str(out_path),
    ]
    stderr_file = tempfile.TemporaryFile()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=stderr_file,
    )
    assert proc.stdin is not None
    try:
        for st in states:
            frame = render_3d_avatar_frame(
                st,
                width=w,
                height=h,
                preset_id=req.preset_id,
                base_bg=base_bg,
                silent_observer=req.silent_observer,
            )
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        rc = proc.wait(timeout=120)
        stderr_file.seek(0)
        stderr = stderr_file.read().decode("utf-8", errors="replace")
        if rc != 0 or not out_path.is_file():
            raise ProcessingError(f"3D avatar FFmpeg encode failed (rc={rc}): {stderr[-300:]}")
    except Exception:
        if proc.poll() is None:
            proc.kill()
        raise
    finally:
        stderr_file.close()

    return Avatar3DRenderResult(
        video_path=str(out_path),
        duration_seconds=round(dur, 3),
        frame_count=len(states),
        width=w,
        height=h,
        preset_id=req.preset_id,
        silent_observer=req.silent_observer,
    )
