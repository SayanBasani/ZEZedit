"""ZE-16.1 Music Metadata & Multi-Mood Cue Auto-Extractor.

Deterministically parses title, artist, filename, description, tags, and
embedded FFprobe container tags into standardized multi-mood hints (8 moods)
plus genre hints and cleaned keyword tags. Zero network calls, zero LLM required.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

SUPPORTED_MUSIC_MOODS: Tuple[str, ...] = (
    "action",
    "sad",
    "romantic",
    "suspense",
    "dramatic",
    "comedy",
    "nostalgic",
    "ambient",
)

_MOOD_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "action": (
        "phonk", "funk", "montagem", "fight", "battle", "combat", "action",
        "amv", "hype", "aggressive", "rage", "gym", "beast", "workout",
        "drift", "sigma", "aura", "drop", "bass", "hardstyle", "war", "boss",
        "energetic", "epic battle", "villain", "shonen", "clutch", "frag",
    ),
    "sad": (
        "sad", "heartbreak", "crying", "cry", "depressed", "lonely", "loneliness",
        "grief", "loss", "breakup", "pain", "tears", "melancholy", "sorrow",
        "tragic", "broken", "rainy", "goodbye", "empty", "miss you",
    ),
    "romantic": (
        "romantic", "romance", "love", "couple", "crush", "kiss", "heartbeat",
        "sweet", "valentine", "affection", "warm embrace", "soulmate", "tender",
        "wedding", "date night", "lover", "darling",
    ),
    "suspense": (
        "suspense", "thriller", "horror", "fear", "scary", "afraid", "dark",
        "creepy", "mystery", "tension", "tense", "chase", "danger", "haunted",
        "eerie", "ominous", "spooky", "psychological", "twist", "crime",
    ),
    "dramatic": (
        "dramatic", "epic", "orchestral", "trailer", "cinematic", "climax",
        "emotional", "heroic", "sacrifice", "intense", "powerful", "anthem",
        "hans zimmer", "choir", "rising", "triumph", "glory", "legendary",
    ),
    "comedy": (
        "comedy", "funny", "meme", "goofy", "joke", "hilarious", "quirky",
        "silly", "laugh", "cartoon", "slapstick", "blooper", "prank", "playful",
        "bouncy", "ukulele", "circus", "kazoo", "awkward", "parody",
    ),
    "nostalgic": (
        "nostalgic", "nostalgia", "memories", "throwback", "retro", "vintage",
        "childhood", "flashback", "remember", "old times", "90s", "80s",
        "classic", "lofi", "bittersweet", "summer nights", "vaporwave",
    ),
    "ambient": (
        "ambient", "chill", "calm", "peaceful", "scenic", "aesthetic", "dreamy",
        "ethereal", "nature", "travel", "sunset", "ocean", "sleep", "meditation",
        "soft", "background", "study", "relax", "floating", "atmospheric", "slowed reverb",
    ),
}

_GENRE_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("phonk", ("phonk", "brazilian phonk", "drift phonk", "cowbell")),
    ("funk", ("funk", "montagem", "baile", "favela")),
    ("lofi", ("lofi", "lo-fi", "chillhop", "study beat")),
    ("orchestral", ("orchestral", "symphony", "choir", "soundtrack", "ost", "score")),
    ("electronic", ("edm", "synthwave", "techno", "house", "dubstep", "trance", "electro")),
    ("hiphop", ("hip hop", "hiphop", "rap", "trap", "drill", "boom bap")),
    ("rock", ("rock", "metal", "guitar", "punk", "grunge", "alt rock")),
    ("pop", ("pop", "indie pop", "kpop", "jpop", "remix")),
    ("piano", ("piano", "violin", "cello", "acoustic", "instrumental")),
    ("ambient", ("ambient", "atmospheric", "soundscape", "drone")),
    ("comedy", ("meme", "comedy", "goofy", "novelty")),
]


class ExtractedMusicMetadata(BaseModel):
    title: Optional[str] = None
    artist: Optional[str] = None
    description: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    mood_tags: List[str] = Field(default_factory=list)
    genre_hint: Optional[str] = None


def _clean_tag_list(raw_tags: Iterable[str], limit: int = 24) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for item in raw_tags:
        for tok in re.split(r"[,;\n]+", str(item or "")):
            clean = tok.strip().lstrip("#").strip()
            low = clean.lower()
            if 2 <= len(clean) <= 36 and low not in seen:
                seen.add(low)
                out.append(clean)
                if len(out) >= limit:
                    return out
    return out


def extract_ffprobe_container_tags(raw_metadata: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Safely extract lowercase container/stream tags from FFprobe raw JSON."""
    if not isinstance(raw_metadata, dict):
        return {}
    merged: Dict[str, str] = {}
    fmt = raw_metadata.get("format") or {}
    if isinstance(fmt, dict) and isinstance(fmt.get("tags"), dict):
        for k, v in fmt["tags"].items():
            if v is not None and str(v).strip():
                merged[str(k).strip().lower()] = str(v).strip()
    for st in raw_metadata.get("streams") or []:
        if isinstance(st, dict) and isinstance(st.get("tags"), dict):
            for k, v in st["tags"].items():
                kl = str(k).strip().lower()
                if kl not in merged and v is not None and str(v).strip():
                    merged[kl] = str(v).strip()
    return merged


