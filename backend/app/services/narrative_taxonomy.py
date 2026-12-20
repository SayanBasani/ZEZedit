"""Extensible multi-category taxonomy & signal schema for Multimodal Narrative Montage Engine (MMNME v2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple


@dataclass(frozen=True)
class SignalSpec:
    """Definition of a single classifiable emotion, action, or genre signal."""

    key: str
    description: str
    keywords: Tuple[str, ...]


EMOTION_TAXONOMY: Dict[str, SignalSpec] = {
    "anger": SignalSpec(
        key="anger",
        description="Fury, shouting, rage, hostility, or heated confrontation.",
        keywords=("angry", "anger", "furious", "rage", "shout", "yell", "scream", "scowl", "glare", "hostile", "mad", "fuming"),
    ),
    "joy": SignalSpec(
        key="joy",
        description="Laughter, smiling, excitement, delight, or cheerful energy.",
        keywords=("joy", "happy", "laugh", "laughing", "smile", "smiling", "cheerful", "excited", "delight", "grin", "fun"),
    ),
    "sadness": SignalSpec(
        key="sadness",
        description="Grief, tears, crying, heartbreak, melancholy, or sorrow.",
        keywords=("sad", "sadness", "cry", "crying", "tears", "grief", "heartbreak", "melancholy", "sorrow", "depressed", "lonely"),
    ),
    "fear_tension": SignalSpec(
        key="fear_tension",
        description="Suspense, panic, dread, anxiety, or startled reaction.",
        keywords=("fear", "tense", "tension", "panic", "scared", "anxious", "dread", "nervous", "startled", "trembling", "threat"),
    ),
    "surprise": SignalSpec(
        key="surprise",
        description="Shock, astonishment, gasp, disbelief, or sudden twist.",
        keywords=("surprise", "surprised", "shock", "shocked", "gasp", "stunned", "disbelief", "unexpected", "twist", "amazed"),
    ),
    "confidence_attitude": SignalSpec(
        key="confidence_attitude",
        description="Bold posture, smirk, swagger, intense presence, or fearless poise.",
        keywords=("attitude", "confident", "confidence", "smirk", "swagger", "bold", "fearless", "sigma", "boss", "dominant", "fierce"),
    ),
    "compassion": SignalSpec(
        key="compassion",
        description="Empathy, warmth, comfort, hug, care, or emotional reassurance.",
        keywords=("compassion", "empathy", "comfort", "hug", "warmth", "care", "gentle", "kind", "reassure", "supportive"),
    ),
    "neutral_calm": SignalSpec(
        key="neutral_calm",
        description="Calm, steady, composed, or matter-of-fact delivery.",
        keywords=("calm", "neutral", "steady", "composed", "serene", "relaxed", "matter-of-fact", "quiet"),
    ),
}

ACTION_TAXONOMY: Dict[str, SignalSpec] = {
    "confrontation_argument": SignalSpec(
        key="confrontation_argument",
        description="Heated debate, interrogation, clash of words, or face-off.",
        keywords=("argue", "argument", "confrontation", "debate", "interrogate", "accuse", "dispute", "face-off", "clash"),
    ),
    "physical_action_combat": SignalSpec(
        key="physical_action_combat",
        description="Fighting, punches, kicks, stunts, martial arts, or physical impact.",
        keywords=("fight", "fighting", "combat", "punch", "kick", "strike", "stunt", "battle", "attack", "martial", "weapon", "hit"),
    ),
    "chase_motion": SignalSpec(
        key="chase_motion",
        description="Running, pursuit, fast vehicle movement, or escaping.",
        keywords=("chase", "run", "running", "sprint", "pursuit", "escape", "flee", "fast", "speed", "driving"),
    ),
    "task_craft_demo": SignalSpec(
        key="task_craft_demo",
        description="Hands-on task execution, building, demonstrating, or explaining a process.",
        keywords=("demonstrate", "demo", "build", "tutorial", "step", "explain", "working", "typing", "crafting", "fixing", "task"),
    ),
    "reaction_gesture": SignalSpec(
        key="reaction_gesture",
        description="Expressive hand gestures, nodding, pointing, or facial double-takes.",
        keywords=("gesture", "pointing", "nod", "nodding", "reaction", "double-take", "applause", "clap", "shrug", "eye contact"),
    ),
    "celebration_triumph": SignalSpec(
        key="celebration_triumph",
        description="Cheering, victory pose, fist pump, or celebratory moment.",
        keywords=("celebrate", "celebration", "victory", "win", "triumph", "cheer", "fist pump", "trophy", "toast"),
    ),
    "quiet_contemplation": SignalSpec(
        key="quiet_contemplation",
        description="Silent reflection, walking alone, or still contemplative beat.",
        keywords=("contemplation", "reflect", "thinking", "staring", "alone", "silent", "pause", "stillness"),
    ),
}

GENRE_TAXONOMY: Dict[str, SignalSpec] = {
    "action": SignalSpec(
        key="action",
        description="High-energy physical movement, combat, stunts, or pursuit.",
        keywords=("action", "combat", "fight", "chase", "stunt", "explosive", "fast-paced"),
    ),
    "dramatic": SignalSpec(
        key="dramatic",
        description="High-stakes conflict, serious turning points, and intense dialogue.",
        keywords=("dramatic", "drama", "conflict", "stakes", "intense", "betrayal", "climax", "serious"),
    ),
    "emotional": SignalSpec(
        key="emotional",
        description="Deep personal feeling, heartbreak, empathy, or moving character moments.",
        keywords=("emotional", "heartfelt", "moving", "tears", "grief", "touching", "vulnerable"),
    ),
    "educational": SignalSpec(
        key="educational",
        description="Clear explanation, insight, breakdown, or instructional value.",
        keywords=("educational", "explain", "tutorial", "lesson", "how to", "because", "therefore", "concept", "insight"),
    ),
    "suspense": SignalSpec(
        key="suspense",
        description="Mystery, tension buildup, uncertainty, or thriller pacing.",
        keywords=("suspense", "thriller", "mystery", "secret", "warning", "danger", "tense", "cliffhanger"),
    ),
    "comedy": SignalSpec(
        key="comedy",
        description="Humor, wit, punchlines, or playful reactions.",
        keywords=("comedy", "funny", "humor", "joke", "punchline", "hilarious", "witty", "laugh"),
    ),
    "inspirational": SignalSpec(
        key="inspirational",
        description="Motivation, perseverance, breakthrough, or uplifting message.",
        keywords=("inspirational", "inspire", "motivate", "never give up", "dream", "overcome", "believe", "triumph"),
    ),
    "attention_hook": SignalSpec(
        key="attention_hook",
        description="Strong opening question, bold claim, or arresting visual hook.",
        keywords=("attention", "hook", "wait", "watch this", "listen", "truth", "never", "secret", "why"),
    ),
}

TAXONOMY_GROUPS: Dict[str, Dict[str, SignalSpec]] = {
    "emotions": EMOTION_TAXONOMY,
    "actions": ACTION_TAXONOMY,
    "genres": GENRE_TAXONOMY,
}

INTERACTION_MODES = ("scenery", "solo", "duo", "group")


def register_taxonomy_signal(
    group: str,
    key: str,
    keywords: Iterable[str],
    description: str = "",
) -> SignalSpec:
    """Register or extend a signal definition in emotions, actions, or genres."""
    norm_group = group.strip().lower()
    if norm_group not in TAXONOMY_GROUPS:
        raise ValueError(f"Unsupported taxonomy group '{group}'. Expected one of {sorted(TAXONOMY_GROUPS)}")
    norm_key = key.strip().lower().replace(" ", "_")
    if not norm_key:
        raise ValueError("Signal key must not be empty")
    kw_tuple = tuple(sorted({str(k).strip().lower() for k in keywords if str(k).strip()}))
    spec = SignalSpec(key=norm_key, description=description.strip() or norm_key, keywords=kw_tuple)
    TAXONOMY_GROUPS[norm_group][norm_key] = spec
    return spec


def infer_interaction_mode(character_count: int) -> str:
    """Map observed character headcount to canonical interaction mode."""
    if character_count <= 0:
        return "scenery"
    if character_count == 1:
        return "solo"
    if character_count == 2:
        return "duo"
    return "group"


@dataclass
class SignalClassification:
    """Structured multi-label multimodal classification for a scene, beat, or observation."""

    emotions: Dict[str, float] = field(default_factory=dict)
    actions: Dict[str, float] = field(default_factory=dict)
    genres: Dict[str, float] = field(default_factory=dict)
    primary_emotion: str = "neutral_calm"
    primary_action: str = "quiet_contemplation"
    primary_genre: str = "dramatic"
    character_count: int = 0
    interaction_mode: str = "scenery"
    character_ids: List[str] = field(default_factory=list)
    evidence_sources: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "emotions": {k: round(float(v), 4) for k, v in self.emotions.items()},
            "actions": {k: round(float(v), 4) for k, v in self.actions.items()},
            "genres": {k: round(float(v), 4) for k, v in self.genres.items()},
            "primary_emotion": self.primary_emotion,
            "primary_action": self.primary_action,
            "primary_genre": self.primary_genre,
            "character_count": int(self.character_count),
            "interaction_mode": self.interaction_mode,
            "character_ids": list(self.character_ids),
            "evidence_sources": list(self.evidence_sources),
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "SignalClassification":
        if not isinstance(data, dict):
            return cls()
        char_count = int(data.get("character_count", 0) or 0)
        mode = str(data.get("interaction_mode") or infer_interaction_mode(char_count))
        if mode not in INTERACTION_MODES:
            mode = infer_interaction_mode(char_count)
        return cls(
            emotions={str(k): float(v) for k, v in (data.get("emotions") or {}).items()},
            actions={str(k): float(v) for k, v in (data.get("actions") or {}).items()},
            genres={str(k): float(v) for k, v in (data.get("genres") or {}).items()},
            primary_emotion=str(data.get("primary_emotion") or "neutral_calm"),
            primary_action=str(data.get("primary_action") or "quiet_contemplation"),
            primary_genre=str(data.get("primary_genre") or "dramatic"),
            character_count=char_count,
            interaction_mode=mode,
            character_ids=[str(c) for c in (data.get("character_ids") or [])],
            evidence_sources=[str(s) for s in (data.get("evidence_sources") or [])],
        )


def _score_group(text_lower: str, registry: Dict[str, SignalSpec]) -> Dict[str, float]:
    scores: Dict[str, float] = {}
    for key, spec in registry.items():
        hits = sum(1 for kw in spec.keywords if kw in text_lower)
        if hits > 0:
            scores[key] = round(min(1.0, 0.45 + (hits - 1) * 0.25), 4)
    return scores


def classify_text_signals(
    text: str,
    *,
    character_count: int = 0,
    character_ids: Optional[List[str]] = None,
    evidence_source: str = "text_lexicon",
) -> SignalClassification:
    """Classify emotions, actions, and genres from visual descriptions or transcript text."""
    text_lower = (text or "").strip().lower()
    emotions = _score_group(text_lower, EMOTION_TAXONOMY) if text_lower else {}
    actions = _score_group(text_lower, ACTION_TAXONOMY) if text_lower else {}
    genres = _score_group(text_lower, GENRE_TAXONOMY) if text_lower else {}

    primary_emotion = max(emotions, key=emotions.get) if emotions else "neutral_calm"
    primary_action = max(actions, key=actions.get) if actions else "quiet_contemplation"
    primary_genre = max(genres, key=genres.get) if genres else "dramatic"

    return SignalClassification(
        emotions=emotions,
        actions=actions,
        genres=genres,
        primary_emotion=primary_emotion,
        primary_action=primary_action,
        primary_genre=primary_genre,
        character_count=max(0, int(character_count)),
        interaction_mode=infer_interaction_mode(max(0, int(character_count))),
        character_ids=list(character_ids or []),
        evidence_sources=[evidence_source] if text_lower else [],
    )


DIRECTION_SIGNAL_AFFINITIES: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "best_overall": {
        "emotions": ("confidence_attitude", "surprise", "joy", "anger", "sadness"),
        "actions": ("confrontation_argument", "physical_action_combat", "reaction_gesture", "celebration_triumph"),
        "genres": ("dramatic", "action", "attention_hook", "emotional"),
    },
    "dramatic": {
        "emotions": ("anger", "fear_tension", "sadness", "surprise"),
        "actions": ("confrontation_argument", "reaction_gesture", "quiet_contemplation"),
        "genres": ("dramatic", "suspense", "emotional"),
    },
    "action_motion": {
        "emotions": ("anger", "fear_tension", "confidence_attitude"),
        "actions": ("physical_action_combat", "chase_motion", "celebration_triumph"),
        "genres": ("action", "suspense", "attention_hook"),
    },
    "attitude_edit": {
        "emotions": ("confidence_attitude", "anger", "surprise"),
        "actions": ("reaction_gesture", "confrontation_argument", "physical_action_combat"),
        "genres": ("action", "dramatic", "attention_hook"),
    },
    "emotional_sad": {
        "emotions": ("sadness", "compassion", "fear_tension"),
        "actions": ("quiet_contemplation", "reaction_gesture"),
        "genres": ("emotional", "dramatic", "inspirational"),
    },
    "engaging_dialogue": {
        "emotions": ("surprise", "anger", "joy", "compassion"),
        "actions": ("confrontation_argument", "reaction_gesture"),
        "genres": ("dramatic", "comedy", "educational"),
    },
    "humorous": {
        "emotions": ("joy", "surprise"),
        "actions": ("reaction_gesture", "celebration_triumph"),
        "genres": ("comedy", "attention_hook"),
    },
    "educational": {
        "emotions": ("neutral_calm", "confidence_attitude", "surprise"),
        "actions": ("task_craft_demo", "reaction_gesture"),
        "genres": ("educational", "inspirational", "attention_hook"),
    },
    "viral_punchy": {
        "emotions": ("surprise", "confidence_attitude", "anger", "joy"),
        "actions": ("reaction_gesture", "physical_action_combat", "celebration_triumph"),
        "genres": ("attention_hook", "action", "comedy"),
    },
}


def get_direction_affinities(creative_direction: str) -> Dict[str, Tuple[str, ...]]:
    """Return expected emotion, action, and genre affinities for a creative direction."""
    return DIRECTION_SIGNAL_AFFINITIES.get(
        creative_direction,
        DIRECTION_SIGNAL_AFFINITIES["best_overall"],
    )
