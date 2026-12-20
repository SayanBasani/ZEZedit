"""Context-Aware YouTube SEO Metadata Engine (SEO-01 through SEO-11)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from app.social.metadata.schemas import (
    ClipEvidenceBundle,
    ConfidenceLevel,
    MetadataQualityIndicators,
    MetadataValidationResult,
    TagCandidateDetail,
)
from app.social.metadata.validators import (
    compute_youtube_tags_serialized_length,
    normalize_hashtags,
    normalize_youtube_tags,
)

# Generic spam / bait keywords that must never be injected as filler tags
_GENERIC_SPAM_TERMS = frozenset({
    "viral", "fyp", "trending", "popular", "best video", "must watch",
    "subscribe", "like", "follow", "foryou", "foryoupage", "explore",
    "explorepage", "viralvideo", "trendingshorts", "viralshorts",
    "clickbait", "shocking", "unbelievable", "omg",
})

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "your", "into", "here",
    "about", "have", "will", "what", "when", "where", "clip", "short", "video",
    "are", "was", "were", "been", "they", "them", "then", "than", "each", "more",
    "how", "why", "who", "you", "our", "can", "just", "only", "also", "very",
    "into", "onto", "over", "under", "through", "between", "after", "before",
    # Bengali stopwords
    "এবং", "একটি", "এই", "যে", "করে", "করা", "হয়", "থেকে", "জন্য", "আমি", "আমরা", "আজ", "কে", "না", "ও", "এক",
    # Hindi stopwords
    "और", "एक", "इस", "यह", "वह", "के", "की", "को", "में", "से", "पर", "है", "हैं", "था", "हम", "मैं", "अब", "भी", "नहीं",
})

# Common plausible transliteration / spelling variants for well-known terms when grounded in evidence
_SPELLING_ALIASES: Dict[str, List[str]] = {
    "gta vi": ["GTA 6", "Grand Theft Auto 6"],
    "gta 6": ["GTA VI", "Grand Theft Auto VI"],
    "grand theft auto vi": ["GTA 6", "GTA VI"],
    "zezedit": ["ZezEdit"],
    "tutorial": ["guide", "how to"],
    "বাংলা": ["Bangla", "Bengali"],
    "বাংলাদেশ": ["Bangladesh"],
    "हिन्दी": ["Hindi"],
    "भारत": ["India", "Bharat"],
}


def detect_spoken_language_and_confidence(
    evidence: ClipEvidenceBundle,
    topic: Optional[str] = None,
) -> Tuple[str, ConfidenceLevel]:
    """Detect spoken language from cached transcript/evidence with honest confidence."""
    transcript_text = " ".join(s.get("text", "") for s in evidence.transcript_segments).strip()
    corpus = f"{transcript_text} {topic or ''} {evidence.candidate_title or ''}".strip()

    bn_chars = len(re.findall(r"[\u0980-\u09FF]", corpus))
    hi_chars = len(re.findall(r"[\u0900-\u097F]", corpus))
    latin_chars = len(re.findall(r"[A-Za-z]", corpus))
    raw_lang = (evidence.language or "").strip().lower()

    if bn_chars >= 6 and bn_chars >= hi_chars and (bn_chars >= latin_chars * 0.4 or raw_lang.startswith("bn")):
        return "bn", "high" if bn_chars >= 20 else "medium"
    if hi_chars >= 6 and hi_chars > bn_chars and (hi_chars >= latin_chars * 0.4 or raw_lang.startswith("hi")):
        return "hi", "high" if hi_chars >= 20 else "medium"

    if raw_lang.startswith("bn"):
        return "bn", "high" if transcript_text else "medium"
    if raw_lang.startswith("hi"):
        return "hi", "high" if transcript_text else "medium"
    if raw_lang.startswith("en"):
        return "en", "high" if latin_chars >= 15 else "medium"

    if latin_chars >= 20 and transcript_text:
        return "en", "high"
    if latin_chars >= 8:
        return "en", "low"
    return "en", "uncertain"


def truncate_utf8_safe(text: str, max_bytes: int) -> str:
    """Truncate text to at most max_bytes in UTF-8 without splitting code points or breaking trailing URLs."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text

    raw_cut = encoded[:max_bytes].decode("utf-8", errors="ignore")
    # Avoid cutting mid-URL if a URL sits right at the boundary
    last_ws = max(raw_cut.rfind(" "), raw_cut.rfind("\n"))
    if last_ws > int(len(raw_cut) * 0.75):
        tail = raw_cut[last_ws + 1 :]
        if "http://" in tail or "https://" in tail:
            raw_cut = raw_cut[:last_ws]
    return raw_cut.rstrip()


