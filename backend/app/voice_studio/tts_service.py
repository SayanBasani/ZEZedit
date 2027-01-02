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
    "dramatic": (0.90, "-3%"),
    "excited": (1.10, "+5%"),
    "hype": (1.12, "+5%"),
    "energetic": (1.10, "+4%"),
    "emotional": (0.88, "-4%"),
    "serious": (0.93, "-4%"),
    "humorous": (1.06, "+3%"),
    "storytelling": (0.96, "-1%"),
    "explanatory": (0.99, "0%"),
    "documentary": (0.95, "-2%"),
}

_TELEMETRY_LINE_RE = re.compile(
    r"(multi[- ]?frame\s+strip|contact\s+strip|motion\s*=|emotion\s*=|action\s*=|"
    r"fps\s*=|score\s*=|confidence\s*=|change_score|variance\s*=|\b\d+(?:\.\d+)?\s*(?:kb|mb|gb)\b|"
    r"^\s*scene\s+\d+\s*$)",
    re.IGNORECASE,
)
_PAREN_TELEMETRY_RE = re.compile(
    r"\([^)]*(?:kb|mb|motion\s*=|emotion\s*=|action\s*=|score\s*=|fps\s*=)[^)]*\)",
    re.IGNORECASE,
)
_FILLER_TRANSCRIPT_RE = re.compile(
    r"^\s*(\[[^\]]+\]|\([^)]+\)|♪+|uh+|um+|hmm+|ah+|oh+|eh+|music|applause|laughter|silence)\s*[.!?]*\s*$",
    re.IGNORECASE,
)


def sanitize_scene_summary(raw: Optional[str]) -> str:
    """Strip internal debug/telemetry text so TTS never speaks stats like 'Multi-frame strip (35.5 KB)'."""
    text = (raw or "").strip()
    if not text:
        return ""
    text = _PAREN_TELEMETRY_RE.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:-")
    if len(text) < 4:
        return ""
    if _TELEMETRY_LINE_RE.search(text):
        return ""
    return text


def _sanitize_script_output(raw: str) -> str:
    """Remove <think> blocks, markdown wrappers, quotes, and preamble text from LLM script output."""
    text = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL | re.IGNORECASE).strip()
    text = re.sub(r"^(?:here(?:'s|\s+is)\s+(?:a|the|your)\s+[^:\n]{0,60}:\s*)", "", text, flags=re.IGNORECASE)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    # Drop stage directions in brackets/parens EXCEPT valid [pause Xms/s]
    def _keep_pause(m: re.Match[str]) -> str:
        inner = m.group(0)
        return inner if re.match(r"\[pause\s+\d+(?:\.\d+)?\s*(?:ms|s)\]", inner, flags=re.IGNORECASE) else " "

    text = re.sub(r"\[[^\]]+\]", _keep_pause, text)
    text = re.sub(r"\s+", " ", text).strip().strip('"').strip("'")
    # Double-check LLM didn't parrot internal telemetry
    if _TELEMETRY_LINE_RE.search(text):
        sentences = re.split(r"(?<=[.!?])\s+", text)
        kept = [s for s in sentences if not _TELEMETRY_LINE_RE.search(s)]
        text = " ".join(kept).strip()
    return text


def _parse_pct(val: str) -> int:
    m = re.match(r"^\s*([+-]?\d+)\s*%\s*$", str(val or ""))
    return int(m.group(1)) if m else 0


def _build_expressive_ssml_body(
    text: str,
    *,
    base_rate_pct: int,
    base_pitch_pct: int,
) -> str:
    """Shape sentence-level SSML rate, pitch, and natural breath pauses instead of one flat block."""
    # Split around explicit [pause ...] markers first so they become exact <break> tags
    chunks = re.split(r"(\[pause\s+\d+(?:\.\d+)?\s*(?:ms|s)\])", text, flags=re.IGNORECASE)
    sentences_out: List[str] = []
    # Flatten non-pause text into sentences while retaining pause tokens
    tokens: List[Tuple[str, str]] = []  # ("pause", raw) | ("sent", sentence)
    for ch in chunks:
        if not ch or not ch.strip():
            continue
        if re.match(r"^\[pause\s+\d+(?:\.\d+)?\s*(?:ms|s)\]$", ch.strip(), flags=re.IGNORECASE):
            tokens.append(("pause", ch.strip()))
        else:
            parts = re.split(r"(?<=[.!?])\s+", ch.strip())
            for p in parts:
                p_clean = p.strip()
                if p_clean:
                    tokens.append(("sent", p_clean))

    sent_indices = [i for i, (kind, _) in enumerate(tokens) if kind == "sent"]
    total_sents = len(sent_indices)
    sent_pos = 0

    for idx, (kind, val) in enumerate(tokens):
        if kind == "pause":
            ms_m = re.match(r"\[pause\s+(\d+(?:\.\d+)?)\s*(ms|s)\]", val, flags=re.IGNORECASE)
            if ms_m:
                num = float(ms_m.group(1))
                unit = ms_m.group(2).lower()
                ms = max(50, min(2500, int(round(num * (1000.0 if unit == "s" else 1.0)))))
                sentences_out.append(f'<break time="{ms}ms"/>')
            continue

        is_first = sent_pos == 0 and total_sents > 1
        is_last = sent_pos == total_sents - 1 and total_sents > 1
        sent_pos += 1

        r_delta = 0
        p_delta = 0
        tail_pause = 200
        if is_first:
            r_delta += 4
            p_delta += 3
            tail_pause = 290
        elif is_last:
            r_delta -= 4
            p_delta -= 2
            tail_pause = 0

        if val.endswith("!"):
            r_delta += 3
            p_delta += 3
            tail_pause = max(tail_pause, 240) if not is_last else 0
        elif val.endswith("?"):
            p_delta += 4
            tail_pause = max(tail_pause, 260) if not is_last else 0

        eff_r = max(-35, min(55, base_rate_pct + r_delta))
        eff_p = max(-20, min(20, base_pitch_pct + p_delta))

        escaped = html.escape(val, quote=False)
        # Subtle breathing pauses after commas/em-dashes inside longer sentences
        escaped = escaped.replace("...", '<break time="240ms"/> ')
        escaped = re.sub(r"\s+—\s+|\s+--\s+", ' <break time="140ms"/> ', escaped)

        sentences_out.append(f'<prosody rate="{eff_r:+d}%" pitch="{eff_p:+d}%">{escaped}</prosody>')
        # Avoid doubling a <break> if an explicit pause token immediately follows
        next_is_pause = idx + 1 < len(tokens) and tokens[idx + 1][0] == "pause"
        if tail_pause > 0 and not next_is_pause:
            sentences_out.append(f'<break time="{tail_pause}ms"/>')

    if not sentences_out:
        return _convert_pause_tags_to_ssml(text)
    return " ".join(sentences_out)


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
    transcript_lines: List[str] = Field(default_factory=list)
    segment_windows: List[Tuple[float, float]] = Field(default_factory=list)
    delivery_style: str = "storytelling"
    target_duration_sec: float = Field(default=30.0, ge=5.0, le=90.0)
    language: str = "en"
    audience: str = "general"


class ScriptGenerateResponse(BaseModel):
    script: str
    word_count: int
    estimated_duration_seconds: float
    used_ollama: bool = False
    grounded_in_transcript: bool = False
    delivery_style: str


