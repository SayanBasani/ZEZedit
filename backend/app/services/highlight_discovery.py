"""AI Highlight Discovery, Contextual Clip Selection, Multimodal Scoring & Persistent Novelty Engine."""

import bisect
import json
import logging
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ProcessingError
from app.db.connection import sqlite_session
from app.services.jobs import JobOrchestrator
from app.services.montage_planner import plan_senior_editorial_montage
from app.services.narrative_graph import NarrativeBeatNode, NarrativeGraphEngine, build_narrative_node
from app.services.universal_moment_index import (
    load_anime_action_telemetry,
    summarize_interval_anime_telemetry,
)

logger = logging.getLogger("zezedit.highlight_discovery")

SCORING_VERSION = "2.0.0-m6"

# 7-dimension multimodal signals for highlight evaluation & ranking
SIGNAL_DIMENSIONS = [
    "speech_interest",
    "emotional_intensity",
    "audio_activity",
    "visual_interest",
    "context_completeness",
    "narrative_coherence",
    "distinctiveness",
]

# Supported creative directions
SUPPORTED_CREATIVE_DIRECTIONS = {
    "best_overall": "Balanced multimodal scoring across speech, visual dynamics, and context.",
    "viral_punchy": "Heavy hook weighting, rapid visual changes, high punchline density.",
    "dramatic": "Prioritizes emotional tension, vocal inflection, dramatic pauses, narrative peaks.",
    "action_motion": "Prioritizes fighting, combat skills, rapid scene dynamics, and physical activity.",
    "attitude_edit": "Prioritizes confident posture, sharp visual presence, intense expressions, and punchy beats.",
    "emotional_sad": "Prioritizes emotional expression, sadness beats, reflective pauses, and sustained shot continuity.",
    "engaging_dialogue": "Prioritizes multi-turn conversational exchanges, questions, and replies.",
    "humorous": "Prioritizes punchlines, snappy conversational exchanges, and expressive turns.",
    "educational": "Prioritizes informative speech turns, structured explanation, and clear concepts.",
}

# Aliases mapping UI / alternative names to canonical internal creative direction keys
CREATIVE_DIRECTION_ALIASES = {
    "best_overall": "best_overall",
    "best": "best_overall",
    "auto": "best_overall",
    "viral_punchy": "viral_punchy",
    "viral": "viral_punchy",
    "quote_hook": "viral_punchy",
    "dramatic": "dramatic",
    "drama": "dramatic",
    "action_motion": "action_motion",
    "action": "action_motion",
    "motion": "action_motion",
    "fight": "action_motion",
    "fighting": "action_motion",
    "combat": "action_motion",
    "attitude_edit": "attitude_edit",
    "attitude": "attitude_edit",
    "sigma": "attitude_edit",
    "boss": "attitude_edit",
    "confidence": "attitude_edit",
    "emotional_sad": "emotional_sad",
    "emotional": "emotional_sad",
    "sad": "emotional_sad",
    "melancholy": "emotional_sad",
    "engaging_dialogue": "engaging_dialogue",
    "dialogue": "engaging_dialogue",
    "conversational": "engaging_dialogue",
    "humorous": "humorous",
    "humor": "humorous",
    "funny": "humorous",
    "comedy": "humorous",
    "educational": "educational",
    "informative": "educational",
    "explainer": "educational",
}

# Creative direction component weight matrices (normalized to sum to 1.0)
DIRECTION_WEIGHTS: Dict[str, Dict[str, float]] = {
    "best_overall": {
        "hook": 0.15,
        "dialogue": 0.20,
        "emotional": 0.15,
        "action_motion": 0.15,
        "visual": 0.15,
        "narrative": 0.20,
    },
    "viral_punchy": {
        "hook": 0.30,
        "dialogue": 0.15,
        "emotional": 0.10,
        "action_motion": 0.20,
        "visual": 0.10,
        "narrative": 0.15,
    },
    "dramatic": {
        "hook": 0.10,
        "dialogue": 0.15,
        "emotional": 0.35,
        "action_motion": 0.10,
        "visual": 0.10,
        "narrative": 0.20,
    },
    "action_motion": {
        "hook": 0.15,
        "dialogue": 0.10,
        "emotional": 0.10,
        "action_motion": 0.35,
        "visual": 0.20,
        "narrative": 0.10,
    },
    "attitude_edit": {
        "hook": 0.20,
        "dialogue": 0.05,
        "emotional": 0.20,
        "action_motion": 0.20,
        "visual": 0.25,
        "narrative": 0.10,
    },
    "emotional_sad": {
        "hook": 0.10,
        "dialogue": 0.20,
        "emotional": 0.35,
        "action_motion": 0.05,
        "visual": 0.10,
        "narrative": 0.20,
    },
    "engaging_dialogue": {
        "hook": 0.10,
        "dialogue": 0.40,
        "emotional": 0.10,
        "action_motion": 0.05,
        "visual": 0.10,
        "narrative": 0.25,
    },
    "humorous": {
        "hook": 0.20,
        "dialogue": 0.30,
        "emotional": 0.20,
        "action_motion": 0.15,
        "visual": 0.05,
        "narrative": 0.10,
    },
    "educational": {
        "hook": 0.15,
        "dialogue": 0.35,
        "emotional": 0.05,
        "action_motion": 0.05,
        "visual": 0.10,
        "narrative": 0.30,
    },
}

# 7-dimension multimodal signal default weights per creative direction (sum to 1.0)
_HOOK_KEYWORDS = (
    "why", "how", "what", "secret", "never", "always", "best", "truth",
    "discover", "important", "stop", "listen", "imagine", "watch",
    "breakthrough", "shocking",
)
_DRAMATIC_KEYWORDS = (
    "incredible", "amazing", "worst", "fear", "love", "breakthrough",
    "danger", "secret", "never", "realized", "hate", "pain", "surprising",
    "crazy", "unbelievable",
)
_HUMOR_KEYWORDS = (
    "laugh", "funny", "joke", "kidding", "hilarious", "crazy", "ridiculous",
    "haha", "chuckle", "smile", "mess", "silly", "fool", "prank", "mad", "weird",
    "fun", "entertaining", "teasing",
)
_EDUCATIONAL_KEYWORDS = (
    "why", "how", "because", "step", "learn", "understand", "reason",
    "guide", "means", "remember", "definition", "technique", "process",
    "result", "formula", "important", "fact", "study", "analysis",
)
_VISUAL_ACTION_KEYWORDS = (
    "fight", "fighting", "combat", "punch", "kick", "sword", "battle", "clash",
    "chase", "stunt", "explosion", "attack", "dodge", "weapon",
    "sparring", "martial arts", "gunfight", "shootout", "physical_action_combat",
    "chase_motion", "fast motion", "kinetic", "brawl", "duel", "slam",
)
_VISUAL_ATTITUDE_KEYWORDS = (
    "confident", "attitude", "smirk", "stare", "glare", "walk", "boss",
    "dominant", "intense", "cool", "pose", "silhouette", "look back", "swag",
)
_VISUAL_SAD_KEYWORDS = (
    "sad", "cry", "crying", "tears", "grief", "alone", "lonely", "rain",
    "heartbreak", "sorrow", "melancholy", "look away", "emotional", "hug", "loss",
)
_PRONOUN_STARTS = frozenset(("he", "she", "they", "this", "that", "it"))
_CONJ_STARTS = frozenset(("and", "so", "but", "because", "or", "then"))
_PENALTY_PRONOUNS = frozenset(("he", "she", "they", "this", "that"))

DEFAULT_SIGNAL_WEIGHTS: Dict[str, Dict[str, float]] = {
    "best_overall": {
        "speech_interest": 0.20,
        "emotional_intensity": 0.15,
        "audio_activity": 0.10,
        "visual_interest": 0.15,
        "context_completeness": 0.15,
        "narrative_coherence": 0.15,
        "distinctiveness": 0.10,
    },
    "viral_punchy": {
        "speech_interest": 0.20,
        "emotional_intensity": 0.20,
        "audio_activity": 0.15,
        "visual_interest": 0.15,
        "context_completeness": 0.10,
        "narrative_coherence": 0.10,
        "distinctiveness": 0.10,
    },
    "dramatic": {
        "speech_interest": 0.15,
        "emotional_intensity": 0.30,
        "audio_activity": 0.15,
        "visual_interest": 0.10,
        "context_completeness": 0.10,
        "narrative_coherence": 0.10,
        "distinctiveness": 0.10,
    },
    "action_motion": {
        "speech_interest": 0.10,
        "emotional_intensity": 0.10,
        "audio_activity": 0.20,
        "visual_interest": 0.30,
        "context_completeness": 0.10,
        "narrative_coherence": 0.10,
        "distinctiveness": 0.10,
    },
    "attitude_edit": {
        "speech_interest": 0.05,
        "emotional_intensity": 0.20,
        "audio_activity": 0.10,
        "visual_interest": 0.35,
        "context_completeness": 0.10,
        "narrative_coherence": 0.10,
        "distinctiveness": 0.10,
    },
    "emotional_sad": {
        "speech_interest": 0.15,
        "emotional_intensity": 0.35,
        "audio_activity": 0.10,
        "visual_interest": 0.10,
        "context_completeness": 0.10,
        "narrative_coherence": 0.10,
        "distinctiveness": 0.10,
    },
    "engaging_dialogue": {
        "speech_interest": 0.35,
        "emotional_intensity": 0.10,
        "audio_activity": 0.10,
        "visual_interest": 0.05,
        "context_completeness": 0.15,
        "narrative_coherence": 0.15,
        "distinctiveness": 0.10,
    },
    "humorous": {
        "speech_interest": 0.30,
        "emotional_intensity": 0.20,
        "audio_activity": 0.10,
        "visual_interest": 0.10,
        "context_completeness": 0.10,
        "narrative_coherence": 0.10,
        "distinctiveness": 0.10,
    },
    "educational": {
        "speech_interest": 0.30,
        "emotional_intensity": 0.05,
        "audio_activity": 0.05,
        "visual_interest": 0.10,
        "context_completeness": 0.20,
        "narrative_coherence": 0.20,
        "distinctiveness": 0.10,
    },
}


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def format_timestamp(seconds: float) -> str:
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m:02d}:{s:02d}"


@dataclass
class QualityGateResult:
    passed: bool
    status: str  # 'recommended', 'needs_review', 'rejected'
    rejection_reasons: List[str]
    warnings: List[str]


@dataclass
class ScoreBreakdown:
    semantic_interest: float
    narrative_completeness: float
    conversation_structure: float
    visual_interest: float
    audio_evidence: float
    opening_clarity: float
    ending_completeness: float
    duration_suitability: float
    context_dependency_penalty: float
    total_score: float
    # Extended Multimodal Components (Session 4)
    hook_strength: float = 0.0
    dialogue_interest: float = 0.0
    emotional_signal: float = 0.0
    action_motion: float = 0.0
    attractiveness_estimate: float = 0.0
    # 7-dimension P2.2 metrics
    speech_interest: float = 0.0
    emotional_intensity: float = 0.0
    audio_activity: float = 0.0
    context_completeness: float = 0.0
    narrative_coherence: float = 0.0
    distinctiveness: float = 0.0


@dataclass
class GeneratedCandidate:
    id: str
    start_time: float
    end_time: float
    duration: float
    suggested_title: str
    description: str
    category: str
    secondary_categories: List[str]
    score_breakdown: ScoreBreakdown
    gate_result: QualityGateResult
    transcript_refs: List[str]
    scene_refs: List[str]
    visual_refs: List[Dict[str, Any]]
    audio_refs: List[Dict[str, Any]]
    ai_explanation: Dict[str, Any]
    creative_direction: str = "best_overall"
    natural_boundary_confidence: float = 1.0
    overlap_group_id: Optional[str] = None
    alternative_of_id: Optional[str] = None
    generation_run_id: Optional[str] = None
    # P2.2 Multimodal Extensions
    signal_scores: Dict[str, float] = field(default_factory=dict)
    evidence_coverage: float = 1.0
    missing_evidence: List[str] = field(default_factory=list)
    generation_reason: str = ""
    transcript_excerpt: str = ""
    rank_position: Optional[int] = None
    edit_mode: str = "single"
    montage_segments: List[Dict[str, Any]] = field(default_factory=list)
    artistic_style: str = "natural"