def extract_music_metadata_hints(
    *,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    filename: Optional[str] = None,
    description: Optional[str] = None,
    raw_tags: Optional[Iterable[str]] = None,
    ffprobe_raw_metadata: Optional[Dict[str, Any]] = None,
    explicit_mood_tags: Optional[Iterable[str]] = None,
    explicit_genre_hint: Optional[str] = None,
) -> ExtractedMusicMetadata:
    """Combine user fields, container ID3/MP4 tags, and text cues into clean metadata hints."""
    ctags = extract_ffprobe_container_tags(ffprobe_raw_metadata)

    resolved_title = (title or "").strip() or ctags.get("title") or None
    resolved_artist = (artist or "").strip() or ctags.get("artist") or ctags.get("album_artist") or None
    resolved_desc = (description or "").strip() or ctags.get("description") or ctags.get("comment") or None

    tag_candidates: List[str] = list(raw_tags or [])
    for key in ("genre", "keywords", "tags", "grouping", "mood"):
        if ctags.get(key):
            tag_candidates.append(ctags[key])
    # Extract hashtags from title or description
    corpus_for_hash = " ".join(x for x in (resolved_title, resolved_desc) if x)
    for htag in re.findall(r"#([A-Za-z0-9_]{2,28})", corpus_for_hash):
        tag_candidates.append(htag.replace("_", " "))
    cleaned_tags = _clean_tag_list(tag_candidates)

    corpus = " ".join(
        x for x in (resolved_title, resolved_artist, filename, resolved_desc, " ".join(cleaned_tags), ctags.get("genre"))
        if x
    ).lower()

    # Score moods by keyword hits
    mood_scores: List[Tuple[str, int]] = []
    for mood, kws in _MOOD_KEYWORDS.items():
        score = 0
        for kw in kws:
            if " " in kw:
                if kw in corpus:
                    score += 2
            elif re.search(rf"\b{re.escape(kw)}\b", corpus):
                score += 1
        if score > 0:
            mood_scores.append((mood, score))
    mood_scores.sort(key=lambda item: item[1], reverse=True)

    moods_out: List[str] = []
    seen_moods: set[str] = set()
    for em in (explicit_mood_tags or []):
        m_low = str(em or "").strip().lower()
        if m_low in SUPPORTED_MUSIC_MOODS and m_low not in seen_moods:
            seen_moods.add(m_low)
            moods_out.append(m_low)
    for m_name, _ in mood_scores[:3]:
        if m_name not in seen_moods:
            seen_moods.add(m_name)
            moods_out.append(m_name)

    genre_out = (explicit_genre_hint or "").strip().lower() or None
    if not genre_out:
        c_genre = (ctags.get("genre") or "").strip().lower()
        for g_name, kws in _GENRE_KEYWORDS:
            if any(
                (kw in corpus) if " " in kw else bool(re.search(rf"\b{re.escape(kw)}\b", corpus))
                for kw in kws
            ):
                genre_out = g_name
                break
        if not genre_out and c_genre and len(c_genre) <= 32:
            genre_out = c_genre

    return ExtractedMusicMetadata(
        title=resolved_title,
        artist=resolved_artist,
        description=resolved_desc[:2000] if resolved_desc else None,
        tags=cleaned_tags,
        mood_tags=moods_out,
        genre_hint=genre_out,
    )