class TtsSynthesizeRequest(BaseModel):
    project_id: str
    text: str = Field(min_length=2, max_length=5000)
    provider_id: Optional[str] = None  # None = best locally available
    voice_id: Optional[str] = None
    delivery_style: str = "storytelling"
    speaking_rate: float = Field(default=1.0, ge=0.5, le=1.8)
    pronunciation_map: Dict[str, str] = Field(default_factory=dict)
    emotion_blending: bool = True
    preferred_gender: Optional[str] = None  # "male" | "female" | None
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
    emotion_profile_used: Optional[str] = None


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
        **_extra,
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
        **_extra,
    ) -> Tuple[str, int]:
        ps = self._powershell()
        if not ps:
            raise ProcessingError("PowerShell is required for Windows SAPI speech synthesis.")

        output_wav.parent.mkdir(parents=True, exist_ok=True)
        prepped_text = _apply_pronunciation(text, pronunciation_map)
        style_rate, pitch_hint = DELIVERY_STYLE_PROSODY.get(delivery_style.lower(), (1.0, "default"))
        eff_rate = max(0.55, min(1.65, speaking_rate * style_rate))
        rate_pct = int(round((eff_rate - 1.0) * 100.0))
        pitch_pct = _parse_pct(pitch_hint)

        # Prefer natural-sounding voice if none specified (Zira/Mark/Aria before older David when available)
        eff_voice_id = voice_id
        if not eff_voice_id and sys.platform == "win32":
            installed = self._probe_voices()
            names = [v.voice_id for v in installed]
            for preferred in ("Aria", "Jenny", "Guy", "Zira", "Mark", "David"):
                hit = next((n for n in names if preferred.lower() in n.lower()), None)
                if hit:
                    eff_voice_id = hit
                    break

        ssml_body = _build_expressive_ssml_body(
            prepped_text,
            base_rate_pct=rate_pct,
            base_pitch_pct=pitch_pct,
        )
        voice_tag_open = f'<voice name="{html.escape(eff_voice_id)}">' if eff_voice_id else ""
        voice_tag_close = "</voice>" if eff_voice_id else ""
        ssml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
            f"{voice_tag_open}"
            f"{ssml_body}"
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
        **_extra,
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


EDGE_TTS_VOICE_CATALOG: List[Tuple[str, str, str, str]] = [
    # (voice_id, display_name, language, gender) — live-verified via edge_tts.list_voices()
    # Native Hindi (hi-IN)
    ("hi-IN-SwaraNeural", "Swara (Hindi Female · Warm & Clear)", "hi-IN", "female"),
    ("hi-IN-MadhurNeural", "Madhur (Hindi Male · Confident & Natural)", "hi-IN", "male"),
    # Multilingual Neural (fluent Hindi, Hinglish & English)
    ("en-US-AvaMultilingualNeural", "Ava Multilingual (Female · Expressive Hindi/EN)", "hi-IN", "female"),
    ("en-US-EmmaMultilingualNeural", "Emma Multilingual (Female · Bright Hindi/EN)", "hi-IN", "female"),
    ("en-US-AndrewMultilingualNeural", "Andrew Multilingual (Male · Natural Hindi/EN)", "hi-IN", "male"),
    ("en-US-BrianMultilingualNeural", "Brian Multilingual (Male · Smooth Hindi/EN)", "hi-IN", "male"),
    ("en-AU-WilliamMultilingualNeural", "William Multilingual (Male · Crisp Hindi/EN)", "hi-IN", "male"),
    # Indian English (en-IN)
    ("en-IN-NeerjaExpressiveNeural", "Neerja Expressive (Female · Indian EN)", "en-IN", "female"),
    ("en-IN-NeerjaNeural", "Neerja (Female · Indian EN)", "en-IN", "female"),
    ("en-IN-PrabhatNeural", "Prabhat (Male · Indian EN)", "en-IN", "male"),
]

_EDGE_VOICE_IDS: set[str] = {vid for vid, _n, _l, _g in EDGE_TTS_VOICE_CATALOG}

EDGE_DELIVERY_PROSODY: Dict[str, Tuple[int, int]] = {
    # (rate_pct, pitch_hz)
    "storytelling": (0, 0),
    "dramatic": (-6, -4),
    "conversational": (4, 2),
    "explanatory": (-2, 0),
    "hype": (12, 6),
    "excited": (10, 5),
    "sad": (-10, -6),
    "suspense": (-8, -5),
    "humorous": (6, 4),
}


