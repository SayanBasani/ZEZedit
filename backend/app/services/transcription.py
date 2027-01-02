"""Faster-Whisper CPU transcription provider with word and segment normalization."""

import logging
import os
import tempfile
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Compatibility patch for PyAV 14+ with faster-whisper
try:
    import av
    if hasattr(av, "open"):
        _orig_av_open = av.open
        def _compat_av_open(*args, **kwargs):
            kwargs.pop("metadata_errors", None)
            return _orig_av_open(*args, **kwargs)
        av.open = _compat_av_open
except ImportError:
    pass

from app.core.errors import ProcessingError
from app.services.speech_segmentation import NormalizedSegment

logger = logging.getLogger("zezedit.transcription")

# Singleton process-level model cache to prevent repeated HuggingFace downloads and reloads
_WHISPER_CACHE: Dict[Tuple[str, str, str, int], Any] = {}
_CACHE_LOCK = threading.Lock()

SUPPORTED_WHISPER_MODELS: Tuple[str, ...] = (
    "tiny",
    "base",
    "small",
    "medium",
    "large-v3-turbo",
    "large-v3",
)

# ZE-28.6: Guides Faster-Whisper decoder on code-switched Hindi/English (Hinglish) & Devanagari punctuation
HINGLISH_INITIAL_PROMPT = (
    "यह हिंदी और English (Hinglish) dialogue है। "
    "Use clear punctuation (। ? ! , .) and preserve natural Hindi/Hinglish wording."
)


def resolve_whisper_model_size(requested: Optional[str]) -> str:
    """Validate requested Whisper model size against safe CPU/local allowlist."""
    val = (requested or "tiny").strip().lower()
    return val if val in SUPPORTED_WHISPER_MODELS else "tiny"


def resolve_transcription_language(
    container_lang: Optional[str],
    *,
    explicit_language: Optional[str] = None,
    trust_container_tag: bool = False,
) -> Optional[str]:
    """Return explicit/trusted language code, or ``None`` to probe spoken audio directly.

    ZE-28.6: MKV/MP4 tracks frequently carry noisy default ``eng`` metadata tags on Hindi/Japanese
    uploads. Passing ``None`` lets Faster-Whisper detect the real spoken language from audio.
    """
    if explicit_language:
        norm = str(explicit_language).strip().lower()
        if norm in ("hi-in", "hinglish"):
            return "hi"
        if norm and norm not in ("auto", "und", "unknown", "none"):
            return norm[:2]
    if trust_container_tag and container_lang:
        norm = str(container_lang).strip().lower()
        if norm and norm not in ("auto", "und", "unknown", "none"):
            return norm[:2]
    return None


@dataclass
class TranscriptionResult:
    detected_language: str
    language_probability: float
    duration_seconds: float
    segments: List[NormalizedSegment]