def _extract_tokens(text: str) -> List[str]:
    tokens = re.findall(r"[A-Za-z0-9\u0980-\u09FF\u0900-\u097F]+", text or "")
    out: List[str] = []
    for w in tokens:
        w = w.strip("।॥.,!?;:\"'")
        if w.isdigit() or len(w) < 2:
            continue
        if w.isascii() and len(w) < 3 and not (w.isupper() or any(ch.isdigit() for ch in w)):
            continue
        if w.lower() in _STOPWORDS:
            continue
        out.append(w)
    return out


def _is_semantic_duplicate(candidate_lower: str, existing_lowers: List[str]) -> bool:
    if candidate_lower in existing_lowers:
        return True
    # Avoid trivial singular/plural duplicates (e.g., "cutscene" vs "cutscenes")
    for ex in existing_lowers:
        if candidate_lower + "s" == ex or ex + "s" == candidate_lower:
            return True
    return False


def rank_youtube_tags(
    *,
    evidence: ClipEvidenceBundle,
    title: str,
    transcript: str,
    scenes_text: str,
    topic: Optional[str] = None,
    metadata_language: str = "en",
    max_budget: int = 500,
) -> Tuple[List[str], List[TagCandidateDetail]]:
    """Generate a relevance-ranked, provenance-tracked, budget-compliant YouTube tag list."""
    candidates: List[TagCandidateDetail] = []

    def add_candidate(
        text: str,
        category: str,
        source: str,
        score: float,
        confidence: ConfidenceLevel,
        reason: str,
        is_spelling_variant: bool = False,
    ) -> None:
        cleaned = re.sub(r"\s+", " ", (text or "").lstrip("#").strip())
        cleaned = cleaned.replace("<", "").replace(">", "")
        if not cleaned or len(cleaned) < 2 or len(cleaned) > 60:
            return
        low = cleaned.lower()
        if low in _GENERIC_SPAM_TERMS or low in _STOPWORDS:
            return
        if low == "shorts":
            # Never blindly inject generic 'Shorts' tag unless explicitly part of a game/format phrase
            return
        candidates.append(
            TagCandidateDetail(
                text=cleaned,
                category=category,
                source=source,
                relevance_score=round(score, 2),
                confidence=confidence,
                reason=reason,
                is_spelling_variant=is_spelling_variant,
                included=False,
            )
        )

    # 1. Explicit user topic & title phrases (highest relevance)
    if topic:
        add_candidate(topic, "primary_topic", "user_topic", 98.0, "high", "User-provided topic focus")
        for w in _extract_tokens(topic)[:4]:
            add_candidate(w, "primary_topic", "user_topic", 86.0, "high", "Core term from topic focus")

    title_tokens = _extract_tokens(title)
    for i in range(min(4, max(0, len(title_tokens) - 1))):
        bigram = f"{title_tokens[i]} {title_tokens[i + 1]}"
        add_candidate(bigram, "primary_topic", "title", 92.0 - i * 2.0, "high", "Key phrase from clip title")

    # 2. Verified detected entities (characters, people, objects)
    for idx, ent in enumerate(evidence.detected_entities[:6]):
        add_candidate(ent, "entity", "character_observations", 94.0 - idx * 2.0, "high", "Detected entity in clip")

    # 3. Scene / action terms from visual observations
    scene_tokens = _extract_tokens(scenes_text)
    for i in range(min(3, max(0, len(scene_tokens) - 1))):
        add_candidate(f"{scene_tokens[i]} {scene_tokens[i + 1]}", "scene_action", "visual_observations", 84.0 - i * 2.0, "medium", "Visual scene action phrase")
    for w in scene_tokens[:5]:
        add_candidate(w, "scene_action", "visual_observations", 76.0, "medium", "Visual scene term")

    # 4. Transcript key terms (frequency-weighted)
    transcript_tokens = _extract_tokens(transcript)
    freq: Dict[str, Tuple[str, int]] = {}
    for w in transcript_tokens:
        low = w.lower()
        if low not in freq:
            freq[low] = (w, 1)
        else:
            freq[low] = (freq[low][0], freq[low][1] + 1)
    sorted_tr = sorted(freq.values(), key=lambda x: (-x[1], x[0].lower()))
    for word, count in sorted_tr[:8]:
        score = min(89.0, 74.0 + count * 3.0)
        add_candidate(word, "primary_topic", "transcript", score, "high" if count >= 2 else "medium", f"Spoken in clip ({count}x)")

    # 5. Verified / user-confirmed parent video context ONLY (SEO-02 / SEO-04)
    if evidence.parent_relationship_status in ("verified", "user_confirmed"):
        for idx, term in enumerate(evidence.parent_topic_terms[:8]):
            add_candidate(
                term,
                "parent_topic",
                f"parent_{evidence.parent_relationship_status}",
                87.0 - idx * 1.5,
                "high" if evidence.parent_relationship_status == "verified" else "medium",
                f"From {evidence.parent_relationship_status} parent video context",
            )
        for idx, ent in enumerate(evidence.parent_entities[:5]):
            add_candidate(
                ent,
                "parent_topic",
                f"parent_{evidence.parent_relationship_status}",
                84.0 - idx * 1.5,
                "medium",
                f"Entity from {evidence.parent_relationship_status} parent video",
            )

    # 6. Search-intent & viewer-discovery query expansion (grounded in verified core terms)
    core_anchors: List[str] = []
    if topic and topic.strip():
        core_anchors.append(re.sub(r"\s+", " ", topic.strip()))
    for ent in evidence.detected_entities[:3]:
        if ent.strip() and ent.strip() not in core_anchors:
            core_anchors.append(ent.strip())
    if not core_anchors and title_tokens:
        core_anchors.append(" ".join(title_tokens[:2]))

    for anchor in core_anchors[:3]:
        if evidence.is_short:
            add_candidate(f"{anchor} shorts", "search_intent", "discovery_expansion", 80.0, "medium", f"Viewer search query for '{anchor}' Shorts")
            add_candidate(f"{anchor} clip", "search_intent", "discovery_expansion", 78.0, "medium", f"Viewer search query for '{anchor}' clips")
            add_candidate(f"{anchor} edit", "search_intent", "discovery_expansion", 75.0, "medium", f"Viewer search query for '{anchor}' edits")
            add_candidate(f"{anchor} moment", "search_intent", "discovery_expansion", 74.0, "medium", f"Viewer search query for '{anchor}' moments")
        else:
            add_candidate(f"{anchor} explained", "search_intent", "discovery_expansion", 79.0, "medium", f"Viewer search query for '{anchor}'")
            add_candidate(f"{anchor} highlights", "search_intent", "discovery_expansion", 77.0, "medium", f"Viewer search query for '{anchor}' highlights")
            add_candidate(f"{anchor} full scene", "search_intent", "discovery_expansion", 75.0, "medium", f"Viewer search query for '{anchor}' scene")

    if evidence.is_short:
        add_candidate("youtube shorts", "format_genre", "format", 73.0, "high", "Short-form discovery format")
        if metadata_language == "bn":
            add_candidate("bangla shorts", "format_genre", "language", 74.0, "high", "Bengali Shorts search discovery")
        elif metadata_language == "hi":
            add_candidate("hindi shorts", "format_genre", "language", 74.0, "high", "Hindi Shorts search discovery")
    elif evidence.duration_seconds >= 120.0:
        add_candidate("full video", "format_genre", "duration", 68.0, "high", "Long-form video format")
    if evidence.scene_descriptions and any("game" in s.get("description", "").lower() for s in evidence.scene_descriptions):
        add_candidate("gameplay clip", "format_genre", "visual_observations", 72.0, "medium", "Gameplay visual context")
    if evidence.scene_descriptions and any(w in s.get("description", "").lower() for s in evidence.scene_descriptions for w in ("fight", "action", "combat", "battle")):
        add_candidate("action scene", "scene_action", "visual_observations", 76.0, "medium", "Action/fight scene discovery")

    # 7. Plausible spelling / transliteration variants for high-confidence terms
    snapshot = list(candidates)
    for c in snapshot:
        aliases = _SPELLING_ALIASES.get(c.text.lower())
        if aliases:
            for alias in aliases:
                add_candidate(
                    alias,
                    "spelling_variant",
                    f"alias:{c.text}",
                    c.relevance_score - 4.0,
                    c.confidence,
                    f"Common spelling/script variant of '{c.text}'",
                    is_spelling_variant=True,
                )

    # Sort deterministically by relevance descending, then case-insensitive text
    candidates.sort(key=lambda c: (-c.relevance_score, c.text.lower()))

    selected: List[str] = []
    selected_lowers: List[str] = []
    details_out: List[TagCandidateDetail] = []

    for cand in candidates:
        low = cand.text.lower()
        if _is_semantic_duplicate(low, selected_lowers):
            continue
        trial = normalize_youtube_tags(selected + [cand.text])
        if len(trial) > 30:
            details_out.append(cand.model_copy(update={"included": False}))
            continue
        if compute_youtube_tags_serialized_length(trial) > max_budget:
            details_out.append(cand.model_copy(update={"included": False}))
            continue
        selected = trial
        selected_lowers.append(low)
        details_out.append(cand.model_copy(update={"included": True}))

    return selected, details_out


