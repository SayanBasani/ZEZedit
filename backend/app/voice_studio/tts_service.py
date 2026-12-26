"""Modular Natural AI Voice (TTS) & Script Generation Service (ZE-7.1).

Supports:
- Windows built-in System.Speech (SAPI + SSML prosody/rate/breaks/pronunciation) zero-download local synthesis
- FFmpeg libflite cross-platform offline fallback
- Capability-gated adapters for neural TTS (`edge-tts` and `kokoro-onnx` on existing onnxruntime)
  reported honestly without silently installing packages or downloading unapproved weights.
"""

from __future__ import annotations

import html
import importlib.util
import json
import logging
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
import wave
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ProcessingError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.media_probe import probe_media_file

logger = logging.getLogger("zezedit.voice_studio.tts")

DELIVERY_STYLE_PROSODY: Dict[str, Tuple[float, str]] = {
    # delivery_style -> (default_rate_multiplier, pitch_hint)
    "conversational": (1.0, "default"),
    "dramatic": (0.88, "-4%"),
    "excited": (1.14, "+6%"),
    "emotional": (0.86, "-5%"),
    "serious": (0.92, "-6%"),
    "humorous": (1.08, "+4%"),
    "storytelling": (0.94, "-2%"),
    "documentary": (0.96, "-3%"),
}


class TtsVoiceInfo(BaseModel):
    voice_id: str
    display_name: str
    language: str = "en-US"
    gender: str = "neutral"
    provider_id: str


class TtsProviderCapability(BaseModel):
    provider_id: str
    display_name: str
    quality_tier: str  # "neural" | "standard_desktop" | "basic_offline"
    requires_network: bool = False
    estimated_download_mb: float = 0.0
    license_name: str
    availability_status: str  # "available_verified" | "missing_dependencies" | "missing_weights"
    availability_reason: str
    voices: List[TtsVoiceInfo] = Field(default_factory=list)


class ScriptGenerateRequest(BaseModel):
    project_id: str
    media_asset_id: Optional[str] = None
    topic: Optional[str] = None
    rough_idea: Optional[str] = None
    scene_summaries: List[str] = Field(default_factory=list)
    delivery_style: str = "storytelling"
    target_duration_sec: float = Field(default=30.0, ge=5.0, le=90.0)
    language: str = "en"
    audience: str = "general"


class ScriptGenerateResponse(BaseModel):
    script: str
    word_count: int
    estimated_duration_seconds: float
    used_ollama: bool = False
    delivery_style: str


class TtsSynthesizeRequest(BaseModel):
    project_id: str
    text: str = Field(min_length=2, max_length=5000)
    provider_id: Optional[str] = None  # None = best locally available
    voice_id: Optional[str] = None
    delivery_style: str = "storytelling"
    speaking_rate: float = Field(default=1.0, ge=0.5, le=1.8)
    pronunciation_map: Dict[str, str] = Field(default_factory=dict)
    register_asset: bool = True
    title: Optional[str] = None


class TtsSynthesizeResponse(BaseModel):
    media_asset_id: Optional[str] = None
    file_path: str
    duration_seconds: float
    provider_used: str
    voice_used: str
    quality_tier: str
    sample_rate: int = 22050


def _apply_pronunciation(text: str, pron_map: Dict[str, str]) -> str:
    out = text
    for term, phonetic in (pron_map or {}).items():
        if term and phonetic:
            out = re.sub(re.escape(term), phonetic, out, flags=re.IGNORECASE)
    return out


def _convert_pause_tags_to_ssml(text: str) -> str:
    """Convert `[pause 400ms]` or `[pause 1s]` markers into valid SSML `<break>` tags cleanly."""
    escaped = html.escape(text, quote=False)

    def _repl_ms(match: re.Match[str]) -> str:
        val = int(match.group(1))
        val = max(50, min(4000, val))
        return f'<break time="{val}ms"/>'

    def _repl_s(match: re.Match[str]) -> str:
        sec = float(match.group(1))
        ms = max(50, min(4000, int(round(sec * 1000.0))))
        return f'<break time="{ms}ms"/>'

    escaped = re.sub(r"\[pause\s+(\d+)\s*ms\]", _repl_ms, escaped, flags=re.IGNORECASE)
    escaped = re.sub(r"\[pause\s+(\d+(?:\.\d+)?)\s*s\]", _repl_s, escaped, flags=re.IGNORECASE)
    # Natural breath pauses at ellipses or double newlines
    escaped = escaped.replace("\n\n", '<break time="450ms"/> ')
    escaped = escaped.replace("...", '<break time="280ms"/> ')
    return escaped


