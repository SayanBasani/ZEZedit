"""Configurable platform-specific metadata limits and validators (verified 2026-11-25)."""

import re
from typing import Any, Dict, List

from app.social.metadata.schemas import MetadataValidationResult

# Official platform character limits & guidelines (checked 2026-12-03)
# Separates API-enforced limits from editorial/advisory fold limits.
PLATFORM_LIMITS: Dict[str, Dict[str, int]] = {
    "youtube": {
        "title_max": 100,  # YouTube Data API v3 snippet.title max
        "title_fold_advisory": 70,  # Mobile Shorts fold advisory
        "description_max": 5000,  # YouTube Data API v3 snippet.description max UTF-8 bytes
        "tags_serialized_max": 500,  # YouTube Data API v3 snippet.tags serialized max chars
        "hashtags_max": 15,  # YouTube ignores all hashtags if > 15
        "hashtags_recommended_max": 5,
        "tags_max": 30,  # Editorial sanity cap (500-char serialized limit is the real API cap)
        "pinned_comment_max": 1000,
    },
    "instagram": {
        "caption_max": 2200,  # Instagram Graph API Reels caption max
        "caption_fold_advisory": 125,  # Feed fold advisory
        "hashtags_max": 30,  # Instagram hashtag cap
        "hashtags_recommended_max": 5,
        "accessibility_max": 1000,
    },
    "facebook": {
        "description_max": 63206,  # Facebook Graph API video/Reels description max
        "description_fold_advisory": 480,  # Feed "See more" fold advisory
        "hashtags_max": 15,
        "hashtags_recommended_max": 3,
    },
}

# Supported payload fields per platform (used to prevent YouTube-only fields leaking to Meta APIs)
PLATFORM_API_FIELDS: Dict[str, frozenset[str]] = {
    "youtube": frozenset(
        {
            "title",
            "description",
            "tags",
            "hashtags",
            "category_id",
            "default_language",
            "privacy_status",
            "pinned_comment_suggestion",
            "thumbnail_ref",
            "contains_synthetic_media",
        }
    ),
    "facebook": frozenset(
        {
            "description",
            "hashtags",
            "cover_frame_ref",
            "privacy_status",
        }
    ),
    "instagram": frozenset(
        {
            "caption",
            "hashtags",
            "accessibility_description",
            "cover_frame_ref",
            "share_to_feed",
        }
    ),
}