def build_youtube_hashtags(
    *,
    evidence: ClipEvidenceBundle,
    title: str,
    transcript: str,
    topic: Optional[str] = None,
    metadata_language: str = "en",
) -> List[str]:
    """Generate a small, focused set (2-4) of description hashtags, distinct from API tags."""
    raw_terms: List[str] = []
    if topic:
        raw_terms.append(re.sub(r"[^A-Za-z0-9_]", "", topic.title()))
    for ent in evidence.detected_entities[:2]:
        clean = re.sub(r"[^A-Za-z0-9_]", "", ent.title())
        if clean:
            raw_terms.append(clean)
    for tok in _extract_tokens(f"{title} {transcript}"):
        if tok.isascii():
            clean = re.sub(r"[^A-Za-z0-9_]", "", tok.title())
            if clean and clean.lower() not in _GENERIC_SPAM_TERMS and clean.lower() not in ("shorts", "dramatic", "highlight", "yeah", "okay"):
                raw_terms.append(clean)
        if len(raw_terms) >= 6:
            break

    if evidence.is_short:
        raw_terms.append("Shorts")
    hashtags = normalize_hashtags(raw_terms)[:5]
    if not hashtags:
        # Only use format hashtag if no ASCII topic terms exist (e.g. pure non-Latin or silent clip)
        if metadata_language == "bn":
            hashtags = ["#Bangla", "#Shorts"] if evidence.is_short else ["#Bangla", "#Video"]
        elif metadata_language == "hi":
            hashtags = ["#Hindi", "#Shorts"] if evidence.is_short else ["#Hindi", "#Video"]
        else:
            hashtags = ["#Shorts", "#VideoClip"] if evidence.is_short else ["#VideoClip"]
    return hashtags


