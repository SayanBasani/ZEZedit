"""Conversational speech turn segmentation and dialogue grouping."""

import logging
import math
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover
    np = None

logger = logging.getLogger("zezedit.speech_segmentation")


@dataclass
class SegmentWord:
    word: str
    start: float
    end: float
    probability: float


@dataclass
class NormalizedSegment:
    start_time: float
    end_time: float
    text: str
    language: str
    confidence: float
    words: List[Dict[str, Any]]


@dataclass
class SpeechTurn:
    start_time: float
    end_time: float
    speaker_label: str
    text: str
    segment_indices: List[int]
    turn_type: str  # 'question', 'statement', 'exclamation'


def segment_dialogue_turns(
    segments: List[NormalizedSegment],
    pause_threshold_seconds: float = 0.8,
    max_turn_duration_seconds: float = 30.0,
) -> List[SpeechTurn]:
    """Group consecutive transcript segments into coherent speech turns.
    
    A new turn is created when:
    1. A pause > pause_threshold_seconds occurs between segments.
    2. A segment ends with strong sentence-ending punctuation followed by a pause.
    3. The turn exceeds max_turn_duration_seconds.
    """
    if not segments:
        return []

    turns: List[SpeechTurn] = []
    current_segment_indices: List[int] = []
    current_texts: List[str] = []
    turn_start = segments[0].start_time
    turn_end = segments[0].end_time
    speaker_counter = 1

    for idx, seg in enumerate(segments):
        text = seg.text.strip()
        if not text:
            continue

        if not current_segment_indices:
            current_segment_indices = [idx]
            current_texts = [text]
            turn_start = seg.start_time
            turn_end = seg.end_time
            continue

        pause = seg.start_time - turn_end
        turn_duration = seg.end_time - turn_start

        # Check turn break conditions
        should_break = False
        if pause >= pause_threshold_seconds:
            should_break = True
        elif turn_duration >= max_turn_duration_seconds:
            should_break = True
        elif current_texts[-1].endswith(("?", "!", ".", "।", "॥")) and pause >= (pause_threshold_seconds * 0.6):
            should_break = True

        if should_break:
            # Finalize previous turn
            combined_text = " ".join(current_texts).strip()
            turn_type = "statement"
            if combined_text.endswith(("?", "？")):
                turn_type = "question"
            elif combined_text.endswith(("!", "！")):
                turn_type = "exclamation"

            turns.append(
                SpeechTurn(
                    start_time=round(turn_start, 3),
                    end_time=round(turn_end, 3),
                    speaker_label=f"Speaker {speaker_counter}",
                    text=combined_text,
                    segment_indices=list(current_segment_indices),
                    turn_type=turn_type,
                )
            )

            # Alternate speaker label if pause suggests dialogue shift
            if pause >= (pause_threshold_seconds * 1.2):
                speaker_counter = 2 if speaker_counter == 1 else 1

            # Start new turn
            current_segment_indices = [idx]
            current_texts = [text]
            turn_start = seg.start_time
            turn_end = seg.end_time
        else:
            current_segment_indices.append(idx)
            current_texts.append(text)
            turn_end = seg.end_time

    # Finalize any remaining turn
    if current_segment_indices:
        combined_text = " ".join(current_texts).strip()
        turn_type = "statement"
        if combined_text.endswith(("?", "？")):
            turn_type = "question"
        elif combined_text.endswith(("!", "！")):
            turn_type = "exclamation"

        turns.append(
            SpeechTurn(
                start_time=round(turn_start, 3),
                end_time=round(turn_end, 3),
                speaker_label=f"Speaker {speaker_counter}",
                text=combined_text,
                segment_indices=list(current_segment_indices),
                turn_type=turn_type,
            )
        )

    logger.info("Grouped %d segments into %d speech turn(s)", len(segments), len(turns))
    return turns


