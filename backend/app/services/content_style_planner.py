"""Phase 6 Content-Specific & Information Style Planners (ZE-6.1 & ZE-6.2).

Implements:
- Style 12: Transcript-Based Edit (complete-sentence guard, silence trim, subtitles OFF default)
- Style 21: Educational / Explainer Edit (explanatory scoring, logical sequence, zero mid-word cuts)
- Style 20: Comedy / Meme Edit (setup-to-punchline preservation + optional SFX/hook)
- Style 22: Sports Highlight Edit (sport-agnostic action/play ranking + optional peak slow-mo)
- Style 23: Gaming Montage (game-agnostic high-intensity gameplay ranking + optional beat sync/SFX)
- Style 24: Travel / Aesthetic Montage (scenic/location progression + smooth dissolve & warm grade)
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel

from app.models.timeline import SpeedInterpolation, SpeedSegment
from app.services.editing_plan_compiler import EditingPlanSegment
from app.services.music_analyzer import MusicTrackAnalysis
from app.services.beat_sync_planner import BeatSyncClipInput, match_clips_to_music_sections
from app.services.shot_suitability_engine import (
    classify_shot_and_effect_suitability,
    compute_speech_density,
    load_speech_intervals_for_assets,
)
from app.services.style_registry import ResolvedStyleConfig
from app.services.universal_moment_index import MomentIndexEntry

_EXPLAINER_KEYWORDS = (
    "because", "therefore", "however", "first", "second", "third", "step",
    "how to", "why", "reason", "key", "important", "remember", "tip",
    "example", "mistake", "instead", "means", "actually", "secret", "lesson",
    "summary", "conclusion", "result", "learned",
)

_HOOK_QUESTION_WORDS = ("how", "why", "what", "when", "did you", "here is", "watch", "listen", "stop")

_HUMOR_KEYWORDS = (
    "funny", "laugh", "haha", "joke", "hilarious", "crazy", "wait", "bro",
    "no way", "oh no", "oops", "fail", "plot twist", "prank", "meme", "seriously",
)

_SENTENCE_END_RE = re.compile(r"[.!?…]+[\"'”’\)]*$")


class SpeechUnit(BaseModel):
    """Normalized complete speech/transcript unit sourced from speech_turns or transcript_segments."""

    id: str
    media_asset_id: str
    start_time: float
    end_time: float
    text: str
    speaker_label: Optional[str] = None
    words: List[Dict[str, Any]] = []

    @property
    def duration(self) -> float:
        return max(0.05, self.end_time - self.start_time)

    @property
    def is_complete_sentence(self) -> bool:
        return bool(_SENTENCE_END_RE.search(self.text.strip()))


def load_speech_units(
    db_path: Path,
    media_asset_ids: List[str],
) -> List[SpeechUnit]:
    """Load speech units across 1+ videos, preferring speech_turns and falling back to transcript_segments."""
    if not media_asset_ids:
        return []
    ph = ",".join("?" for _ in media_asset_ids)
    units: List[SpeechUnit] = []
    from app.db.connection import sqlite_session

    with sqlite_session(db_path) as conn:
        conn.row_factory = sqlite3.Row
        seg_rows = conn.execute(
            f"""
            SELECT id, media_asset_id, start_time, end_time, text, words_json
            FROM transcript_segments
            WHERE media_asset_id IN ({ph})
            ORDER BY media_asset_id, start_time ASC
            """,
            media_asset_ids,
        ).fetchall()

        turn_rows = conn.execute(
            f"""
            SELECT id, media_asset_id, start_time, end_time, speaker_label, text
            FROM speech_turns
            WHERE media_asset_id IN ({ph})
            ORDER BY media_asset_id, start_time ASC
            """,
            media_asset_ids,
        ).fetchall()

    words_by_media: Dict[str, List[Dict[str, Any]]] = {}
    for sr in seg_rows:
        try:
            ws = json.loads(sr["words_json"] or "[]")
            if isinstance(ws, list):
                words_by_media.setdefault(str(sr["media_asset_id"]), []).extend(
                    w for w in ws if isinstance(w, dict)
                )
        except (TypeError, json.JSONDecodeError):
            pass

    if turn_rows:
        for tr in turn_rows:
            s_t, e_t = float(tr["start_time"]), float(tr["end_time"])
            txt = str(tr["text"] or "").strip()
            if e_t <= s_t + 0.1 or not txt:
                continue
            mid = str(tr["media_asset_id"])
            local_words = [
                w for w in words_by_media.get(mid, [])
                if float(w.get("end", 0.0)) >= s_t - 0.05 and float(w.get("start", 0.0)) <= e_t + 0.05
            ]
            units.append(
                SpeechUnit(
                    id=str(tr["id"]),
                    media_asset_id=mid,
                    start_time=round(s_t, 3),
                    end_time=round(e_t, 3),
                    text=txt,
                    speaker_label=tr["speaker_label"],
                    words=local_words,
                )
            )
    else:
        for sr in seg_rows:
            s_t, e_t = float(sr["start_time"]), float(sr["end_time"])
            txt = str(sr["text"] or "").strip()
            if e_t <= s_t + 0.1 or not txt:
                continue
            try:
                ws = json.loads(sr["words_json"] or "[]")
                ws_list = [w for w in ws if isinstance(w, dict)] if isinstance(ws, list) else []
            except (TypeError, json.JSONDecodeError):
                ws_list = []
            units.append(
                SpeechUnit(
                    id=str(sr["id"]),
                    media_asset_id=str(sr["media_asset_id"]),
                    start_time=round(s_t, 3),
                    end_time=round(e_t, 3),
                    text=txt,
                    words=ws_list,
                )
            )
    return units


def _lookup_media_durations(db_path: Optional[Path], media_asset_ids: List[str]) -> Dict[str, float]:
    if not db_path or not media_asset_ids:
        return {}
    ph = ",".join("?" for _ in media_asset_ids)
    from app.db.connection import sqlite_session

    out: Dict[str, float] = {}
    try:
        with sqlite_session(db_path) as conn:
            rows = conn.execute(
                f"SELECT id, duration_seconds FROM media_assets WHERE id IN ({ph})",
                list(set(media_asset_ids)),
            ).fetchall()
            for r in rows:
                dur = float(r[1] or 0.0)
                if dur > 0.1:
                    out[str(r[0])] = dur
    except Exception:
        pass
    return out


def snap_speech_unit_boundaries(
    unit: SpeechUnit,
    *,
    trim_silence: bool = True,
    pad_sec: float = 0.12,
    max_duration: Optional[float] = None,
) -> Tuple[float, float]:
    """Ensure cuts NEVER slice mid-word or overshoot media duration while trimming dead silence."""
    s_t, e_t = unit.start_time, unit.end_time
    if trim_silence and unit.words:
        valid_starts = [float(w["start"]) for w in unit.words if "start" in w]
        valid_ends = [float(w["end"]) for w in unit.words if "end" in w]
        if valid_starts and valid_ends:
            first_w = min(valid_starts)
            last_w = max(valid_ends)
            # Only trim if there is genuine silence margin, keeping safe pad so no consonant is clipped
            s_t = max(0.0, min(first_w - pad_sec, max(s_t, first_w - pad_sec)))
            e_t = max(s_t + 0.2, last_w + pad_sec)
    if max_duration is not None and max_duration > 0.2:
        e_t = min(float(max_duration), e_t)
        s_t = min(s_t, max(0.0, e_t - 0.15))
    return round(max(0.0, s_t), 3), round(max(s_t + 0.15, e_t), 3)


def _group_complete_sentences(units: List[SpeechUnit]) -> List[SpeechUnit]:
    """Merge trailing fragments lacking terminal punctuation with the next unit on same asset."""
    if not units:
        return []
    grouped: List[SpeechUnit] = []
    idx = 0
    while idx < len(units):
        curr = units[idx]
        merged_words = list(curr.words)
        merged_text = curr.text
        end_t = curr.end_time
        while (
            not _SENTENCE_END_RE.search(merged_text.strip())
            and idx + 1 < len(units)
            and units[idx + 1].media_asset_id == curr.media_asset_id
            and (units[idx + 1].start_time - end_t) <= 1.2
            and (units[idx + 1].end_time - curr.start_time) <= 20.0
        ):
            idx += 1
            nxt = units[idx]
            merged_text = f"{merged_text.rstrip()} {nxt.text.lstrip()}"
            end_t = nxt.end_time
            merged_words.extend(nxt.words)
        grouped.append(
            SpeechUnit(
                id=curr.id,
                media_asset_id=curr.media_asset_id,
                start_time=curr.start_time,
                end_time=end_t,
                text=merged_text,
                speaker_label=curr.speaker_label,
                words=merged_words,
            )
        )
        idx += 1
    return grouped


def plan_transcript_or_educational(
    db_path: Path,
    media_asset_ids: List[str],
    pool: List[MomentIndexEntry],
    style_cfg: ResolvedStyleConfig,
    *,
    is_educational: bool = False,
    topic_filter: Optional[str] = None,
    trim_silence: bool = True,
    target_duration_sec: float = 45.0,
    warnings: Optional[List[str]] = None,
) -> List[EditingPlanSegment]:
    """ZE-6.1: Styles 12 (Transcript-Based) & 21 (Educational/Explainer) with zero mid-sentence cuts."""
    raw_units = load_speech_units(db_path, media_asset_ids)
    units = _group_complete_sentences(raw_units)
    if not units:
        if warnings is not None:
            warnings.append("No transcript segments found; falling back to visual/scene moments.")
        return [
            EditingPlanSegment(
                source_media_id=m.media_asset_id,
                source_in=round(m.start_time, 3),
                source_out=round(m.end_time, 3),
                label=m.summary_text[:48] or f"Scene {m.scene_index + 1}",
            )
            for m in pool[: max(1, min(6, len(pool)))]
        ]

    topic_toks = [t for t in (topic_filter or "").lower().split() if t]
    scored: List[Tuple[SpeechUnit, float]] = []
    for u in units:
        low = u.text.lower()
        if topic_toks and not any(t in low for t in topic_toks):
            continue
        score = 0.4 if u.is_complete_sentence else 0.1
        word_count = len(low.split())
        # Prefer substantial complete thoughts (4..50 words)
        if 4 <= word_count <= 50:
            score += 0.35
        elif word_count >= 2:
            score += 0.15

        if is_educational:
            exp_hits = sum(1 for kw in _EXPLAINER_KEYWORDS if kw in low)
            score += min(0.8, exp_hits * 0.22)
            if any(hq in low for hq in _HOOK_QUESTION_WORDS) or "?" in low:
                score += 0.25
        else:
            if any(ch in u.text for ch in ("?", "!")):
                score += 0.25
            score += min(0.35, word_count / 40.0)
        scored.append((u, score))

    if not scored:
        # Topic filter returned no matches; fall back cleanly with warning
        if warnings is not None and topic_filter:
            warnings.append(f"No speech units matched topic '{topic_filter}'; using top complete statements.")
        scored = [(u, 0.5 + (0.3 if u.is_complete_sentence else 0.0)) for u in units]

    scored.sort(key=lambda x: x[1], reverse=True)
    media_durs = _lookup_media_durations(db_path, media_asset_ids)

    # Select whole complete sentences up to target_duration_sec (NEVER truncate mid-sentence!)
    chosen: List[SpeechUnit] = []
    acc = 0.0
    for u, _sc in scored:
        s_in, s_out = snap_speech_unit_boundaries(
            u,
            trim_silence=trim_silence,
            max_duration=media_durs.get(u.media_asset_id),
        )
        dur = max(0.2, s_out - s_in)
        if chosen and (acc + dur) > target_duration_sec:
            continue
        chosen.append(u)
        acc += dur
        if acc >= target_duration_sec * 0.9:
            break

    if not chosen:
        chosen = [scored[0][0]]

    # Educational keeps logical chronological flow (with optional question hook first if clearly an intro)
    chosen.sort(key=lambda u: (u.media_asset_id, u.start_time))
    if is_educational and len(chosen) >= 3:
        q_idx = next((i for i, u in enumerate(chosen) if "?" in u.text), None)
        if q_idx is not None and q_idx != 0:
            q_unit = chosen.pop(q_idx)
            chosen.insert(0, q_unit)

    segments: List[EditingPlanSegment] = []
    for u in chosen:
        s_in, s_out = snap_speech_unit_boundaries(
            u,
            trim_silence=trim_silence,
            max_duration=media_durs.get(u.media_asset_id),
        )
        # ZE-28.5: Merge adjacent overlapping/micro-gap transcript units on same asset to eliminate jagged cuts
        if (
            not is_educational
            and segments
            and segments[-1].source_media_id == u.media_asset_id
            and s_in <= segments[-1].source_out + 0.18
        ):
            prev = segments[-1]
            merged_out = max(prev.source_out, s_out)
            if u.media_asset_id in media_durs:
                merged_out = min(media_durs[u.media_asset_id], merged_out)
            segments[-1] = prev.model_copy(
                update={
                    "source_out": round(merged_out, 3),
                    "metadata": {
                        **prev.metadata,
                        "complete_sentence": bool(prev.metadata.get("complete_sentence") or u.is_complete_sentence),
                    },
                }
            )
            continue
        segments.append(
            EditingPlanSegment(
                source_media_id=u.media_asset_id,
                source_in=s_in,
                source_out=s_out,
                label=u.text[:48],
                metadata={
                    "speech_unit_id": u.id,
                    "complete_sentence": u.is_complete_sentence,
                    "speaker_label": u.speaker_label,
                    "subtitles_auto_added": False,
                },
            )
        )
    return segments


def plan_comedy_meme(
    db_path: Path,
    media_asset_ids: List[str],
    pool: List[MomentIndexEntry],
    style_cfg: ResolvedStyleConfig,
    *,
    preserve_setup_sec: float = 1.5,
    target_duration_sec: float = 30.0,
) -> List[EditingPlanSegment]:
    """ZE-6.2 Style 20: Preserve setup-to-punchline comedic timing across speech & visual cues."""
    units = load_speech_units(db_path, media_asset_ids)
    media_durs = _lookup_media_durations(db_path, media_asset_ids)
    candidates: List[Tuple[str, float, float, float, str]] = []  # (media_id, start, end, score, label)

    for u in units:
        low = u.text.lower()
        hits = sum(1 for kw in _HUMOR_KEYWORDS if kw in low)
        punct = 0.25 if ("!" in u.text or "?" in u.text) else 0.0
        sc = hits * 0.35 + punct + (0.2 if u.is_complete_sentence else 0.0)
        if hits > 0 or punct > 0:
            s_in = max(0.0, u.start_time - preserve_setup_sec)
            s_out = max(s_in + 0.5, u.end_time + 0.35)
            # ZE-28.5: Clamp +0.35s tail pad against real media duration to avoid overshoot
            max_dur = media_durs.get(u.media_asset_id)
            if max_dur is not None and max_dur > 0.2:
                s_out = min(max_dur, s_out)
                s_in = min(s_in, max(0.0, s_out - 0.3))
            candidates.append((u.media_asset_id, round(s_in, 3), round(max(s_in + 0.15, s_out), 3), sc, u.text[:44]))

    for m in pool:
        emo_sc = float(m.emotions.get("joy", 0.0)) + float(m.emotions.get("surprise", 0.0)) * 0.8
        gen_sc = float(m.genres.get("comedy", 0.0)) + float(m.actions.get("reaction_gesture", 0.0)) * 0.5
        low = m.summary_text.lower()
        kw_sc = 0.35 if any(kw in low for kw in _HUMOR_KEYWORDS) else 0.0
        sc = emo_sc + gen_sc + kw_sc + m.motion_score * 0.15
        s_in = max(0.0, m.start_time - min(preserve_setup_sec, 0.8))
        candidates.append((m.media_asset_id, round(s_in, 3), round(m.end_time, 3), sc, m.summary_text[:44] or f"Scene {m.scene_index + 1}"))

    candidates.sort(key=lambda x: x[3], reverse=True)
    chosen: List[Tuple[str, float, float, float, str]] = []
    acc = 0.0
    for item in candidates:
        mid, s_in, s_out, sc, lbl = item
        if any(c[0] == mid and not (s_out <= c[1] or s_in >= c[2]) for c in chosen):
            continue
        dur = max(0.4, s_out - s_in)
        if chosen and acc + dur > target_duration_sec:
            continue
        chosen.append(item)
        acc += dur
        if acc >= target_duration_sec * 0.9:
            break
    if not chosen and candidates:
        chosen = [candidates[0]]

    chosen.sort(key=lambda x: (x[0], x[1]))
    return [
        EditingPlanSegment(
            source_media_id=mid,
            source_in=s_in,
            source_out=s_out,
            label=lbl,
            metadata={"comedy_setup_preserved_sec": preserve_setup_sec},
        )
        for mid, s_in, s_out, _sc, lbl in chosen
    ]


def plan_sports_or_gaming(
    pool: List[MomentIndexEntry],
    style_cfg: ResolvedStyleConfig,
    music_analysis: Optional[MusicTrackAnalysis],
    *,
    is_gaming: bool = False,
    slow_mo_on_peak: bool = True,
    target_duration_sec: float = 30.0,
    music_start_time: Optional[float] = None,
    music_end_time: Optional[float] = None,
    beat_sensitivity: float = 0.75,
    cut_density: str = "high",
    db_path: Optional[Path] = None,
) -> Tuple[Optional[float], Optional[float], List[EditingPlanSegment]]:
    """ZE-6.2 Styles 22 (Sports) & 23 (Gaming): Sport/game-agnostic peak highlight ranking."""
    keys = (
        ("gameplay_event", "explosion_impact", "physical_action_combat", "gaming", "action", "triumph")
        if is_gaming
        else ("sports_play", "celebration_triumph", "chase_motion", "sports", "triumph", "action")
    )

    # ZE-30.5: Exclude static talking / pan-only scenes from sports_highlight and gaming_montage
    # when enough suitable non-talking candidates exist.
    speech_by_asset = (
        load_speech_intervals_for_assets(db_path, [m.media_asset_id for m in pool])
        if db_path and pool
        else {}
    )
    suitable_pool = [
        m
        for m in pool
        if not classify_shot_and_effect_suitability(
            m,
            compute_speech_density(m.start_time, m.end_time, speech_by_asset.get(m.media_asset_id) or []),
        ).exclude_from_action
    ]
    min_required = 3 if len(pool) >= 4 else 1
    active_pool = suitable_pool if len(suitable_pool) >= min_required else pool

    scored: List[Tuple[MomentIndexEntry, float]] = []
    for m in active_pool:
        sig_pool = {**m.emotions, **m.actions, **m.genres}
        aff = sum(float(sig_pool.get(k, 0.0)) * max(0.3, 1.0 - idx * 0.12) for idx, k in enumerate(keys))
        sc = m.motion_score * 0.55 + aff * 0.45
        scored.append((m, sc))
    scored.sort(key=lambda x: x[1], reverse=True)

    # Deduplicate overlapping windows and cap per-clip length
    clip_cap = 4.2 if is_gaming else 5.5
    chosen: List[MomentIndexEntry] = []
    acc = 0.0
    for m, _sc in scored:
        if any(c.media_asset_id == m.media_asset_id and not (m.end_time <= c.start_time or m.start_time >= c.end_time) for c in chosen):
            continue
        take = min(m.duration, clip_cap)
        if take < m.duration:
            m = m.model_copy(update={"end_time": round(m.start_time + take, 3), "duration": round(take, 3)})
        chosen.append(m)
        acc += m.duration
        if acc >= target_duration_sec * (1.25 if music_analysis else 1.0):
            break
    if not chosen:
        chosen = [pool[0]]

    if music_analysis:
        beat_clips = [
            BeatSyncClipInput(
                source_media_id=m.media_asset_id,
                source_in=m.start_time,
                source_out=m.end_time,
                label=m.summary_text[:48] or f"Highlight {i + 1}",
                motion_score=max(0.05, min(1.0, m.motion_score)),
                emotional_score=max([0.2, *m.emotions.values()]),
            )
            for i, m in enumerate(chosen)
        ]
        m_start, m_end, segs = match_clips_to_music_sections(
            beat_clips,
            music_analysis,
            music_start_time=music_start_time,
            music_end_time=music_end_time,
            target_duration_sec=target_duration_sec,
            style_energy=style_cfg.energy,
            beat_sensitivity=beat_sensitivity,
            cut_density=cut_density,
        )
    else:
        m_start, m_end = None, None
        segs = [
            EditingPlanSegment(
                source_media_id=m.media_asset_id,
                source_in=round(m.start_time, 3),
                source_out=round(m.end_time, 3),
                label=m.summary_text[:48] or f"Play {i + 1}",
                transition_in=(style_cfg.transition_type if i > 0 and style_cfg.transition_type != "none" and i % 2 == 1 else None),
                transition_duration_sec=(min(0.15, style_cfg.transition_duration_sec or 0.12) if i > 0 and i % 2 == 1 else 0.0),
                metadata={"motion_score": m.motion_score},
            )
            for i, m in enumerate(chosen)
        ]

    # Subtle replay slow-mo on the single strongest sports highlight if requested (beat-locked invariant!)
    if not is_gaming and slow_mo_on_peak and segs:
        peak_i = max(range(len(segs)), key=lambda i: float(segs[i].metadata.get("motion_score", segs[i].metadata.get("slot_energy", 0.5))))
        pk_seg = segs[peak_i]
        orig_tl_dur = float(pk_seg.metadata.get("slot_duration_sec") or pk_seg.timeline_duration)
        src_d = pk_seg.source_duration
        if src_d >= 0.8:
            mid_speed = 0.58
            new_src_out = pk_seg.source_out
            if pk_seg.metadata.get("beat_locked"):
                inv_rate = 0.25 + (0.50 / mid_speed) + 0.25
                solved_src = orig_tl_dur / inv_rate
                media_durs = _lookup_media_durations(db_path, [pk_seg.source_media_id]) if db_path else {}
                max_out = float(media_durs.get(pk_seg.source_media_id, 0.0))
                if max_out > pk_seg.source_in + 0.2 and (pk_seg.source_in + solved_src) > max_out:
                    src_d = max(0.3, max_out - pk_seg.source_in)
                    rem_tl = orig_tl_dur - src_d * 0.50
                    if rem_tl > 0.05:
                        mid_speed = round(max(0.25, min(1.5, (0.50 * src_d) / rem_tl)), 2)
                else:
                    src_d = max(0.3, solved_src)
                new_src_out = round(pk_seg.source_in + src_d, 3)
            mid_a = round(src_d * 0.25, 3)
            mid_b = round(src_d * 0.75, 3)
            segs[peak_i] = pk_seg.model_copy(
                update={
                    "source_out": new_src_out,
                    "speed_segments": [
                        SpeedSegment(start_offset=0.0, end_offset=mid_a, speed=1.0, interpolation=SpeedInterpolation.CONSTANT),
                        SpeedSegment(start_offset=mid_a, end_offset=mid_b, speed=mid_speed, interpolation=SpeedInterpolation.SMOOTH),
                        SpeedSegment(start_offset=mid_b, end_offset=round(src_d, 3), speed=1.0, interpolation=SpeedInterpolation.CONSTANT),
                    ],
                }
            )
    return m_start, m_end, segs


def plan_travel_aesthetic(
    pool: List[MomentIndexEntry],
    style_cfg: ResolvedStyleConfig,
    music_analysis: Optional[MusicTrackAnalysis],
    *,
    target_duration_sec: float = 30.0,
    music_start_time: Optional[float] = None,
    music_end_time: Optional[float] = None,
) -> Tuple[Optional[float], Optional[float], List[EditingPlanSegment]]:
    """ZE-6.2 Style 24: Scenic, calm-to-flowing travel/lifestyle montage."""
    scenic_keys = ("travel_aesthetic", "animal_nature", "nostalgia", "hope", "quiet_contemplation", "joy")
    scored: List[Tuple[MomentIndexEntry, float]] = []
    for m in pool:
        sig_pool = {**m.emotions, **m.actions, **m.genres}
        aff = sum(float(sig_pool.get(k, 0.0)) * max(0.3, 1.0 - idx * 0.1) for idx, k in enumerate(scenic_keys))
        # Reward smooth gentle movement over frantic shake
        smooth_motion = 1.0 - abs(m.motion_score - 0.35)
        sc = aff * 0.55 + smooth_motion * 0.30 + (0.15 if m.interaction_mode == "scenery" else 0.0)
        scored.append((m, sc))
    scored.sort(key=lambda x: x[1], reverse=True)

    chosen: List[MomentIndexEntry] = []
    acc = 0.0
    for m, _sc in scored:
        if any(c.media_asset_id == m.media_asset_id and not (m.end_time <= c.start_time or m.start_time >= c.end_time) for c in chosen):
            continue
        take = min(m.duration, 7.0)
        if take < m.duration:
            m = m.model_copy(update={"end_time": round(m.start_time + take, 3), "duration": round(take, 3)})
        chosen.append(m)
        acc += m.duration
        if acc >= target_duration_sec:
            break
    if not chosen:
        chosen = [pool[0]]
    chosen.sort(key=lambda m: (m.media_asset_id, m.start_time))

    m_start: Optional[float] = None
    m_end: Optional[float] = None
    if music_analysis:
        rec = music_analysis.recommendations.get("low") or music_analysis.recommendations.get("medium")
        if rec:
            m_start = music_start_time if music_start_time is not None else rec.start_time
            m_end = music_end_time if music_end_time is not None else min(rec.end_time, m_start + target_duration_sec)

    segs = [
        EditingPlanSegment(
            source_media_id=m.media_asset_id,
            source_in=round(m.start_time, 3),
            source_out=round(m.end_time, 3),
            label=m.summary_text[:48] or f"Shot {i + 1}",
            transition_in=("dissolve" if i > 0 and m.duration >= 0.8 else None),
            transition_duration_sec=(min(0.40, m.duration * 0.25) if i > 0 and m.duration >= 0.8 else 0.0),
        )
        for i, m in enumerate(chosen)
    ]
    return m_start, m_end, segs