def strip_incompatible_platform_fields(platform: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Return a clean copy containing only fields supported by the target platform."""
    allowed = PLATFORM_API_FIELDS.get(platform)
    if not allowed:
        return dict(metadata)
    return {k: v for k, v in metadata.items() if k in allowed}

_HASHTAG_RE = re.compile(r"^#[A-Za-z0-9_\u0980-\u09FF\u0900-\u097F]{1,60}$")


def normalize_hashtags(raw_tags: Any) -> List[str]:
    """Normalize hashtag list into unique `#tag` strings without empty entries."""
    if not raw_tags:
        return []
    if isinstance(raw_tags, str):
        items = [p.strip() for p in re.split(r"[\s,]+", raw_tags) if p.strip()]
    elif isinstance(raw_tags, list):
        items = [str(p).strip() for p in raw_tags if str(p).strip()]
    else:
        return []

    seen = set()
    cleaned: List[str] = []
    for item in items:
        tag = item if item.startswith("#") else f"#{item}"
        tag = re.sub(r"[^#A-Za-z0-9_]", "", tag)
        if len(tag) <= 1:
            continue
        low = tag.lower()
        if low not in seen:
            seen.add(low)
            cleaned.append(tag)
    return cleaned


def normalize_youtube_tags(raw_tags: Any) -> List[str]:
    """Normalize YouTube tags: strip leading '#', trim whitespace, and deduplicate case-insensitively."""
    if not raw_tags:
        return []
    if isinstance(raw_tags, str):
        items = [p.strip() for p in raw_tags.split(",") if p.strip()]
    elif isinstance(raw_tags, list):
        items = [str(p).strip() for p in raw_tags if str(p).strip()]
    else:
        return []

    seen = set()
    cleaned: List[str] = []
    for item in items:
        t = item.lstrip("#").strip()
        if not t:
            continue
        low = t.lower()
        if low not in seen:
            seen.add(low)
            cleaned.append(t)
    return cleaned


def compute_youtube_tags_serialized_length(tags: List[str]) -> int:
    """Compute exact YouTube Data API v3 serialized tag budget (comma-separated, quoting multi-word tags)."""
    if not tags:
        return 0
    serialized_parts = [f'"{t}"' if " " in t else t for t in tags]
    return len(",".join(serialized_parts))


def validate_platform_metadata(platform: str, metadata: Dict[str, Any]) -> MetadataValidationResult:
    """Validate metadata against configurable platform limits and formatting rules."""
    limits = PLATFORM_LIMITS.get(platform)
    if not limits:
        return MetadataValidationResult(
            status="blocked",
            is_valid=False,
            errors=[f"Unsupported metadata platform '{platform}'."],
        )

    errors: List[str] = []
    warnings: List[str] = []
    char_counts: Dict[str, int] = {}
    char_limits: Dict[str, int] = dict(limits)

    raw_hashtags = metadata.get("hashtags") or []
    hashtags_list = raw_hashtags if isinstance(raw_hashtags, list) else [str(raw_hashtags)]
    # Check duplicates before normalization
    lower_tags = [str(t).strip().lower() for t in hashtags_list if str(t).strip()]
    if len(lower_tags) != len(set(lower_tags)):
        warnings.append("Duplicate hashtags detected; remove repeated tags to avoid spam signals.")

    for t in hashtags_list:
        ts = str(t).strip()
        if ts and not _HASHTAG_RE.match(ts if ts.startswith("#") else f"#{ts}"):
            warnings.append(f"Hashtag '{ts}' contains unsupported characters or spaces.")

    if len(hashtags_list) > limits["hashtags_max"]:
        errors.append(
            f"Too many hashtags ({len(hashtags_list)}). Maximum allowed for {platform} is {limits['hashtags_max']}."
        )
    elif len(hashtags_list) > limits["hashtags_recommended_max"]:
        warnings.append(
            f"Using {len(hashtags_list)} hashtags; {platform} best practice is {limits['hashtags_recommended_max']} or fewer relevant hashtags."
        )

    if platform == "youtube":
        title = str(metadata.get("title") or "").strip()
        desc = str(metadata.get("description") or "")
        pinned = str(metadata.get("pinned_comment_suggestion") or "")
        raw_tags = metadata.get("tags") or []
        raw_tags_list = (
            [p.strip().lstrip("#") for p in raw_tags.split(",") if p.strip().lstrip("#")]
            if isinstance(raw_tags, str)
            else [str(p).strip().lstrip("#") for p in raw_tags if str(p).strip().lstrip("#")]
        )
        tags_total_chars = compute_youtube_tags_serialized_length(raw_tags_list)
        desc_utf8_bytes = len(desc.encode("utf-8"))

        char_counts = {
            "title": len(title),
            "description": len(desc),
            "description_utf8_bytes": desc_utf8_bytes,
            "hashtags": len(hashtags_list),
            "tags_count": len(raw_tags_list),
            "tags_total_chars": tags_total_chars,
        }
        char_limits["tags_budget_max"] = 500
        char_limits["description_utf8_bytes_max"] = limits["description_max"]

        if not title:
            errors.append("YouTube Shorts requires a non-empty title.")
        elif len(title) > limits["title_max"]:
            errors.append(f"Title length ({len(title)}) exceeds YouTube's {limits['title_max']}-character limit.")
        elif "<" in title or ">" in title:
            errors.append("YouTube titles cannot contain '<' or '>' characters.")
        elif len(title) > 70:
            warnings.append("Title exceeds 70 characters and may truncate in mobile Shorts feeds.")

        if desc_utf8_bytes > limits["description_max"]:
            errors.append(
                f"Description exceeds YouTube's {limits['description_max']}-character limit ({desc_utf8_bytes} UTF-8 bytes)."
            )

        if tags_total_chars > 500:
            errors.append(f"Combined YouTube tags ({tags_total_chars} serialized chars) exceed 500-character budget.")

        if len(pinned) > limits["pinned_comment_max"]:
            warnings.append("Pinned comment suggestion exceeds 1,000 characters.")

    elif platform == "instagram":
        caption = str(metadata.get("caption") or "").strip()
        acc_desc = str(metadata.get("accessibility_description") or "")
        char_counts = {
            "caption": len(caption),
            "hashtags": len(hashtags_list),
            "accessibility_description": len(acc_desc),
        }
        if not caption:
            errors.append("Instagram Reels requires a caption.")
        elif len(caption) > limits["caption_max"]:
            errors.append(f"Caption length ({len(caption)}) exceeds Instagram's {limits['caption_max']}-character limit.")
        elif len(caption) > limits["caption_fold_advisory"]:
            warnings.append("First 125 characters are visible before '...more' in Instagram feeds; keep your key hook early.")

        if len(acc_desc) > limits.get("accessibility_max", 1000):
            warnings.append("Accessibility description exceeds 1,000 characters.")

    elif platform == "facebook":
        desc = str(metadata.get("description") or "").strip()
        char_counts = {"description": len(desc), "hashtags": len(hashtags_list)}
        if not desc:
            errors.append("Facebook Reels requires a description/caption.")
        elif len(desc) > limits["description_max"]:
            errors.append(f"Description exceeds Facebook's {limits['description_max']}-character limit.")
        elif len(desc) > limits["description_fold_advisory"]:
            warnings.append("Description exceeds ~480 characters and may collapse behind 'See more'.")

    status = "blocked" if errors else ("warning" if warnings else "passed")
    return MetadataValidationResult(
        status=status,
        is_valid=len(errors) == 0,
        character_counts=char_counts,
        character_limits=char_limits,
        warnings=warnings,
        errors=errors,
    )