def _extract_acoustic_voice_embedding(
    samples: "np.ndarray",
    sr: int,
) -> Optional["np.ndarray"]:
    """Compute lightweight 32-D vocal timbre embedding (log-mel spectral envelope + DCT + F0 pitch + ZCR)."""
    if np is None or samples.size < int(sr * 0.20):
        return None
    x = samples.astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(x * x)))
    if rms < 1e-3:
        return None
    # Pre-emphasis sharpens formants separating vocal tract identities; compute gate RMS after pre-emphasis
    x = np.append(x[0], x[1:] - 0.95 * x[:-1])
    post_rms = float(np.sqrt(np.mean(x * x)))
    if post_rms < 1e-4:
        return None

    frame_len = max(256, int(sr * 0.032))
    hop = max(128, frame_len // 2)
    win = np.hanning(frame_len).astype(np.float32)
    # Cap analyzed frames per turn for instant CPU speed
    max_frames = 40
    starts = list(range(0, max(1, len(x) - frame_len), hop))
    if len(starts) > max_frames:
        stride = len(starts) / float(max_frames)
        starts = [starts[int(i * stride)] for i in range(max_frames)]

    n_bands = 16
    freqs = np.fft.rfftfreq(frame_len, d=1.0 / sr)
    edges = np.geomspace(80.0, min(sr * 0.48, 7200.0), n_bands + 1)
    band_masks = [(freqs >= edges[i]) & (freqs < edges[i + 1]) for i in range(n_bands)]

    band_acc = np.zeros(n_bands, dtype=np.float32)
    zcr_vals: List[float] = []
    f0_vals: List[float] = []
    min_lag = max(1, int(sr / 360.0))
    max_lag = min(frame_len - 1, int(sr / 75.0))
    used = 0
    for st in starts:
        fr = x[st : st + frame_len]
        if fr.size < frame_len:
            continue
        f_rms = float(np.sqrt(np.mean(fr * fr)))
        if f_rms < post_rms * 0.35:
            continue
        mag = np.abs(np.fft.rfft(fr * win))
        for b_i, mask in enumerate(band_masks):
            band_acc[b_i] += float(np.log1p(np.mean(mag[mask]) * 100.0)) if np.any(mask) else 0.0
        zcr_vals.append(float(np.mean(np.abs(np.diff(np.signbit(fr))))))
        # Coarse pitch proxy via autocorrelation peak
        ac = np.correlate(fr, fr, mode="full")[frame_len - 1 :]
        if max_lag > min_lag and ac[0] > 1e-6:
            seg_ac = ac[min_lag:max_lag]
            peak_i = int(np.argmax(seg_ac))
            if float(seg_ac[peak_i] / ac[0]) >= 0.25:
                f0_vals.append((sr / float(min_lag + peak_i)) / 360.0)
        used += 1

    if used == 0:
        return None
    env = band_acc / float(used)
    env = env - float(np.mean(env))
    # 12 real DCT-like cepstral coefficients capturing vocal timbre
    idx_k = np.arange(1, 13, dtype=np.float32)[:, None]
    idx_n = np.arange(n_bands, dtype=np.float32)[None, :]
    cep = np.sum(env[None, :] * np.cos(math.pi * idx_k * (idx_n + 0.5) / n_bands), axis=1) / float(n_bands)

    f0_mean = float(np.mean(f0_vals)) if f0_vals else 0.45
    f0_std = float(np.std(f0_vals)) if f0_vals else 0.05
    zcr_mean = float(np.mean(zcr_vals)) if zcr_vals else 0.10
    zcr_std = float(np.std(zcr_vals)) if zcr_vals else 0.02

    vec = np.concatenate([
        env * 0.75,
        cep * 1.15,
        np.array([f0_mean * 2.2, f0_std * 0.8, zcr_mean * 1.4, zcr_std * 0.6], dtype=np.float32),
    ])
    norm = float(np.linalg.norm(vec))
    return (vec / norm) if norm > 1e-6 else None


def assign_acoustic_speakers(
    turns: List[SpeechTurn],
    wav_path: Optional[Path],
    *,
    similarity_threshold: float = 0.80,
    max_speakers: int = 6,
) -> List[SpeechTurn]:
    """Cluster speech_turns by acoustic vocal timbre (replaces naive pause-alternating Speaker 1/2).

    Gracefully leaves existing labels unchanged when NumPy or the 16kHz mono WAV file is unavailable.
    """
    if np is None or not turns or wav_path is None or not Path(wav_path).is_file():
        return turns

    embeddings: List[Optional["np.ndarray"]] = []
    try:
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            total_frames = wf.getnframes()
            if sr <= 0 or sw != 2:
                return turns
            for t in turns:
                f0 = max(0, min(total_frames, int(float(t.start_time) * sr)))
                f1 = max(f0, min(total_frames, int(float(t.end_time) * sr)))
                if (f1 - f0) < int(sr * 0.20):
                    embeddings.append(None)
                    continue
                wf.setpos(f0)
                raw = wf.readframes(f1 - f0)
                arr = np.frombuffer(raw, dtype=np.int16)
                if ch > 1:
                    arr = arr.reshape(-1, ch).mean(axis=1).astype(np.int16)
                embeddings.append(_extract_acoustic_voice_embedding(arr, sr))
    except Exception as exc:
        logger.debug("Acoustic speaker clustering skipped (%s): %s", wav_path, exc)
        return turns

    if sum(1 for e in embeddings if e is not None) < 2:
        return turns

    # Agglomerative centroid clustering across valid vocal embeddings
    clusters: List[Dict[str, Any]] = []
    for idx, emb in enumerate(embeddings):
        if emb is None:
            continue
        best_c = None
        best_sim = -1.0
        for ci, cl in enumerate(clusters):
            sim = float(np.dot(emb, cl["centroid"]))
            if sim >= similarity_threshold and sim > best_sim:
                best_sim = sim
                best_c = ci
        if best_c is None and len(clusters) >= max_speakers:
            best_c = max(range(len(clusters)), key=lambda ci: float(np.dot(emb, clusters[ci]["centroid"])))
        if best_c is not None:
            cl = clusters[best_c]
            cl["members"].append(idx)
            cl["vecs"].append(emb)
            mean_v = np.mean(np.stack(cl["vecs"], axis=0), axis=0)
            nrm = float(np.linalg.norm(mean_v))
            cl["centroid"] = (mean_v / nrm) if nrm > 1e-6 else mean_v
        else:
            clusters.append({"members": [idx], "vecs": [emb], "centroid": emb.copy()})

    # Assign Speaker 1..N ordered by earliest turn index
    clusters.sort(key=lambda cl: min(cl["members"]))
    assigned_by_idx: Dict[int, str] = {}
    for spk_num, cl in enumerate(clusters, start=1):
        label = f"Speaker {spk_num}"
        for m_idx in cl["members"]:
            assigned_by_idx[m_idx] = label

    last_label = "Speaker 1"
    for idx, t in enumerate(turns):
        if idx in assigned_by_idx:
            t.speaker_label = assigned_by_idx[idx]
            last_label = t.speaker_label
        else:
            t.speaker_label = last_label

    logger.info("Acoustic speaker clustering assigned %d speaker(s) across %d turn(s)", len(clusters), len(turns))
    return turns