class WhisperTranscriber:
    """Wrapper around faster-whisper WhisperModel running on CPU with int8 quantization."""

    def __init__(
        self,
        model_size: str = "tiny",
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 4,
    ) -> None:
        self.model_size = resolve_whisper_model_size(model_size)
        self.device = device
        self.compute_type = compute_type
        self.cpu_threads = cpu_threads

    def _get_model(self):
        cache_key = (self.model_size, self.device, self.compute_type, self.cpu_threads)
        with _CACHE_LOCK:
            if cache_key in _WHISPER_CACHE:
                return _WHISPER_CACHE[cache_key]

            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise ProcessingError(
                    "faster-whisper is not installed. Please install faster-whisper to enable transcription."
                ) from exc

            logger.info(
                "Loading Faster-Whisper model '%s' on %s (%s, %d threads)",
                self.model_size,
                self.device,
                self.compute_type,
                self.cpu_threads,
            )
            model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
            )
            _WHISPER_CACHE[cache_key] = model
            return model

    def transcribe(
        self,
        audio_path: Path,
        language: Optional[str] = None,
        word_timestamps: bool = True,
        beam_size: int = 2,
        vad_filter: bool = True,
        initial_prompt: Optional[str] = None,
        progress_callback: Optional[Callable[[float, float, str], None]] = None,
    ) -> TranscriptionResult:
        """Transcribe an audio file (preferably 16kHz mono WAV) into normalized segments with streaming progress."""
        if not audio_path.exists():
            raise ProcessingError(f"Audio file does not exist: {audio_path}")

        model = self._get_model()
        eff_lang = (language or "").strip().lower() or None
        if eff_lang in ("auto", "hinglish"):
            if eff_lang == "hinglish" and not initial_prompt:
                initial_prompt = HINGLISH_INITIAL_PROMPT
            eff_lang = "hi" if eff_lang == "hinglish" else None
        elif eff_lang in ("hi", "hi-in"):
            eff_lang = "hi"
            if not initial_prompt:
                initial_prompt = HINGLISH_INITIAL_PROMPT

        logger.info("Transcribing audio %s with Faster-Whisper (%s, lang=%s, vad=%s, beam=%d)...", audio_path.name, self.model_size, eff_lang or "auto", vad_filter, beam_size)
        try:
            # For very long WAV audio (>30 min), transcribe in 15-minute chunks to avoid 10GB+ STFT numpy OOM
            chunk_seconds = 900.0
            wav_duration = 0.0
            if audio_path.suffix.lower() == ".wav":
                try:
                    with wave.open(str(audio_path), "rb") as wf:
                        fr = wf.getframerate()
                        if fr > 0:
                            wav_duration = wf.getnframes() / float(fr)
                except Exception:
                    wav_duration = 0.0

            if wav_duration > 1800.0:
                return self._transcribe_wav_chunked(
                    model=model,
                    audio_path=audio_path,
                    total_duration=wav_duration,
                    chunk_seconds=chunk_seconds,
                    language=eff_lang,
                    word_timestamps=word_timestamps,
                    beam_size=beam_size,
                    vad_filter=vad_filter,
                    initial_prompt=initial_prompt,
                    progress_callback=progress_callback,
                )

            transcribe_kwargs: Dict[str, Any] = {
                "language": eff_lang,
                "beam_size": max(1, int(beam_size)),
                "word_timestamps": word_timestamps,
                "vad_filter": vad_filter,
                "vad_parameters": dict(min_silence_duration_ms=450) if vad_filter else None,
            }
            if initial_prompt:
                transcribe_kwargs["initial_prompt"] = initial_prompt
            raw_segments, info = model.transcribe(str(audio_path), **transcribe_kwargs)

            total_duration = float(info.duration) if hasattr(info, "duration") and info.duration else 0.0

            normalized_segments: List[NormalizedSegment] = []
            for seg in raw_segments:
                seg_text = seg.text.strip()
                if not seg_text:
                    continue

                words_data: List[Dict[str, Any]] = []
                if hasattr(seg, "words") and seg.words:
                    for w in seg.words:
                        words_data.append(
                            {
                                "word": w.word,
                                "start": round(float(w.start), 3),
                                "end": round(float(w.end), 3),
                                "probability": round(float(w.probability), 3) if hasattr(w, "probability") else 1.0,
                            }
                        )

                # Estimate confidence from avg_logprob if available
                confidence = 1.0
                if hasattr(seg, "avg_logprob") and seg.avg_logprob is not None:
                    import math
                    confidence = round(max(0.0, min(1.0, math.exp(seg.avg_logprob))), 3)

                norm_seg = NormalizedSegment(
                    start_time=round(float(seg.start), 3),
                    end_time=round(float(seg.end), 3),
                    text=seg_text,
                    language=info.language,
                    confidence=confidence,
                    words=words_data,
                )
                normalized_segments.append(norm_seg)

                # Dispatch streaming progress callback
                if progress_callback and total_duration > 0.0:
                    try:
                        progress_callback(float(seg.end), total_duration, seg_text)
                    except Exception as p_err:
                        logger.debug("Transcription progress callback error: %s", p_err)

            # If VAD filter was requested and yielded 0 segments, fall back cleanly without VAD
            if not normalized_segments and vad_filter:
                logger.info("VAD filter yielded 0 segments for %s; retrying without VAD filter", audio_path.name)
                fb_kwargs: Dict[str, Any] = {
                    "language": eff_lang,
                    "beam_size": max(1, int(beam_size)),
                    "word_timestamps": word_timestamps,
                    "vad_filter": False,
                }
                if initial_prompt:
                    fb_kwargs["initial_prompt"] = initial_prompt
                raw_segments, info = model.transcribe(str(audio_path), **fb_kwargs)
                total_duration = float(info.duration) if hasattr(info, "duration") and info.duration else total_duration
                for seg in raw_segments:
                    seg_text = seg.text.strip()
                    if not seg_text:
                        continue
                    words_data = []
                    if hasattr(seg, "words") and seg.words:
                        for w in seg.words:
                            words_data.append(
                                {
                                    "word": w.word,
                                    "start": round(float(w.start), 3),
                                    "end": round(float(w.end), 3),
                                    "probability": round(float(w.probability), 3) if hasattr(w, "probability") else 1.0,
                                }
                            )
                    confidence = 1.0
                    if hasattr(seg, "avg_logprob") and seg.avg_logprob is not None:
                        import math
                        confidence = round(max(0.0, min(1.0, math.exp(seg.avg_logprob))), 3)
                    norm_seg = NormalizedSegment(
                        start_time=round(float(seg.start), 3),
                        end_time=round(float(seg.end), 3),
                        text=seg_text,
                        language=info.language,
                        confidence=confidence,
                        words=words_data,
                    )
                    normalized_segments.append(norm_seg)
                    if progress_callback and total_duration > 0.0:
                        try:
                            progress_callback(float(seg.end), total_duration, seg_text)
                        except Exception:
                            pass

            logger.info(
                "Transcription complete: %d segments detected (language: %s, prob: %.2f)",
                len(normalized_segments),
                info.language,
                info.language_probability,
            )

            return TranscriptionResult(
                detected_language=info.language,
                language_probability=round(float(info.language_probability), 3),
                duration_seconds=round(total_duration, 3),
                segments=normalized_segments,
            )

        except Exception as exc:
            logger.error("Whisper transcription failed: %s", exc)
            raise ProcessingError(f"Transcription failed: {exc}") from exc

    def _transcribe_wav_chunked(
        self,
        model: Any,
        audio_path: Path,
        total_duration: float,
        chunk_seconds: float,
        language: Optional[str],
        word_timestamps: bool,
        beam_size: int,
        vad_filter: bool,
        initial_prompt: Optional[str] = None,
        progress_callback: Optional[Callable[[float, float, str], None]] = None,
    ) -> TranscriptionResult:
        """Transcribe long WAV files in bounded chunks to prevent multi-GB numpy allocation OOM."""
        import math

        logger.info(
            "Using chunked Whisper transcription for %.1fs audio (%s, chunk=%.0fs)",
            total_duration,
            audio_path.name,
            chunk_seconds,
        )
        normalized_segments: List[NormalizedSegment] = []
        detected_language = language or "en"
        lang_prob = 1.0
        first_chunk = True

        with wave.open(str(audio_path), "rb") as wf:
            params = wf.getparams()
            framerate = params.framerate
            nframes_total = params.nframes
            frames_per_chunk = int(chunk_seconds * framerate)
            offset_frames = 0

            while offset_frames < nframes_total:
                chunk_offset_sec = offset_frames / float(framerate)
                wf.setpos(offset_frames)
                raw_bytes = wf.readframes(frames_per_chunk)
                if not raw_bytes:
                    break

                tmp_fd, tmp_name = tempfile.mkstemp(suffix=".wav", prefix="zez_whisper_chunk_")
                os.close(tmp_fd)
                try:
                    with wave.open(tmp_name, "wb") as out_wf:
                        out_wf.setnchannels(params.nchannels)
                        out_wf.setsampwidth(params.sampwidth)
                        out_wf.setframerate(framerate)
                        out_wf.writeframes(raw_bytes)

                    # ZE-28.6: Re-probe spoken language if chunk 1 had low confidence (<0.70) instead of locking a bad guess
                    chunk_lang = language if language else (detected_language if (not first_chunk and lang_prob >= 0.70) else None)
                    c_kwargs: Dict[str, Any] = {
                        "language": chunk_lang,
                        "beam_size": max(1, int(beam_size)),
                        "word_timestamps": word_timestamps,
                        "vad_filter": vad_filter,
                        "vad_parameters": dict(min_silence_duration_ms=450) if vad_filter else None,
                    }
                    if initial_prompt:
                        c_kwargs["initial_prompt"] = initial_prompt
                    raw_segments, info = model.transcribe(tmp_name, **c_kwargs)
                    info_prob = round(float(getattr(info, "language_probability", 1.0) or 1.0), 3)
                    if (first_chunk or info_prob > lang_prob) and hasattr(info, "language") and info.language:
                        detected_language = info.language
                        lang_prob = info_prob
                        first_chunk = False

                    chunk_segs = list(raw_segments)
                    if not chunk_segs and vad_filter:
                        c_fb: Dict[str, Any] = {
                            "language": language or (detected_language if lang_prob >= 0.70 else None),
                            "beam_size": max(1, int(beam_size)),
                            "word_timestamps": word_timestamps,
                            "vad_filter": False,
                        }
                        if initial_prompt:
                            c_fb["initial_prompt"] = initial_prompt
                        raw_segments, _ = model.transcribe(tmp_name, **c_fb)
                        chunk_segs = list(raw_segments)

                    for seg in chunk_segs:
                        seg_text = seg.text.strip()
                        if not seg_text:
                            continue
                        words_data: List[Dict[str, Any]] = []
                        if hasattr(seg, "words") and seg.words:
                            for w in seg.words:
                                words_data.append(
                                    {
                                        "word": w.word,
                                        "start": round(chunk_offset_sec + float(w.start), 3),
                                        "end": round(chunk_offset_sec + float(w.end), 3),
                                        "probability": round(float(w.probability), 3) if hasattr(w, "probability") else 1.0,
                                    }
                                )
                        confidence = 1.0
                        if hasattr(seg, "avg_logprob") and seg.avg_logprob is not None:
                            confidence = round(max(0.0, min(1.0, math.exp(seg.avg_logprob))), 3)

                        abs_end = round(chunk_offset_sec + float(seg.end), 3)
                        normalized_segments.append(
                            NormalizedSegment(
                                start_time=round(chunk_offset_sec + float(seg.start), 3),
                                end_time=abs_end,
                                text=seg_text,
                                language=detected_language,
                                confidence=confidence,
                                words=words_data,
                            )
                        )
                        if progress_callback and total_duration > 0.0:
                            try:
                                progress_callback(abs_end, total_duration, seg_text)
                            except Exception:
                                pass
                finally:
                    try:
                        os.remove(tmp_name)
                    except OSError:
                        pass

                offset_frames += frames_per_chunk

        return TranscriptionResult(
            detected_language=detected_language,
            language_probability=lang_prob,
            duration_seconds=round(total_duration, 3),
            segments=normalized_segments,
        )