class HighlightDiscoveryEngine:
    """Discovers, bounds, scores, and deduplicates Shorts candidate moments from media analysis."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.db_path = db_path or (self.settings.storage_root / "db" / "zezedit.db")
        self.job_orchestrator = JobOrchestrator(settings=self.settings, db_path=self.db_path)

    def _row_to_candidate_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        """Convert a database row into a candidate dictionary with all multimodal fields."""
        def _parse_json(val: Any, default: Any) -> Any:
            if not val:
                return default
            if isinstance(val, (dict, list)):
                return val
            try:
                return json.loads(val)
            except Exception:
                return default

        keys = row.keys()
        ai_expl = _parse_json(row["ai_explanation_json"], {}) if "ai_explanation_json" in keys else {}
        montage_segs = ai_expl.get("montage_segments", []) if isinstance(ai_expl, dict) else []
        edit_mode = ai_expl.get("edit_mode", "montage" if len(montage_segs) >= 2 else "single") if isinstance(ai_expl, dict) else "single"
        artistic_style = ai_expl.get("artistic_style", "natural") if isinstance(ai_expl, dict) else "natural"
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "media_asset_id": row["media_asset_id"],
            "analysis_run_id": row["analysis_run_id"],
            "generation_run_id": row["generation_run_id"] if "generation_run_id" in keys else None,
            "creative_direction": row["creative_direction"] if "creative_direction" in keys else "best_overall",
            "start_time": float(row["start_time"]),
            "end_time": float(row["end_time"]),
            "duration": float(row["duration"]),
            "suggested_start_time": float(row["suggested_start_time"] or row["start_time"]) if "suggested_start_time" in keys else float(row["start_time"]),
            "suggested_end_time": float(row["suggested_end_time"] or row["end_time"]) if "suggested_end_time" in keys else float(row["end_time"]),
            "is_user_modified": bool(row["is_user_modified"]) if "is_user_modified" in keys else False,
            "title": row["title"],
            "suggested_title": row["suggested_title"] if "suggested_title" in keys else row["title"],
            "description": row["description"] or "",
            "category": row["category"] or "Highlight",
            "secondary_categories": _parse_json(row["secondary_categories_json"], []) if "secondary_categories_json" in keys else [],
            "quality_score": float(row["quality_score"]),
            "rank_position": row["rank_position"] if "rank_position" in keys else None,
            "evidence_coverage": float(row["evidence_coverage"]) if ("evidence_coverage" in keys and row["evidence_coverage"] is not None) else 1.0,
            "signal_scores": _parse_json(row["signal_scores_json"], {}) if "signal_scores_json" in keys else {},
            "generation_reason": row["generation_reason"] if "generation_reason" in keys else None,
            "transcript_excerpt": row["transcript_excerpt"] if "transcript_excerpt" in keys else None,
            "review_status": row["review_status"] or "needs_review",
            "rejection_reason": row["rejection_reason"] if "rejection_reason" in keys else None,
            "score_breakdown": _parse_json(row["score_breakdown_json"], {}) if "score_breakdown_json" in keys else {},
            "gate_results": _parse_json(row["gate_results_json"], {}) if "gate_results_json" in keys else {},
            "warnings": _parse_json(row["warnings_json"], []) if "warnings_json" in keys else [],
            "missing_evidence": _parse_json(row["missing_evidence_json"], []) if "missing_evidence_json" in keys else [],
            "natural_boundary_confidence": float(row["natural_boundary_confidence"] or 1.0) if "natural_boundary_confidence" in keys else 1.0,
            "overlap_group_id": row["overlap_group_id"] if "overlap_group_id" in keys else None,
            "alternative_of_candidate_id": row["alternative_of_candidate_id"] if "alternative_of_candidate_id" in keys else None,
            "alternative_of_id": row["alternative_of_candidate_id"] if "alternative_of_candidate_id" in keys else None,
            "transcript_references": _parse_json(row["transcript_references_json"], []) if "transcript_references_json" in keys else [],
            "scene_references": _parse_json(row["scene_references_json"], []) if "scene_references_json" in keys else [],
            "visual_evidence": _parse_json(row["visual_evidence_json"], []) if "visual_evidence_json" in keys else [],
            "audio_evidence": _parse_json(row["audio_evidence_json"], []) if "audio_evidence_json" in keys else [],
            "ai_explanation": ai_expl,
            "edit_mode": edit_mode,
            "montage_segments": montage_segs,
            "artistic_style": artistic_style,
            "scoring_version": row["scoring_version"] if "scoring_version" in keys else SCORING_VERSION,
            "queued_for_render": bool(row["queued_for_render"]) if "queued_for_render" in keys else False,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _fetch_candidates_by_run_id(
        self,
        conn: sqlite3.Connection,
        generation_run_id: str,
        min_score: float = 0.0,
        target_clip_count: Optional[int] = None,
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch candidates associated with a specific generation run ID."""
        rows = conn.execute(
            """
            SELECT * FROM shorts_candidates
            WHERE generation_run_id = ?
            ORDER BY CASE WHEN rank_position IS NOT NULL THEN rank_position ELSE 999999 END ASC, quality_score DESC, start_time ASC
            """,
            (generation_run_id,),
        ).fetchall()

        if not rows:
            return None

        candidates = []
        for r in rows:
            cand = self._row_to_candidate_dict(r)
            if min_score > 0.0 and cand["quality_score"] < min_score:
                continue
            candidates.append(cand)

        if not candidates:
            return None

        if target_clip_count and target_clip_count > 0:
            candidates = candidates[:target_clip_count]

        return candidates

    @staticmethod
    def _cluster_action_bursts(
        scenes: List[Dict[str, Any]],
        min_duration: float = 10.0,
        max_duration: float = 90.0,
        max_gap: float = 2.5,
    ) -> List[Dict[str, Any]]:
        """Merge contiguous rapid-cut or high-motion scenes into uninterrupted full Action Blocks."""
        if not scenes:
            return []

        ordered = sorted(scenes, key=lambda s: float(s.get("start_time", 0.0)))
        n = len(ordered)

        def _is_action_shot(idx: int) -> bool:
            sc = ordered[idx]
            s0 = float(sc.get("start_time", 0.0))
            s1 = float(sc.get("end_time", 0.0))
            dur = max(0.0, s1 - s0)
            chg = float(sc.get("change_score", 0.0) or 0.0)
            if chg >= 0.42:
                return True
            # Rapid anime/action cut cadence: shot <= 3.2s next to another short/dynamic shot
            if dur <= 3.2:
                prev_short = idx > 0 and (float(ordered[idx - 1]["end_time"]) - float(ordered[idx - 1]["start_time"])) <= 3.5
                next_short = idx + 1 < n and (float(ordered[idx + 1]["end_time"]) - float(ordered[idx + 1]["start_time"])) <= 3.5
                if prev_short or next_short:
                    return True
            return False

        bursts: List[Dict[str, Any]] = []
        i = 0
        while i < n:
            if not _is_action_shot(i):
                i += 1
                continue

            b_start = float(ordered[i]["start_time"])
            b_end = float(ordered[i]["end_time"])
            motions = [float(ordered[i].get("change_score", 0.0) or 0.0)]
            cuts = 1
            j = i + 1
            bridged_quiet = False

            while j < n:
                nx = ordered[j]
                ns = float(nx["start_time"])
                ne = float(nx["end_time"])
                ndur = ne - ns
                gap = ns - b_end
                if gap > max_gap or (ne - b_start) > max_duration:
                    break
                if _is_action_shot(j):
                    b_end = ne
                    motions.append(float(nx.get("change_score", 0.0) or 0.0))
                    cuts += 1
                    bridged_quiet = False
                    j += 1
                elif not bridged_quiet and ndur <= 3.0 and (j + 1 < n) and _is_action_shot(j + 1) and (float(ordered[j + 1]["end_time"]) - b_start) <= max_duration:
                    # Bridge a single brief reaction shot inside an ongoing fight sequence
                    b_end = ne
                    motions.append(float(nx.get("change_score", 0.0) or 0.0))
                    cuts += 1
                    bridged_quiet = True
                    j += 1
                else:
                    break

            span = round(b_end - b_start, 3)
            if span >= min_duration and cuts >= 2:
                bursts.append({
                    "start_time": round(b_start, 3),
                    "end_time": round(b_end, 3),
                    "duration": span,
                    "cut_count": cuts,
                    "avg_motion": round(sum(motions) / max(1, len(motions)), 4),
                })
                i = j
            else:
                i += 1

        return bursts

    def _fetch_cached_candidates(
        self,
        conn: sqlite3.Connection,
        project_id: str,
        media_asset_id: str,
        analysis_run_id: str,
        creative_direction: str,
        aspect_ratio: Optional[str] = None,
        min_score: float = 0.0,
        target_clip_count: Optional[int] = None,
    ) -> Optional[List[Dict[str, Any]]]:
        """Fetch previously generated candidates if the source analysis, creative direction, and aspect ratio match."""
        query = """
            SELECT id, creative_direction, aspect_ratio FROM candidate_generation_runs
            WHERE media_asset_id = ? AND analysis_run_id = ? AND creative_direction = ? AND status = 'completed'
        """
        params: List[Any] = [media_asset_id, analysis_run_id, creative_direction]
        if aspect_ratio:
            query += " AND aspect_ratio = ?"
            params.append(aspect_ratio)
        query += " ORDER BY created_at DESC LIMIT 1"

        run_row = conn.execute(query, tuple(params)).fetchone()

        if not run_row:
            return None

        return self._fetch_candidates_by_run_id(
            conn=conn,
            generation_run_id=run_row["id"],
            min_score=min_score,
            target_clip_count=target_clip_count,
        )

    def discover_highlights(
        self,
        project_id: str,
        media_asset_id: str,
        analysis_run_id: Optional[str] = None,
        job_id: Optional[str] = None,
        creative_direction: str = "best_overall",
        aspect_ratio: str = "9:16",
        min_duration: Optional[float] = None,
        max_duration: Optional[float] = None,
        target_clip_count: Optional[int] = None,
        use_ai_explanations: bool = True,
        is_generate_more: bool = False,
        selected_scene_ids: Optional[List[str]] = None,
        excluded_scene_ids: Optional[List[str]] = None,
        duration_preference: str = "ai_best_duration",
        novelty_mode: str = "strict",
        generation_type: Optional[str] = None,
        force_rediscovery: Optional[bool] = None,
        custom_weights: Optional[Dict[str, float]] = None,
        min_score: float = 0.0,
        min_separation_seconds: float = 0.0,
        edit_mode: str = "single",
        artistic_style: str = "natural",
        story_mode: str = "auto",
    ) -> List[Dict[str, Any]]:
        """Main highlight discovery workflow with persistent novelty, 7-dimension scoring, and natural boundaries."""
        creative_direction = CREATIVE_DIRECTION_ALIASES.get(
            str(creative_direction).lower().strip(), "best_overall"
        )
        normalized_edit_mode = str(edit_mode or "single").lower().strip()
        if normalized_edit_mode not in ("single", "montage", "auto"):
            normalized_edit_mode = "single"
        from app.models.export import ARTISTIC_STYLE_PRESETS
        normalized_style = str(artistic_style or "natural").lower().strip()
        if normalized_style not in ARTISTIC_STYLE_PRESETS:
            normalized_style = "natural"

        # Resolve duration bounds dynamically from preset table unless explicit overrides were provided
        preset_key = str(duration_preference or "ai_best_duration").lower().strip()
        preset_bounds = {
            "short": (15.0, 30.0),
            "15s": (10.0, 22.0),
            "medium": (25.0, 60.0),
            "30s": (18.0, 42.0),
            "60s": (35.0, 70.0),
            "long": (45.0, 90.0),
            "90s": (45.0, 90.0),
            "flexible_90s": (15.0, 90.0),
            "ai_best_duration": (12.0, 60.0),
            "ai_best": (12.0, 60.0),
        }
        pref_min, pref_max = preset_bounds.get(preset_key, (12.0, 90.0))
        if min_duration is None:
            min_duration = pref_min
        if max_duration is None:
            max_duration = pref_max
        min_duration = float(min_duration)
        max_duration = max(min_duration + 5.0, float(max_duration))

        generation_run_id = f"cgr_{uuid.uuid4().hex[:12]}"
        now = _now_utc()

        # Step 0: Progress telemetry - Loading analysis
        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="loading_analysis", progress_pct=10.0)
            except Exception as e:
                logger.warning("Failed to save job checkpoint: %s", e)

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            # 1. Verify media asset
            asset = conn.execute(
                "SELECT id, project_id, duration_seconds FROM media_assets WHERE id = ? AND project_id = ?",
                (media_asset_id, project_id),
            ).fetchone()
            if not asset:
                raise NotFoundError(f"Media asset '{media_asset_id}' not found in project '{project_id}'.")
            media_duration = float(asset["duration_seconds"] or 0.0)

            # 2. Resolve analysis run
            if not analysis_run_id:
                run_row = conn.execute(
                    """
                    SELECT id FROM analysis_runs
                    WHERE media_asset_id = ? AND status = 'completed'
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (media_asset_id,),
                ).fetchone()
                if not run_row:
                    raise ProcessingError(
                        f"No completed video analysis run found for asset '{media_asset_id}'. Please analyze the video first."
                    )
                analysis_run_id = run_row["id"]
            else:
                run_row = conn.execute(
                    "SELECT id, status FROM analysis_runs WHERE id = ?",
                    (analysis_run_id,),
                ).fetchone()
                if not run_row or run_row["status"] != "completed":
                    raise ProcessingError(f"Analysis run '{analysis_run_id}' is not in completed state.")

            # Load persistent novelty history for this asset early (with segment-level montage intervals)
            hist_cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(media_generated_clips_history)").fetchall()
            }
            seg_col_sql = "h.segments_json" if "segments_json" in hist_cols else "NULL AS segments_json"
            history_rows = conn.execute(
                f"""
                SELECT h.id, h.start_time, h.end_time, h.duration, h.creative_direction,
                       h.aspect_ratio, h.score, h.title, {seg_col_sql},
                       sc.ai_explanation_json AS candidate_ai_explanation_json
                FROM media_generated_clips_history h
                LEFT JOIN shorts_candidates sc ON h.candidate_id = sc.id
                WHERE h.media_asset_id = ?
                ORDER BY h.created_at ASC
                """,
                (media_asset_id,),
            ).fetchall()
            history_clips = []
            for r in history_rows:
                hd = dict(r)
                hd["segments"] = self._extract_history_segments(hd)
                history_clips.append(hd)

            # 2a. Job Retry Check: If this exact job_id was already executed and completed, return its candidates
            if job_id and not force_rediscovery:
                job_run = conn.execute(
                    """
                    SELECT id FROM candidate_generation_runs
                    WHERE job_id = ? AND status = 'completed'
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (job_id,),
                ).fetchone()
                if job_run:
                    cached_job = self._fetch_candidates_by_run_id(
                        conn=conn,
                        generation_run_id=job_run["id"],
                        min_score=min_score,
                        target_clip_count=target_clip_count,
                    )
                    if cached_job:
                        logger.info(
                            "Returning %d cached candidates for already-completed job %s (asset %s)",
                            len(cached_job), job_id, media_asset_id
                        )
                        return cached_job

            # 2b. Subsequent "Generate More" vs Cache Decision:
            # - Explicit flags (is_generate_more=True, generation_type="generate_more") require fresh non-repeating candidates.
            # - When prior clip history exists and caller omitted force_rediscovery (force_rediscovery is None),
            #   subsequent discovery is semantically a "Generate More" batch governed by the novelty ledger.
            # - When force_rediscovery is explicitly False (or no history exists yet), fast cache retrieval is permitted.
            has_history = len(history_clips) > 0
            if is_generate_more or generation_type == "generate_more":
                is_more = True
                if not generation_type:
                    generation_type = "generate_more"
            elif has_history and force_rediscovery is None:
                is_more = True
                if not generation_type:
                    generation_type = "generate_more"
            else:
                is_more = False

            can_cache = (
                not force_rediscovery
                and not is_more
                and not selected_scene_ids
                and not excluded_scene_ids
                and not custom_weights
            )
            if can_cache:
                cached = self._fetch_cached_candidates(
                    conn=conn,
                    project_id=project_id,
                    media_asset_id=media_asset_id,
                    analysis_run_id=analysis_run_id,
                    creative_direction=creative_direction,
                    aspect_ratio=aspect_ratio,
                    min_score=min_score,
                    target_clip_count=target_clip_count,
                )
                cache_mode_ok = True
                if cached and normalized_edit_mode == "montage":
                    cache_mode_ok = any(c.get("edit_mode") == "montage" for c in cached)
                elif cached and normalized_edit_mode == "single":
                    cache_mode_ok = all(c.get("edit_mode", "single") == "single" for c in cached)
                if cached and cache_mode_ok:
                    logger.info(
                        "Returning %d cached candidates for asset %s (analysis %s, direction %s)",
                        len(cached), media_asset_id, analysis_run_id, creative_direction
                    )
                    if job_id:
                        try:
                            self.job_orchestrator.save_checkpoint(job_id=job_id, stage="completed", progress_pct=100.0)
                        except Exception:
                            pass
                    return cached

            # 3. Load analysis data
            segments = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM transcript_segments WHERE analysis_run_id = ? ORDER BY start_time ASC",
                    (analysis_run_id,),
                ).fetchall()
            ]
            turns = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM speech_turns WHERE analysis_run_id = ? ORDER BY start_time ASC",
                    (analysis_run_id,),
                ).fetchall()
            ]
            scenes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM video_scenes WHERE analysis_run_id = ? ORDER BY start_time ASC",
                    (analysis_run_id,),
                ).fetchall()
            ]

            # Filter scenes based on user selection / exclusion
            if selected_scene_ids:
                selected_set = set(selected_scene_ids)
                scenes = [s for s in scenes if s["id"] in selected_set]
            if excluded_scene_ids:
                excluded_set = set(excluded_scene_ids)
                scenes = [s for s in scenes if s["id"] not in excluded_set]
            observations = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM visual_observations WHERE analysis_run_id = ? ORDER BY timestamp ASC",
                    (analysis_run_id,),
                ).fetchall()
            ]
            audio_feat = conn.execute(
                "SELECT * FROM audio_analysis WHERE media_asset_id = ? ORDER BY created_at DESC LIMIT 1",
                (media_asset_id,),
            ).fetchone()
            audio_data = dict(audio_feat) if audio_feat else None

            scene_narrative_meta: List[Dict[str, Any]] = []
            has_snm_tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='scene_narrative_metadata'"
            ).fetchone()
            if has_snm_tbl:
                scene_narrative_meta = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM scene_narrative_metadata WHERE analysis_run_id = ? ORDER BY start_time ASC",
                        (analysis_run_id,),
                    ).fetchall()
                ]
            anime_telemetry_map = load_anime_action_telemetry(
                conn, [media_asset_id], analysis_run_id=analysis_run_id
            )
            anime_telemetry = anime_telemetry_map.get(media_asset_id)

        # Resolve target clip count (AI Recommended if not explicitly passed)
        if target_clip_count is None or target_clip_count <= 0:
            base_clips = max(1, int(media_duration / 60.0))
            scene_factor = max(1, len(scenes) // 4)
            recommended = min(10, max(2, (base_clips + scene_factor) // 2))
            if len(history_clips) > 0:
                recommended = max(1, min(4, recommended - (len(history_clips) // 3)))
            target_clip_count = recommended
            logger.info("AI Recommended clip count for %s: %d", media_asset_id, target_clip_count)

        if not generation_type:
            generation_type = "generate_more" if is_more else "initial"

        logger.info(
            "Loaded analysis for asset %s: %d segments, %d turns, %d scenes, %d observations, %d history clips (mode=%s, gen_type=%s, target=%d)",
            media_asset_id,
            len(segments),
            len(turns),
            len(scenes),
            len(observations),
            len(history_clips),
            novelty_mode,
            generation_type,
            target_clip_count,
        )

        # Parse word-level timing from segments
        all_words: List[Dict[str, Any]] = []
        for s in segments:
            raw_w = s.get("words_json")
            if raw_w:
                try:
                    w_list = json.loads(raw_w)
                    if isinstance(w_list, list):
                        all_words.extend(w_list)
                except Exception:
                    pass

        # Step 1: Progress telemetry - Grouping dialogue & building moments
        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="grouping_dialogue", progress_pct=25.0)
            except Exception:
                pass

        # 4. Generate candidate intervals
        raw_candidates = self._generate_candidate_intervals(
            segments=segments,
            turns=turns,
            scenes=scenes,
            observations=observations,
            words=all_words,
            media_duration=media_duration,
            min_duration=min_duration,
            max_duration=max_duration,
            creative_direction=creative_direction,
        )

        # If specific scenes were selected, prioritize candidates overlapping selected scenes
        if selected_scene_ids and scenes:
            filtered_cands = [
                c for c in raw_candidates
                if any(s["start_time"] < c["end_time"] and s["end_time"] > c["start_time"] for s in scenes)
            ]
            if filtered_cands:
                raw_candidates = filtered_cands

        total_discovered = len(raw_candidates)

        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="building_moment_windows", progress_pct=40.0)
            except Exception:
                pass

        # Step 2: Progress telemetry - Evaluating multimodal signals & boundary snapping
        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="evaluating_multimodal_signals", progress_pct=60.0)
            except Exception:
                pass

        # 5. Score and apply natural boundary snapping to each candidate
        temporal_index = self._build_temporal_index(
            words=all_words,
            segments=segments,
            turns=turns,
            scenes=scenes,
            observations=observations,
            anime_telemetry=anime_telemetry,
        )
        scored_candidates: List[GeneratedCandidate] = []
        total_cands = len(raw_candidates)
        last_heartbeat = time.monotonic()
        for idx, cand in enumerate(raw_candidates):
            scored = self._score_candidate(
                cand=cand,
                segments=segments,
                turns=turns,
                scenes=scenes,
                observations=observations,
                audio_data=audio_data,
                words=all_words,
                media_duration=media_duration,
                min_duration=min_duration,
                max_duration=max_duration,
                creative_direction=creative_direction,
                generation_run_id=generation_run_id,
                custom_weights=custom_weights,
                temporal_index=temporal_index,
            )
            scored_candidates.append(scored)
            if job_id and (idx % 500 == 0 or (time.monotonic() - last_heartbeat) >= 5.0):
                last_heartbeat = time.monotonic()
                try:
                    pct = 60.0 + min(14.0, (idx / max(1, total_cands)) * 14.0)
                    self.job_orchestrator.save_checkpoint(
                        job_id=job_id,
                        stage="evaluating_multimodal_signals",
                        progress_pct=round(pct, 1),
                    )
                except Exception:
                    pass

        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="refining_natural_boundaries", progress_pct=75.0)
            except Exception:
                pass

        # Filter out hard-rejected candidates (invalid boundaries)
        valid_candidates = [c for c in scored_candidates if c.gate_result.passed]
        hard_rejected_count = len(scored_candidates) - len(valid_candidates)

        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="scoring_candidates", progress_pct=85.0)
            except Exception:
                pass

        # 6. Multi-Layer Persistent Novelty & Non-Repetition Filter
        novelty_passed: List[GeneratedCandidate] = []
        novelty_exclusions_count = 0

        def _tokenize(text: str) -> set[str]:
            if not text:
                return set()
            return {w.lower().strip(".,!?;:\"'()[]") for w in text.split() if len(w) > 2}

        for cand in valid_candidates:
            if self._is_candidate_novel_against_history(cand, history_clips, novelty_mode):
                novelty_passed.append(cand)
            else:
                novelty_exclusions_count += 1

        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="filtering_novelty_and_overlaps", progress_pct=95.0)
            except Exception:
                pass

        # 7. Deduplicate & cluster overlapping alternatives among newly discovered candidates
        processed_candidates = self._deduplicate_and_group(novelty_passed)

        # 8. Sort by attractiveness score descending
        processed_candidates.sort(key=lambda c: c.score_breakdown.total_score, reverse=True)

        # Select distinct non-overlapping candidate moments up to target_clip_count
        # When edit_mode == "montage" (or "auto" blending montage), build multi-segment Shorts
        # by stitching top non-contiguous beats across the video and cutting boring gaps.
        selected_candidates: List[GeneratedCandidate] = []
        if normalized_edit_mode in ("montage", "auto"):
            montage_cands = self._synthesize_montage_candidates(
                segments=segments,
                turns=turns,
                scenes=scenes,
                observations=observations,
                audio_data=audio_data,
                words=all_words,
                media_duration=media_duration,
                min_duration=min_duration,
                max_duration=max_duration,
                target_clip_count=target_clip_count if normalized_edit_mode == "montage" else max(1, target_clip_count // 2),
                creative_direction=creative_direction,
                generation_run_id=generation_run_id,
                custom_weights=custom_weights,
                temporal_index=temporal_index,
                selected_scene_ids=selected_scene_ids,
                artistic_style=normalized_style,
                scene_narrative_meta=scene_narrative_meta,
                story_mode=story_mode,
                history_clips=history_clips,
                novelty_mode=novelty_mode,
            )
            # Post-synthesis segment-level novelty gate + intra-batch anti-clone lock
            seg_overlap_cap = 0.35 if novelty_mode == "relaxed" else 0.25
            for mc in montage_cands:
                if not self._is_candidate_novel_against_history(mc, history_clips, novelty_mode):
                    novelty_exclusions_count += 1
                    continue
                mc_segs = self._extract_candidate_segments(mc)
                overlaps_sibling = False
                for sel in selected_candidates:
                    sel_segs = self._extract_candidate_segments(sel)
                    _, shorter_seg_ratio, matched_segs = self._segments_overlap_metrics(mc_segs, sel_segs)
                    if shorter_seg_ratio >= seg_overlap_cap or matched_segs >= 2:
                        overlaps_sibling = True
                        break
                if overlaps_sibling:
                    continue
                selected_candidates.append(mc)
                if len(selected_candidates) >= (
                    target_clip_count if normalized_edit_mode == "montage" else max(1, target_clip_count // 2)
                ):
                    break

        allow_single_fill = (normalized_edit_mode != "montage") or (len(selected_candidates) == 0)
        if allow_single_fill and len(selected_candidates) < target_clip_count:
            for cand in processed_candidates:
                if cand.alternative_of_id is not None:
                    continue

                if min_score > 0.0 and cand.score_breakdown.total_score < min_score:
                    continue

                # Compare against already selected candidates in current batch (segment-aware)
                overlaps_batch = False
                cand_segs = [(cand.start_time, cand.end_time)]
                for sel in selected_candidates:
                    if sel.edit_mode == "montage":
                        sel_segs = self._extract_candidate_segments(sel)
                        _, shorter_seg_ratio, _ = self._segments_overlap_metrics(cand_segs, sel_segs)
                        if shorter_seg_ratio >= 0.35:
                            overlaps_batch = True
                            break
                        continue
                    tiou, _, shorter_ratio = self._compute_temporal_overlap(
                        cand.start_time, cand.end_time, sel.start_time, sel.end_time
                    )
                    if tiou >= 0.50 or shorter_ratio >= 0.60:
                        overlaps_batch = True
                        break
                    if min_separation_seconds > 0.0:
                        sep = min(abs(cand.start_time - sel.end_time), abs(sel.start_time - cand.end_time))
                        if sep < min_separation_seconds and (cand.start_time < sel.end_time and sel.start_time < cand.end_time):
                            overlaps_batch = True
                            break

                if overlaps_batch:
                    continue

                selected_candidates.append(cand)
                if len(selected_candidates) >= target_clip_count:
                    break

        # For action_motion montages, also promote strong contiguous Action Burst Blocks if slots remain or top action burst beats sparse multi-cut scraps
        if creative_direction == "action_motion" and normalized_edit_mode in ("montage", "auto"):
            action_burst_cands = [
                c
                for c in processed_candidates
                if c.alternative_of_id is None
                and c.gate_result.passed
                and "action_burst" in (c.secondary_categories or [])
                and (min_score <= 0.0 or c.score_breakdown.total_score >= min_score)
            ]
            for ab in action_burst_cands:
                if len(selected_candidates) >= target_clip_count:
                    break
                ab_segs = [(ab.start_time, ab.end_time)]
                if any(
                    self._segments_overlap_metrics(ab_segs, self._extract_candidate_segments(sel))[1] >= 0.30
                    for sel in selected_candidates
                ):
                    continue
                selected_candidates.append(ab)

        for cand in selected_candidates:
            cand.artistic_style = normalized_style
            cand.ai_explanation = dict(cand.ai_explanation or {})
            cand.ai_explanation["artistic_style"] = normalized_style

        # Deterministic Ranking Assignment (Tie-breaking: quality_score DESC, start_time ASC, id ASC)
        selected_candidates.sort(key=lambda c: (-c.score_breakdown.total_score, c.start_time, c.id))
        for idx, cand in enumerate(selected_candidates, start=1):
            cand.rank_position = idx

        total_selected = len(selected_candidates)
        total_rejected = hard_rejected_count + (len(novelty_passed) - total_selected)

        # 9. AI-Assisted explanations for top recommended candidates
        final_candidates = self._enrich_ai_explanations(
            candidates=selected_candidates,
            use_ai=use_ai_explanations,
            creative_direction=creative_direction,
        )

        warnings_list: List[str] = []
        is_novelty_exhausted = 0
        if total_selected < target_clip_count:
            if novelty_exclusions_count > 0:
                is_novelty_exhausted = 1
                warnings_list.append(
                    f"Returned {total_selected} candidates (requested {target_clip_count}). "
                    f"{novelty_exclusions_count} candidates were excluded by the persistent novelty ledger to avoid repeating previously generated moments. "
                    f"You can switch creative direction or relax the novelty threshold to extract more moments."
                )
            else:
                warnings_list.append(
                    f"Returned {total_selected} candidates (requested {target_clip_count}) because only {total_selected} distinct, "
                    f"naturally bounded segments met quality thresholds in this {format_timestamp(media_duration)} source video."
                )

        # 10. Persist candidates, generation run, and clip history transactionally to SQLite
        persisted = self._persist_candidates_and_history(
            candidates=final_candidates,
            project_id=project_id,
            media_asset_id=media_asset_id,
            analysis_run_id=analysis_run_id,
            job_id=job_id,
            generation_run_id=generation_run_id,
            creative_direction=creative_direction,
            aspect_ratio=aspect_ratio,
            requested_count=target_clip_count,
            min_duration=min_duration,
            max_duration=max_duration,
            candidates_discovered=total_discovered,
            candidates_selected=total_selected,
            candidates_rejected=total_rejected,
            novelty_exclusions=novelty_exclusions_count,
            warnings=warnings_list,
            generation_type=generation_type,
            reused_analysis_run_id=analysis_run_id,
            duration_preference=duration_preference,
            is_novelty_exhausted=is_novelty_exhausted,
            custom_weights=custom_weights,
            min_score=min_score,
            min_separation_seconds=min_separation_seconds,
        )

        if job_id:
            try:
                self.job_orchestrator.save_checkpoint(job_id=job_id, stage="completed", progress_pct=100.0)
            except Exception:
                pass

        logger.info(
            "Highlight discovery completed: %d selected, %d discovered, %d novelty exclusions (run %s)",
            total_selected,
            total_discovered,
            novelty_exclusions_count,
            generation_run_id,
        )
        return persisted

    def _generate_candidate_intervals(
        self,
        segments: List[Dict[str, Any]],
        turns: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        observations: List[Dict[str, Any]],
        words: List[Dict[str, Any]],
        media_duration: float,
        min_duration: float,
        max_duration: float,
        creative_direction: str,
    ) -> List[Dict[str, Any]]:
        """Generate candidate boundaries from complete sentences, conversational exchanges, and scene cuts."""
        candidates: List[Dict[str, Any]] = []

        # Strategy A: Individual cohesive speech turns (e.g. self-contained statement or punchline)
        for turn in turns:
            dur = turn["end_time"] - turn["start_time"]
            if min_duration <= dur <= max_duration:
                candidates.append(
                    {
                        "start_time": turn["start_time"],
                        "end_time": turn["end_time"],
                        "source": "single_turn",
                        "turn_ids": [turn["id"]],
                        "text": turn["text"],
                        "primary_speaker": turn["speaker_label"],
                    }
                )

        # Strategy B: Multi-turn dialogue exchanges (2 to 6 consecutive turns)
        num_turns = len(turns)
        for i in range(num_turns):
            curr_text = [turns[i]["text"]]
            curr_turn_ids = [turns[i]["id"]]
            start_t = turns[i]["start_time"]

            for j in range(i + 1, min(i + 6, num_turns)):
                pause = turns[j]["start_time"] - turns[j - 1]["end_time"]
                if pause > 3.0:
                    # Break dialogue sequence on long pause
                    break

                curr_text.append(turns[j]["text"])
                curr_turn_ids.append(turns[j]["id"])
                end_t = turns[j]["end_time"]
                dur = end_t - start_t

                if min_duration <= dur <= max_duration:
                    candidates.append(
                        {
                            "start_time": start_t,
                            "end_time": end_t,
                            "source": "dialogue_exchange",
                            "turn_ids": list(curr_turn_ids),
                            "text": " ".join(curr_text),
                            "primary_speaker": f"Exchange ({len(curr_turn_ids)} turns)",
                        }
                    )
                elif dur > max_duration:
                    break

        # Strategy C: Sentence-level grouping from transcript segments
        if segments:
            current_sentence_words: List[Dict[str, Any]] = []
            sentence_windows: List[Tuple[float, float, str]] = []

            for seg in segments:
                text = seg.get("text", "").strip()
                s_start = seg.get("start_time", 0.0)
                s_end = seg.get("end_time", 0.0)
                sentence_windows.append((s_start, s_end, text))

            # Combine adjacent sentence windows into natural duration blocks
            # For very long videos (>1500 segments), stride starting positions to avoid combinatorial explosion
            n_sent = len(sentence_windows)
            seg_step = max(1, n_sent // 1500) if n_sent > 1500 else 1
            for i in range(0, n_sent, seg_step):
                accum_start = sentence_windows[i][0]
                accum_texts = [sentence_windows[i][2]]
                for j in range(i + 1, min(i + 12, n_sent)):
                    accum_end = sentence_windows[j][1]
                    dur = accum_end - accum_start
                    accum_texts.append(sentence_windows[j][2])
                    if min_duration <= dur <= max_duration:
                        candidates.append(
                            {
                                "start_time": accum_start,
                                "end_time": accum_end,
                                "source": "sentence_group",
                                "turn_ids": [],
                                "text": " ".join(accum_texts),
                                "primary_speaker": "Dialogue",
                            }
                        )
                    elif dur > max_duration:
                        break

        # Strategy D: Scene-aligned windows (single scenes + multi-scene visual clusters for silent/action cuts)
        turn_index = self._build_interval_index(turns) if turns else None
        for sc in scenes:
            sc_dur = sc["end_time"] - sc["start_time"]
            if min_duration <= sc_dur <= max_duration:
                if turn_index is not None:
                    sc_turns = self._query_interval_index(turn_index, sc["start_time"], sc["end_time"])
                else:
                    sc_turns = []
                text = " ".join(t["text"] for t in sc_turns) if sc_turns else "Visual scene segment"
                candidates.append(
                    {
                        "start_time": sc["start_time"],
                        "end_time": sc["end_time"],
                        "source": "scene_boundary",
                        "turn_ids": [t["id"] for t in sc_turns],
                        "text": text,
                        "primary_speaker": sc_turns[0]["speaker_label"] if sc_turns else "Visual",
                    }
                )

        # Strategy D2: Cluster consecutive rapid visual scenes (e.g. fighting/action cuts < min_duration each)
        n_sc = len(scenes)
        for i in range(n_sc):
            sc_start = scenes[i]["start_time"]
            for j in range(i + 1, min(i + 8, n_sc)):
                sc_end = scenes[j]["end_time"]
                span = sc_end - sc_start
                if span < min_duration:
                    continue
                if span > max_duration:
                    break
                sc_turns = self._query_interval_index(turn_index, sc_start, sc_end) if turn_index is not None else []
                text = " ".join(t["text"] for t in sc_turns) if sc_turns else "Multi-cut visual action sequence"
                candidates.append(
                    {
                        "start_time": sc_start,
                        "end_time": sc_end,
                        "source": "scene_cluster",
                        "turn_ids": [t["id"] for t in sc_turns],
                        "text": text,
                        "primary_speaker": sc_turns[0]["speaker_label"] if sc_turns else "Visual",
                    }
                )

        # Strategy D3: Action Burst Clustering — merge contiguous rapid-cut fight/motion shots into full unbroken Action Blocks
        action_bursts = self._cluster_action_bursts(
            scenes=scenes,
            min_duration=min_duration,
            max_duration=max_duration,
        )
        for burst in action_bursts:
            bs, be = burst["start_time"], burst["end_time"]
            sc_turns = self._query_interval_index(turn_index, bs, be) if turn_index is not None else []
            text = " ".join(t["text"] for t in sc_turns) if sc_turns else "Continuous high-motion action burst"
            candidates.append(
                {
                    "start_time": bs,
                    "end_time": be,
                    "source": "action_burst",
                    "turn_ids": [t["id"] for t in sc_turns],
                    "text": text,
                    "primary_speaker": sc_turns[0]["speaker_label"] if sc_turns else "Visual",
                    "burst_cut_count": burst["cut_count"],
                    "burst_avg_motion": burst["avg_motion"],
                }
            )

        # Strategy E: Fallback if video has no speech turns: generate uniform duration candidate windows
        if not candidates and media_duration > min_duration:
            step = min(max_duration / 2.0, 30.0)
            t = 0.0
            while t + min_duration <= media_duration:
                end_t = min(t + 30.0, media_duration)
                candidates.append(
                    {
                        "start_time": round(t, 2),
                        "end_time": round(end_t, 2),
                        "source": "time_window",
                        "turn_ids": [],
                        "text": "Media window without detected speech",
                        "primary_speaker": "Visual",
                    }
                )
                t += step

        return candidates

    @staticmethod
    def _cluster_action_bursts(
        scenes: List[Dict[str, Any]],
        min_duration: float = 10.0,
        max_duration: float = 90.0,
        max_gap: float = 2.5,
    ) -> List[Dict[str, Any]]:
        """Merge contiguous rapid-cut or high-motion scenes into uninterrupted full Action Blocks."""
        if not scenes:
            return []

        ordered = sorted(scenes, key=lambda s: float(s.get("start_time", 0.0)))
        n = len(ordered)

        def _is_action_shot(idx: int) -> bool:
            sc = ordered[idx]
            s0 = float(sc.get("start_time", 0.0))
            s1 = float(sc.get("end_time", 0.0))
            dur = max(0.0, s1 - s0)
            chg = float(sc.get("change_score", 0.0) or 0.0)
            if chg >= 0.42:
                return True
            # Rapid anime/action cut cadence: shot <= 3.2s next to another short/dynamic shot
            if dur <= 3.2:
                prev_short = idx > 0 and (float(ordered[idx - 1]["end_time"]) - float(ordered[idx - 1]["start_time"])) <= 3.5
                next_short = idx + 1 < n and (float(ordered[idx + 1]["end_time"]) - float(ordered[idx + 1]["start_time"])) <= 3.5
                if prev_short or next_short:
                    return True
            return False

        bursts: List[Dict[str, Any]] = []
        i = 0
        while i < n:
            if not _is_action_shot(i):
                i += 1
                continue

            b_start = float(ordered[i]["start_time"])
            b_end = float(ordered[i]["end_time"])
            motions = [float(ordered[i].get("change_score", 0.0) or 0.0)]
            cuts = 1
            j = i + 1
            bridged_quiet = False

            while j < n:
                nx = ordered[j]
                ns = float(nx["start_time"])
                ne = float(nx["end_time"])
                ndur = ne - ns
                gap = ns - b_end
                if gap > max_gap or (ne - b_start) > max_duration:
                    break
                if _is_action_shot(j):
                    b_end = ne
                    motions.append(float(nx.get("change_score", 0.0) or 0.0))
                    cuts += 1
                    bridged_quiet = False
                    j += 1
                elif not bridged_quiet and ndur <= 3.0 and (j + 1 < n) and _is_action_shot(j + 1) and (float(ordered[j + 1]["end_time"]) - b_start) <= max_duration:
                    # Bridge a single brief reaction shot inside an ongoing fight sequence
                    b_end = ne
                    motions.append(float(nx.get("change_score", 0.0) or 0.0))
                    cuts += 1
                    bridged_quiet = True
                    j += 1
                else:
                    break

            span = round(b_end - b_start, 3)
            if span >= min_duration and cuts >= 2:
                bursts.append({
                    "start_time": round(b_start, 3),
                    "end_time": round(b_end, 3),
                    "duration": span,
                    "cut_count": cuts,
                    "avg_motion": round(sum(motions) / max(1, len(motions)), 4),
                })
                i = j
            else:
                i += 1

        return bursts

    @staticmethod
    def _build_interval_index(items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[float], List[float]]:
        """Build a sorted interval index with monotonic prefix max_end for O(log N + k) overlap queries."""
        sorted_items = sorted(items, key=lambda x: x.get("start_time", 0.0))
        starts: List[float] = []
        prefix_max_end: List[float] = []
        running_max = float("-inf")
        for item in sorted_items:
            starts.append(float(item.get("start_time", 0.0)))
            end_val = float(item.get("end_time", 0.0))
            if end_val > running_max:
                running_max = end_val
            prefix_max_end.append(running_max)
        return sorted_items, starts, prefix_max_end

    @staticmethod
    def _query_interval_index(
        index: Tuple[List[Dict[str, Any]], List[float], List[float]],
        q_start: float,
        q_end: float,
    ) -> List[Dict[str, Any]]:
        """Return all intervals overlapping [q_start, q_end] in O(log N + k) time."""
        items, starts, prefix_max_end = index
        if not items:
            return []
        lo = bisect.bisect_left(prefix_max_end, q_start)
        hi = bisect.bisect_right(starts, q_end)
        if lo >= hi:
            return []
        return [
            items[idx]
            for idx in range(lo, hi)
            if items[idx].get("end_time", 0.0) >= q_start and items[idx].get("start_time", 0.0) <= q_end
        ]

    def _build_temporal_index(
        self,
        words: List[Dict[str, Any]],
        segments: List[Dict[str, Any]],
        turns: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        observations: List[Dict[str, Any]],
        anime_telemetry: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Precompute O(log N) binary-search indices for all temporal collections."""
        words_by_start = sorted((w for w in words if "start" in w), key=lambda w: w["start"])
        word_starts = [float(w["start"]) for w in words_by_start]
        words_by_end = sorted((w for w in words if "end" in w), key=lambda w: w["end"])
        word_ends = [float(w["end"]) for w in words_by_end]

        scenes_sorted = sorted(scenes, key=lambda sc: sc.get("start_time", 0.0))
        scene_starts = [float(sc.get("start_time", 0.0)) for sc in scenes_sorted]
        scenes_by_end = sorted(scenes, key=lambda sc: sc.get("end_time", 0.0))
        scene_ends = [float(sc.get("end_time", 0.0)) for sc in scenes_by_end]

        obs_sorted = sorted(observations, key=lambda o: o.get("timestamp", 0.0))
        obs_ts = [float(o.get("timestamp", 0.0)) for o in obs_sorted]

        return {
            "words_by_start": words_by_start,
            "word_starts": word_starts,
            "words_by_end": words_by_end,
            "word_ends": word_ends,
            "segments": self._build_interval_index(segments),
            "turns": self._build_interval_index(turns),
            "scenes": self._build_interval_index(scenes),
            "scenes_sorted": scenes_sorted,
            "scene_starts": scene_starts,
            "scenes_by_end": scenes_by_end,
            "scene_ends": scene_ends,
            "obs_sorted": obs_sorted,
            "obs_ts": obs_ts,
            "anime_telemetry": anime_telemetry,
        }

    def _snap_natural_boundaries(
        self,
        raw_start: float,
        raw_end: float,
        words: List[Dict[str, Any]],
        segments: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        media_duration: float,
        min_duration: float,
        max_duration: float,
        temporal_index: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, float, float, List[str]]:
        """Natural boundary algorithm: snaps to sentence start, word boundaries, and scene cuts."""
        warnings: List[str] = []
        confidence = 1.0

        snapped_start = raw_start
        snapped_end = raw_end

        # 1. Start boundary snapping: Ensure word boundary alignment & breathing lead-in
        if temporal_index is not None:
            w_starts = temporal_index["word_starts"]
            w_list_s = temporal_index["words_by_start"]
            lo = bisect.bisect_left(w_starts, raw_start - 2.0)
            hi = bisect.bisect_right(w_starts, raw_start + 2.0)
            words_in_window = w_list_s[lo:hi]
        else:
            words_in_window = [w for w in words if "start" in w and abs(w["start"] - raw_start) <= 2.0]
        if words_in_window:
            closest_word = min(words_in_window, key=lambda w: abs(w["start"] - raw_start))
            # Pad 0.15s before the word start so the consonant is not clipped
            snapped_start = max(0.0, closest_word["start"] - 0.15)
        else:
            snapped_start = max(0.0, raw_start - 0.25)

        # Check for preceding visual scene cut within 0.4s to prevent flash frames
        if temporal_index is not None:
            sc_starts = temporal_index["scene_starts"]
            sc_list_s = temporal_index["scenes_sorted"]
            lo = bisect.bisect_left(sc_starts, snapped_start - 0.45)
            hi = bisect.bisect_right(sc_starts, snapped_start)
            for idx in range(lo, hi):
                sc_start = sc_list_s[idx]["start_time"]
                if 0.0 <= (snapped_start - sc_start) <= 0.45:
                    snapped_start = sc_start
                    break
        else:
            for sc in scenes:
                sc_start = sc["start_time"]
                if 0.0 <= (snapped_start - sc_start) <= 0.45:
                    snapped_start = sc_start
                    break

        # 2. End boundary snapping: Snap to sentence closure or trailing silence
        if temporal_index is not None:
            w_ends = temporal_index["word_ends"]
            w_list_e = temporal_index["words_by_end"]
            lo = bisect.bisect_left(w_ends, raw_end - 2.5)
            hi = bisect.bisect_right(w_ends, raw_end + 2.5)
            words_near_end = w_list_e[lo:hi]
        else:
            words_near_end = [w for w in words if "end" in w and abs(w["end"] - raw_end) <= 2.5]
        if words_near_end:
            punctuated_words = [
                w for w in words_near_end
                if any(w.get("word", "").endswith(p) for p in (".", "!", "?", ","))
            ]
            if punctuated_words:
                target_word = max(punctuated_words, key=lambda w: w["end"])
                snapped_end = target_word["end"] + 0.35
            else:
                target_word = max(words_near_end, key=lambda w: w["end"])
                snapped_end = target_word["end"] + 0.30
        else:
            snapped_end = min(media_duration, raw_end + 0.40)

        # Check for trailing visual scene cut within 0.5s after speech closure
        if temporal_index is not None:
            sc_ends = temporal_index["scene_ends"]
            sc_list_e = temporal_index["scenes_by_end"]
            lo = bisect.bisect_left(sc_ends, snapped_end)
            hi = bisect.bisect_right(sc_ends, snapped_end + 0.50)
            for idx in range(lo, hi):
                sc_end = sc_list_e[idx]["end_time"]
                if 0.0 <= (sc_end - snapped_end) <= 0.50:
                    snapped_end = sc_end
                    break
        else:
            for sc in scenes:
                sc_end = sc["end_time"]
                if 0.0 <= (sc_end - snapped_end) <= 0.50:
                    snapped_end = sc_end
                    break

        # Check duration bounds and enforce limits safely
        dur = snapped_end - snapped_start
        if dur > max_duration:
            snapped_end = snapped_start + max_duration
            confidence = 0.75
            warnings.append(f"Trimmed candidate to maximum allowed duration ({max_duration:.1f}s)")
        elif dur < min_duration:
            # Expand slightly if boundary allows
            expansion_needed = min_duration - dur
            snapped_end = min(media_duration, snapped_end + expansion_needed)
            dur = snapped_end - snapped_start
            if dur < min_duration:
                confidence = 0.70

        snapped_start = round(max(0.0, snapped_start), 3)
        snapped_end = round(min(media_duration, snapped_end), 3)

        return snapped_start, snapped_end, confidence, warnings

    def _score_candidate(
        self,
        cand: Dict[str, Any],
        segments: List[Dict[str, Any]],
        turns: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        observations: List[Dict[str, Any]],
        audio_data: Optional[Dict[str, Any]],
        words: List[Dict[str, Any]],
        media_duration: float,
        min_duration: float,
        max_duration: float,
        creative_direction: str,
        generation_run_id: str,
        custom_weights: Optional[Dict[str, float]] = None,
        temporal_index: Optional[Dict[str, Any]] = None,
    ) -> GeneratedCandidate:
        """Context-aware boundary snapping, multimodal 7-dimension explainable scoring, and quality gates."""
        raw_start = cand["start_time"]
        raw_end = cand["end_time"]

        # 1. Natural Boundary Snapping
        snapped_start, snapped_end, boundary_confidence, boundary_warnings = self._snap_natural_boundaries(
            raw_start=raw_start,
            raw_end=raw_end,
            words=words,
            segments=segments,
            scenes=scenes,
            media_duration=media_duration,
            min_duration=min_duration,
            max_duration=max_duration,
            temporal_index=temporal_index,
        )

        duration = round(snapped_end - snapped_start, 3)

        # Extract text and evidence inside the clip
        if temporal_index is not None:
            clip_turns = self._query_interval_index(temporal_index["turns"], snapped_start, snapped_end)
            clip_segments = self._query_interval_index(temporal_index["segments"], snapped_start, snapped_end)
            clip_scenes = self._query_interval_index(temporal_index["scenes"], snapped_start, snapped_end)
            obs_ts = temporal_index["obs_ts"]
            obs_sorted = temporal_index["obs_sorted"]
            obs_lo = bisect.bisect_left(obs_ts, snapped_start)
            obs_hi = bisect.bisect_right(obs_ts, snapped_end)
            clip_obs = obs_sorted[obs_lo:obs_hi]
        else:
            clip_turns = [
                t for t in turns
                if t["end_time"] >= snapped_start and t["start_time"] <= snapped_end
            ]
            clip_segments = [
                s for s in segments
                if s["end_time"] >= snapped_start and s["start_time"] <= snapped_end
            ]
            clip_scenes = [
                sc for sc in scenes
                if sc["end_time"] >= snapped_start and sc["start_time"] <= snapped_end
            ]
            clip_obs = [
                o for o in observations
                if snapped_start <= o["timestamp"] <= snapped_end
            ]

        raw_cand_text = str(cand.get("text", "") or "").strip()
        is_placeholder_visual_source = cand.get("source") in (
            "scene_boundary",
            "scene_cluster",
            "time_window",
            "montage_scene",
            "montage_scene_peak",
            "montage_visual_obs",
        )
        speech_text = " ".join(t["text"] for t in clip_turns).strip()
        if not speech_text and clip_segments:
            speech_text = " ".join(s["text"] for s in clip_segments).strip()
        text = speech_text or ("" if is_placeholder_visual_source else raw_cand_text)

        lower_text = text.lower()
        words_in_text = lower_text.split()
        first_words = words_in_text[:3]
        first_words_str = " ".join(first_words)
        first_eight_has_q = any("?" in w for w in words_in_text[:8])
        unique_word_count = len(set(words_in_text))

        hook_keywords = _HOOK_KEYWORDS
        dramatic_keywords = _DRAMATIC_KEYWORDS
        humor_keywords = _HUMOR_KEYWORDS

        # Evidence Availability Checks (No Fabricated Modalities)
        speech_present = bool(speech_text or (words_in_text and not is_placeholder_visual_source))
        audio_present = bool(
            audio_data is not None
            and bool(audio_data.get("has_audio", True))
            and int(audio_data.get("has_audio", 1) or 0) != 0
            and not audio_data.get("is_silent", False)
            and float(audio_data.get("rms_energy", 1.0) or 1.0) > 0.0001
        )
        visual_present = bool(clip_scenes or clip_obs)

        missing_evidence: List[str] = []
        if not speech_present:
            missing_evidence.append("transcript_missing")
        if not audio_present:
            missing_evidence.append("audio_track_missing")
        if not visual_present:
            missing_evidence.append("visual_scenes_missing")

        evidence_coverage = round(
            (int(speech_present) + int(audio_present) + int(visual_present)) / 3.0, 2
        )

        # 2. 7-Dimension Multimodal Scoring Model (P2.2)
        # Dimension 1: speech_interest (0 to 100)
        speakers = {t.get("speaker_label", "speaker") for t in clip_turns}
        has_question = any(t.get("turn_type") == "question" for t in clip_turns)
        has_exclamation = any(t.get("turn_type") == "exclamation" for t in clip_turns)
        word_count = len(words_in_text)
        wps = word_count / max(1.0, duration)
        if speech_present:
            speech_raw = 20.0
            if len(speakers) >= 2:
                speech_raw += 25.0
            if len(clip_turns) >= 2:
                speech_raw += 20.0
            if has_question or first_eight_has_q:
                speech_raw += 15.0
            if 1.8 <= wps <= 3.8:
                speech_raw += 20.0
            elif wps > 0.5:
                speech_raw += 10.0
            speech_interest = max(0.0, min(100.0, speech_raw))
        else:
            speech_interest = 0.0

        # Visual cue extraction across scene observations (enables fighting, attitude & sad edits without dialogue)
        raw_obs_text = " ".join(str(o.get("description", "")) for o in clip_obs).lower()
        clean_obs_text = raw_obs_text
        for benign_tag in ("action=calm_dialogue", "action=reaction_gesture", "action=minimal_motion", "action=none"):
            clean_obs_text = clean_obs_text.replace(benign_tag, "")
        has_visual_action = any(k in clean_obs_text for k in _VISUAL_ACTION_KEYWORDS)
        has_visual_attitude = any(k in clean_obs_text for k in _VISUAL_ATTITUDE_KEYWORDS)
        has_visual_sad = any(k in clean_obs_text for k in _VISUAL_SAD_KEYWORDS)
        avg_scene_change = (
            sum(float(sc.get("change_score", 0.0) or 0.0) for sc in clip_scenes) / len(clip_scenes)
            if clip_scenes
            else 0.0
        )
        max_scene_change = (
            max(float(sc.get("change_score", 0.0) or 0.0) for sc in clip_scenes)
            if clip_scenes
            else 0.0
        )
        anime_tel = temporal_index.get("anime_telemetry") if temporal_index else None
        tel_summary = (
            summarize_interval_anime_telemetry(snapped_start, snapped_end, anime_tel)
            if anime_tel
            else None
        )
        tel_action_score = float(tel_summary["anime_action_score"]) if tel_summary else 0.0
        tel_has_impacts = bool(
            tel_summary
            and (
                tel_summary["flash_timestamps"]
                or tel_summary["lighting_burst_timestamps"]
                or len(tel_summary["audio_impact_timestamps"]) >= 2
                or tel_action_score >= 0.45
            )
        )
        tel_camera_pan = bool(tel_summary and tel_summary["camera_pan_suspect"])

        # ZE-29.3: Compute explicit speech coverage ratio inside the candidate window
        speech_overlap_sec = sum(
            max(0.0, min(snapped_end, float(s.get("end_time", 0.0) or 0.0)) - max(snapped_start, float(s.get("start_time", 0.0) or 0.0)))
            for s in clip_segments
        )
        speech_density_ratio = min(1.0, speech_overlap_sec / max(0.01, duration))

        cut_density = len(clip_scenes) / max(1.0, duration / 10.0)
        is_talking_heavy_no_hit = (
            speech_density_ratio >= 0.55 and not tel_has_impacts and not has_visual_action
        )
        has_action_evidence = (
            has_visual_action
            or tel_has_impacts
            or avg_scene_change >= 0.46
            or max_scene_change >= 0.62
            or cut_density >= 2.4
            or cand.get("source") == "action_burst"
        ) and not tel_camera_pan and not is_talking_heavy_no_hit

        # Dimension 2: emotional_intensity (0 to 100) — grounded in both speech and visual mood/action
        emotional_raw = 20.0
        if any(w in lower_text for w in dramatic_keywords) or any(w in lower_text for w in humor_keywords):
            emotional_raw += 35.0
        if has_exclamation or "!" in text:
            emotional_raw += 25.0
        if has_question:
            emotional_raw += 15.0
        if has_visual_sad:
            emotional_raw += 35.0
        if has_visual_attitude or has_visual_action:
            emotional_raw += 20.0
        emotional_intensity = max(0.0, min(100.0, emotional_raw))

        # Dimension 3: audio_activity (0 to 100)
        if audio_present:
            audio_raw = 45.0
            speech_pct = float(audio_data.get("speech_percentage", 0.7) or 0.7)
            audio_raw += speech_pct * 30.0
            rms = float(audio_data.get("rms_energy", 0.1) or 0.1)
            if rms > 0.05:
                audio_raw += 15.0
            if len(clip_turns) >= 2 or len(clip_segments) >= 2:
                audio_raw += 10.0
            audio_activity = max(0.0, min(100.0, audio_raw))
        else:
            audio_activity = 0.0

        # Dimension 4: visual_interest (0 to 100) — boosts dynamic cuts, fighting/action, attitude & artistic mood
        visual_raw = 25.0
        if len(clip_scenes) >= 3:
            visual_raw += 35.0
        elif len(clip_scenes) == 2:
            visual_raw += 20.0
        elif len(clip_scenes) == 1:
            visual_raw += 10.0
        if avg_scene_change >= 0.45:
            visual_raw += 12.0
        if clip_obs:
            avg_obs_conf = sum(float(o.get("confidence", 0.7) or 0.7) for o in clip_obs) / len(clip_obs)
            visual_raw += avg_obs_conf * 25.0
            if len(clip_obs) >= 2:
                visual_raw += 10.0
        if has_visual_action or has_visual_attitude or has_visual_sad:
            visual_raw += 15.0
        visual_interest = max(0.0, min(100.0, visual_raw))

        # Dimension 5: context_completeness (0 to 100)
        if speech_present:
            context_raw = 40.0
            starts_with_pronoun = any(w in _PRONOUN_STARTS for w in first_words)
            if not starts_with_pronoun:
                context_raw += 25.0
            starts_with_conj = any(w in _CONJ_STARTS for w in first_words)
            if not starts_with_conj:
                context_raw += 20.0
            ends_with_punct = text.endswith((".", "!", "?"))
            if ends_with_punct:
                context_raw += 15.0
        elif visual_present:
            context_raw = 65.0 + min(25.0, len(clip_scenes) * 8.0 + len(clip_obs) * 6.0)
        else:
            context_raw = 45.0
        context_completeness = max(0.0, min(100.0, context_raw))

        # Dimension 6: narrative_coherence (0 to 100)
        if speech_present:
            narrative_raw = 35.0
            if text.endswith((".", "!", "?")):
                narrative_raw += 30.0
            has_hook_kw = any(w in first_words_str for w in hook_keywords)
            if has_hook_kw:
                narrative_raw += 20.0
            if 15.0 <= duration <= 60.0:
                narrative_raw += 15.0
        elif visual_present:
            has_hook_kw = False
            narrative_raw = 60.0 + (20.0 if len(clip_scenes) >= 2 else 10.0) + (15.0 if 12.0 <= duration <= 60.0 else 0.0)
        else:
            has_hook_kw = False
            narrative_raw = 40.0
        narrative_coherence = max(0.0, min(100.0, narrative_raw))

        # Dimension 7: distinctiveness (0 to 100)
        distinct_raw = 50.0
        if snapped_start > 5.0 and snapped_end < media_duration - 5.0:
            distinct_raw += 20.0
        if unique_word_count >= 10:
            distinct_raw += 30.0
        elif unique_word_count >= 5:
            distinct_raw += 15.0
        elif visual_present and (has_visual_action or has_visual_attitude or has_visual_sad):
            distinct_raw += 25.0
        distinctiveness = max(0.0, min(100.0, distinct_raw))

        # Direction-specific Boosts
        if creative_direction == "educational":
            if any(w in lower_text for w in _EDUCATIONAL_KEYWORDS):
                speech_interest = min(100.0, speech_interest + 25.0)
                narrative_coherence = min(100.0, narrative_coherence + 20.0)

        elif creative_direction == "humorous":
            if any(w in lower_text for w in humor_keywords):
                emotional_intensity = min(100.0, emotional_intensity + 25.0)
            if len(clip_turns) >= 3:
                speech_interest = min(100.0, speech_interest + 20.0)

        elif creative_direction == "engaging_dialogue":
            if len(speakers) >= 2 and has_question:
                speech_interest = min(100.0, speech_interest + 30.0)
                narrative_coherence = min(100.0, narrative_coherence + 15.0)
            elif len(speakers) >= 2:
                speech_interest = min(100.0, speech_interest + 20.0)

        elif creative_direction == "action_motion":
            if tel_has_impacts and not tel_camera_pan:
                visual_interest = min(100.0, visual_interest + 22.0 + tel_action_score * 24.0)
            elif has_action_evidence:
                visual_interest = min(100.0, visual_interest + 25.0)
            elif tel_camera_pan or is_talking_heavy_no_hit or speech_present:
                # ZE-29.3: Strictly penalize calm talking-head segments or smooth dialogue pans in Action & Fight mode
                visual_interest = max(0.0, visual_interest - (36.0 if (tel_camera_pan or is_talking_heavy_no_hit) else 26.0))
                audio_activity = max(0.0, audio_activity - (24.0 if is_talking_heavy_no_hit else 12.0))

        elif creative_direction == "attitude_edit":
            if has_visual_attitude or has_visual_action:
                visual_interest = min(100.0, visual_interest + 25.0)
                emotional_intensity = min(100.0, emotional_intensity + 20.0)

        elif creative_direction == "emotional_sad":
            if has_visual_sad or any(w in lower_text for w in ("sad", "miss", "cry", "sorry", "alone", "lost", "love", "pain")):
                emotional_intensity = min(100.0, emotional_intensity + 25.0)

        signal_scores = {
            "speech_interest": round(speech_interest, 1),
            "emotional_intensity": round(emotional_intensity, 1),
            "audio_activity": round(audio_activity, 1),
            "visual_interest": round(visual_interest, 1),
            "context_completeness": round(context_completeness, 1),
            "narrative_coherence": round(narrative_coherence, 1),
            "distinctiveness": round(distinctiveness, 1),
        }

        # 3. Dynamic Weight Normalization & Quality Score Computation
        raw_weights = dict(custom_weights) if custom_weights else dict(
            DEFAULT_SIGNAL_WEIGHTS.get(creative_direction, DEFAULT_SIGNAL_WEIGHTS["best_overall"])
        )
        for dim in SIGNAL_DIMENSIONS:
            if dim not in raw_weights:
                raw_weights[dim] = 0.0

        effective_weights = dict(raw_weights)
        if not speech_present:
            effective_weights["speech_interest"] = 0.0
        if not audio_present:
            effective_weights["audio_activity"] = 0.0
        if not visual_present:
            effective_weights["visual_interest"] = 0.0

        total_w = sum(effective_weights.values())
        if total_w <= 0.0:
            total_w = sum(raw_weights.values()) or 1.0
            effective_weights = {k: v / total_w for k, v in raw_weights.items()}
        else:
            effective_weights = {k: v / total_w for k, v in effective_weights.items()}

        weighted_total = sum(signal_scores[dim] * effective_weights[dim] for dim in SIGNAL_DIMENSIONS)

        # Context-dependency penalty
        context_penalty = 0.0
        if any(w in _PENALTY_PRONOUNS for w in first_words) and len(clip_turns) <= 1:
            context_penalty = 5.0
            weighted_total = max(0.0, weighted_total - context_penalty)

        total_score = round(max(0.0, min(100.0, weighted_total)), 1)

        # Hook & Action components for backward compatibility
        hook_raw = 30.0
        if has_hook_kw:
            hook_raw += 35.0
        if clip_turns and clip_turns[0].get("turn_type") == "question":
            hook_raw += 25.0
        if first_eight_has_q:
            hook_raw += 15.0
        if len(clip_scenes) >= 2:
            hook_raw += 10.0
        hook_score = max(0.0, min(100.0, hook_raw))

        action_raw = 30.0
        if len(clip_scenes) >= 3:
            action_raw += 35.0
        elif len(clip_scenes) == 2:
            action_raw += 20.0
        if len(clip_obs) >= 2:
            action_raw += 25.0
        if has_visual_action or avg_scene_change >= 0.45 or tel_has_impacts:
            action_raw += 20.0 + (tel_action_score * 15.0 if tel_has_impacts else 0.0)
        if tel_camera_pan:
            action_raw = max(0.0, action_raw - 22.0)
        action_score = max(0.0, min(100.0, action_raw))

        # Backward-compatible ScoreBreakdown fields (maps to 0-20 or 0-10 scale as expected by tests)
        breakdown = ScoreBreakdown(
            semantic_interest=round(hook_score * 0.20, 1),
            narrative_completeness=round(narrative_coherence * 0.20, 1),
            conversation_structure=round(speech_interest * 0.15, 1),
            visual_interest=round(visual_interest * 0.15, 1),
            audio_evidence=round(audio_activity * 0.10, 1),
            opening_clarity=round(min(10.0, context_completeness * 0.10), 1),
            ending_completeness=round(min(10.0, 10.0 if text.endswith((".", "!", "?")) else 6.0), 1),
            duration_suitability=10.0 if 15.0 <= duration <= 50.0 else 5.0,
            context_dependency_penalty=-context_penalty,
            total_score=total_score,
            hook_strength=round(hook_score, 1),
            dialogue_interest=round(speech_interest, 1),
            emotional_signal=round(emotional_intensity, 1),
            action_motion=round(action_score, 1),
            attractiveness_estimate=total_score,
            speech_interest=round(speech_interest, 1),
            emotional_intensity=round(emotional_intensity, 1),
            audio_activity=round(audio_activity, 1),
            context_completeness=round(context_completeness, 1),
            narrative_coherence=round(narrative_coherence, 1),
            distinctiveness=round(distinctiveness, 1),
        )

        # 4. Quality Gates
        rejection_reasons = []
        warnings = list(boundary_warnings)

        if duration < min_duration:
            rejection_reasons.append(f"Duration ({duration:.1f}s) is shorter than minimum {min_duration}s")
        if duration > max_duration:
            rejection_reasons.append(f"Duration ({duration:.1f}s) exceeds maximum {max_duration}s")
        if snapped_start < 0.0 or snapped_end > media_duration + 0.1:
            rejection_reasons.append("Candidate boundary exceeds source media boundaries")
        if not text.strip() and not clip_scenes and not clip_obs:
            rejection_reasons.append("Empty candidate: no speech or scene content detected")
        if creative_direction == "action_motion" and speech_present and not has_action_evidence:
            rejection_reasons.append(
                "Action-floor gate: talking-only or low-motion sequence lacks action intensity"
            )

        if any(w in first_words for w in ("and", "so", "but", "because")) and speech_present:
            warnings.append("Opening may require prior context (starts with conjunction)")
        if speech_present and not text.endswith((".", "!", "?")):
            warnings.append("Ending may sound slightly abrupt (ends mid-sentence)")

        passed = len(rejection_reasons) == 0
        if not passed:
            gate_status = "rejected"
        elif total_score >= 60.0:
            gate_status = "recommended"
        else:
            gate_status = "needs_review"

        gate_result = QualityGateResult(
            passed=passed,
            status=gate_status,
            rejection_reasons=rejection_reasons,
            warnings=warnings,
        )

        # 5. Category Classification
        category = "Conversation"
        secondary_categories: List[str] = []
        if cand.get("source") == "action_burst":
            secondary_categories.append("action_burst")

        if has_visual_action or cand.get("source") == "action_burst" or (creative_direction == "action_motion" and has_action_evidence):
            category = "Action & Fight" if (has_visual_action or avg_scene_change >= 0.44 or cand.get("source") == "action_burst") else "Action & Motion"
        elif creative_direction == "attitude_edit" or has_visual_attitude:
            category = "Attitude & Presence"
        elif creative_direction == "emotional_sad" or has_visual_sad:
            category = "Emotional & Sad"
        elif creative_direction == "dramatic" or "!" in text or any(t.get("turn_type") == "exclamation" for t in clip_turns):
            category = "Dramatic"
        elif any(t.get("turn_type") == "question" for t in clip_turns):
            category = "Informative"
            secondary_categories.append("Reaction")
        elif len(speakers) >= 2:
            category = "Conversation"
        else:
            category = "Highlight"

        # 6. Suggested Title (use spoken hook or rich visual observation summary)
        suggested_title = "Interesting Moment"
        if text:
            first_sentence = text.split(".")[0].split("?")[0].split("!")[0].strip()
            if len(first_sentence) > 60:
                suggested_title = first_sentence[:57] + "..."
            elif len(first_sentence) > 5:
                suggested_title = first_sentence
            else:
                suggested_title = f"{category} Highlight ({format_timestamp(snapped_start)})"
        elif clip_obs:
            best_obs = str(clip_obs[0].get("description", "")).strip()
            suggested_title = (best_obs[:57] + "...") if len(best_obs) > 60 else (best_obs or f"{category} Scene ({format_timestamp(snapped_start)})")
        else:
            suggested_title = f"{category} Scene ({format_timestamp(snapped_start)})"

        visual_summary = "; ".join(str(o.get("description", "")).strip() for o in clip_obs[:3] if o.get("description"))
        transcript_excerpt = text[:200] if text else (visual_summary[:200] or "Visual or ambient scene moment")
        generation_reason = (
            f"Ranked {total_score:.1f}/100 in {creative_direction} direction "
            f"(speech: {signal_scores['speech_interest']}, visual: {signal_scores['visual_interest']}, "
            f"narrative: {signal_scores['narrative_coherence']})."
        )

        return GeneratedCandidate(
            id=f"cand_{uuid.uuid4().hex[:12]}",
            start_time=snapped_start,
            end_time=snapped_end,
            duration=duration,
            suggested_title=suggested_title,
            description=text[:250],
            category=category,
            secondary_categories=secondary_categories,
            score_breakdown=breakdown,
            gate_result=gate_result,
            transcript_refs=[t["id"] for t in clip_turns],
            scene_refs=[sc["id"] for sc in clip_scenes],
            visual_refs=[{"timestamp": o["timestamp"], "description": o["description"]} for o in clip_obs],
            audio_refs=[{"segments_count": len(clip_segments), "turns_count": len(clip_turns)}] if audio_present else [],
            ai_explanation={},
            creative_direction=creative_direction,
            natural_boundary_confidence=boundary_confidence,
            generation_run_id=generation_run_id,
            signal_scores=signal_scores,
            evidence_coverage=evidence_coverage,
            missing_evidence=missing_evidence,
            generation_reason=generation_reason,
            transcript_excerpt=transcript_excerpt,
        )

    def _compute_temporal_overlap(
        self,
        start_a: float,
        end_a: float,
        start_b: float,
        end_b: float,
    ) -> Tuple[float, float, float]:
        """Calculates Temporal Intersection over Union (tIoU), Overlap Ratio relative to A, and relative to shorter."""
        intersection = max(0.0, min(end_a, end_b) - max(start_a, start_b))
        if intersection <= 0.0:
            return 0.0, 0.0, 0.0

        dur_a = max(0.001, end_a - start_a)
        dur_b = max(0.001, end_b - start_b)
        union = max(0.001, max(end_a, end_b) - min(start_a, start_b))
        tiou = intersection / union
        overlap_ratio_a = intersection / dur_a
        overlap_ratio_shorter = intersection / min(dur_a, dur_b)
        return tiou, overlap_ratio_a, overlap_ratio_shorter

    @staticmethod
    def _extract_history_segments(hist: Dict[str, Any]) -> List[Tuple[float, float]]:
        """Extract segment-level intervals from history row or linked candidate ai_explanation."""
        segs: List[Tuple[float, float]] = []
        raw_segs = hist.get("segments_json")
        if raw_segs:
            try:
                parsed = json.loads(raw_segs) if isinstance(raw_segs, str) else raw_segs
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and "start_time" in item and "end_time" in item:
                            s0, s1 = float(item["start_time"]), float(item["end_time"])
                            if s1 > s0:
                                segs.append((s0, s1))
            except Exception:
                pass
        if not segs and hist.get("candidate_ai_explanation_json"):
            try:
                expl = json.loads(hist["candidate_ai_explanation_json"])
                for item in (expl.get("montage_segments") or []) if isinstance(expl, dict) else []:
                    if isinstance(item, dict) and "start_time" in item and "end_time" in item:
                        s0, s1 = float(item["start_time"]), float(item["end_time"])
                        if s1 > s0:
                            segs.append((s0, s1))
            except Exception:
                pass
        if not segs:
            s0 = float(hist.get("start_time", 0.0))
            s1 = float(hist.get("end_time", 0.0))
            if s1 > s0:
                segs.append((s0, s1))
        return segs

    @staticmethod
    def _extract_candidate_segments(cand: GeneratedCandidate) -> List[Tuple[float, float]]:
        """Return inner montage segments if present, otherwise the candidate's outer interval."""
        if cand.montage_segments:
            out: List[Tuple[float, float]] = []
            for seg in cand.montage_segments:
                s0, s1 = float(seg.get("start_time", 0.0)), float(seg.get("end_time", 0.0))
                if s1 > s0:
                    out.append((s0, s1))
            if out:
                return out
        return [(float(cand.start_time), float(cand.end_time))]

    @staticmethod
    def _segments_overlap_metrics(
        segs_a: List[Tuple[float, float]],
        segs_b: List[Tuple[float, float]],
    ) -> Tuple[float, float, int]:
        """Compute segment-level intersection seconds, shorter-set overlap ratio, and matched segment count."""
        if not segs_a or not segs_b:
            return 0.0, 0.0, 0
        dur_a = sum(max(0.0, e - s) for s, e in segs_a)
        dur_b = sum(max(0.0, e - s) for s, e in segs_b)
        if dur_a <= 0.0 or dur_b <= 0.0:
            return 0.0, 0.0, 0

        total_inter = 0.0
        matched_segments = 0
        for a0, a1 in segs_a:
            a_dur = max(0.001, a1 - a0)
            seg_inter_acc = 0.0
            for b0, b1 in segs_b:
                inter = min(a1, b1) - max(a0, b0)
                if inter > 0.0:
                    seg_inter_acc += inter
            total_inter += min(a_dur, seg_inter_acc)
            if seg_inter_acc >= min(1.5, a_dur * 0.40):
                matched_segments += 1

        shorter_dur = min(dur_a, dur_b)
        return total_inter, min(1.0, total_inter / shorter_dur), matched_segments

    def _is_candidate_novel_against_history(
        self,
        cand: GeneratedCandidate,
        history_clips: List[Dict[str, Any]],
        novelty_mode: str = "strict",
    ) -> bool:
        """Check single-cut or montage candidate novelty at segment granularity against persistent history."""
        if not history_clips:
            return True

        def _tokenize(text: str) -> set[str]:
            if not text:
                return set()
            return {w.lower().strip(".,!?;:\"'()[]") for w in text.split() if len(w) > 2}

        cand_segs = self._extract_candidate_segments(cand)
        is_cand_montage = bool(cand.montage_segments) or cand.edit_mode == "montage"
        cand_tokens = _tokenize(cand.description + " " + cand.suggested_title)
        seg_ratio_limit = 0.35 if novelty_mode == "relaxed" else 0.25

        for hist in history_clips:
            hist_segs = hist.get("segments") or self._extract_history_segments(hist)
            is_hist_montage = len(hist_segs) >= 2

            if is_cand_montage or is_hist_montage:
                inter_sec, shorter_seg_ratio, matched_segs = self._segments_overlap_metrics(cand_segs, hist_segs)
                if shorter_seg_ratio >= seg_ratio_limit or matched_segs >= 2:
                    return False
                # Also reject near-exact single-span clone
                if (
                    len(cand_segs) == 1
                    and len(hist_segs) == 1
                    and abs(cand_segs[0][0] - hist_segs[0][0]) < 2.5
                    and abs(cand_segs[0][1] - hist_segs[0][1]) < 2.5
                ):
                    return False
                continue

            # Single-cut vs single-cut historical checks
            if abs(cand.start_time - hist["start_time"]) < 2.5 and abs(cand.end_time - hist["end_time"]) < 2.5:
                return False

            tiou, cand_overlap_ratio, shorter_overlap_ratio = self._compute_temporal_overlap(
                cand.start_time, cand.end_time, hist["start_time"], hist["end_time"]
            )
            intersection = max(0.0, min(cand.end_time, hist["end_time"]) - max(cand.start_time, hist["start_time"]))
            hist_dur = max(0.001, hist["end_time"] - hist["start_time"])
            hist_overlap_ratio = intersection / hist_dur

            iou_limit = 0.55 if novelty_mode == "relaxed" else 0.45
            ratio_limit = 0.65 if novelty_mode == "relaxed" else 0.55
            shorter_limit = 0.70 if novelty_mode == "relaxed" else 0.60

            if (
                tiou >= iou_limit
                or cand_overlap_ratio >= ratio_limit
                or hist_overlap_ratio >= ratio_limit
                or shorter_overlap_ratio >= shorter_limit
            ):
                return False

            hist_tokens = _tokenize(hist.get("title", ""))
            if cand_tokens and hist_tokens and len(cand_tokens) > 3 and len(hist_tokens) > 3:
                jaccard = len(cand_tokens & hist_tokens) / len(cand_tokens | hist_tokens)
                if jaccard > 0.75 and cand_overlap_ratio > 0.30:
                    return False

        return True

    def _synthesize_montage_candidates(
        self,
        *,
        segments: List[Dict[str, Any]],
        turns: List[Dict[str, Any]],
        scenes: List[Dict[str, Any]],
        observations: List[Dict[str, Any]],
        audio_data: Optional[Dict[str, Any]],
        words: List[Dict[str, Any]],
        media_duration: float,
        min_duration: float,
        max_duration: float,
        target_clip_count: int,
        creative_direction: str,
        generation_run_id: str,
        custom_weights: Optional[Dict[str, float]] = None,
        temporal_index: Optional[Dict[str, Any]] = None,
        selected_scene_ids: Optional[List[str]] = None,
        artistic_style: str = "natural",
        scene_narrative_meta: Optional[List[Dict[str, Any]]] = None,
        story_mode: str = "auto",
        history_clips: Optional[List[Dict[str, Any]]] = None,
        novelty_mode: str = "strict",
    ) -> List[GeneratedCandidate]:
        """Build cohesive non-contiguous Master Edit Shorts by removing gaps and ordering Hook -> Buildup -> Climax."""
        if media_duration < 6.0:
            return []

        from app.models.export import ARTISTIC_STYLE_PRESETS
        style_cfg = ARTISTIC_STYLE_PRESETS.get(artistic_style, ARTISTIC_STYLE_PRESETS["natural"])
        beat_min = 2.5
        style_beat_cap = float(style_cfg.get("beat_max_sec", 14.0))
        beat_max = min(style_beat_cap, max(5.0, max_duration * 0.45))
        raw_beats: List[Dict[str, Any]] = []

        for turn in turns:
            dur = float(turn["end_time"]) - float(turn["start_time"])
            if beat_min <= dur <= beat_max:
                raw_beats.append({
                    "start_time": float(turn["start_time"]),
                    "end_time": float(turn["end_time"]),
                    "source": "montage_turn",
                    "turn_ids": [turn["id"]],
                    "text": turn.get("text", ""),
                    "primary_speaker": turn.get("speaker_label", "Speaker"),
                })

        for i in range(len(segments)):
            s0 = segments[i]
            s_start = float(s0.get("start_time", 0.0))
            acc_text = [str(s0.get("text", "")).strip()]
            for j in range(i, min(i + 4, len(segments))):
                s_end = float(segments[j].get("end_time", 0.0))
                if j > i:
                    acc_text.append(str(segments[j].get("text", "")).strip())
                dur = s_end - s_start
                if beat_min <= dur <= beat_max:
                    raw_beats.append({
                        "start_time": s_start,
                        "end_time": s_end,
                        "source": "montage_segment",
                        "turn_ids": [],
                        "text": " ".join(t for t in acc_text if t),
                        "primary_speaker": "Dialogue",
                    })
                elif dur > beat_max:
                    break

        if creative_direction in ("action_motion", "attitude_edit"):
            burst_cap = min(max_duration, max(28.0, beat_max * 2.5))
            for burst in self._cluster_action_bursts(
                scenes=scenes,
                min_duration=max(3.5, beat_min),
                max_duration=burst_cap,
            ):
                bs, be = burst["start_time"], burst["end_time"]
                raw_beats.append({
                    "start_time": bs,
                    "end_time": be,
                    "source": "action_burst",
                    "turn_ids": [],
                    "text": f"Full action burst ({burst['cut_count']} cuts)",
                    "primary_speaker": "Visual",
                })

        for sc in scenes:
            sc_start = float(sc["start_time"])
            sc_end = float(sc["end_time"])
            sc_dur = sc_end - sc_start
            if beat_min <= sc_dur <= beat_max:
                raw_beats.append({
                    "start_time": sc_start,
                    "end_time": sc_end,
                    "source": "montage_scene",
                    "turn_ids": [],
                    "text": "Visual scene beat",
                    "primary_speaker": "Visual",
                })
            elif sc_dur > beat_max:
                mid = sc_start + sc_dur * 0.5
                half = min(beat_max * 0.6, 8.0) / 2.0
                raw_beats.append({
                    "start_time": round(max(sc_start, mid - half), 2),
                    "end_time": round(min(sc_end, mid + half), 2),
                    "source": "montage_scene_peak",
                    "turn_ids": [],
                    "text": "Visual scene highlight",
                    "primary_speaker": "Visual",
                })

        for obs in observations:
            ts = float(obs.get("timestamp", 0.0))
            b_start = max(0.0, ts - 2.5)
            b_end = min(media_duration, ts + 4.5)
            if (b_end - b_start) >= beat_min:
                raw_beats.append({
                    "start_time": round(b_start, 2),
                    "end_time": round(b_end, 2),
                    "source": "montage_visual_obs",
                    "turn_ids": [],
                    "text": str(obs.get("description", "Visual moment")),
                    "primary_speaker": "Visual",
                })

        if not raw_beats:
            return []

        effective_beat_cap = min(max_duration, max(28.0, beat_max * 2.5)) if creative_direction in ("action_motion", "attitude_edit") else beat_max
        scored_beats: List[GeneratedCandidate] = []
        for beat in raw_beats[:400]:
            cur_beat_max = effective_beat_cap if beat.get("source") == "action_burst" else beat_max
            sb = self._score_candidate(
                cand=beat,
                segments=segments,
                turns=turns,
                scenes=scenes,
                observations=observations,
                audio_data=audio_data,
                words=words,
                media_duration=media_duration,
                min_duration=beat_min,
                max_duration=cur_beat_max,
                creative_direction=creative_direction,
                generation_run_id=generation_run_id,
                custom_weights=custom_weights,
                temporal_index=temporal_index,
            )
            if sb.duration >= beat_min and (sb.end_time - sb.start_time) <= cur_beat_max and sb.gate_result.passed:
                scored_beats.append(sb)

        # Exclude beats that overlap previously generated clip segments so Generate More discovers fresh chapters
        if history_clips:
            beat_overlap_cap = 0.45 if novelty_mode == "relaxed" else 0.30
            hist_all_segs: List[Tuple[float, float]] = []
            for h in history_clips:
                hist_all_segs.extend(h.get("segments") or self._extract_history_segments(h))
            fresh_beats: List[GeneratedCandidate] = []
            for sb in scored_beats:
                _, beat_hist_ratio, _ = self._segments_overlap_metrics(
                    [(sb.start_time, sb.end_time)], hist_all_segs
                )
                if beat_hist_ratio < beat_overlap_cap:
                    fresh_beats.append(sb)
            scored_beats = fresh_beats

        if not scored_beats:
            return []

        # Deduplicate overlapping beats keeping the strongest cut per moment
        scored_beats.sort(key=lambda b: b.score_breakdown.total_score, reverse=True)
        distinct_beats: List[GeneratedCandidate] = []
        for b in scored_beats:
            if any(
                self._compute_temporal_overlap(b.start_time, b.end_time, d.start_time, d.end_time)[2] >= 0.25
                or abs(b.start_time - d.start_time) < 2.5
                for d in distinct_beats
            ):
                continue
            distinct_beats.append(b)

        if len(distinct_beats) < 2:
            return []

        def _safe_json_loads(raw_val: Any, fallback: Any) -> Any:
            if isinstance(raw_val, (list, dict)):
                return raw_val
            if isinstance(raw_val, str) and raw_val.strip():
                try:
                    return json.loads(raw_val)
                except Exception:
                    return fallback
            return fallback

        # Enrich distinct beats into NarrativeBeatNodes and build coherent story threads (Task 4.4)
        snm_list = scene_narrative_meta or []
        beat_by_id: Dict[str, GeneratedCandidate] = {}
        nodes: List[NarrativeBeatNode] = []

        for idx_d, b in enumerate(distinct_beats):
            beat_by_id[b.id] = b
            # Gather overlapping scene narrative metadata, characters, speakers & prosody
            over_cids: List[str] = []
            over_sig: Dict[str, Any] = {}
            over_prosody: Dict[str, Any] = {}
            max_motion = 0.0
            cam_shot = "medium"
            role_hint = "escalation"
            sc_idx_match = idx_d

            b_dur = max(0.1, float(b.end_time) - float(b.start_time))
            min_scene_ov = min(0.5, max(0.12, b_dur * 0.20))
            best_scene_ov = 0.0
            for snm in snm_list:
                s0 = float(snm.get("start_time", 0.0))
                s1 = float(snm.get("end_time", 0.0))
                ov = min(s1, b.end_time) - max(s0, b.start_time)
                # Require genuine overlap so adjacent scenes touching at a cut never bleed characters/emotions
                if ov >= min_scene_ov:
                    c_raw = _safe_json_loads(snm.get("character_ids_json"), [])
                    over_cids.extend(str(c) for c in c_raw if str(c).strip())
                    max_motion = max(max_motion, float(snm.get("motion_score", 0.0) or 0.0))
                    if ov > best_scene_ov:
                        best_scene_ov = ov
                        sc_idx_match = int(snm.get("scene_index", sc_idx_match))
                        parsed_sig = _safe_json_loads(snm.get("signals_json"), {})
                        if isinstance(parsed_sig, dict) and parsed_sig:
                            over_sig = parsed_sig
                        parsed_pro = _safe_json_loads(snm.get("prosody_json"), {})
                        if isinstance(parsed_pro, dict) and parsed_pro:
                            over_prosody = parsed_pro
                        cam_shot = str(snm.get("camera_shot") or cam_shot)
                        role_hint = str(over_sig.get("narrative_role_hint") or role_hint)

            over_speakers = [
                str(t.get("speaker_label", ""))
                for t in turns
                if (min(float(t.get("end_time", 0.0)), b.end_time) - max(float(t.get("start_time", 0.0)), b.start_time)) >= 0.15
            ]
            over_obs_text = " ".join(
                str(o.get("description", ""))
                for o in observations
                if b.start_time - 1.5 <= float(o.get("timestamp", -999.0)) <= b.end_time + 1.5
            )
            combined_beat_text = " ".join(
                part for part in (b.transcript_excerpt, b.description, over_obs_text) if part and part.strip()
            )
            nodes.append(
                build_narrative_node(
                    node_id=b.id,
                    scene_index=sc_idx_match,
                    start_time=b.start_time,
                    end_time=b.end_time,
                    text=combined_beat_text,
                    character_ids=over_cids,
                    speaker_labels=over_speakers,
                    camera_shot=cam_shot,
                    narrative_role_hint=role_hint,
                    motion_score=max_motion,
                    signals_dict=over_sig or None,
                    prosody_dict=over_prosody or None,
                    base_score=b.score_breakdown.total_score,
                )
            )

        graph_engine = NarrativeGraphEngine()
        threads = graph_engine.select_coherent_montage_threads(
            nodes,
            target_count=target_clip_count,
            min_duration=min_duration,
            max_duration=max_duration,
            creative_direction=creative_direction,
            story_mode=story_mode,
        )

        # Build coherent non-contiguous montage Shorts (rejecting weak/disconnected threads)
        montages: List[GeneratedCandidate] = []
        node_by_id = {n.node_id: n for n in nodes}

        for m_idx, (thread_nodes, thread_coherence, thread_edges) in enumerate(threads):
            chosen = [beat_by_id[n.node_id] for n in thread_nodes if n.node_id in beat_by_id]
            if len(chosen) < 2:
                continue

            # Order chosen beats chronologically inside chapter & refine boundaries/transitions (Tasks 4.5 + 5.6)
            planned_cuts, shot_variety_score = plan_senior_editorial_montage(
                chosen,
                node_by_id,
                words=words,
                artistic_style=artistic_style,
                media_duration=media_duration,
                chronological=(story_mode != "teaser_hook"),
            )
            if len(planned_cuts) < 2:
                continue

            ordered_beats = [p.beat for p in planned_cuts]
            hook_beat = ordered_beats[0]
            climax_beat = ordered_beats[-1]

            montage_segments: List[Dict[str, Any]] = []
            for p in planned_cuts:
                nd = p.node
                montage_segments.append({
                    "order": p.order,
                    "role": p.role,
                    "start_time": p.start_time,
                    "end_time": p.end_time,
                    "duration": p.duration,
                    "score": round(p.beat.score_breakdown.total_score, 2),
                    "summary": (p.beat.transcript_excerpt or p.beat.suggested_title or "")[:120],
                    "character_ids": list(p.character_ids),
                    "primary_emotion": nd.signals.primary_emotion,
                    "primary_action": nd.signals.primary_action,
                    "camera_shot": p.shot_scale,
                    "transition_type": p.transition_type,
                    "transition_duration": p.transition_duration,
                    "boundary_reason": p.boundary_reason,
                })

            total_montage_dur = round(sum(seg["duration"] for seg in montage_segments), 3)
            span_start = min(seg["start_time"] for seg in montage_segments)
            span_end = max(seg["end_time"] for seg in montage_segments)
            avg_score = round(sum(b.score_breakdown.total_score for b in ordered_beats) / len(ordered_beats), 2)
            montage_score = min(99.0, round(avg_score + min(6.0, thread_coherence * 6.0), 2))
            coherence_pct = round(min(100.0, max(0.0, thread_coherence * 100.0)), 2)
            continuity_reasons = sorted({r for e in thread_edges for r in e.relation_reason.split("; ") if r})

            base_b = ordered_beats[0].score_breakdown
            merged_breakdown = ScoreBreakdown(
                semantic_interest=round(sum(b.score_breakdown.semantic_interest for b in ordered_beats) / len(ordered_beats), 2),
                narrative_completeness=round(min(10.0, 6.5 + thread_coherence * 3.5), 2),
                conversation_structure=round(sum(b.score_breakdown.conversation_structure for b in ordered_beats) / len(ordered_beats), 2),
                visual_interest=round(max(b.score_breakdown.visual_interest for b in ordered_beats), 2),
                audio_evidence=round(sum(b.score_breakdown.audio_evidence for b in ordered_beats) / len(ordered_beats), 2),
                opening_clarity=round(hook_beat.score_breakdown.opening_clarity, 2),
                ending_completeness=round(climax_beat.score_breakdown.ending_completeness, 2),
                duration_suitability=round(base_b.duration_suitability, 2),
                context_dependency_penalty=0.0,
                total_score=montage_score,
                hook_strength=round(hook_beat.score_breakdown.hook_strength, 2),
                dialogue_interest=round(sum(b.score_breakdown.dialogue_interest for b in ordered_beats) / len(ordered_beats), 2),
                emotional_signal=round(max(b.score_breakdown.emotional_signal for b in ordered_beats), 2),
                action_motion=round(max(b.score_breakdown.action_motion for b in ordered_beats), 2),
                attractiveness_estimate=montage_score,
                speech_interest=round(sum(b.score_breakdown.speech_interest for b in ordered_beats) / len(ordered_beats), 2),
                emotional_intensity=round(max(b.score_breakdown.emotional_intensity for b in ordered_beats), 2),
                audio_activity=round(sum(b.score_breakdown.audio_activity for b in ordered_beats) / len(ordered_beats), 2),
                context_completeness=round(min(100.0, 70.0 + thread_coherence * 28.0), 2),
                narrative_coherence=coherence_pct,
                distinctiveness=round(sum(b.score_breakdown.distinctiveness for b in ordered_beats) / len(ordered_beats), 2),
            )

            cut_summary = " -> ".join(
                f"{seg['role'].title()} ({format_timestamp(seg['start_time'])}-{format_timestamp(seg['end_time'])})"
                for seg in montage_segments
            )
            merged_desc = " ".join(
                b.description.strip() for b in ordered_beats if b.description and b.description.strip()
            )[:300] or f"Master Edit combining {len(montage_segments)} narratively coherent scenes."
            hook_title = hook_beat.suggested_title or f"Master Edit #{m_idx + 1}"
            if len(hook_title) > 48:
                hook_title = hook_title[:45].rstrip() + "..."
            montage_title = f"{hook_title} ({len(montage_segments)}-Cut Edit)"

            signal_avg: Dict[str, float] = {}
            for k in SIGNAL_DIMENSIONS:
                signal_avg[k] = round(
                    sum(float(b.signal_scores.get(k, 50.0)) for b in ordered_beats) / len(ordered_beats),
                    2,
                )
            signal_avg["narrative_coherence"] = coherence_pct

            montages.append(
                GeneratedCandidate(
                    id=f"cand_{uuid.uuid4().hex[:12]}",
                    start_time=span_start,
                    end_time=span_end,
                    duration=total_montage_dur,
                    suggested_title=montage_title,
                    description=merged_desc,
                    category="Master Edit",
                    secondary_categories=[creative_direction, "Multi-Segment"],
                    score_breakdown=merged_breakdown,
                    gate_result=QualityGateResult(passed=True, status="recommended", rejection_reasons=[], warnings=[]),
                    transcript_refs=[ref for b in ordered_beats for ref in b.transcript_refs],
                    scene_refs=[ref for b in ordered_beats for ref in b.scene_refs],
                    visual_refs=[vr for b in ordered_beats for vr in b.visual_refs][:8],
                    audio_refs=[ar for b in ordered_beats for ar in b.audio_refs][:4],
                    ai_explanation={
                        "edit_mode": "montage",
                        "story_mode": story_mode,
                        "coherence_score": thread_coherence,
                        "shot_variety_score": shot_variety_score,
                        "continuity_reasons": continuity_reasons[:6],
                        "montage_segments": montage_segments,
                    },
                    creative_direction=creative_direction,
                    natural_boundary_confidence=round(
                        sum(b.natural_boundary_confidence for b in ordered_beats) / len(ordered_beats), 3
                    ),
                    generation_run_id=generation_run_id,
                    signal_scores=signal_avg,
                    evidence_coverage=round(sum(b.evidence_coverage for b in ordered_beats) / len(ordered_beats), 3),
                    missing_evidence=[],
                    generation_reason=(
                        f"Coherent Master Edit (coherence {coherence_pct:.0f}%): "
                        + ("; ".join(continuity_reasons[:3]) if continuity_reasons else cut_summary)
                    ),
                    transcript_excerpt=" / ".join(b.transcript_excerpt[:70] for b in ordered_beats if b.transcript_excerpt)[:220],
                    edit_mode="montage",
                    montage_segments=montage_segments,
                    artistic_style=artistic_style,
                )
            )

        return montages

    def _deduplicate_and_group(
        self,
        candidates: List[GeneratedCandidate],
        overlap_threshold: float = 0.50,
        shorter_overlap_threshold: float = 0.60,
    ) -> List[GeneratedCandidate]:
        """Detect heavily overlapping candidate intervals (including full/substantial containment) and cluster alternative cuts."""
        candidates.sort(key=lambda c: c.score_breakdown.total_score, reverse=True)
        clustered: List[GeneratedCandidate] = []
        bucket_size = 120.0
        buckets: Dict[int, List[Tuple[int, float, float]]] = {}

        for cand in candidates:
            c_start = cand.start_time
            c_end = cand.end_time
            c_dur = c_end - c_start
            best_existing_idx: Optional[int] = None

            b_start = int(c_start // bucket_size)
            b_end = int(c_end // bucket_size)
            seen_ids = set()

            for b in range(b_start - 1, b_end + 2):
                bucket = buckets.get(b)
                if not bucket:
                    continue
                for existing_idx, ex_start, ex_end in bucket:
                    # Buckets append monotonically by cand_idx, so later entries cannot beat best_existing_idx.
                    if best_existing_idx is not None and existing_idx >= best_existing_idx:
                        break
                    if existing_idx in seen_ids:
                        continue
                    seen_ids.add(existing_idx)

                    inter_start = c_start if c_start > ex_start else ex_start
                    inter_end = c_end if c_end < ex_end else ex_end
                    if inter_end <= inter_start:
                        continue
                    inter = inter_end - inter_start
                    ex_dur = ex_end - ex_start
                    union = c_dur + ex_dur - inter
                    tiou = (inter / union) if union > 0.0 else 0.0
                    shorter = c_dur if c_dur < ex_dur else ex_dur
                    shorter_ratio = (inter / shorter) if shorter > 0.0 else 0.0
                    if tiou >= overlap_threshold or shorter_ratio >= shorter_overlap_threshold:
                        best_existing_idx = existing_idx
                        if existing_idx == 0:
                            break
                if best_existing_idx == 0:
                    break

            if best_existing_idx is not None:
                existing = clustered[best_existing_idx]
                matched_group_id = existing.overlap_group_id or f"group_{existing.id}"
                existing.overlap_group_id = matched_group_id
                cand.overlap_group_id = matched_group_id
                cand.alternative_of_id = existing.id
                if cand.gate_result.status == "recommended":
                    cand.gate_result.status = "needs_review"
                    cand.gate_result.warnings.append(f"Alternative cut of candidate {existing.id}")

            cand_idx = len(clustered)
            clustered.append(cand)
            entry = (cand_idx, c_start, c_end)
            for b in range(b_start, b_end + 1):
                buckets.setdefault(b, []).append(entry)

        return clustered

    def _enrich_ai_explanations(
        self,
        candidates: List[GeneratedCandidate],
        use_ai: bool,
        creative_direction: str,
    ) -> List[GeneratedCandidate]:
        """Add structured explainable evaluation summaries for selected candidates."""
        for cand in candidates:
            explanation = {
                "what_happens": cand.description or "A focused video moment highlighting key dialogue or visual activity.",
                "why_interesting": f"Rated with attractiveness estimate {cand.score_breakdown.total_score:.1f}/100 in '{creative_direction}' direction. Category: {cand.category}.",
                "hook_evaluation": f"Hook strength: {cand.score_breakdown.hook_strength:.1f}/100. Opening words and setup establish clear attention.",
                "boundary_quality": f"Natural boundary confidence: {cand.natural_boundary_confidence * 100:.0f}%. Snapped to speech pauses and visual scene cuts.",
                "context_required": "Minimal; moment contains self-contained speech or visual action.",
                "opening_clarity": "Opening is clear and preserves complete sentence setup." if cand.score_breakdown.opening_clarity >= 6.0 else "May require brief surrounding context.",
                "ending_completeness": "Concludes on natural sentence closure." if cand.score_breakdown.ending_completeness >= 8.0 else "Concludes near natural boundary.",
                "uncertainties": cand.gate_result.warnings,
                "edit_mode": cand.edit_mode,
                "montage_segments": cand.montage_segments,
                "artistic_style": cand.artistic_style,
            }
            existing = dict(cand.ai_explanation or {})
            existing.update(explanation)
            cand.ai_explanation = existing

        return candidates

    @staticmethod
    def _cluster_action_bursts(
        scenes: List[Dict[str, Any]],
        min_duration: float = 10.0,
        max_duration: float = 90.0,
        max_gap: float = 2.5,
    ) -> List[Dict[str, Any]]:
        """Merge contiguous rapid-cut or high-motion scenes into uninterrupted full Action Blocks."""
        if not scenes:
            return []

        ordered = sorted(scenes, key=lambda s: float(s.get("start_time", 0.0)))
        n = len(ordered)

        def _is_action_shot(idx: int) -> bool:
            sc = ordered[idx]
            s0 = float(sc.get("start_time", 0.0))
            s1 = float(sc.get("end_time", 0.0))
            dur = max(0.0, s1 - s0)
            chg = float(sc.get("change_score", 0.0) or 0.0)
            if chg >= 0.42:
                return True
            # Rapid anime/action cut cadence: shot <= 3.2s next to another short/dynamic shot
            if dur <= 3.2:
                prev_short = idx > 0 and (float(ordered[idx - 1]["end_time"]) - float(ordered[idx - 1]["start_time"])) <= 3.5
                next_short = idx + 1 < n and (float(ordered[idx + 1]["end_time"]) - float(ordered[idx + 1]["start_time"])) <= 3.5
                if prev_short or next_short:
                    return True
            return False

        bursts: List[Dict[str, Any]] = []
        i = 0
        while i < n:
            if not _is_action_shot(i):
                i += 1
                continue

            b_start = float(ordered[i]["start_time"])
            b_end = float(ordered[i]["end_time"])
            motions = [float(ordered[i].get("change_score", 0.0) or 0.0)]
            cuts = 1
            j = i + 1
            bridged_quiet = False

            while j < n:
                nx = ordered[j]
                ns = float(nx["start_time"])
                ne = float(nx["end_time"])
                ndur = ne - ns
                gap = ns - b_end
                if gap > max_gap or (ne - b_start) > max_duration:
                    break
                if _is_action_shot(j):
                    b_end = ne
                    motions.append(float(nx.get("change_score", 0.0) or 0.0))
                    cuts += 1
                    bridged_quiet = False
                    j += 1
                elif not bridged_quiet and ndur <= 3.0 and (j + 1 < n) and _is_action_shot(j + 1) and (float(ordered[j + 1]["end_time"]) - b_start) <= max_duration:
                    # Bridge a single brief reaction shot inside an ongoing fight sequence
                    b_end = ne
                    motions.append(float(nx.get("change_score", 0.0) or 0.0))
                    cuts += 1
                    bridged_quiet = True
                    j += 1
                else:
                    break

            span = round(b_end - b_start, 3)
            if span >= min_duration and cuts >= 2:
                bursts.append({
                    "start_time": round(b_start, 3),
                    "end_time": round(b_end, 3),
                    "duration": span,
                    "cut_count": cuts,
                    "avg_motion": round(sum(motions) / max(1, len(motions)), 4),
                })
                i = j
            else:
                i += 1

        return bursts

    def _persist_candidates_and_history(
        self,
        candidates: List[GeneratedCandidate],
        project_id: str,
        media_asset_id: str,
        analysis_run_id: str,
        job_id: Optional[str],
        generation_run_id: str,
        creative_direction: str,
        aspect_ratio: str,
        requested_count: int,
        min_duration: float,
        max_duration: float,
        candidates_discovered: int,
        candidates_selected: int,
        candidates_rejected: int,
        novelty_exclusions: int,
        warnings: List[str],
        generation_type: str = "initial",
        reused_analysis_run_id: Optional[str] = None,
        duration_preference: str = "ai_best_duration",
        is_novelty_exhausted: int = 0,
        custom_weights: Optional[Dict[str, float]] = None,
        min_score: float = 0.0,
        min_separation_seconds: float = 0.0,
    ) -> List[Dict[str, Any]]:
        """Persists generation run, candidates, and novelty history in a single SQLite transaction."""
        now = _now_utc()
        results: List[Dict[str, Any]] = []

        with sqlite_session(self.db_path) as conn:
            # Concurrency guard: Re-fetch latest history from DB inside the write transaction
            # to prevent concurrent generation runs from accepting overlapping intervals.
            latest_history = conn.execute(
                """
                SELECT id, start_time, end_time, duration, creative_direction, aspect_ratio, score, title, generation_run_id
                FROM media_generated_clips_history
                WHERE media_asset_id = ?
                """,
                (media_asset_id,),
            ).fetchall()
            latest_history_clips = [dict(r) for r in latest_history]

            effective_candidates: List[GeneratedCandidate] = []
            concurrent_exclusions = 0
            for cand in candidates:
                conflict = False
                if cand.edit_mode != "montage":
                    for h in latest_history_clips:
                        if h.get("generation_run_id") == generation_run_id:
                            continue
                        if abs(cand.start_time - h["start_time"]) < 2.5 and abs(cand.end_time - h["end_time"]) < 2.5:
                            conflict = True
                            break
                        tiou, cand_ratio, hist_ratio = self._compute_temporal_overlap(
                            cand.start_time, cand.end_time, h["start_time"], h["end_time"]
                        )
                        if tiou >= 0.50 or cand_ratio >= 0.60 or hist_ratio >= 0.60:
                            conflict = True
                            break
                if conflict:
                    concurrent_exclusions += 1
                else:
                    effective_candidates.append(cand)

            candidates_selected = len(effective_candidates)
            novelty_exclusions += concurrent_exclusions

            # 1. Record candidate generation run
            effective_weights = dict(custom_weights) if custom_weights else dict(
                DEFAULT_SIGNAL_WEIGHTS.get(creative_direction, DEFAULT_SIGNAL_WEIGHTS["best_overall"])
            )
            total_w = sum(effective_weights.values()) or 1.0
            normalized_weights = {k: v / total_w for k, v in effective_weights.items()}

            conn.execute(
                """
                INSERT INTO candidate_generation_runs (
                    id, project_id, media_asset_id, analysis_run_id, job_id,
                    creative_direction, aspect_ratio, requested_count,
                    min_duration, max_duration, status,
                    candidates_discovered, candidates_selected, candidates_rejected,
                    novelty_exclusions, error_message, warnings_json,
                    started_at, completed_at, created_at, updated_at,
                    generation_type, reused_analysis_run_id, duration_preference, is_novelty_exhausted,
                    score_weights_json, min_score, min_separation_seconds, source_signature
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    ?, ?, ?,
                    ?, ?, 'completed',
                    ?, ?, ?,
                    ?, NULL, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?
                )
                """,
                (
                    generation_run_id, project_id, media_asset_id, analysis_run_id, job_id,
                    creative_direction, aspect_ratio, requested_count,
                    min_duration, max_duration,
                    candidates_discovered, candidates_selected, candidates_rejected,
                    novelty_exclusions, json.dumps(warnings),
                    now, now, now, now,
                    generation_type, reused_analysis_run_id, duration_preference, is_novelty_exhausted,
                    json.dumps(normalized_weights), min_score, min_separation_seconds,
                    f"{media_asset_id}:{analysis_run_id}:{creative_direction}",
                ),
            )

            # 2. Record selected candidates and clip history
            for cand in effective_candidates:
                b = cand.score_breakdown
                g = cand.gate_result

                conn.execute(
                    """
                    INSERT INTO shorts_candidates (
                        id, project_id, media_asset_id, analysis_run_id, job_id,
                        start_time, end_time, duration, suggested_start_time, suggested_end_time,
                        is_user_modified, title, suggested_title, description, category,
                        secondary_categories_json, quality_score, score_breakdown_json,
                        gate_results_json, warnings_json, missing_evidence_json, review_status,
                        rejection_reason, transcript_references_json, scene_references_json,
                        visual_evidence_json, audio_evidence_json, ai_explanation_json,
                        alternative_of_candidate_id, overlap_group_id, scoring_version,
                        queued_for_render, created_at, updated_at,
                        generation_run_id, creative_direction, natural_boundary_confidence,
                        rank_position, evidence_coverage, signal_scores_json, generation_reason, transcript_excerpt
                    ) VALUES (
                        ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        0, ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?,
                        0, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?, ?
                    )
                    """,
                    (
                        cand.id, project_id, media_asset_id, analysis_run_id, job_id,
                        cand.start_time, cand.end_time, cand.duration, cand.start_time, cand.end_time,
                        cand.suggested_title, cand.suggested_title, cand.description, cand.category,
                        json.dumps(cand.secondary_categories), b.total_score, json.dumps(asdict(b)),
                        json.dumps(asdict(g)), json.dumps(g.warnings), json.dumps(cand.missing_evidence), g.status,
                        "; ".join(g.rejection_reasons) if g.rejection_reasons else None,
                        json.dumps(cand.transcript_refs), json.dumps(cand.scene_refs),
                        json.dumps(cand.visual_refs), json.dumps(cand.audio_refs),
                        json.dumps(cand.ai_explanation), cand.alternative_of_id, cand.overlap_group_id,
                        SCORING_VERSION, now, now,
                        generation_run_id, cand.creative_direction, cand.natural_boundary_confidence,
                        cand.rank_position, cand.evidence_coverage, json.dumps(cand.signal_scores),
                        cand.generation_reason, cand.transcript_excerpt,
                    ),
                )

                # Persist to media_generated_clips_history for persistent novelty non-repetition
                clip_hist_id = f"clip_hist_{uuid.uuid4().hex[:12]}"
                segs_payload = (
                    json.dumps(
                        [
                            {"start_time": float(s["start_time"]), "end_time": float(s["end_time"])}
                            for s in cand.montage_segments
                        ]
                    )
                    if cand.montage_segments
                    else None
                )
                hist_cols = {
                    r["name"]
                    for r in conn.execute("PRAGMA table_info(media_generated_clips_history)").fetchall()
                }
                if "segments_json" in hist_cols:
                    conn.execute(
                        """
                        INSERT INTO media_generated_clips_history (
                            id, media_asset_id, project_id, generation_run_id,
                            candidate_id, start_time, end_time, duration,
                            creative_direction, aspect_ratio, score, title, segments_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            clip_hist_id, media_asset_id, project_id, generation_run_id,
                            cand.id, cand.start_time, cand.end_time, cand.duration,
                            cand.creative_direction, aspect_ratio, b.total_score, cand.suggested_title,
                            segs_payload, now,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO media_generated_clips_history (
                            id, media_asset_id, project_id, generation_run_id,
                            candidate_id, start_time, end_time, duration,
                            creative_direction, aspect_ratio, score, title, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            clip_hist_id, media_asset_id, project_id, generation_run_id,
                            cand.id, cand.start_time, cand.end_time, cand.duration,
                            cand.creative_direction, aspect_ratio, b.total_score, cand.suggested_title, now,
                        ),
                    )

                results.append(
                    {
                        "id": cand.id,
                        "project_id": project_id,
                        "media_asset_id": media_asset_id,
                        "analysis_run_id": analysis_run_id,
                        "generation_run_id": generation_run_id,
                        "creative_direction": cand.creative_direction,
                        "start_time": cand.start_time,
                        "end_time": cand.end_time,
                        "duration": cand.duration,
                        "title": cand.suggested_title,
                        "suggested_title": cand.suggested_title,
                        "description": cand.description,
                        "category": cand.category,
                        "quality_score": b.total_score,
                        "rank_position": cand.rank_position,
                        "evidence_coverage": cand.evidence_coverage,
                        "signal_scores": cand.signal_scores,
                        "generation_reason": cand.generation_reason,
                        "transcript_excerpt": cand.transcript_excerpt,
                        "review_status": g.status,
                        "score_breakdown": asdict(b),
                        "gate_results": asdict(g),
                        "warnings": g.warnings,
                        "missing_evidence": cand.missing_evidence,
                        "natural_boundary_confidence": cand.natural_boundary_confidence,
                        "overlap_group_id": cand.overlap_group_id,
                        "alternative_of_candidate_id": cand.alternative_of_id,
                        "alternative_of_id": cand.alternative_of_id,
                        "visual_refs": cand.visual_refs,
                        "scene_refs": cand.scene_refs,
                        "audio_refs": cand.audio_refs,
                        "edit_mode": cand.edit_mode,
                        "montage_segments": cand.montage_segments,
                        "artistic_style": cand.artistic_style,
                        "ai_explanation": cand.ai_explanation,
                    }
                )

        return results

    def get_generation_runs(self, media_asset_id: str) -> List[Dict[str, Any]]:
        """Retrieve all candidate generation runs for a media asset."""
        def _parse_json(val: Any, default: Any) -> Any:
            if not val:
                return default
            if isinstance(val, (dict, list)):
                return val
            try:
                return json.loads(val)
            except Exception:
                return default

        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT * FROM candidate_generation_runs
                WHERE media_asset_id = ?
                ORDER BY created_at DESC
                """,
                (media_asset_id,),
            ).fetchall()
            output = []
            for r in rows:
                d = dict(r)
                d["score_weights"] = _parse_json(d.get("score_weights_json"), {})
                d["warnings"] = _parse_json(d.get("warnings_json"), [])
                d["is_novelty_exhausted"] = bool(d.get("is_novelty_exhausted", 0))
                output.append(d)
            return output

    def get_novelty_history(self, media_asset_id: str) -> Dict[str, Any]:
        """Retrieve persistent novelty history intervals for a media asset."""
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT id, candidate_id, start_time, end_time, duration, creative_direction, aspect_ratio, score, title, created_at
                FROM media_generated_clips_history
                WHERE media_asset_id = ?
                ORDER BY created_at ASC
                """,
                (media_asset_id,),
            ).fetchall()
            history = [dict(r) for r in rows]
            total_duration = sum(r["duration"] for r in history)
            return {
                "media_asset_id": media_asset_id,
                "total_clips_generated": len(history),
                "total_duration_covered": round(total_duration, 2),
                "history": history,
            }