def build_youtube_description(
    *,
    evidence: ClipEvidenceBundle,
    title: str,
    transcript: str,
    scenes_text: str,
    topic: Optional[str],
    hashtags: List[str],
    publishing_context: Optional[str] = None,
    metadata_language: str = "en",
    max_bytes: int = 5000,
) -> str:
    """Build a natural, clip-grounded YouTube description for Shorts or long-form videos."""
    opening = transcript.strip()
    if opening and len(opening) > 280:
        opening = opening[:277].rstrip() + "..."
    if not opening:
        opening = scenes_text.strip() or title.strip()

    parts: List[str] = [opening]

    if scenes_text.strip() and scenes_text.strip().lower() not in opening.lower():
        parts.append(scenes_text.strip())
    if topic and topic.strip():
        parts.append(f"Topic: {topic.strip()}")
    if publishing_context and publishing_context.strip():
        parts.append(publishing_context.strip())

    # Interactive viewer prompt grounded in clip language
    if metadata_language == "bn":
        parts.append("এই মুহূর্তটা আপনার কেমন লাগল? কমেন্টে জানান।")
    elif metadata_language == "hi":
        parts.append("आपको यह पल कैसा लगा? कमेंट में अपनी राय बताएं।")
    else:
        parts.append("What did you think of this moment? Share your take in the comments.")

    # Verified / user-confirmed parent video reference (SEO-02 / SEO-05)
    if evidence.parent_relationship_status in ("verified", "user_confirmed") and evidence.parent_video_title:
        if evidence.parent_video_url:
            parts.append(f"Original / Full Video: {evidence.parent_video_title} ({evidence.parent_video_url})")
        else:
            parts.append(f"Clip from: {evidence.parent_video_title}")

    # Long-form structured chapters ONLY if valid timestamped scenes exist
    if not evidence.is_short and len(evidence.scene_descriptions) >= 2:
        chapter_lines: List[str] = ["Chapters:"]
        for sc in evidence.scene_descriptions[:8]:
            ts = max(0, int(sc.get("timestamp", 0)))
            mm, ss = divmod(ts, 60)
            hh, mm = divmod(mm, 60)
            stamp = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh > 0 else f"{mm:02d}:{ss:02d}"
            desc = (sc.get("description") or "").strip()
            if desc:
                chapter_lines.append(f"{stamp} {desc[:80]}")
        if len(chapter_lines) >= 3:
            parts.append("\n".join(chapter_lines))

    if hashtags:
        parts.append(" ".join(hashtags))

    return truncate_utf8_safe("\n\n".join(p for p in parts if p), max_bytes)