class EdgeTtsSlotProvider(BaseTtsProvider):
    provider_id = "edge_tts"
    display_name = "Edge Neural TTS (Hindi, Hinglish & EN)"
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
                f"edge-tts ready with {len(EDGE_TTS_VOICE_CATALOG)} native Hindi, Multilingual & Indian English voices."
                if installed
                else "Optional package 'edge-tts' is not installed."
            ),
            voices=[
                TtsVoiceInfo(
                    voice_id=vid,
                    display_name=dname,
                    language=lang,
                    gender=gender,
                    provider_id=self.provider_id,
                )
                for vid, dname, lang, gender in EDGE_TTS_VOICE_CATALOG
            ],
        )

    def synthesize(self, **kwargs) -> Tuple[str, int]:
        if importlib.util.find_spec("edge_tts") is None:
            raise ValidationError("Optional 'edge-tts' package is not installed; use 'kokoro_onnx' or 'windows_sapi'.")
        import asyncio
        import edge_tts
        import numpy as np

        raw_text = _apply_pronunciation(str(kwargs["text"]), kwargs.get("pronunciation_map") or {})
        plain_full = _strip_ssml_for_plain(raw_text)
        pref_gender = str(kwargs.get("preferred_gender") or "").strip().lower()
        req_voice = (kwargs.get("voice_id") or "").strip()
        if req_voice in _EDGE_VOICE_IDS:
            voice = req_voice
        elif re.search(r"[\u0900-\u097F]", plain_full):
            voice = "hi-IN-MadhurNeural" if pref_gender == "male" else "hi-IN-SwaraNeural"
        else:
            voice = "en-US-AndrewMultilingualNeural" if pref_gender == "male" else "en-US-AvaMultilingualNeural"

        delivery = str(kwargs.get("delivery_style") or "storytelling").lower()
        base_pct, base_pitch_hz = EDGE_DELIVERY_PROSODY.get(delivery, (0, 0))
        user_pct = int(round((float(kwargs.get("speaking_rate", 1.0)) - 1.0) * 100.0))

        # ZE-28.6: Per-sentence emotion prosody + real [pause X.Xs] silence gaps for edge-tts
        raw_chunks = _split_kokoro_pause_chunks(raw_text)
        if not raw_chunks:
            raw_chunks = [(plain_full, 0.0)]
        sent_items: List[Tuple[str, float, bool]] = []
        for chunk_text, pause_sec in raw_chunks:
            sents = [s.strip() for s in re.split(r"(?<=[.!?।॥])\s+", chunk_text) if s.strip()]
            if not sents:
                continue
            for si, sent in enumerate(sents):
                is_last = si == len(sents) - 1
                sent_items.append((sent, pause_sec if is_last else 0.0, is_last and pause_sec > 0.0))
        if not sent_items:
            sent_items = [(plain_full, 0.0, False)]

        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        out_wav = Path(kwargs["output_wav"])
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        emo_delta_map: Dict[str, Tuple[int, int]] = {
            "dramatic": (-6, -3),
            "hype": (10, 5),
            "excited": (8, 4),
            "sad": (-12, -5),
            "emotional": (-10, -4),
            "suspense": (-8, -3),
            "humorous": (6, 4),
            "serious": (-5, -2),
        }

        pcm_parts: List[np.ndarray] = []
        sample_rate = 24000
        for s_idx, (sent, explicit_pause, has_explicit) in enumerate(sent_items):
            emo = detect_sentence_emotion(sent, delivery)
            e_rate, e_pitch = emo_delta_map.get(emo, (0, 0))
            rate_pct = max(-35, min(55, base_pct + user_pct + e_rate))
            pitch_val = max(-20, min(20, base_pitch_hz + e_pitch))
            rate_str = f"{rate_pct:+d}%"
            pitch_str = f"{pitch_val:+d}Hz"
            tmp_mp3 = out_wav.with_name(f"{out_wav.stem}.edge_{s_idx}.mp3")
            tmp_wav = out_wav.with_name(f"{out_wav.stem}.edge_{s_idx}.wav")

            async def _run_once(v_name: str, txt: str = sent, r_s: str = rate_str, p_s: str = pitch_str, dest: Path = tmp_mp3):
                comm = edge_tts.Communicate(txt, v_name, rate=r_s, pitch=p_s)
                await comm.save(str(dest))

            last_err: Optional[Exception] = None
            for attempt in range(2):
                try:
                    asyncio.run(_run_once(voice))
                    if tmp_mp3.exists() and tmp_mp3.stat().st_size > 200:
                        last_err = None
                        break
                except Exception as exc:
                    last_err = exc
                    logger.warning("edge-tts attempt %d failed for %s: %s", attempt + 1, voice, exc)
                    tmp_mp3.unlink(missing_ok=True)
            if last_err is not None or not tmp_mp3.exists() or tmp_mp3.stat().st_size <= 200:
                tmp_mp3.unlink(missing_ok=True)
                tmp_wav.unlink(missing_ok=True)
                raise ProcessingError(f"Edge Neural TTS failed for '{voice}': {last_err or 'empty audio'}")

            proc = subprocess.run(
                [ffmpeg, "-y", "-i", str(tmp_mp3), "-ar", str(sample_rate), "-ac", "1", str(tmp_wav)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            tmp_mp3.unlink(missing_ok=True)
            if proc.returncode != 0 or not tmp_wav.exists():
                tmp_wav.unlink(missing_ok=True)
                raise ProcessingError(f"Failed converting edge-tts output: {proc.stderr[:200]}")

            with wave.open(str(tmp_wav), "rb") as wf:
                raw_frames = wf.readframes(wf.getnframes())
            tmp_wav.unlink(missing_ok=True)
            seg_arr = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
            if seg_arr.size > 0:
                pcm_parts.append(seg_arr)
            if s_idx < len(sent_items) - 1:
                prof = EMOTION_KOKORO_PROFILES.get(emo, EMOTION_KOKORO_PROFILES["storytelling"])
                gap_sec = explicit_pause if has_explicit else float(prof.get("post_pause_sec", 0.22))
                if gap_sec > 0.01:
                    pcm_parts.append(np.zeros(int(round(sample_rate * gap_sec)), dtype=np.float32))

        if not pcm_parts:
            raise ProcessingError(f"Edge Neural TTS returned empty audio for '{voice}'.")
        merged = np.concatenate(pcm_parts) if len(pcm_parts) > 1 else pcm_parts[0]
        pcm16 = (np.clip(merged, -0.98, 0.98) * 32767.0).astype(np.int16)
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm16.tobytes())
        return voice, sample_rate


KOKORO_VOICE_CATALOG: List[Tuple[str, str, str, str]] = [
    # (voice_id, display_name, language, gender)
    # Native Hindi (hi-IN) neural voices — bundled offline in voices-v1.0.bin
    ("hf_alpha", "Alpha (Hindi Female Host)", "hi-IN", "female"),
    ("hf_beta", "Beta (Hindi Female Narrator)", "hi-IN", "female"),
    ("hm_omega", "Omega (Hindi Male Host)", "hi-IN", "male"),
    ("hm_psi", "Psi (Hindi Male Narrator)", "hi-IN", "male"),
    # English US & UK neural voices
    ("am_michael", "Michael (Warm Male Narrator)", "en-US", "male"),
    ("am_adam", "Adam (Deep Male Host)", "en-US", "male"),
    ("am_eric", "Eric (Crisp Male Commentator)", "en-US", "male"),
    ("am_fenrir", "Fenrir (Bold Dramatic Male)", "en-US", "male"),
    ("bm_george", "George (British Male Storyteller)", "en-GB", "male"),
    ("bm_lewis", "Lewis (British Male Explainer)", "en-GB", "male"),
    ("af_heart", "Heart (Expressive Female Host)", "en-US", "female"),
    ("af_nova", "Nova (Modern Female Host)", "en-US", "female"),
    ("af_bella", "Bella (Warm Female Storyteller)", "en-US", "female"),
    ("af_nicole", "Nicole (Calm Female Narrator)", "en-US", "female"),
    ("af_sky", "Sky (Bright Female Creator)", "en-US", "female"),
    ("bf_emma", "Emma (British Female Host)", "en-GB", "female"),
    ("bf_isabella", "Isabella (British Female Narrator)", "en-GB", "female"),
]

_KOKORO_GENDER_MAP: Dict[str, str] = {vid: g for vid, _n, _l, g in KOKORO_VOICE_CATALOG}

# ZE-18.2: Emotion-aware Kokoro-82M prosody + secondary voice-style embedding blend weights
# (speed_mult, post_pause_sec, blend_secondary_male, blend_secondary_female)
EMOTION_KOKORO_PROFILES: Dict[str, Dict[str, object]] = {
    "dramatic": {
        "speed_mult": 0.90,
        "post_pause_sec": 0.34,
        "male_blend": [("am_fenrir", 0.45)],
        "female_blend": [("af_bella", 0.40)],
    },
    "hype": {
        "speed_mult": 1.13,
        "post_pause_sec": 0.19,
        "male_blend": [("am_eric", 0.40)],
        "female_blend": [("af_sky", 0.48)],
    },
    "excited": {
        "speed_mult": 1.11,
        "post_pause_sec": 0.20,
        "male_blend": [("am_eric", 0.35)],
        "female_blend": [("af_sky", 0.45)],
    },
    "sad": {
        "speed_mult": 0.86,
        "post_pause_sec": 0.38,
        "male_blend": [("bm_george", 0.40)],
        "female_blend": [("af_nicole", 0.45)],
    },
    "emotional": {
        "speed_mult": 0.88,
        "post_pause_sec": 0.36,
        "male_blend": [("bm_george", 0.35)],
        "female_blend": [("af_nicole", 0.40)],
    },
    "suspense": {
        "speed_mult": 0.91,
        "post_pause_sec": 0.38,
        "male_blend": [("am_adam", 0.45)],
        "female_blend": [("af_nicole", 0.45)],
    },
    "humorous": {
        "speed_mult": 1.07,
        "post_pause_sec": 0.23,
        "male_blend": [("am_eric", 0.40)],
        "female_blend": [("af_sky", 0.38)],
    },
    "serious": {
        "speed_mult": 0.93,
        "post_pause_sec": 0.32,
        "male_blend": [("am_adam", 0.35)],
        "female_blend": [("bf_emma", 0.30)],
    },
    "conversational": {
        "speed_mult": 1.03,
        "post_pause_sec": 0.22,
        "male_blend": [],
        "female_blend": [("af_sky", 0.25)],
    },
    "storytelling": {
        "speed_mult": 1.00,
        "post_pause_sec": 0.25,
        "male_blend": [],
        "female_blend": [("af_bella", 0.30)],
    },
    "explanatory": {
        "speed_mult": 1.02,
        "post_pause_sec": 0.24,
        "male_blend": [],
        "female_blend": [("af_nova", 0.25)],
    },
    "documentary": {
        "speed_mult": 0.94,
        "post_pause_sec": 0.30,
        "male_blend": [("bm_george", 0.30)],
        "female_blend": [("bf_emma", 0.30)],
    },
}

# ZE-28.6: Unicode-safe multilingual emotion cues (English + Devanagari Hindi + Romanized Hinglish)
_SAD_CUES = re.compile(
    r"(?<!\w)(lost|alone|tears|goodbye|sacrifice|sorry|heartbreak|crying|died|pain|grief|miss you|never again|"
    r"dard|alvida|akela|akele|aansu|bichhad|dukh|rona|khoya|kho diya|yaad|toot|"
    r"दुख|दर्द|अलविदा|बलिदान|अकेला|अकेले|आंसू|रो|रोया|माफ़|खोया|टूट|मौत)(?!\w)",
    re.IGNORECASE,
)
_HYPE_CUES = re.compile(
    r"(?<!\w)(insane|unbelievable|incredible|crazy|exploded|boom|epic|legendary|wild|no way|watch this|monster|"
    r"kamaal|dhamaka|zabardast|bawal|khatarnak|gajab|gazab|tabahi|fire|op|"
    r"धमाका|कमाल|जबरदस्त|खतरनाक|गजब|तबाही|बवाल|अविश्वसनीय)(?!\w)",
    re.IGNORECASE,
)
_SUSPENSE_CUES = re.compile(
    r"(?<!\w)(wait|shadow|shadows|secret|hidden|behind|whisper|silence|suddenly|before you know|what happens next|mystery|"
    r"raaz|chhupa|achanak|ruko|suno|peeche|khamoshi|sannata|shaque|kya hoga|"
    r"राज|राज़|रहस्य|अचानक|रुको|रुक|पीछे|खामोशी|चुप|साया|आगे क्या)(?!\w)",
    re.IGNORECASE,
)
_DRAMATIC_CUES = re.compile(
    r"(?<!\w)(blade|clash|strike|final|battle|fight|power|flame|vengeance|betray|destroy|destiny|shocking|truth|"
    r"badla|dhokha|jung|ladai|talwar|takat|taqat|aag|sach|khatam|antim|"
    r"बदला|धोखा|जंग|लड़ाई|तलवार|ताकत|शक्ति|आग|सच|अंतिम|युद्ध|प्रहार)(?!\w)",
    re.IGNORECASE,
)
_HUMOR_CUES = re.compile(
    r"(?<!\w)(funny|hilarious|ridiculous|laugh|joke|awkward|oops|meme|goofy|absurd|"
    r"maza|mazak|hasi|hasna|pagal|bakwas|funny|haha|"
    r"मजाक|मज़ाक|हंसी|हँसी|मजेदार|मज़ेदार|हाहा|कमेडी)(?!\w)",
    re.IGNORECASE,
)


def detect_sentence_emotion(sentence: str, fallback_delivery: str = "storytelling") -> str:
    """Classify a single spoken sentence into a Kokoro delivery emotion."""
    s = (sentence or "").strip()
    fb = (fallback_delivery or "storytelling").strip().lower()
    if fb not in EMOTION_KOKORO_PROFILES:
        fb = "storytelling"
    if not s:
        return fb
    if _SAD_CUES.search(s):
        return "sad"
    if _HUMOR_CUES.search(s):
        return "humorous"
    if _SUSPENSE_CUES.search(s) or s.endswith("?"):
        return "suspense"
    if _HYPE_CUES.search(s) or s.endswith("!"):
        return "hype"
    if _DRAMATIC_CUES.search(s):
        return "dramatic"
    return fb


def _parse_voice_blend_spec(raw_voice: str, valid_ids: set[str]) -> List[Tuple[str, float]]:
    """Parse direct blend strings like 'am_michael+am_fenrir' or 'af_heart:0.7+af_bella:0.3'."""
    parts = [p.strip() for p in (raw_voice or "").split("+") if p.strip()]
    weighted: List[Tuple[str, float]] = []
    for p in parts:
        if ":" in p:
            vid, w_str = p.split(":", 1)
            vid = vid.strip()
            try:
                w = float(w_str.strip())
            except ValueError:
                w = 1.0
        else:
            vid = p
            w = 1.0
        if vid in valid_ids and w > 0.0:
            weighted.append((vid, w))
    if not weighted:
        return []
    total = sum(w for _, w in weighted)
    return [(vid, w / total) for vid, w in weighted]


def _resolve_kokoro_voice_embedding(
    kokoro,
    *,
    base_voice: str,
    emotion: str,
    gender: str,
    valid_ids: set[str],
    enable_blending: bool,
    explicit_blend: Optional[List[Tuple[str, float]]] = None,
):
    """Build a normalized float32 Kokoro style embedding blended for the sentence emotion."""
    import numpy as np

    if explicit_blend and len(explicit_blend) >= 1:
        vec = None
        for vid, w in explicit_blend:
            st = np.asarray(kokoro.get_voice_style(vid), dtype=np.float32)
            vec = st * float(w) if vec is None else (vec + st * float(w))
        return vec

    base_vec = np.asarray(kokoro.get_voice_style(base_voice), dtype=np.float32)
    if not enable_blending:
        return base_vec

    # ZE-28.6: Enable Hindi emotion blending exclusively with same-gender Hindi peers (preserves hi-IN accent)
    if base_voice.startswith(("hf_", "hm_")):
        hindi_peer_map: Dict[str, List[Tuple[str, float]]] = {
            "hf_alpha": [("hf_beta", 0.35 if emotion in ("dramatic", "sad", "emotional", "suspense") else 0.20)],
            "hf_beta": [("hf_alpha", 0.38 if emotion in ("hype", "excited", "humorous") else 0.22)],
            "hm_omega": [("hm_psi", 0.36 if emotion in ("dramatic", "sad", "emotional", "suspense") else 0.20)],
            "hm_psi": [("hm_omega", 0.38 if emotion in ("hype", "excited", "humorous") else 0.22)],
        }
        hi_extras = [
            (ev, ew) for ev, ew in hindi_peer_map.get(base_voice, []) if ev in valid_ids and ev != base_voice
        ]
        if not hi_extras:
            return base_vec
        w_tot = min(0.45, sum(w for _, w in hi_extras))
        blended_hi = base_vec * (1.0 - w_tot)
        for ev, ew in hi_extras:
            blended_hi = blended_hi + np.asarray(kokoro.get_voice_style(ev), dtype=np.float32) * (ew * (w_tot / sum(w for _, w in hi_extras)))
        return blended_hi.astype(np.float32)

    prof = EMOTION_KOKORO_PROFILES.get(emotion, EMOTION_KOKORO_PROFILES["storytelling"])
    blend_key = "male_blend" if gender == "male" else "female_blend"
    extras = [
        (ev, float(ew))
        for ev, ew in (prof.get(blend_key) or [])  # type: ignore[union-attr]
        if ev in valid_ids and ev != base_voice and float(ew) > 0.0
    ]
    if not extras:
        return base_vec

    extra_total = min(0.55, sum(w for _, w in extras))
    scale = extra_total / sum(w for _, w in extras)
    blended = base_vec * (1.0 - extra_total)
    for ev, ew in extras:
        blended = blended + np.asarray(kokoro.get_voice_style(ev), dtype=np.float32) * (ew * scale)
    return blended.astype(np.float32)


def resolve_gender_matched_voice(
    tts_service: "TtsVoiceService",
    *,
    gender: str,
    preferred_provider_id: Optional[str] = None,
    preferred_voice_id: Optional[str] = None,
) -> Tuple[str, str, str]:
    """Pick the best verified neural/local TTS voice matching a presenter's gender.

    Always prioritizes verified offline `kokoro_onnx` ahead of desktop fallbacks.
    Returns (provider_id, voice_id, reason).
    """
    norm_gender = (gender or "neutral").strip().lower()
    caps = [c for c in tts_service.list_capabilities() if c.availability_status == "available_verified"]
    if not caps:
        raise ProcessingError("No verified local TTS provider is available on this system.")

    # Honor explicit provider if ready, otherwise keep priority order (kokoro_onnx first!)
    ordered = list(caps)
    if preferred_provider_id:
        ordered.sort(key=lambda c: 0 if c.provider_id == preferred_provider_id else 1)

    if preferred_voice_id:
        for cap in ordered:
            for v in cap.voices:
                if v.voice_id == preferred_voice_id:
                    return (
                        cap.provider_id,
                        v.voice_id,
                        f"Auto-matched neural voice '{v.display_name}' ({cap.provider_id}).",
                    )

    if norm_gender in {"male", "female"}:
        for cap in ordered:
            for v in cap.voices:
                if v.gender.lower() == norm_gender:
                    return (
                        cap.provider_id,
                        v.voice_id,
                        f"Auto-matched {norm_gender} voice '{v.display_name}' ({cap.provider_id}).",
                    )

    top = ordered[0]
    vid = top.voices[0].voice_id if top.voices else "default"
    return (top.provider_id, vid, f"Using top verified local voice ({top.provider_id}).")

_KOKORO_INSTANCE_CACHE: Dict[str, object] = {}


def verify_kokoro_weights(weights_dir: Path) -> Dict[str, object]:
    """Verify Kokoro-82M ONNX model & voice pack presence and optional manifest metadata."""
    model_path = weights_dir / "kokoro-v1.0.onnx"
    voices_path = weights_dir / "voices-v1.0.bin"
    manifest_path = weights_dir / "manifest.json"
    model_ok = model_path.is_file() and model_path.stat().st_size > 1_000_000
    voices_ok = voices_path.is_file() and voices_path.stat().st_size > 100_000
    total_bytes = (
        (model_path.stat().st_size if model_path.is_file() else 0)
        + (voices_path.stat().st_size if voices_path.is_file() else 0)
    )
    manifest_info: Optional[Dict[str, object]] = None
    if manifest_path.is_file():
        try:
            manifest_info = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest_info = None
    return {
        "weights_dir": str(weights_dir),
        "model_present": model_ok,
        "voices_present": voices_ok,
        "ready": bool(model_ok and voices_ok),
        "total_bytes": total_bytes,
        "manifest": manifest_info,
    }


def _split_kokoro_pause_chunks(text: str) -> List[Tuple[str, float]]:
    """Split text into (spoken_chunk, trailing_pause_sec) tuples honoring [pause Xms/s]."""
    raw_parts = re.split(r"(\[pause\s+\d+(?:\.\d+)?\s*(?:ms|s)\])", text, flags=re.IGNORECASE)
    chunks: List[Tuple[str, float]] = []
    pending_text = ""
    for part in raw_parts:
        m = re.match(r"^\[pause\s+(\d+(?:\.\d+)?)\s*(ms|s)\]$", part.strip(), flags=re.IGNORECASE)
        if m:
            val = float(m.group(1))
            unit = m.group(2).lower()
            pause_sec = max(0.05, min(3.0, val / 1000.0 if unit == "ms" else val))
            cleaned = _strip_ssml_for_plain(pending_text)
            if cleaned:
                chunks.append((cleaned, pause_sec))
            elif chunks:
                prev_t, prev_p = chunks[-1]
                chunks[-1] = (prev_t, min(3.0, prev_p + pause_sec))
            pending_text = ""
        else:
            pending_text += " " + part
    tail = _strip_ssml_for_plain(pending_text)
    if tail:
        chunks.append((tail, 0.0))
    return chunks


class KokoroOnnxSlotProvider(BaseTtsProvider):
    provider_id = "kokoro_onnx"
    display_name = "Kokoro-82M ONNX Local Neural TTS"
    quality_tier = "neural"
    requires_network = False
    estimated_download_mb = 337.0
    license_name = "Apache-2.0"

    def __init__(self, settings: Settings) -> None:
        self.weights_dir = settings.storage_root / "models" / "tts" / "kokoro"

    def _get_engine(self):
        key = str(self.weights_dir.resolve())
        eng = _KOKORO_INSTANCE_CACHE.get(key)
        if eng is None:
            from kokoro_onnx import Kokoro

            eng = Kokoro(
                str(self.weights_dir / "kokoro-v1.0.onnx"),
                str(self.weights_dir / "voices-v1.0.bin"),
            )
            _KOKORO_INSTANCE_CACHE[key] = eng
        return eng

    def detect(self) -> TtsProviderCapability:
        pkg_ok = importlib.util.find_spec("kokoro_onnx") is not None
        status_info = verify_kokoro_weights(self.weights_dir)
        weights_ok = bool(status_info["ready"])
        voices: List[TtsVoiceInfo] = []
        if not pkg_ok:
            st = "missing_dependencies"
            rsn = "Optional package 'kokoro_onnx' is not installed (runs on CPU onnxruntime once approved)."
        elif not weights_ok:
            st = "missing_weights"
            rsn = f"Requires ~337 MB Kokoro-82M ONNX weights in '{self.weights_dir}' (download via Settings or ZE-18.1)."
        else:
            st = "available_verified"
            rsn = "Offline CPU neural TTS ready (Kokoro-82M v1.0, 12 curated male/female voices)."
            voices = [
                TtsVoiceInfo(
                    voice_id=vid,
                    display_name=dname,
                    language=lang,
                    gender=gender,
                    provider_id=self.provider_id,
                )
                for vid, dname, lang, gender in KOKORO_VOICE_CATALOG
            ]
        return TtsProviderCapability(
            provider_id=self.provider_id,
            display_name=self.display_name,
            quality_tier=self.quality_tier,
            requires_network=False,
            estimated_download_mb=self.estimated_download_mb,
            license_name=self.license_name,
            availability_status=st,
            availability_reason=rsn,
            voices=voices,
        )

    def synthesize(self, **kwargs) -> Tuple[str, int]:
        cap = self.detect()
        if cap.availability_status != "available_verified":
            raise ValidationError(cap.availability_reason)
        import numpy as np

        kokoro = self._get_engine()
        valid_ids = {vid for vid, _n, _l, _g in KOKORO_VOICE_CATALOG}
        req_voice = (kwargs.get("voice_id") or "").strip()
        pref_gender = str(kwargs.get("preferred_gender") or "").strip().lower()
        explicit_blend: Optional[List[Tuple[str, float]]] = None

        if "+" in req_voice:
            parsed = _parse_voice_blend_spec(req_voice, valid_ids)
            if parsed:
                explicit_blend = parsed
                voice = parsed[0][0]
            else:
                voice = "am_michael" if pref_gender == "male" else "af_heart"
        elif req_voice in valid_ids:
            voice = req_voice
        else:
            voice = "am_michael" if pref_gender == "male" else "af_heart"

        gender = _KOKORO_GENDER_MAP.get(voice, pref_gender if pref_gender in {"male", "female"} else "female")
        raw_text_probe = str(kwargs["text"])
        if voice.startswith(("hf_", "hm_")) or re.search(r"[\u0900-\u097F]", raw_text_probe):
            lang = "hi"
        elif voice.startswith(("bm_", "bf_")):
            lang = "en-gb"
        else:
            lang = "en-us"
        fallback_delivery = str(kwargs.get("delivery_style") or "storytelling").lower()
        user_rate = float(kwargs.get("speaking_rate", 1.0))
        enable_blending = bool(kwargs.get("emotion_blending", True))

        raw_text = _apply_pronunciation(str(kwargs["text"]), kwargs.get("pronunciation_map") or {})
        raw_chunks = _split_kokoro_pause_chunks(raw_text)
        if not raw_chunks:
            plain = _strip_ssml_for_plain(raw_text)
            raw_chunks = [(plain, 0.0)]

        # Expand each pause-delimited chunk into individual sentences so each gets its own emotion blend & pace
        sent_items: List[Tuple[str, float, bool]] = []  # (sentence, pause_after_sec, is_explicit_pause)
        for chunk_text, pause_sec in raw_chunks:
            sents = [s.strip() for s in re.split(r"(?<=[.!?।॥])\s+", chunk_text) if s.strip()]
            if not sents:
                continue
            for si, sent in enumerate(sents):
                is_last = si == len(sents) - 1
                sent_items.append((sent, pause_sec if is_last else 0.0, is_last and pause_sec > 0.0))

        segments: List[np.ndarray] = []
        sample_rate = 24000
        emotions_seen: List[str] = []
        for s_idx, (sent, explicit_pause, has_explicit) in enumerate(sent_items):
            emo = detect_sentence_emotion(sent, fallback_delivery)
            emotions_seen.append(emo)
            prof = EMOTION_KOKORO_PROFILES.get(emo, EMOTION_KOKORO_PROFILES["storytelling"])
            eff_speed = max(0.68, min(1.45, user_rate * float(prof["speed_mult"])))
            style_vec = _resolve_kokoro_voice_embedding(
                kokoro,
                base_voice=voice,
                emotion=emo,
                gender=gender,
                valid_ids=valid_ids,
                enable_blending=enable_blending,
                explicit_blend=explicit_blend,
            )
            samples, sr = kokoro.create(sent, voice=style_vec, speed=eff_speed, lang=lang)
            sample_rate = int(sr)
            arr = np.asarray(samples, dtype=np.float32)
            if arr.size > 0:
                # Subtle 12ms fade in/out prevents boundary clicks between blended sentences
                fade_n = min(arr.size // 4, int(round(sample_rate * 0.012)))
                if fade_n >= 4:
                    ramp = np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
                    arr = arr.copy()
                    arr[:fade_n] *= ramp
                    arr[-fade_n:] *= ramp[::-1]
                segments.append(arr)
            if s_idx < len(sent_items) - 1:
                gap_sec = explicit_pause if has_explicit else float(prof["post_pause_sec"])
                if gap_sec > 0.01:
                    segments.append(np.zeros(int(round(sample_rate * gap_sec)), dtype=np.float32))

        if not segments:
            raise ProcessingError("Kokoro ONNX returned empty audio output.")
        merged = np.concatenate(segments) if len(segments) > 1 else segments[0]
        pcm = (np.clip(merged, -0.98, 0.98) * 32767.0).astype(np.int16)
        Path(kwargs["output_wav"]).parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(kwargs["output_wav"]), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm.tobytes())
        return (req_voice if explicit_blend else voice), sample_rate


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


KOKORO_RELEASE_ASSETS: List[Tuple[str, str, int]] = [
    (
        "kokoro-v1.0.onnx",
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
        325532387,
    ),
    (
        "voices-v1.0.bin",
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
        28214398,
    ),
]


def _sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_kokoro_checksums(weights_dir: Path) -> Dict[str, object]:
    """Verify Kokoro-82M files against manifest.json SHA-256 checksums and expected sizes."""
    base = verify_kokoro_weights(weights_dir)
    manifest = base.get("manifest") if isinstance(base.get("manifest"), dict) else {}
    manifest_files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
    details: Dict[str, Dict[str, object]] = {}
    all_ok = bool(base["ready"])

    for name, _url, expected_size in KOKORO_RELEASE_ASSETS:
        fpath = weights_dir / name
        if not fpath.is_file():
            details[name] = {"present": False, "size_ok": False, "sha256_ok": False}
            all_ok = False
            continue
        actual_size = fpath.stat().st_size
        size_ok = actual_size == expected_size
        exp_sha = None
        if isinstance(manifest_files.get(name), dict):
            exp_sha = manifest_files[name].get("sha256")
        actual_sha = _sha256_file(fpath)
        sha_ok = (exp_sha is None) or (str(exp_sha).lower() == actual_sha.lower())
        if not size_ok or not sha_ok:
            all_ok = False
        details[name] = {
            "present": True,
            "size_bytes": actual_size,
            "expected_size_bytes": expected_size,
            "size_ok": size_ok,
            "sha256": actual_sha,
            "sha256_ok": sha_ok,
        }

    return {
        "ok": all_ok,
        "ready": bool(base["ready"]),
        "total_bytes": int(base["total_bytes"]),
        "weights_dir": str(weights_dir),
        "files": details,
    }


def download_kokoro_weights(weights_dir: Path, *, force: bool = False) -> Dict[str, object]:
    """Download official Apache-2.0 Kokoro-82M v1.0 ONNX weights with atomic rename & manifest."""
    import urllib.request

    weights_dir.mkdir(parents=True, exist_ok=True)
    manifest: Dict[str, object] = {
        "model": "Kokoro-82M v1.0",
        "license": "Apache-2.0",
        "files": {},
    }
    downloaded_bytes = 0
    for name, url, expected_size in KOKORO_RELEASE_ASSETS:
        dest = weights_dir / name
        tmp = weights_dir / f"{name}.part"
        if force or not (dest.is_file() and dest.stat().st_size == expected_size):
            req = urllib.request.Request(url, headers={"User-Agent": "ZEZEdit/2.0"})
            try:
                with urllib.request.urlopen(req, timeout=300) as resp, open(tmp, "wb") as fh:
                    while True:
                        chunk = resp.read(1024 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        downloaded_bytes += len(chunk)
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                raise ProcessingError(f"Failed to download '{name}': {exc}") from exc
            if tmp.stat().st_size != expected_size:
                actual = tmp.stat().st_size
                tmp.unlink(missing_ok=True)
                raise ProcessingError(
                    f"Size mismatch downloading '{name}': expected {expected_size} bytes, got {actual}."
                )
            tmp.replace(dest)
        digest = _sha256_file(dest)
        manifest["files"][name] = {  # type: ignore[index]
            "size_bytes": dest.stat().st_size,
            "sha256": digest,
            "url": url,
        }

    (weights_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    _KOKORO_INSTANCE_CACHE.pop(str(weights_dir.resolve()), None)
    return {
        "ok": True,
        "downloaded_bytes": downloaded_bytes,
        "total_bytes": sum(s for _n, _u, s in KOKORO_RELEASE_ASSETS),
        "weights_dir": str(weights_dir),
        "manifest": manifest,
    }


def delete_kokoro_weights(weights_dir: Path) -> Dict[str, object]:
    """Safely remove downloaded Kokoro-82M weights and evict cached ONNX session."""
    removed: List[str] = []
    freed_bytes = 0
    for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin", "manifest.json", "kokoro-v1.0.onnx.part", "voices-v1.0.bin.part"):
        fpath = weights_dir / name
        if fpath.is_file():
            try:
                freed_bytes += fpath.stat().st_size
                fpath.unlink()
                removed.append(name)
            except OSError as exc:
                raise ProcessingError(f"Could not delete '{name}': {exc}") from exc
    _KOKORO_INSTANCE_CACHE.pop(str(weights_dir.resolve()), None)
    return {"deleted": True, "removed_files": removed, "freed_bytes": freed_bytes}


def get_unified_ai_voice_models_status(settings: Settings) -> Dict[str, object]:
    """Return unified inventory of offline TTS neural weights, Whisper STT, and Ollama LLMs."""
    weights_dir = Path(settings.storage_root) / "models" / "tts" / "kokoro"
    pkg_ok = importlib.util.find_spec("kokoro_onnx") is not None
    w_info = verify_kokoro_weights(weights_dir)
    kokoro_ready = bool(pkg_ok and w_info["ready"])

    whisper_ok = importlib.util.find_spec("faster_whisper") is not None
    ollama_url = str(getattr(settings, "ollama_base_url", "http://127.0.0.1:11434") or "").rstrip("/")
    ollama_online = False
    ollama_models: List[str] = []
    if ollama_url:
        try:
            resp = httpx.get(f"{ollama_url}/api/tags", timeout=1.0)
            if resp.status_code == 200:
                ollama_online = True
                for item in resp.json().get("models", []) or []:
                    m_name = item.get("name")
                    if m_name:
                        ollama_models.append(str(m_name))
        except Exception:
            ollama_online = False

    voices = [
        {
            "voice_id": vid,
            "display_name": dname,
            "language": lang,
            "gender": gender,
            "provider_id": "kokoro_onnx",
        }
        for vid, dname, lang, gender in KOKORO_VOICE_CATALOG
    ]
    edge_pkg_ok = importlib.util.find_spec("edge_tts") is not None
    edge_voices = [
        {
            "voice_id": vid,
            "display_name": dname,
            "language": lang,
            "gender": gender,
            "provider_id": "edge_tts",
        }
        for vid, dname, lang, gender in EDGE_TTS_VOICE_CATALOG
    ]
    return {
        "kokoro": {
            "provider_id": "kokoro_onnx",
            "display_name": "Kokoro-82M v1.0 (Offline Neural TTS)",
            "license": "Apache-2.0",
            "requires_network": False,
            "package_installed": pkg_ok,
            "weights_ready": bool(w_info["ready"]),
            "ready": kokoro_ready,
            "size_bytes": int(w_info["total_bytes"]),
            "estimated_download_mb": 337.0,
            "weights_dir": str(weights_dir),
            "manifest": w_info.get("manifest"),
            "voice_count": len(voices),
            "voices": voices,
        },
        "edge_tts": {
            "provider_id": "edge_tts",
            "display_name": "Edge Neural TTS (Hindi, Hinglish & EN)",
            "license": "LGPL-3.0 (edge-tts)",
            "requires_network": True,
            "ready": edge_pkg_ok,
            "voice_count": len(edge_voices),
            "voices": edge_voices,
        },
        "windows_sapi": {
            "provider_id": "windows_sapi",
            "display_name": "Windows SAPI Desktop Fallback",
            "ready": sys.platform == "win32",
            "quality_tier": "standard_desktop",
            "requires_network": False,
        },
        "whisper": {
            "provider_id": "faster_whisper",
            "display_name": "Faster-Whisper (Offline Speech-to-Text)",
            "ready": whisper_ok,
            "requires_network": False,
        },
        "ollama": {
            "provider_id": "ollama",
            "display_name": "Ollama Local LLMs",
            "base_url": ollama_url,
            "online": ollama_online,
            "models": ollama_models,
        },
    }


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

    def _load_transcript_context(
        self,
        media_asset_id: Optional[str],
        segment_windows: List[Tuple[float, float]],
        max_lines: int = 10,
    ) -> List[str]:
        """Pull clean, substantive Whisper dialogue lines prioritized to the active B-roll windows."""
        if not media_asset_id:
            return []
        try:
            with sqlite_session(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(
                    """
                    SELECT start_time, end_time, text
                    FROM transcript_segments
                    WHERE media_asset_id = ?
                    ORDER BY start_time ASC
                    LIMIT 400
                    """,
                    (media_asset_id,),
                ).fetchall()
        except Exception:
            return []

        cleaned: List[Tuple[float, float, str]] = []
        seen_low: set[str] = set()
        for r in rows:
            txt = re.sub(r"\s+", " ", str(r["text"] or "")).strip()
            if len(txt) < 8 or _FILLER_TRANSCRIPT_RE.match(txt) or _TELEMETRY_LINE_RE.search(txt):
                continue
            low = txt.lower()
            if low in seen_low:
                continue
            seen_low.add(low)
            cleaned.append((float(r["start_time"] or 0.0), float(r["end_time"] or 0.0), txt))

        if not cleaned:
            return []

        chosen: List[str] = []
        if segment_windows:
            for s_t, e_t, txt in cleaned:
                if any(not (e_t < w_s - 0.8 or s_t > w_e + 0.8) for w_s, w_e in segment_windows):
                    chosen.append(txt)
                    if len(chosen) >= max_lines:
                        return chosen

        # Top up with evenly distributed dialogue lines across the video if window overlap was sparse
        if len(chosen) < min(4, len(cleaned)):
            chosen_set = set(chosen)
            remaining = [t for _, _, t in cleaned if t not in chosen_set]
            need = min(max_lines - len(chosen), len(remaining))
            if need > 0:
                step = max(1, len(remaining) / need)
                for i in range(need):
                    line = remaining[min(len(remaining) - 1, int(round(i * step)))]
                    if line not in chosen_set:
                        chosen.append(line)
                        chosen_set.add(line)
        return chosen[:max_lines]

    def _build_grounded_fallback_script(
        self,
        *,
        topic_str: str,
        delivery_style: str,
        transcript_lines: List[str],
        clean_summaries: List[str],
        max_words: int,
    ) -> str:
        """Build a tight, human-sounding commentary grounded strictly in real dialogue & clean scene notes."""
        style = (delivery_style or "storytelling").lower()
        if style in {"hype", "excited", "energetic"}:
            hook = f"Hold on — you have to see how intense {topic_str} gets right here!"
            closer = "That payoff hit way harder than expected."
        elif style in {"dramatic", "serious"}:
            hook = f"Watch this turning point in {topic_str} closely."
            closer = "Everything shifts after that single moment."
        elif style in {"emotional"}:
            hook = f"This moment in {topic_str} really lingers with you."
            closer = "It's the quiet details that make it hit so hard."
        elif style in {"explanatory", "documentary"}:
            hook = f"Let's break down what actually happens in {topic_str}."
            closer = "That's why this sequence works so well."
        elif style in {"humorous"}:
            hook = f"Okay, look at what just happened in {topic_str}!"
            closer = "You really couldn't script that timing."
        else:
            hook = f"Pay close attention to this moment in {topic_str}."
            closer = "And right there, the whole tone changes."

        body: List[str] = []
        if transcript_lines:
            # Ground directly in actual spoken dialogue (trimmed nicely for speech flow)
            trimmed_lines: List[str] = []
            for line in transcript_lines[:4]:
                ln = re.sub(r"\s+", " ", line).strip().rstrip(".!?")
                if len(ln.split()) > 16:
                    ln = " ".join(ln.split()[:16]).rstrip(",;:")
                if ln:
                    trimmed_lines.append(ln)
            if trimmed_lines:
                body.append(f'The scene opens with, "{trimmed_lines[0]}."')
            for extra in trimmed_lines[1:3]:
                body.append(f'Then the tension builds: "{extra}."')
            if len(trimmed_lines) >= 4:
                body.append(f'Right before the turn, we hear, "{trimmed_lines[3]}."')
        elif clean_summaries:
            for sm in clean_summaries[:3]:
                body.append(sm.rstrip(".!?") + ".")
        else:
            body.append(f"Notice the pacing and visual shift as the scene moves forward.")

        # Enforce strict word budget on COMPLETE sentences only (no mid-sentence cutoffs!)
        result_parts = [hook]
        budget = max(16, max_words)
        cur_words = len(hook.split())
        closer_words = len(closer.split())
        for bp in body:
            bw = len(bp.split())
            if cur_words + bw + closer_words <= budget or len(result_parts) == 1:
                result_parts.append(bp)
                cur_words += bw
            else:
                break
        if cur_words + closer_words <= budget + 4:
            result_parts.append(closer)

        if len(result_parts) >= 3:
            return f"{result_parts[0]} [pause 320ms] {' '.join(result_parts[1:-1])} [pause 260ms] {result_parts[-1]}"
        return " [pause 280ms] ".join(result_parts)

    def generate_script(self, req: ScriptGenerateRequest) -> ScriptGenerateResponse:
        """Generate an editable narration script grounded strictly in real dialogue & clean scene notes."""
        # 1. Sanitize scene summaries — NEVER feed debug telemetry like 'Multi-frame strip (35.5 KB)'!
        raw_summaries = list(req.scene_summaries)
        if not raw_summaries and req.media_asset_id:
            try:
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
                    raw_summaries = [str(r["summary_text"]).strip() for r in rows if r["summary_text"]]
            except Exception:
                raw_summaries = []
        clean_summaries = [s for s in (sanitize_scene_summary(x) for x in raw_summaries) if s]

        # 2. Load real Whisper transcript dialogue prioritized to the selected B-roll windows
        transcript_lines = [
            re.sub(r"\s+", " ", t).strip()
            for t in (req.transcript_lines or [])
            if t and len(t.strip()) >= 6 and not _TELEMETRY_LINE_RE.search(t)
        ]
        if not transcript_lines and req.media_asset_id:
            transcript_lines = self._load_transcript_context(req.media_asset_id, list(req.segment_windows or []))
        grounded_in_transcript = len(transcript_lines) > 0

        # Tight word budget (~2.1 words/sec) so SAPI narration stays right around target_duration_sec
        max_words = max(14, min(145, int(round(req.target_duration_sec * 2.1))))
        topic_str = (req.topic or req.rough_idea or "this scene").strip()
        used_ollama = False
        script_text = ""

        # 3. Optional local Ollama generation (quick health probe so offline hosts fail in <1.5s)
        ollama_url = getattr(self.settings, "ollama_base_url", "http://127.0.0.1:11434").rstrip("/")
        ollama_model = getattr(self.settings, "ollama_model", "") or "qwen3-vl:4b-instruct"
        if ollama_url and getattr(self.settings, "enable_ollama_script", True):
            ollama_ready = False
            try:
                ping = httpx.get(f"{ollama_url}/api/tags", timeout=1.5)
                ollama_ready = ping.status_code == 200
            except Exception:
                ollama_ready = False
            if ollama_ready:
                try:
                    dialogue_ctx = (
                        " | ".join(f'"{ln}"' for ln in transcript_lines[:6])
                        if transcript_lines
                        else "(No spoken dialogue transcript available)"
                    )
                    scene_ctx = (
                        "; ".join(clean_summaries[:5])
                        if clean_summaries
                        else "Focus directly on the spoken lines above."
                    )
                    prompt = (
                        f"You are a sharp short-form video creator writing a {req.delivery_style} voiceover "
                        f"in {req.language} for a {req.audience} audience.\n"
                        f"STRICT LENGTH: at most {max_words} words (~{int(req.target_duration_sec)}s spoken).\n"
                        f"Topic: {topic_str}\n"
                        f"Actual dialogue from the clips: {dialogue_ctx}\n"
                        f"Visual context: {scene_ctx}\n"
                        "RULES:\n"
                        "- React to or explain ONLY what is actually supported by the dialogue/visual context.\n"
                        "- Never mention metadata, frame strips, KB, motion scores, or system terms.\n"
                        "- Start with a natural, punchy 1-sentence hook and end with a crisp closing line.\n"
                        "- Output ONLY spoken words (optional [pause 300ms] markers allowed, no markdown, no preamble)."
                    )
                    r = httpx.post(
                        f"{ollama_url}/api/generate",
                        json={"model": ollama_model, "prompt": prompt, "stream": False},
                        timeout=25.0,
                    )
                    if r.status_code == 200:
                        cand = _sanitize_script_output(str(r.json().get("response") or ""))
                        if 8 <= len(cand.split()) <= max_words + 25:
                            script_text = cand
                            used_ollama = True
                except Exception:
                    used_ollama = False

        if not script_text:
            script_text = self._build_grounded_fallback_script(
                topic_str=topic_str,
                delivery_style=req.delivery_style,
                transcript_lines=transcript_lines,
                clean_summaries=clean_summaries,
                max_words=max_words,
            )

        plain_words = _strip_ssml_for_plain(script_text).split()
        wc = len(plain_words)
        est_dur = round(max(1.0, wc / 2.2), 2)
        return ScriptGenerateResponse(
            script=script_text,
            word_count=wc,
            estimated_duration_seconds=est_dur,
            used_ollama=used_ollama,
            grounded_in_transcript=grounded_in_transcript,
            delivery_style=req.delivery_style,
        )

    def _resolve_provider_for_voice(
        self,
        provider_id: Optional[str],
        voice_id: Optional[str],
        text: str,
    ) -> Tuple[BaseTtsProvider, TtsProviderCapability]:
        if provider_id:
            return self._select_provider(provider_id)
        vid = (voice_id or "").strip()
        if vid in _EDGE_VOICE_IDS:
            try:
                return self._select_provider("edge_tts")
            except Exception:
                pass
        return self._select_provider(None)

    def synthesize(self, req: TtsSynthesizeRequest) -> TtsSynthesizeResponse:
        provider, cap = self._resolve_provider_for_voice(req.provider_id, req.voice_id, req.text)
        tts_dir = self.layout.media / req.project_id / "_tts"
        tts_dir.mkdir(parents=True, exist_ok=True)
        out_wav = tts_dir / f"narration_{uuid.uuid4().hex[:10]}.wav"

        try:
            voice_used, sr = provider.synthesize(
                text=req.text,
                output_wav=out_wav,
                voice_id=req.voice_id,
                speaking_rate=req.speaking_rate,
                delivery_style=req.delivery_style,
                pronunciation_map=req.pronunciation_map,
                emotion_blending=req.emotion_blending,
                preferred_gender=req.preferred_gender,
            )
        except Exception as exc:
            if provider.provider_id == "edge_tts":
                logger.warning("edge_tts synthesis failed (%s); falling back to offline provider.", exc)
                provider, cap = self._select_provider("kokoro_onnx")
                voice_used, sr = provider.synthesize(
                    text=req.text,
                    output_wav=out_wav,
                    voice_id=None,
                    speaking_rate=req.speaking_rate,
                    delivery_style=req.delivery_style,
                    pronunciation_map=req.pronunciation_map,
                    emotion_blending=req.emotion_blending,
                    preferred_gender=req.preferred_gender,
                )
            else:
                raise
        emotion_summary = detect_sentence_emotion(req.text, req.delivery_style)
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
                        json.dumps({
                            "tts_provider": provider.provider_id,
                            "voice_id": voice_used,
                            "sample_rate": sr,
                            "emotion_profile": emotion_summary,
                            "emotion_blending": bool(req.emotion_blending),
                        }),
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
            emotion_profile_used=emotion_summary,
        )

    def synthesize_preview(
        self,
        *,
        text: str,
        provider_id: Optional[str] = None,
        voice_id: Optional[str] = None,
        delivery_style: str = "storytelling",
        speaking_rate: float = 1.0,
    ) -> Path:
        """Synthesize a short disposable WAV preview without writing into media_assets."""
        clean_text = (text or "").strip()[:240]
        if len(clean_text) < 2:
            raise ValidationError("Preview text must be at least 2 characters.")
        provider, _cap = self._resolve_provider_for_voice(provider_id, voice_id, clean_text)
        prev_dir = self.layout.temp / "tts_previews"
        prev_dir.mkdir(parents=True, exist_ok=True)
        # Keep directory tidy (retain latest 12 previews)
        existing = sorted(prev_dir.glob("preview_*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in existing[12:]:
            old.unlink(missing_ok=True)
        out_wav = prev_dir / f"preview_{uuid.uuid4().hex[:10]}.wav"
        try:
            provider.synthesize(
                text=clean_text,
                output_wav=out_wav,
                voice_id=voice_id,
                speaking_rate=max(0.65, min(1.5, float(speaking_rate))),
                delivery_style=delivery_style,
                pronunciation_map={},
                emotion_blending=True,
            )
        except Exception as exc:
            if provider.provider_id == "edge_tts":
                logger.warning("edge_tts preview failed (%s); falling back to offline Kokoro.", exc)
                fallback_prov, _ = self._select_provider("kokoro_onnx")
                fallback_prov.synthesize(
                    text=clean_text,
                    output_wav=out_wav,
                    voice_id=None,
                    speaking_rate=max(0.65, min(1.5, float(speaking_rate))),
                    delivery_style=delivery_style,
                    pronunciation_map={},
                    emotion_blending=True,
                )
            else:
                raise
        return out_wav
