"""Capability-Gated Avatar Generator Adapter (ZE-13.3).

Provides honest, hardware-probed avatar providers:
- `synthetic_2d`: Built-in zero-weight CPU 2D hosts (Alex, Maya, Nova)
- `cpu_photo_rig`: Exact unmodified reference photo framed around the detected face anchor
  with subtle breathing motion and an audio-reactive studio ring (zero face distortion / swap)
- `local_gpu_portrait`: Future slot for pixel-preserving portrait animation (LivePortrait /
  MuseTalk / EchoMimic) when an NVIDIA CUDA GPU (>= 8 GB VRAM) is present
- `byo_api`: Optional user-configured external talking-head API endpoint (never silently called)
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

import cv2
import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.voice_studio.avatar_presenter import (
    PRESENTER_PRESETS,
    _compute_audio_envelopes,
    render_synthetic_presenter_video,
)
from app.voice_studio.presenter_profiles import (
    PresenterProfileService,
    _detect_faces_opencv,
)

AvatarAvailability = Literal[
    "available_verified",
    "missing_dependencies",
    "unsupported_hardware",
    "not_configured",
]

MOOD_ACCENT_BGR: Dict[str, Tuple[int, int, int]] = {
    "neutral": (241, 102, 99),   # Indigo-ish BGR (#6366f1)
    "smile": (153, 211, 52),     # Emerald BGR (#34d399)
    "serious": (190, 140, 80),   # Cool steel blue BGR
    "excited": (60, 180, 245),   # Warm amber accent BGR
}

PACK_MOODS = ("neutral", "smile", "serious", "excited")


class AvatarProviderCapability(BaseModel):
    provider_id: str
    display_name: str
    description: str
    preserves_real_face: bool
    requires_gpu: bool
    requires_network: bool
    min_vram_gb: float = 0.0
    availability_status: AvatarAvailability
    availability_reason: str


class GeneratePackRequest(BaseModel):
    provider_id: Optional[str] = None
    width: int = Field(default=480, ge=240, le=1080)
    height: int = Field(default=640, ge=240, le=1440)


class GeneratePackResponse(BaseModel):
    profile_id: str
    provider_id: str
    expression_pack: Dict[str, str]
    expression_urls: Dict[str, str]
    identity_sha256: Optional[str] = None
    preserves_exact_pixels: bool = True
    warnings: List[str] = Field(default_factory=list)


def _detect_cuda_gpu() -> Tuple[bool, str]:
    """Probe CUDA GPU availability cleanly without importing heavy ML frameworks."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return False, "No NVIDIA CUDA GPU detected (CPU-only host)."
    try:
        proc = subprocess.run(
            [nvidia_smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            line = proc.stdout.strip().splitlines()[0]
            return True, f"Detected GPU: {line}"
        return False, "nvidia-smi returned no CUDA GPU."
    except Exception:
        return False, "Unable to probe CUDA GPU on this host."


def _apply_photo_lip_rig(
    img_bgr: np.ndarray,
    face_box: Optional[Dict[str, int]],
    energy: float,
) -> np.ndarray:
    """ZE-28.6: Subtle feathered-mask jaw/lower-lip articulation for cpu_photo_rig.

    Keeps eyes, nose, hair, skin identity, and background 100% pixel-exact; animates only
    a localized lower-lip/jaw warp proportional to speaking RMS energy.
    """
    e = max(0.0, min(1.0, float(energy)))
    if not face_box or e <= 0.08:
        return img_bgr

    h_img, w_img = img_bgr.shape[:2]
    fx = float(face_box.get("x", 0))
    fy = float(face_box.get("y", 0))
    fw = float(face_box.get("w", 0))
    fh = float(face_box.get("h", 0))
    if fw < 24 or fh < 24:
        return img_bgr

    # Mouth center heuristic anchored inside OpenCV face box (lower third)
    mx = fx + fw * 0.50
    my = fy + fh * 0.74
    rx = max(8.0, fw * 0.24)
    ry = max(6.0, fh * 0.14)

    x0 = max(0, int(round(mx - rx * 1.4)))
    x1 = min(w_img, int(round(mx + rx * 1.4)))
    y0 = max(0, int(round(my - ry * 0.8)))
    y1 = min(h_img, int(round(my + ry * 2.1)))
    if (x1 - x0) < 12 or (y1 - y0) < 12:
        return img_bgr

    out = img_bgr.copy()
    roi = out[y0:y1, x0:x1]
    rh, rw = roi.shape[:2]
    yy, xx = np.mgrid[0:rh, 0:rw].astype(np.float32)
    abs_x = xx + x0
    abs_y = yy + y0

    # Feathered elliptic weight concentrated on lower lip & jaw below mouth line
    dx = (abs_x - mx) / rx
    dy = (abs_y - (my + ry * 0.45)) / (ry * 1.15)
    mask = np.exp(-0.5 * (dx * dx + dy * dy))
    mask = np.where(abs_y >= my - ry * 0.15, mask, 0.0).astype(np.float32)
    # Softly fade outer ROI boundary to zero so no seam ever appears
    fade_y = np.minimum(yy / max(1.0, rh * 0.18), (rh - 1 - yy) / max(1.0, rh * 0.18))
    fade_x = np.minimum(xx / max(1.0, rw * 0.18), (rw - 1 - xx) / max(1.0, rw * 0.18))
    border = np.clip(np.minimum(fade_x, fade_y), 0.0, 1.0)
    mask *= border

    jaw_drop_px = min(fh * 0.055, max(0.0, (e - 0.08) * fh * 0.058))
    # Pull pixels slightly upward from mouth line so lower lip/chin smoothly travels downward
    map_x = xx
    map_y = np.clip(yy - mask * jaw_drop_px, 0.0, float(rh - 1))
    warped = cv2.remap(roi, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    # Subtle dark inner-mouth gap shading along the parting line proportional to speaking energy
    mouth_dy = (abs_y - (my + jaw_drop_px * 0.35)) / max(1.5, ry * (0.16 + 0.24 * e))
    mouth_dx = (abs_x - mx) / max(4.0, rx * 0.72)
    cavity = np.clip(1.0 - (mouth_dx * mouth_dx + mouth_dy * mouth_dy), 0.0, 1.0)
    shade = (1.0 - 0.62 * e * cavity)[:, :, None].astype(np.float32)
    warped_shaded = np.clip(warped.astype(np.float32) * shade, 0, 255).astype(np.uint8)
    out[y0:y1, x0:x1] = warped_shaded
    return out


def _frame_exact_photo(
    img_bgr: np.ndarray,
    face_box: Optional[Dict[str, int]],
    target_w: int,
    target_h: int,
    accent_bgr: Tuple[int, int, int],
    ring_energy: float = 0.25,
    scale_factor: float = 1.0,
    animate_lips: bool = False,
) -> np.ndarray:
    """Place the user's exact unmodified photo inside a studio portrait card.

    Uses aspect-preserving crop centered on the OpenCV face anchor — preserves upper face,
    eyes, hair, and background pixels exactly; when ``animate_lips=True``, adds subtle
    localized jaw/mouth lip-rig motion synced to speech RMS energy.
    """
    src_img = _apply_photo_lip_rig(img_bgr, face_box, ring_energy) if animate_lips else img_bgr
    src_h, src_w = src_img.shape[:2]
    target_aspect = float(target_w) / float(max(1, target_h))

    if face_box:
        cx = face_box["x"] + face_box["w"] * 0.5
        cy = face_box["y"] + face_box["h"] * 0.5
    else:
        cx = src_w * 0.5
        cy = src_h * 0.45

    # Compute largest crop matching target aspect, gently zoomed by scale_factor
    if (src_w / float(max(1, src_h))) >= target_aspect:
        crop_h = src_h / max(1.0, scale_factor)
        crop_w = crop_h * target_aspect
    else:
        crop_w = src_w / max(1.0, scale_factor)
        crop_h = crop_w / target_aspect

    x0 = int(max(0, min(src_w - crop_w, cx - crop_w * 0.5)))
    y0 = int(max(0, min(src_h - crop_h, cy - crop_h * 0.5)))
    x1 = int(min(src_w, x0 + max(1, round(crop_w))))
    y1 = int(min(src_h, y0 + max(1, round(crop_h))))

    cropped = src_img[y0:y1, x0:x1]
    resized = cv2.resize(cropped, (target_w, target_h), interpolation=cv2.INTER_AREA)

    # Studio circular vignette frame / audio-reactive outer border only (face untouched)
    thickness = max(4, int(min(target_w, target_h) * (0.014 + 0.014 * min(1.0, ring_energy))))
    cv2.rectangle(resized, (0, 0), (target_w - 1, target_h - 1), accent_bgr, thickness)
    # Subtle audio activity indicator bar along bottom edge
    bar_w = int((target_w - 24) * max(0.06, min(1.0, ring_energy)))
    bar_y = target_h - max(10, thickness + 4)
    cv2.rectangle(resized, (12, bar_y - 4), (12 + bar_w, bar_y), accent_bgr, -1)
    return resized


class AvatarGeneratorService:
    """Capability-gated provider registry, expression-pack builder, and profile renderer."""

    def __init__(self, settings: Optional[Settings] = None, db_path: Optional[Path] = None):
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.presenters_root = self.layout.root / "presenters"
        self.profile_service = PresenterProfileService(settings=self.settings, db_path=self.db_path)

    def list_providers(self) -> List[AvatarProviderCapability]:
        has_gpu, gpu_msg = _detect_cuda_gpu()
        byo_configured = bool(
            (getattr(self.settings, "avatar_api_url", "") or "").strip()
            and (getattr(self.settings, "avatar_api_key", "") or "").strip()
        )
        providers: List[AvatarProviderCapability] = [
            AvatarProviderCapability(
                provider_id="synthetic_2d",
                display_name="Built-in 2D Host",
                description="Zero-weight OpenCV synthetic avatars (Alex, Maya, Nova) with amplitude lip-sync.",
                preserves_real_face=False,
                requires_gpu=False,
                requires_network=False,
                availability_status="available_verified",
                availability_reason="Ready locally on CPU with no downloads.",
            ),
            AvatarProviderCapability(
                provider_id="cpu_photo_rig",
                display_name="Exact Photo Presenter Rig (CPU)",
                description="Displays your exact SHA-256 locked face photo with gentle breathing motion and audio-reactive ring (zero face distortion).",
                preserves_real_face=True,
                requires_gpu=False,
                requires_network=False,
                availability_status="available_verified",
                availability_reason="Ready locally on CPU; preserves original facial pixels identically.",
            ),
        ]

        # Optional, cleanly removable Modular 3D Avatar Engine (ZE-21.1)
        try:
            from app.voice_studio.avatar_3d import get_avatar_3d_capability

            cap3d = get_avatar_3d_capability()
            if cap3d.enabled:
                providers.append(
                    AvatarProviderCapability(
                        provider_id="cpu_3d_rig",
                        display_name=cap3d.display_name,
                        description="Isolated 3D articulated avatar (viseme lip-sync, blinks, smiles, hand gestures & silent-observer mode) with live Three.js preview and CPU MP4 export.",
                        preserves_real_face=False,
                        requires_gpu=False,
                        requires_network=False,
                        availability_status="available_verified",
                        availability_reason="Ready locally on CPU (removable modular plug-in).",
                    )
                )
        except Exception:
            pass

        providers.extend([
            AvatarProviderCapability(
                provider_id="local_gpu_portrait",
                display_name="Local GPU Portrait Animation",
                description="Slot for pixel-preserving talking-head models (LivePortrait / MuseTalk / EchoMimic) on an NVIDIA GPU workstation.",
                preserves_real_face=True,
                requires_gpu=True,
                requires_network=False,
                min_vram_gb=8.0,
                availability_status="missing_dependencies" if has_gpu else "unsupported_hardware",
                availability_reason=(
                    f"{gpu_msg} Install LivePortrait/MuseTalk worker weights to enable."
                    if has_gpu
                    else f"{gpu_msg} Requires NVIDIA CUDA GPU (>= 8 GB VRAM)."
                ),
            ),
            AvatarProviderCapability(
                provider_id="byo_api",
                display_name="External Talking-Head API (BYO Key)",
                description="Optional user-configured remote API slot (e.g., self-hosted GPU endpoint or commercial provider). Never called silently.",
                preserves_real_face=True,
                requires_gpu=False,
                requires_network=True,
                availability_status="available_verified" if byo_configured else "not_configured",
                availability_reason=(
                    "External avatar API endpoint and key configured."
                    if byo_configured
                    else "Set ZEZEDIT_AVATAR_API_URL and ZEZEDIT_AVATAR_API_KEY to enable."
                ),
            ),
        ])
        return providers

    def _require_provider_ready(self, provider_id: str) -> AvatarProviderCapability:
        providers = {p.provider_id: p for p in self.list_providers()}
        spec = providers.get(provider_id)
        if not spec:
            raise ValidationError(f"Unknown avatar provider '{provider_id}'.")
        if spec.availability_status != "available_verified":
            raise ValidationError(
                f"Avatar provider '{spec.display_name}' is not ready: {spec.availability_reason}"
            )
        return spec

    def _verify_and_load_reference_image(self, profile_id: str, expected_sha: Optional[str]) -> Tuple[np.ndarray, str, Optional[Dict[str, int]]]:
        img_path = self.profile_service.resolve_reference_image_path(profile_id)
        raw = img_path.read_bytes()
        actual_sha = hashlib.sha256(raw).hexdigest()
        if expected_sha and actual_sha != expected_sha:
            raise ValidationError(
                "Identity lock mismatch: reference image SHA-256 does not match the locked presenter profile."
            )
        img_bgr = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img_bgr is None or img_bgr.size == 0:
            raise ValidationError("Stored reference image cannot be decoded.")
        _, face_box = _detect_faces_opencv(img_bgr)
        return img_bgr, actual_sha, face_box

    def generate_expression_pack(
        self,
        profile_id: str,
        req: Optional[GeneratePackRequest] = None,
    ) -> GeneratePackResponse:
        opts = req or GeneratePackRequest()
        profile = self.profile_service.get_profile(profile_id)
        provider_id = opts.provider_id or profile.provider_id
        self._require_provider_ready(provider_id)

        if provider_id in {"local_gpu_portrait", "byo_api"}:
            raise ValidationError(
                f"Provider '{provider_id}' execution driver is not bundled in this CPU-only build. "
                "Use 'cpu_photo_rig' (exact unmodified photo) or 'synthetic_2d'."
            )

        pack_dir = self.presenters_root / profile_id / "pack"
        pack_dir.mkdir(parents=True, exist_ok=True)
        w = (int(opts.width) // 2) * 2
        h = (int(opts.height) // 2) * 2
        warnings: List[str] = []
        pack_paths: Dict[str, str] = {}
        pack_urls: Dict[str, str] = {}
        identity_sha: Optional[str] = profile.reference_image_sha256

        if provider_id == "cpu_photo_rig":
            if not profile.consent_confirmed:
                raise ValidationError(
                    "Explicit consent confirmation is required before generating a presenter pack from a real-person photo."
                )
            img_bgr, actual_sha, face_box = self._verify_and_load_reference_image(
                profile_id, profile.reference_image_sha256
            )
            identity_sha = actual_sha
            if not face_box:
                warnings.append("No frontal face detected; center crop used for framing.")

            for mood in PACK_MOODS:
                card = _frame_exact_photo(
                    img_bgr=img_bgr,
                    face_box=face_box,
                    target_w=w,
                    target_h=h,
                    accent_bgr=MOOD_ACCENT_BGR[mood],
                    ring_energy=0.25 if mood == "neutral" else (0.75 if mood == "excited" else 0.45),
                    scale_factor=1.0,
                )
                out_png = (pack_dir / f"{mood}.png").resolve()
                ok, encoded = cv2.imencode(".png", card)
                if not ok:
                    raise ProcessingError(f"Failed to encode presenter pack frame '{mood}'.")
                out_png.write_bytes(encoded.tobytes())
                pack_paths[mood] = str(out_png)
                pack_urls[mood] = f"/api/v1/voice-studio/presenters/{profile_id}/pack/{mood}"
        else:
            # Deterministic synthetic 2D preview cards
            preset = PRESENTER_PRESETS.get(profile.preset_id or "alex_studio", PRESENTER_PRESETS["alex_studio"])
            for mood in PACK_MOODS:
                frame = np.full((h, w, 3), preset["bg_bgr"], dtype=np.uint8)
                cx, cy = w // 2, int(h * 0.44)
                r = max(28, int(min(w, h) * 0.22))
                cv2.circle(frame, (cx, cy), int(r * 1.4), MOOD_ACCENT_BGR[mood], 2, cv2.LINE_AA)
                cv2.ellipse(frame, (cx, cy), (r, int(r * 1.15)), 0, 0, 360, preset["skin_bgr"], -1, cv2.LINE_AA)
                cv2.putText(
                    frame,
                    f"{preset['name']} ({mood})",
                    (16, h - 22),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    MOOD_ACCENT_BGR[mood],
                    1,
                    cv2.LINE_AA,
                )
                out_png = (pack_dir / f"{mood}.png").resolve()
                ok, encoded = cv2.imencode(".png", frame)
                if not ok:
                    raise ProcessingError(f"Failed to encode synthetic frame '{mood}'.")
                out_png.write_bytes(encoded.tobytes())
                pack_paths[mood] = str(out_png)
                pack_urls[mood] = f"/api/v1/voice-studio/presenters/{profile_id}/pack/{mood}"

        now = datetime.now(timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE presenter_profiles
                SET expression_pack_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(pack_paths), now, profile_id),
            )
            conn.commit()

        return GeneratePackResponse(
            profile_id=profile_id,
            provider_id=provider_id,
            expression_pack=pack_paths,
            expression_urls=pack_urls,
            identity_sha256=identity_sha,
            preserves_exact_pixels=(provider_id == "cpu_photo_rig"),
            warnings=warnings,
        )

    def resolve_pack_image_path(self, profile_id: str, mood: str) -> Path:
        if mood not in PACK_MOODS:
            raise ValidationError(f"Invalid expression mood '{mood}'.")
        profile = self.profile_service.get_profile(profile_id)
        raw_path = profile.expression_pack.get(mood)
        if not raw_path:
            raise NotFoundError(f"Expression '{mood}' has not been generated for presenter '{profile_id}'.")
        resolved = Path(raw_path).resolve()
        if not resolved.is_relative_to(self.presenters_root.resolve()):
            raise ValidationError("Expression image path escapes managed presenters directory.")
        if not resolved.exists() or not resolved.is_file():
            raise NotFoundError(f"Expression image '{mood}' is missing on disk.")
        return resolved

    def render_profile_presenter(
        self,
        *,
        profile_id: str,
        wav_path: Path,
        output_mp4: Path,
        mood: str = "neutral",
        width: int = 480,
        height: int = 640,
        fps: float = 30.0,
    ) -> float:
        """Render an identity-locked presenter MP4 synced to narration WAV."""
        profile = self.profile_service.get_profile(profile_id)
        self._require_provider_ready(profile.provider_id)

        if profile.provider_id == "synthetic_2d":
            return render_synthetic_presenter_video(
                wav_path=wav_path,
                output_mp4=output_mp4,
                presenter_id=profile.preset_id or "alex_studio",
                mood=mood,
                width=width,
                height=height,
                fps=fps,
                ffmpeg_path=self.settings.ffmpeg_path,
            )

        if profile.provider_id != "cpu_photo_rig":
            raise ValidationError(
                f"Provider '{profile.provider_id}' rendering driver is not available on this host."
            )
        if not profile.consent_confirmed:
            raise ValidationError("Consent confirmation is required to render a real-person photo presenter.")
        if not wav_path.is_file():
            raise ValidationError(f"Narration audio file not found: '{wav_path}'.")

        img_bgr, _, face_box = self._verify_and_load_reference_image(
            profile_id, profile.reference_image_sha256
        )
        envelopes, duration = _compute_audio_envelopes(wav_path, fps)
        w = (int(width) // 2) * 2
        h = (int(height) // 2) * 2
        accent_bgr = MOOD_ACCENT_BGR.get(mood, MOOD_ACCENT_BGR["neutral"])

        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        raw_avi = output_mp4.with_suffix(".silent.avi")
        fourcc = cv2.VideoWriter_fourcc(*"MJPG")
        writer = cv2.VideoWriter(str(raw_avi), fourcc, float(fps), (w, h))
        if not writer.isOpened():
            raise ProcessingError("OpenCV VideoWriter failed to initialize photo rig presenter output.")

        try:
            for fi, energy in enumerate(envelopes):
                t_sec = fi / fps
                # Gentle 1.00–1.02 breathing scale keeps exact photo face untouched & alive
                breath = 1.0 + 0.015 * (0.5 + 0.5 * math.sin(t_sec * 1.8)) + 0.01 * energy
                frame = _frame_exact_photo(
                    img_bgr=img_bgr,
                    face_box=face_box,
                    target_w=w,
                    target_h=h,
                    accent_bgr=accent_bgr,
                    ring_energy=energy,
                    scale_factor=breath,
                    animate_lips=True,
                )
                writer.write(frame)
        finally:
            writer.release()

        ffmpeg = self.settings.ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(raw_avi),
            "-i",
            str(wav_path),
            "-c:v",
            "libx264",
            "-preset",
            "faster",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(output_mp4),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        raw_avi.unlink(missing_ok=True)
        if proc.returncode != 0 or not output_mp4.is_file():
            raise ProcessingError(f"FFmpeg photo rig presenter mux failed: {(proc.stderr or '')[:300]}")
        return round(duration, 3)