def _strip_ssml_for_plain(text: str) -> str:
    cleaned = re.sub(r"\[pause\s+[^\]]+\]", ", ", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


class BaseTtsProvider(ABC):
    provider_id: str
    display_name: str
    quality_tier: str
    requires_network: bool = False
    estimated_download_mb: float = 0.0
    license_name: str = "Builtin"

    @abstractmethod
    def detect(self) -> TtsProviderCapability:
        """Probe provider readiness honestly without side effects."""

    @abstractmethod
    def synthesize(
        self,
        *,
        text: str,
        output_wav: Path,
        voice_id: Optional[str],
        speaking_rate: float,
        delivery_style: str,
        pronunciation_map: Dict[str, str],
    ) -> Tuple[str, int]:
        """Synthesize spoken audio WAV and return (voice_used, sample_rate)."""


class WindowsSapiTtsProvider(BaseTtsProvider):
    provider_id = "windows_sapi"
    display_name = "Windows Built-in Speech (SAPI + SSML)"
    quality_tier = "standard_desktop"
    requires_network = False
    estimated_download_mb = 0.0
    license_name = "Windows Built-in"

    def _powershell(self) -> Optional[str]:
        return shutil.which("powershell.exe") or shutil.which("powershell")

    def _probe_voices(self) -> List[TtsVoiceInfo]:
        if sys.platform != "win32":
            return []
        ps = self._powershell()
        if not ps:
            return []
        cmd = [
            ps,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "Add-Type -AssemblyName System.Speech; "
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
            "ForEach-Object { $v = $_.VoiceInfo; Write-Output ($v.Name + '|' + $v.Culture.Name + '|' + $v.Gender) }",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=8, check=False)
            if proc.returncode != 0:
                return []
            voices: List[TtsVoiceInfo] = []
            for line in (proc.stdout or "").splitlines():
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 3 and parts[0]:
                    voices.append(
                        TtsVoiceInfo(
                            voice_id=parts[0],
                            display_name=parts[0],
                            language=parts[1] or "en-US",
                            gender=parts[2].lower() or "neutral",
                            provider_id=self.provider_id,
                        )
                    )
            return voices
        except Exception:
            return []

    def detect(self) -> TtsProviderCapability:
        voices = self._probe_voices()
        if voices:
            return TtsProviderCapability(
                provider_id=self.provider_id,
                display_name=self.display_name,
                quality_tier=self.quality_tier,
                requires_network=False,
                estimated_download_mb=0.0,
                license_name=self.license_name,
                availability_status="available_verified",
                availability_reason=f"{len(voices)} local Windows voice(s) ready with SSML rate, pauses, and pronunciation support.",
                voices=voices,
            )
        return TtsProviderCapability(
            provider_id=self.provider_id,
            display_name=self.display_name,
            quality_tier=self.quality_tier,
            requires_network=False,
            estimated_download_mb=0.0,
            license_name=self.license_name,
            availability_status="missing_dependencies",
            availability_reason="Windows System.Speech voices unavailable on this OS.",
            voices=[],
        )

    def synthesize(
        self,
        *,
        text: str,
        output_wav: Path,
        voice_id: Optional[str],
        speaking_rate: float,
        delivery_style: str,
        pronunciation_map: Dict[str, str],
    ) -> Tuple[str, int]:
        ps = self._powershell()
        if not ps:
            raise ProcessingError("PowerShell is required for Windows SAPI speech synthesis.")

        output_wav.parent.mkdir(parents=True, exist_ok=True)
        prepped_text = _apply_pronunciation(text, pronunciation_map)
        style_rate, pitch_hint = DELIVERY_STYLE_PROSODY.get(delivery_style.lower(), (1.0, "default"))
        eff_rate = max(0.5, min(1.8, speaking_rate * style_rate))
        rate_pct = int(round((eff_rate - 1.0) * 100.0))
        rate_attr = f"{rate_pct:+d}%"

        ssml_body = _convert_pause_tags_to_ssml(prepped_text)
        voice_tag_open = f'<voice name="{html.escape(voice_id)}">' if voice_id else ""
        voice_tag_close = "</voice>" if voice_id else ""
        pitch_attr = f' pitch="{pitch_hint}"' if pitch_hint != "default" else ""
        ssml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
            f"{voice_tag_open}"
            f'<prosody rate="{rate_attr}"{pitch_attr}>{ssml_body}</prosody>'
            f"{voice_tag_close}"
            "</speak>"
        )

        ssml_path = output_wav.with_suffix(".ssml")
        ssml_path.write_text(ssml, encoding="utf-8")
        try:
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.SetOutputToWaveFile('{str(output_wav).replace("'", "''")}'); "
                f"$xml = Get-Content -Raw -Encoding UTF8 '{str(ssml_path).replace("'", "''")}'; "
                "$s.SpeakSsml($xml); "
                "$v = $s.Voice.Name; $s.Dispose(); Write-Output $v"
            )
            proc = subprocess.run(
                [ps, "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode != 0 or not output_wav.is_file() or output_wav.stat().st_size < 100:
                raise ProcessingError(f"Windows SAPI TTS failed: {(proc.stderr or proc.stdout or '')[:300]}")
            used_voice = (proc.stdout or "").strip().splitlines()[-1] if (proc.stdout or "").strip() else (voice_id or "Microsoft David Desktop")
            with wave.open(str(output_wav), "rb") as wf:
                sr = int(wf.getframerate())
            return used_voice, sr
        finally:
            ssml_path.unlink(missing_ok=True)


class FfmpegFliteTtsProvider(BaseTtsProvider):
    provider_id = "ffmpeg_flite"
    display_name = "FFmpeg Flite (Offline Basic Fallback)"
    quality_tier = "basic_offline"
    requires_network = False
    estimated_download_mb = 0.0
    license_name = "BSD-style (Flite)"

    def __init__(self, ffmpeg_path: str = "") -> None:
        self.ffmpeg_path = ffmpeg_path or shutil.which("ffmpeg") or "ffmpeg"

    def detect(self) -> TtsProviderCapability:
        try:
            proc = subprocess.run([self.ffmpeg_path, "-filters"], capture_output=True, text=True, timeout=5, check=False)
            ok = "flite" in (proc.stdout or "")
        except Exception:
            ok = False
        return TtsProviderCapability(
            provider_id=self.provider_id,
            display_name=self.display_name,
            quality_tier=self.quality_tier,
            requires_network=False,
            estimated_download_mb=0.0,
            license_name=self.license_name,
            availability_status="available_verified" if ok else "missing_dependencies",
            availability_reason=(
                "FFmpeg libflite filter ready for emergency offline synthesis (basic synthetic quality)."
                if ok
                else "FFmpeg libflite filter unavailable."
            ),
            voices=[
                TtsVoiceInfo(voice_id=v, display_name=f"Flite {v}", language="en-US", gender="neutral", provider_id=self.provider_id)
                for v in ("kal16", "slt", "rms", "awb")
            ] if ok else [],
        )

    def synthesize(
        self,
        *,
        text: str,
        output_wav: Path,
        voice_id: Optional[str],
        speaking_rate: float,
        delivery_style: str,
        pronunciation_map: Dict[str, str],
    ) -> Tuple[str, int]:
        output_wav.parent.mkdir(parents=True, exist_ok=True)
        plain = _strip_ssml_for_plain(_apply_pronunciation(text, pronunciation_map))
        voice = voice_id if voice_id in {"kal16", "kal", "slt", "rms", "awb"} else "slt"
        safe_txt = plain.replace("'", "").replace(":", " ").replace("\\", " ")
        style_rate, _ = DELIVERY_STYLE_PROSODY.get(delivery_style.lower(), (1.0, "default"))
        tempo = max(0.5, min(1.8, speaking_rate * style_rate))
        af = f"atempo={tempo:.3f}" if abs(tempo - 1.0) > 0.02 else "anull"
        cmd = [
            self.ffmpeg_path,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"flite=text='{safe_txt}':voice={voice}",
            "-af",
            af,
            "-ar",
            "22050",
            "-ac",
            "1",
            str(output_wav),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != 0 or not output_wav.is_file():
            raise ProcessingError(f"FFmpeg flite TTS failed: {(proc.stderr or '')[:300]}")
        return voice, 22050


class EdgeTtsSlotProvider(BaseTtsProvider):
    provider_id = "edge_tts"
    display_name = "Edge Neural TTS (Optional Package)"
    quality_tier = "neural"
    requires_network = True
    estimated_download_mb = 0.0
    license_name = "LGPL-3.0 (edge-tts)"

    def detect(self) -> TtsProviderCapability:
        installed = importlib.util.find_spec("edge_tts") is not None
        return TtsProviderCapability(
            provider_id=self.provider_id,
            display_name=self.display_name,
            quality_tier=self.quality_tier,
            requires_network=True,
            estimated_download_mb=0.0,
            license_name=self.license_name,
            availability_status="available_verified" if installed else "missing_dependencies",
            availability_reason=(
                "edge-tts Python package available."
                if installed
                else "Optional package 'edge-tts' is not installed (no unauthorized auto-install performed)."
            ),
            voices=[
                TtsVoiceInfo(voice_id="en-US-AndrewMultilingualNeural", display_name="Andrew Neural", language="en-US", gender="male", provider_id=self.provider_id),
                TtsVoiceInfo(voice_id="en-US-JennyNeural", display_name="Jenny Neural", language="en-US", gender="female", provider_id=self.provider_id),
            ],
        )

    def synthesize(self, **kwargs) -> Tuple[str, int]:
        if importlib.util.find_spec("edge_tts") is None:
            raise ValidationError("Optional 'edge-tts' package is not installed; use 'windows_sapi' or install with approval.")
        import asyncio
        import edge_tts

        text = _strip_ssml_for_plain(_apply_pronunciation(kwargs["text"], kwargs.get("pronunciation_map") or {}))
        voice = kwargs.get("voice_id") or "en-US-AndrewMultilingualNeural"
        pct = int(round((float(kwargs.get("speaking_rate", 1.0)) - 1.0) * 100.0))
        rate_str = f"{pct:+d}%"
        tmp_mp3 = Path(kwargs["output_wav"]).with_suffix(".edge.mp3")

        async def _run():
            comm = edge_tts.Communicate(text, voice, rate=rate_str)
            await comm.save(str(tmp_mp3))

        asyncio.run(_run())
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        proc = subprocess.run([ffmpeg, "-y", "-i", str(tmp_mp3), "-ar", "22050", "-ac", "1", str(kwargs["output_wav"])], capture_output=True, text=True, timeout=60)
        tmp_mp3.unlink(missing_ok=True)
        if proc.returncode != 0:
            raise ProcessingError(f"Failed converting edge-tts output: {proc.stderr[:200]}")
        return voice, 22050


class KokoroOnnxSlotProvider(BaseTtsProvider):
    provider_id = "kokoro_onnx"
    display_name = "Kokoro ONNX Local Neural TTS (Optional Weights)"
    quality_tier = "neural"
    requires_network = False
    estimated_download_mb = 310.0
    license_name = "Apache-2.0"

    def __init__(self, settings: Settings) -> None:
        self.weights_dir = settings.storage_root / "models" / "tts" / "kokoro"

    def detect(self) -> TtsProviderCapability:
        pkg_ok = importlib.util.find_spec("kokoro_onnx") is not None
        weights_ok = (self.weights_dir / "kokoro-v1.0.onnx").is_file() and (self.weights_dir / "voices-v1.0.bin").is_file()
        if not pkg_ok:
            st = "missing_dependencies"
            rsn = "Optional package 'kokoro_onnx' is not installed (runs on CPU onnxruntime once approved)."
        elif not weights_ok:
            st = "missing_weights"
            rsn = f"Requires ~310 MB Kokoro ONNX weights in '{self.weights_dir}' (explicit download approval required)."
        else:
            st = "available_verified"
            rsn = "Offline CPU neural TTS ready."
        return TtsProviderCapability(
            provider_id=self.provider_id,
            display_name=self.display_name,
            quality_tier=self.quality_tier,
            requires_network=False,
            estimated_download_mb=self.estimated_download_mb,
            license_name=self.license_name,
            availability_status=st,
            availability_reason=rsn,
            voices=[],
        )

    def synthesize(self, **kwargs) -> Tuple[str, int]:
        cap = self.detect()
        if cap.availability_status != "available_verified":
            raise ValidationError(cap.availability_reason)
        from kokoro_onnx import Kokoro

        kokoro = Kokoro(str(self.weights_dir / "kokoro-v1.0.onnx"), str(self.weights_dir / "voices-v1.0.bin"))
        plain = _strip_ssml_for_plain(_apply_pronunciation(kwargs["text"], kwargs.get("pronunciation_map") or {}))
        voice = kwargs.get("voice_id") or "af_heart"
        samples, sr = kokoro.create(plain, voice=voice, speed=float(kwargs.get("speaking_rate", 1.0)))
        import numpy as np

        pcm = (np.clip(samples, -0.98, 0.98) * 32767.0).astype(np.int16)
        Path(kwargs["output_wav"]).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(kwargs["output_wav"]), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sr))
            wf.writeframes(pcm.tobytes())
        return voice, int(sr)


class ByoVoiceCloneSlotProvider(BaseTtsProvider):
    """Capability-gated BYO cloud / self-hosted voice-cloning endpoint slot (ZE-13.4).

    Honest guard: reports `not_configured` until both ZEZEDIT_VOICE_CLONE_API_URL
    and ZEZEDIT_VOICE_CLONE_API_KEY are configured. Never silently calls external APIs
    or fakes voice cloning.
    """

    provider_id = "byo_voice_clone"
    display_name = "Reference Voice Cloning API (BYO Key)"
    quality_tier = "neural"
    requires_network = True
    estimated_download_mb = 0.0
    license_name = "User-Configured API"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def detect(self) -> TtsProviderCapability:
        configured = bool(
            (getattr(self.settings, "voice_clone_api_url", "") or "").strip()
            and (getattr(self.settings, "voice_clone_api_key", "") or "").strip()
        )
        return TtsProviderCapability(
            provider_id=self.provider_id,
            display_name=self.display_name,
            quality_tier=self.quality_tier,
            requires_network=True,
            estimated_download_mb=0.0,
            license_name=self.license_name,
            availability_status="available_verified" if configured else "not_configured",
            availability_reason=(
                "External voice-cloning API endpoint configured (requires explicit voice-owner consent)."
                if configured
                else "Set ZEZEDIT_VOICE_CLONE_API_URL and ZEZEDIT_VOICE_CLONE_API_KEY to enable authorized voice cloning."
            ),
            voices=[],
        )

    def synthesize(self, **kwargs) -> Tuple[str, int]:
        cap = self.detect()
        if cap.availability_status != "available_verified":
            raise ValidationError(cap.availability_reason)
        raise ValidationError(
            "BYO voice-cloning remote execution driver is not bundled in this offline build. "
            "Use verified local TTS with acoustic auto-matching."
        )


class TtsVoiceService:
    """Modular TTS + Ollama script generation service for Style 13 & Style 14."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.providers: List[BaseTtsProvider] = [
            KokoroOnnxSlotProvider(self.settings),
            EdgeTtsSlotProvider(),
            ByoVoiceCloneSlotProvider(self.settings),
            WindowsSapiTtsProvider(),
            FfmpegFliteTtsProvider(ffmpeg_path=self.settings.ffmpeg_path),
        ]

    def list_capabilities(self) -> List[TtsProviderCapability]:
        return [p.detect() for p in self.providers]

    def _select_provider(self, provider_id: Optional[str]) -> Tuple[BaseTtsProvider, TtsProviderCapability]:
        caps = [(p, p.detect()) for p in self.providers]
        if provider_id:
            for p, c in caps:
                if p.provider_id == provider_id:
                    if c.availability_status != "available_verified":
                        raise ValidationError(c.availability_reason)
                    return p, c
            raise NotFoundError(f"TTS provider '{provider_id}' not found.")
        for p, c in caps:
            if c.availability_status == "available_verified":
                return p, c
        raise ProcessingError("No local TTS provider is available on this system.")

    def generate_script(self, req: ScriptGenerateRequest) -> ScriptGenerateResponse:
        """Generate an editable narration script grounded in scene summaries / topic / target duration."""
        summaries = list(req.scene_summaries)
        if not summaries and req.media_asset_id:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT summary_text FROM scene_narrative_metadata
                    WHERE media_asset_id = ?
                    ORDER BY start_time ASC LIMIT 12
                    """,
                    (req.media_asset_id,),
                ).fetchall()
                summaries = [str(r["summary_text"]).strip() for r in rows if r["summary_text"] and str(r["summary_text"]).strip()]

        max_words = max(12, min(220, int(round(req.target_duration_sec * 2.3))))
        topic_str = (req.topic or req.rough_idea or "this moment").strip()
        used_ollama = False
        script_text = ""

        # Optional Ollama generation when running locally (non-blocking short timeout)
        ollama_url = getattr(self.settings, "ollama_base_url", "http://127.0.0.1:11434").rstrip("/")
        ollama_model = getattr(self.settings, "ollama_model", "") or "qwen3-vl:4b-instruct"
        if ollama_url and getattr(self.settings, "enable_ollama_script", True):
            try:
                scene_ctx = "; ".join(summaries[:6]) if summaries else "Visual highlights from the uploaded clip."
                prompt = (
                    f"Write a concise {req.delivery_style} short-video voiceover script in {req.language} "
                    f"for a {req.audience} audience (~{max_words} words, around {int(req.target_duration_sec)}s). "
                    f"Topic: {topic_str}. Visual scenes: {scene_ctx}. "
                    "Output ONLY spoken words (no brackets or stage directions except optional [pause 400ms])."
                )
                r = httpx.post(
                    f"{ollama_url}/api/generate",
                    json={"model": ollama_model, "prompt": prompt, "stream": False},
                    timeout=8.0,
                )
                if r.status_code == 200:
                    cand = str(r.json().get("response") or "").strip()
                    if len(cand.split()) >= 6:
                        script_text = cand
                        used_ollama = True
            except Exception:
                used_ollama = False

        if not script_text:
            style = (req.delivery_style or "storytelling").lower()
            hook = (
                f"Everything changes the moment you look closer at {topic_str}."
                if style in {"dramatic", "storytelling", "documentary"}
                else (
                    f"Here is why {topic_str} matters more than you think!"
                    if style in {"excited", "conversational", "humorous"}
                    else f"Notice what happens in {topic_str}."
                )
            )
            body_parts = []
            if summaries:
                for sm in summaries[:4]:
                    body_parts.append(sm.rstrip(".!?") + ".")
            else:
                body_parts.append(f"Watch how the sequence unfolds step by step around {topic_str}.")
            closing = "Keep watching to see how it all comes together."
            combined = f"{hook} [pause 350ms] {' '.join(body_parts)} [pause 300ms] {closing}"
            # Trim gently at word budget while keeping last complete sentence
            words = combined.split()
            if len(words) > max_words:
                combined = " ".join(words[:max_words]).rstrip(",;:") + "."
            script_text = combined

        plain_words = _strip_ssml_for_plain(script_text).split()
        wc = len(plain_words)
        est_dur = round(max(1.0, wc / 2.35), 2)
        return ScriptGenerateResponse(
            script=script_text,
            word_count=wc,
            estimated_duration_seconds=est_dur,
            used_ollama=used_ollama,
            delivery_style=req.delivery_style,
        )

    def synthesize(self, req: TtsSynthesizeRequest) -> TtsSynthesizeResponse:
        provider, cap = self._select_provider(req.provider_id)
        tts_dir = self.layout.media / req.project_id / "_tts"
        tts_dir.mkdir(parents=True, exist_ok=True)
        out_wav = tts_dir / f"narration_{uuid.uuid4().hex[:10]}.wav"

        voice_used, sr = provider.synthesize(
            text=req.text,
            output_wav=out_wav,
            voice_id=req.voice_id,
            speaking_rate=req.speaking_rate,
            delivery_style=req.delivery_style,
            pronunciation_map=req.pronunciation_map,
        )
        probe = probe_media_file(out_wav, ffprobe_path=self.settings.ffprobe_path)
        dur = float(probe.duration_seconds or 1.0)

        media_asset_id: Optional[str] = None
        if req.register_asset:
            media_asset_id = f"tts_{uuid.uuid4().hex[:10]}"
            now = datetime.now(timezone.utc).isoformat()
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO media_assets (
                        id, project_id, original_filename, storage_path, is_external, media_type,
                        file_size_bytes, duration_seconds, audio_codec,
                        availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 0, 'audio', ?, ?, 'pcm_s16le', 'available', 'extracted', ?, 'none', ?, ?)
                    """,
                    (
                        media_asset_id,
                        req.project_id,
                        req.title or out_wav.name,
                        str(out_wav),
                        out_wav.stat().st_size,
                        round(dur, 3),
                        json.dumps({"tts_provider": provider.provider_id, "voice_id": voice_used, "sample_rate": sr}),
                        now,
                        now,
                    ),
                )
                conn.commit()

        return TtsSynthesizeResponse(
            media_asset_id=media_asset_id,
            file_path=str(out_wav),
            duration_seconds=round(dur, 3),
            provider_used=provider.provider_id,
            voice_used=voice_used,
            quality_tier=cap.quality_tier,
            sample_rate=sr,
        )