def build_youtube_title_variants(
    *,
    evidence: ClipEvidenceBundle,
    base_title: str,
    transcript: str,
    scenes_text: str,
    topic: Optional[str],
) -> List[Dict[str, str]]:
    """Build 3 distinct, factual title options with explanations."""
    raw_base = re.sub(r"[<>]", "", (base_title or "").strip())
    is_weak_generic = (
        not raw_base
        or len(raw_base.split()) <= 2
        or bool(re.search(r"^(dramatic|funny|epic|cool|best)?\s*(highlight|clip|short|moment)\s*(\(\d+:\d+\))?$", raw_base, re.I))
        or raw_base.lower() in ("oh yeah", "yeah", "okay", "ok", "wow", "video highlight", "clip highlight")
    )
    entity_prefix = (
        evidence.detected_entities[0]
        if evidence.detected_entities
        else (topic or (evidence.parent_topic_terms[0] if evidence.parent_topic_terms else ""))
    )
    scene_hint = (evidence.scene_descriptions[0].get("description", "") if evidence.scene_descriptions else "").strip()
    clean_base = raw_base[:100] or "Video Highlight"

    # Upgrade weak/generic titles when richer factual context exists
    tr_first = re.split(r"[.!?\n]+", transcript.strip())[0].strip() if transcript.strip() else ""
    if is_weak_generic:
        if entity_prefix and tr_first and len(tr_first.split()) >= 3:
            rec_title = f"{entity_prefix}: {tr_first}"[:100]
        elif entity_prefix and scene_hint:
            rec_title = f"{entity_prefix} — {scene_hint}"[:100]
        elif tr_first and len(tr_first.split()) >= 4:
            rec_title = tr_first[:100]
        elif scene_hint:
            rec_title = scene_hint[:100]
        elif entity_prefix:
            rec_title = f"{entity_prefix} — {clean_base}"[:100]
        else:
            rec_title = clean_base[:100]
    else:
        rec_title = (
            f"{entity_prefix} | {clean_base}"[:100]
            if (entity_prefix and len(clean_base) < 35 and entity_prefix.lower() not in clean_base.lower())
            else clean_base[:100]
        )

    # 2. Alt 1: Curiosity / factual hook from transcript or entity
    tr_hook = ""
    if tr_first and tr_first.lower() != rec_title.lower():
        tr_hook = tr_first[:100]
    if not tr_hook:
        tr_hook = f"{entity_prefix}: {clean_base}"[:100] if entity_prefix and entity_prefix.lower() not in clean_base.lower() else f"{clean_base} (Clip)"[:100]

    # 3. Alt 2: Scene / parent-context title
    if scene_hint and scene_hint.lower() != rec_title.lower():
        scene_title = f"{entity_prefix} — {scene_hint}"[:100] if entity_prefix else scene_hint[:100]
    elif evidence.parent_relationship_status in ("verified", "user_confirmed") and evidence.parent_video_title:
        scene_title = f"{rec_title[:58]} | {evidence.parent_video_title}"[:100]
    else:
        scene_title = f"{rec_title[:85]} ({int(round(evidence.duration_seconds))}s)"[:100]

    return [
        {
            "variant_id": "recommended",
            "style_label": "Clear & Search-Oriented",
            "distinction_note": "Direct topic-first title prioritizing clarity and search intent.",
            "title": re.sub(r"[<>]", "", rec_title)[:100],
        },
        {
            "variant_id": "alt_1",
            "style_label": "Curiosity-Driven / Factual",
            "distinction_note": "Leads with the clip's opening spoken hook without clickbait.",
            "title": re.sub(r"[<>]", "", tr_hook)[:100],
        },
        {
            "variant_id": "alt_2",
            "style_label": "Informative / Key Takeaway",
            "distinction_note": "Highlights the visual scene or verified parent-video context.",
            "title": re.sub(r"[<>]", "", scene_title)[:100],
        },
    ]


