"""Reference Voice Upload, Acoustic Analysis & Auto-Matching Service (ZE-13.4).

Analyzes an uploaded 5–30s reference audio sample locally on CPU using FFmpeg + NumPy
(no GPU or unapproved model downloads):
- RMS loudness, peak dB, dynamic range dB
- Fundamental pitch (F0 Hz) estimate via autocorrelation in human vocal band (75–350 Hz)
- Speaking pace / envelope onset density heuristic
- Suggested delivery style, speaking rate, and TTS gender hint for automatic voice matching

Persisting a real-person reference voice sample strictly requires explicit owner
authorization (`owner_authorized=True` + non-empty `authorization_note`).
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import numpy as np
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.voice_studio.tts_service import TtsVoiceService

ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac"}
MAX_REFERENCE_AUDIO_BYTES = 25 * 1024 * 1024  # 25 MB
MIN_AUDIO_DURATION_SEC = 0.8


class ReferenceVoiceAnalysisResult(BaseModel):
    voice_profile_id: Optional[str] = None
    media_asset_id: Optional[str] = None
    duration_seconds: float
    sample_rate: int
    mean_rms_db: float
    peak_db: float
    dynamic_range_db: float
    estimated_pitch_hz: Optional[float] = None
    pitch_band: Literal["low", "medium", "high", "unknown"] = "unknown"
    estimated_pace_tier: Literal["slow", "moderate", "fast"] = "moderate"
    onset_rate_per_sec: float = 0.0
    recommended_delivery_style: str = "storytelling"
    recommended_speaking_rate: float = 1.0
    recommended_gender_hint: Literal["male", "female", "neutral"] = "neutral"
    reference_sha256: str
    warnings: List[str] = Field(default_factory=list)


class AutoMatchVoiceRequest(BaseModel):
    project_id: str
    presenter_profile_id: Optional[str] = None
    voice_profile_id: Optional[str] = None


class AutoMatchVoiceResponse(BaseModel):
    provider_id: str
    voice_id: str
    delivery_style: str
    speaking_rate: float
    match_reason: str
    used_reference_voice: bool = False
    acoustic_profile: Optional[ReferenceVoiceAnalysisResult] = None


def _decode_to_mono_wav_16k(src_path: Path, dst_wav: Path, ffmpeg_path: str = "") -> None:
    ffmpeg = ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg,
        "-y",
        "-i",
        str(src_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-sample_fmt",
        "s16",
        "-f",
        "wav",
        str(dst_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if proc.returncode != 0 or not dst_wav.is_file() or dst_wav.stat().st_size < 100:
        raise ValidationError(
            f"Could not decode reference audio file: {(proc.stderr or '')[:240]}"
        )


def _estimate_pitch_autocorr(samples: np.ndarray, sr: int) -> Optional[float]:
    """Estimate median voiced fundamental frequency (75–350 Hz) via frame autocorrelation."""
    frame_len = int(sr * 0.04)  # 40 ms window
    hop = int(sr * 0.02)
    min_lag = max(1, int(sr / 350.0))
    max_lag = min(frame_len - 1, int(sr / 75.0))
    if samples.size < frame_len or max_lag <= min_lag:
        return None

    # Ignore quiet/unvoiced frames below 25% of median active energy
    pitches: List[float] = []
    global_rms = float(np.sqrt(np.mean(samples * samples)))
    if global_rms < 1e-4:
        return None
    thresh = max(0.01, global_rms * 0.35)

    for start in range(0, samples.size - frame_len, hop):
        frame = samples[start : start + frame_len]
        rms = float(np.sqrt(np.mean(frame * frame)))
        if rms < thresh:
            continue
        frame = frame - float(np.mean(frame))
        windowed = frame * np.hanning(frame_len)
        corr = np.correlate(windowed, windowed, mode="full")[frame_len - 1 :]
        if corr[0] <= 1e-6:
            continue
        search = corr[min_lag : max_lag + 1]
        best_idx = int(np.argmax(search))
        peak_ratio = float(search[best_idx] / corr[0])
        if peak_ratio >= 0.35:
            lag = min_lag + best_idx
            pitches.append(float(sr) / float(lag))
        if len(pitches) >= 400:
            break

    if not pitches:
        return None
    return round(float(np.median(np.array(pitches))), 1)


def _extract_acoustics_from_wav(wav_path: Path, sha256_hex: str) -> ReferenceVoiceAnalysisResult:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    if sr <= 0 or n_frames <= 0:
        raise ValidationError("Decoded reference audio contains no samples.")

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    duration = float(n_frames) / float(sr)
    if duration < MIN_AUDIO_DURATION_SEC:
        raise ValidationError(
            f"Reference audio is too short ({duration:.2f}s). Provide at least {MIN_AUDIO_DURATION_SEC:.1f}s (5–30s recommended)."
        )

    eps = 1e-7
    rms_all = float(np.sqrt(np.mean(samples * samples)))
    peak_val = float(np.max(np.abs(samples)))
    mean_rms_db = round(20.0 * math.log10(max(eps, rms_all)), 2)
    peak_db = round(20.0 * math.log10(max(eps, peak_val)), 2)

    # Dynamic range from 100 ms energy windows
    win = max(1, int(sr * 0.10))
    block_count = samples.size // win
    if block_count >= 2:
        reshaped = samples[: block_count * win].reshape(block_count, win)
        blk_rms = np.sqrt(np.mean(reshaped * reshaped, axis=1))
        active = blk_rms[blk_rms > max(0.005, rms_all * 0.2)]
        if active.size >= 2:
            p90 = float(np.percentile(active, 90))
            p10 = float(np.percentile(active, 10))
            dyn_range = round(20.0 * math.log10(max(eps, p90) / max(eps, p10)), 2)
        else:
            dyn_range = 0.0
        # Syllable / envelope onset rate heuristic
        env_diff = np.diff(blk_rms)
        onset_thresh = max(0.015, float(np.std(blk_rms)) * 0.65)
        onsets = int(np.sum(env_diff > onset_thresh))
        onset_rate = round(onsets / max(0.1, duration), 2)
    else:
        dyn_range = 0.0
        onset_rate = 0.0

    est_pitch = _estimate_pitch_autocorr(samples, sr)
    if est_pitch is None:
        pitch_band: Literal["low", "medium", "high", "unknown"] = "unknown"
        gender_hint: Literal["male", "female", "neutral"] = "neutral"
    elif est_pitch < 155.0:
        pitch_band = "low"
        gender_hint = "male"
    elif est_pitch <= 205.0:
        pitch_band = "medium"
        gender_hint = "neutral"
    else:
        pitch_band = "high"
        gender_hint = "female"

    if onset_rate >= 2.8:
        pace_tier: Literal["slow", "moderate", "fast"] = "fast"
        rec_rate = 1.12
        rec_delivery = "excited" if dyn_range >= 9.0 else "conversational"
    elif onset_rate <= 1.2:
        pace_tier = "slow"
        rec_rate = 0.90
        rec_delivery = "dramatic" if dyn_range >= 8.0 else "storytelling"
    else:
        pace_tier = "moderate"
        rec_rate = 1.0
        rec_delivery = "storytelling" if dyn_range >= 7.0 else "conversational"

    warnings: List[str] = []
    if duration < 5.0:
        warnings.append("Clip is shorter than 5s; a clean 5–30s sample improves acoustic matching.")
    elif duration > 30.0:
        warnings.append("Clip exceeds 30s; consider trimming to the cleanest 5–30s speech window.")
    if peak_db > -0.3:
        warnings.append("Possible audio clipping detected near 0 dBFS.")
    if mean_rms_db < -32.0:
        warnings.append("Reference clip is very quiet; normalize or record closer to the microphone.")

    return ReferenceVoiceAnalysisResult(
        duration_seconds=round(duration, 3),
        sample_rate=int(sr),
        mean_rms_db=mean_rms_db,
        peak_db=peak_db,
        dynamic_range_db=dyn_range,
        estimated_pitch_hz=est_pitch,
        pitch_band=pitch_band,
        estimated_pace_tier=pace_tier,
        onset_rate_per_sec=onset_rate,
        recommended_delivery_style=rec_delivery,
        recommended_speaking_rate=rec_rate,
        recommended_gender_hint=gender_hint,
        reference_sha256=sha256_hex,
        warnings=warnings,
    )


class ReferenceVoiceService:
    """Handles reference audio validation, acoustic profiling, consent storage, and auto-matching."""

    def __init__(self, settings: Optional[Settings] = None, db_path: Optional[Path] = None):
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.voice_refs_root = self.layout.root / "voice_references"

    def analyze_and_optionally_register(
        self,
        *,
        project_id: str,
        content: bytes,
        filename: str,
        save_profile: bool = False,
        name: Optional[str] = None,
        speaker_label: str = "speaker_0",
        owner_authorized: bool = False,
        authorization_note: str = "",
    ) -> ReferenceVoiceAnalysisResult:
        if not content:
            raise ValidationError("Uploaded reference audio file is empty.")
        if len(content) > MAX_REFERENCE_AUDIO_BYTES:
            raise ValidationError("Reference audio exceeds the 25 MB size limit.")

        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_AUDIO_EXTENSIONS:
            raise ValidationError(
                f"Unsupported audio format '{ext}'. Use WAV, MP3, M4A, FLAC, OGG, or AAC."
            )

        if save_profile and (not owner_authorized or not authorization_note.strip()):
            raise ValidationError(
                "Explicit voice-owner authorization and authorization_note are required before saving a reference voice profile."
            )

        sha256_hex = hashlib.sha256(content).hexdigest()
        with tempfile.TemporaryDirectory(prefix="zez_vref_") as td:
            src_tmp = Path(td) / f"input{ext}"
            wav_tmp = Path(td) / "decoded_16k.wav"
            src_tmp.write_bytes(content)
            _decode_to_mono_wav_16k(src_tmp, wav_tmp, ffmpeg_path=self.settings.ffmpeg_path)
            analysis = _extract_acoustics_from_wav(wav_tmp, sha256_hex)

        if not save_profile:
            return analysis

        clean_name = (name or Path(filename or "Reference Voice").stem).strip() or "Reference Voice"
        vp_id = f"vp_{uuid.uuid4().hex[:12]}"
        asset_id = f"vref_{uuid.uuid4().hex[:10]}"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        with sqlite_session(self.db_path) as conn:
            proj = conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not proj:
                raise NotFoundError(f"Project '{project_id}' not found.")

        ref_dir = self.voice_refs_root / vp_id
        ref_dir.mkdir(parents=True, exist_ok=True)
        dest_audio = (ref_dir / f"ref_{sha256_hex[:12]}{ext}").resolve()
        if not dest_audio.is_relative_to(self.voice_refs_root.resolve()):
            raise ValidationError("Resolved voice reference path escapes managed storage.")
        dest_audio.write_bytes(content)

        analysis.voice_profile_id = vp_id
        analysis.media_asset_id = asset_id
        analysis_path = ref_dir / "analysis.json"
        analysis_path.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")

        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO media_assets (
                    id, project_id, original_filename, storage_path, is_external, media_type,
                    file_size_bytes, duration_seconds, audio_codec,
                    availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 0, 'audio', ?, ?, ?, 'available', 'extracted', ?, 'none', ?, ?)
                """,
                (
                    asset_id,
                    project_id,
                    Path(filename or dest_audio.name).name,
                    str(dest_audio),
                    len(content),
                    analysis.duration_seconds,
                    ext.lstrip("."),
                    json.dumps(
                        {
                            "is_voice_reference": True,
                            "voice_profile_id": vp_id,
                            "sha256": sha256_hex,
                            "acoustic_analysis_path": str(analysis_path),
                        }
                    ),
                    now_iso,
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT INTO voice_profiles (
                    id, project_id, name, speaker_label, owner_authorized,
                    authorization_note, reference_asset_id, created_at
                ) VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                """,
                (
                    vp_id,
                    project_id,
                    clean_name,
                    speaker_label,
                    authorization_note.strip(),
                    asset_id,
                    now_iso,
                ),
            )
            conn.commit()
        return analysis

    def get_profile_analysis(self, voice_profile_id: str) -> ReferenceVoiceAnalysisResult:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT id FROM voice_profiles WHERE id = ?",
                (voice_profile_id,),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Voice profile '{voice_profile_id}' not found.")
        analysis_path = (self.voice_refs_root / voice_profile_id / "analysis.json").resolve()
        if not analysis_path.is_relative_to(self.voice_refs_root.resolve()) or not analysis_path.is_file():
            raise NotFoundError(f"No acoustic analysis found for voice profile '{voice_profile_id}'.")
        return ReferenceVoiceAnalysisResult.model_validate_json(
            analysis_path.read_text(encoding="utf-8")
        )

    def auto_match_tts_voice(
        self,
        req: AutoMatchVoiceRequest,
        tts_service: Optional[TtsVoiceService] = None,
    ) -> AutoMatchVoiceResponse:
        tts = tts_service or TtsVoiceService(settings=self.settings, db_path=self.db_path)
        vp_id = req.voice_profile_id

        # Inherit linked voice profile from presenter profile if not passed explicitly
        if not vp_id and req.presenter_profile_id:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT linked_voice_profile_id FROM presenter_profiles WHERE id = ?",
                    (req.presenter_profile_id,),
                ).fetchone()
                if row and row["linked_voice_profile_id"]:
                    vp_id = str(row["linked_voice_profile_id"])

        acoustic: Optional[ReferenceVoiceAnalysisResult] = None
        if vp_id:
            try:
                acoustic = self.get_profile_analysis(vp_id)
            except NotFoundError:
                acoustic = None

        caps = [c for c in tts.list_capabilities() if c.availability_status == "available_verified"]
        if not caps:
            raise ProcessingError("No verified local TTS provider is available on this system.")

        gender_hint = acoustic.recommended_gender_hint if acoustic else "neutral"
        chosen_cap = caps[0]
        chosen_voice = chosen_cap.voices[0].voice_id if chosen_cap.voices else "default"
        match_reason = f"Default verified local voice ({chosen_cap.provider_id})."

        if gender_hint in {"male", "female"}:
            for cap in caps:
                for v in cap.voices:
                    if v.gender.lower() == gender_hint:
                        chosen_cap = cap
                        chosen_voice = v.voice_id
                        match_reason = (
                            f"Matched '{v.display_name}' ({gender_hint} tone) from reference pitch "
                            f"{acoustic.estimated_pitch_hz} Hz ({acoustic.pitch_band} band)."
                        )
                        break
                else:
                    continue
                break

        return AutoMatchVoiceResponse(
            provider_id=chosen_cap.provider_id,
            voice_id=chosen_voice,
            delivery_style=acoustic.recommended_delivery_style if acoustic else "storytelling",
            speaking_rate=acoustic.recommended_speaking_rate if acoustic else 1.0,
            match_reason=match_reason,
            used_reference_voice=acoustic is not None,
            acoustic_profile=acoustic,
        )