def score_metadata_quality(
    *,
    evidence: ClipEvidenceBundle,
    metadata: Dict[str, Any],
    validation: MetadataValidationResult,
    metadata_language: str,
    tag_details: List[TagCandidateDetail],
) -> MetadataQualityIndicators:
    """Compute transparent, evidence-based quality indicators (never ranking/virality predictions)."""
    title = str(metadata.get("title") or "").strip()
    desc = str(metadata.get("description") or "").strip()
    tags = normalize_youtube_tags(metadata.get("tags") or [])

    # 1. Content grounding (0-100)
    grounding = 30.0
    if evidence.transcript_segments:
        grounding += 35.0
    if evidence.scene_descriptions:
        grounding += 25.0
    if evidence.detected_entities:
        grounding += 10.0

    # 2. Entity accuracy (0-100)
    entity_acc = 100.0 if not evidence.detected_entities else (
        95.0 if any(e.lower() in f"{title} {desc} {' '.join(tags)}".lower() for e in evidence.detected_entities) else 65.0
    )

    # 3. Title relevance (0-100)
    title_rel = 50.0
    if 10 <= len(title) <= 100:
        title_rel += 30.0
    if title and title.lower() not in ("untitled", "untitled short", "video"):
        title_rel += 20.0

    # 4. Description factuality (0-100)
    desc_fact = 60.0 if len(desc) >= 20 else 30.0
    if not validation.errors:
        desc_fact += 25.0
    if validation.warning_count == 0:
        desc_fact += 15.0

    # 5. Tag relevance & deduplication (0-100)
    included_tags = [t for t in tag_details if t.included]
    if tags:
        spam_hits = sum(1 for t in tags if t.lower() in _GENERIC_SPAM_TERMS)
        tag_rel = max(0.0, min(100.0, 85.0 - spam_hits * 25.0 + (10.0 if len(tags) >= 4 else 0.0)))
        if included_tags and all(t.confidence in ("high", "medium") for t in included_tags):
            tag_rel = min(100.0, tag_rel + 5.0)
    else:
        tag_rel = 40.0

    # 6. Language consistency (0-100)
    lang_cons = 95.0 if metadata_language == (evidence.spoken_language or metadata_language) else 75.0
    if evidence.spoken_language_confidence in ("low", "uncertain"):
        lang_cons = min(lang_cons, 70.0)

    # 7. Parent relationship confidence (0-100)
    parent_conf = {
        "verified": 100.0,
        "user_confirmed": 85.0,
        "unknown": 40.0,
        "unavailable": 50.0,
    }.get(evidence.parent_relationship_status, 50.0)

    # 8. API validity (0-100)
    api_val = 100.0 if validation.is_valid else 20.0

    overall = round(
        (grounding * 0.20 + entity_acc * 0.10 + title_rel * 0.15 + desc_fact * 0.15 + tag_rel * 0.15 + lang_cons * 0.10 + api_val * 0.15),
        1,
    )

    notes: List[str] = []
    if evidence.missing_evidence:
        notes.append(f"Limited source evidence: {len(evidence.missing_evidence)} missing modality check(s).")
    if evidence.parent_relationship_status in ("verified", "user_confirmed"):
        notes.append(f"Parent context ({evidence.parent_relationship_status}): {evidence.parent_video_title or 'linked source'}.")

    return MetadataQualityIndicators(
        content_grounding=round(grounding, 1),
        entity_accuracy=round(entity_acc, 1),
        title_relevance=round(title_rel, 1),
        description_factuality=round(desc_fact, 1),
        tag_relevance=round(tag_rel, 1),
        language_consistency=round(lang_cons, 1),
        parent_confidence=round(parent_conf, 1),
        api_validity=round(api_val, 1),
        overall_score=overall,
        missing_context=list(evidence.missing_evidence),
        notes=notes,
    )
