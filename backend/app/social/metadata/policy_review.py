"""Unified Stage 4 + Stage 5 content accuracy, safety, copyright, and platform policy-risk review."""

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.social.metadata.platform_policies import POLICY_CONFIG_VERSION, get_policy_rule
from app.social.metadata.schemas import (
    REVIEW_DISCLAIMER,
    ClipEvidenceBundle,
    ConfidenceLevel,
    IssueCategory,
    MetadataPlatform,
    MetadataValidationResult,
    PlatformReviewContract,
    ReviewStatus,
    RiskReviewIssue,
)
from app.social.metadata.validators import PLATFORM_LIMITS, normalize_hashtags, validate_platform_metadata

# ---------------------------------------------------------------------------
# Pattern definitions
# ---------------------------------------------------------------------------

_VIRALITY_OR_CLICKBAIT_RE = re.compile(
    r"\b(guaranteed\s+viral|will\s+go\s+viral|100%\s+proven|secret\s+they\s+hide|shocking\s+truth|unbelievable\s+trick)\b",
    re.IGNORECASE,
)
_ENDORSEMENT_RE = re.compile(
    r"\b(official\s+partner|sponsored\s+by|endorsed\s+by|in\s+partnership\s+with|paid\s+partnership|affiliate\s+link|use\s+code\s+[A-Za-z0-9_-]+)\b",
    re.IGNORECASE,
)
_EDUCATIONAL_OR_REPORTING_CONTEXT_RE = re.compile(
    r"\b(discusses|explains|explanation|analysis|reviewing|reports?\s+on|history\s+of|educational|awareness|prevention|documentary|fictional|movie|story)\b",
    re.IGNORECASE,
)
_HARD_BLOCK_HARM_RE = re.compile(
    r"\b(how\s+to\s+(commit\s+suicide|build\s+a\s+bomb|make\s+explosives|harm\s+yourself)|kill\s+yourself)\b",
    re.IGNORECASE,
)
_SENSITIVE_TOPIC_RE = re.compile(
    r"\b(self[- ]harm|suicide|graphic\s+violence|hate\s+speech|nsfw|explicit|gambling)\b",
    re.IGNORECASE,
)
_SCAM_OR_MISLEADING_CLAIMS_RE = re.compile(
    r"\b(guaranteed\s+(profit|returns|income)|get\s+rich\s+quick|send\s+crypto|double\s+your\s+money|cures?\s+(cancer|diabetes|disease)|miracle\s+cure|medical\s+advice)\b",
    re.IGNORECASE,
)
_PII_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PII_PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}\b")
_PII_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")

_COPYRIGHT_AUDIO_SIGNAL_RE = re.compile(
    r"\b(copyrighted|background\s+music|music\s+playing|soundtrack|song|lyrics?|audio\s+track)\b",
    re.IGNORECASE,
)
_COPYRIGHT_BRAND_OR_REUSE_RE = re.compile(
    r"\b(watermark|tiktok\s+logo|repost(?:ed)?\s+from|credit\s+to\s+@?[A-Za-z0-9_.]+|trademark|copyright\s+notice)\b",
    re.IGNORECASE,
)
_QUOTED_SPEECH_RE = re.compile(r'"([^"]{4,140})"')
_NUMERIC_CLAIM_RE = re.compile(
    r"(?:\$\s?\d+(?:,\d{3})*(?:\.\d+)?|\b\d+(?:\.\d+)?(?:\s?%|\s?(?:percent|x|times|million|billion|thousand)\b))",
    re.IGNORECASE,
)
_DEMO_CLAIM_RE = re.compile(r"\b(step[- ]by[- ]step\s+guide|full\s+tutorial|complete\s+review\s+of|how\s+to\s+master)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Hashing & Cache Keys
# ---------------------------------------------------------------------------

def compute_metadata_hash(platform: str, metadata: Dict[str, Any]) -> str:
    """Stable SHA-256 hash of user-editable metadata fields and hashtags."""
    canonical = {
        "platform": platform,
        "title": str(metadata.get("title") or "").strip(),
        "description": str(metadata.get("description") or "").strip(),
        "caption": str(metadata.get("caption") or "").strip(),
        "pinned_comment_suggestion": str(metadata.get("pinned_comment_suggestion") or "").strip(),
        "accessibility_description": str(metadata.get("accessibility_description") or "").strip(),
        "hashtags": [str(h).strip() for h in (metadata.get("hashtags") or []) if str(h).strip()],
    }
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_evidence_hash(evidence: ClipEvidenceBundle) -> str:
    """Stable SHA-256 hash of clip-scoped evidence."""
    canonical = {
        "export_id": evidence.export_id,
        "clip_start_time": round(evidence.clip_start_time, 3),
        "clip_end_time": round(evidence.clip_end_time, 3),
        "export_title": evidence.export_title,
        "candidate_title": evidence.candidate_title or "",
        "candidate_description": evidence.candidate_description or "",
        "highlight_reason": evidence.highlight_reason or "",
        "transcript_segments": evidence.transcript_segments,
        "scene_descriptions": evidence.scene_descriptions,
        "detected_entities": evidence.detected_entities,
        "missing_evidence": evidence.missing_evidence,
    }
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_review_cache_key(
    platform: str,
    metadata_hash: str,
    evidence_hash: str,
    use_ai_review: bool,
) -> str:
    raw = f"{POLICY_CONFIG_VERSION}:{platform}:{metadata_hash}:{evidence_hash}:ai={int(use_ai_review)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Issue Builder Helper
# ---------------------------------------------------------------------------

def _make_issue(
    *,
    rule_id: str,
    code: str,
    category: IssueCategory,
    severity: ReviewStatus,
    platform: Optional[MetadataPlatform],
    affected_field: Optional[str],
    short_explanation: str,
    reason: str,
    suggested_remediation: Optional[str] = None,
    suggested_replacement: Optional[str] = None,
    matched_text: Optional[str] = None,
    evidence_reference: Optional[str] = None,
    confidence: ConfidenceLevel = "medium",
    human_review_recommended: bool = False,
    is_uncertain_risk: bool = True,
) -> RiskReviewIssue:
    rule = get_policy_rule(rule_id)
    seed = f"{rule_id}:{platform or 'all'}:{affected_field or 'general'}:{(matched_text or '')[:40]}"
    issue_id = f"iss_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:10]}"
    return RiskReviewIssue(
        issue_id=issue_id,
        rule_id=rule_id,
        code=code,
        category=category,
        severity=severity,
        status=severity,
        platform=platform,
        affected_field=affected_field,
        matched_text=matched_text[:120] if matched_text else None,
        evidence_reference=evidence_reference,
        message=short_explanation,
        short_explanation=short_explanation,
        reason=reason,
        suggestion=suggested_remediation,
        suggested_remediation=suggested_remediation,
        suggested_replacement=suggested_replacement,
        confidence=confidence,
        human_review_recommended=human_review_recommended or severity in ("needs_review", "blocked"),
        is_uncertain_risk=is_uncertain_risk,
        rule_source_type=rule.rule_type if rule else "internal_heuristic",
        source_url=rule.source_url if rule else None,
        verified_date=rule.verified_date if rule else None,
    )


# ---------------------------------------------------------------------------
# Optional Schema-Validated AI Review Layer
# ---------------------------------------------------------------------------

class _AIFindingItem(BaseModel):
    category: IssueCategory = "accuracy"
    severity: Literal["warning", "needs_review"] = "needs_review"
    affected_field: Optional[str] = None
    matched_text: Optional[str] = None
    short_explanation: str = Field(..., min_length=4, max_length=280)
    reason: str = Field(..., min_length=4, max_length=400)
    suggested_remediation: Optional[str] = Field(None, max_length=280)


class _AIReviewOutput(BaseModel):
    findings: List[_AIFindingItem] = Field(default_factory=list)


def _run_optional_ai_review(
    *,
    platform: MetadataPlatform,
    metadata: Dict[str, Any],
    evidence: ClipEvidenceBundle,
    settings: Optional[Settings],
    http_client: Optional[httpx.Client],
) -> Tuple[List[RiskReviewIssue], str]:
    """Bounded, optional AI-assisted contextual review. Never blocks or throws on failure."""
    if settings is None and http_client is None:
        return [], "deterministic"

    base_url = (getattr(settings, "ollama_base_url", None) or "http://localhost:11434").rstrip("/")
    model = getattr(settings, "ollama_model", None) or getattr(settings, "ollama_default_model", None) or "llama3.1:8b"
    prompt = (
        "You are a conservative content-safety and factual-accuracy reviewer. "
        "Compare the social metadata ONLY against the provided clip evidence. "
        "Do not invent facts. Do not output 'blocked'. Only return JSON matching: "
        '{"findings": [{"category": "accuracy|sensitive_content|copyright|platform_policy", '
        '"severity": "warning|needs_review", "affected_field": "title|description|caption|hashtags", '
        '"matched_text": "...", "short_explanation": "...", "reason": "...", "suggested_remediation": "..."}]}.\n'
        f"Platform: {platform}\n"
        f"Metadata: {json.dumps(metadata, ensure_ascii=True)}\n"
        f"Clip Transcript: {json.dumps([s.get('text') for s in evidence.transcript_segments], ensure_ascii=True)}\n"
        f"Clip Visuals: {json.dumps([s.get('description') for s in evidence.scene_descriptions], ensure_ascii=True)}\n"
    )

    try:
        if http_client is not None:
            resp = http_client.post(
                f"{base_url}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False, "format": "json"},
                timeout=8.0,
            )
        else:
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    f"{base_url}/api/generate",
                    json={"model": model, "prompt": prompt, "stream": False, "format": "json"},
                )
        if resp.status_code != 200:
            return [], "deterministic_ai_unavailable"
        raw_payload = resp.json()
        raw_text = raw_payload.get("response") if isinstance(raw_payload, dict) else None
        if not raw_text or not isinstance(raw_text, str):
            return [], "deterministic_ai_malformed"
        parsed = _AIReviewOutput.model_validate_json(raw_text)
    except Exception:
        return [], "deterministic_ai_fallback"

    ai_issues: List[RiskReviewIssue] = []
    for item in parsed.findings[:5]:
        ai_issues.append(
            _make_issue(
                rule_id="AI_CONTEXTUAL_REVIEW",
                code="AI_CONTEXTUAL_REVIEW_SIGNAL",
                category=item.category,
                severity=item.severity,
                platform=platform,
                affected_field=item.affected_field or "general",
                short_explanation=item.short_explanation,
                reason=f"{item.reason} (AI-assisted signal; requires human confirmation.)",
                suggested_remediation=item.suggested_remediation,
                matched_text=item.matched_text,
                evidence_reference="Clip-scoped transcript and visual observations",
                confidence="uncertain",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )
    return ai_issues, "hybrid_ai_assisted"


# ---------------------------------------------------------------------------
# Main Unified Review Engine
# ---------------------------------------------------------------------------

def review_metadata_against_evidence(
    platform: str,
    metadata: Dict[str, Any],
    evidence: ClipEvidenceBundle,
    *,
    settings: Optional[Settings] = None,
    http_client: Optional[httpx.Client] = None,
    use_ai_review: bool = False,
    prior_validation: Optional[MetadataValidationResult] = None,
    force_refresh: bool = False,
) -> MetadataValidationResult:
    """Validate platform limits and run explainable Stage 5 risk review against clip-only evidence."""
    metadata_hash = compute_metadata_hash(platform, metadata)
    evidence_hash = compute_evidence_hash(evidence)
    cache_key = compute_review_cache_key(platform, metadata_hash, evidence_hash, use_ai_review)

    # Return cached result when metadata, evidence, policy version, and AI mode are unchanged
    if (
        not force_refresh
        and prior_validation is not None
        and prior_validation.review_cache_key == cache_key
        and prior_validation.policy_config_version == POLICY_CONFIG_VERSION
    ):
        return prior_validation.model_copy(update={"cached": True})

    base = validate_platform_metadata(platform, metadata)
    issues: List[RiskReviewIssue] = []
    plat_typed: Optional[MetadataPlatform] = (
        platform if platform in ("youtube", "instagram", "facebook") else None  # type: ignore[assignment]
    )

    # 1. Convert deterministic technical errors & warnings into structured RiskReviewIssue items
    for err in base.errors:
        rule_id = "TECHNICAL_VALIDATION_ERROR"
        field = "general"
        if "title" in err.lower():
            rule_id = "YT_TITLE_REQUIRED" if "empty" in err.lower() else "YT_TITLE_MAX_LENGTH"
            field = "title"
        elif "caption" in err.lower():
            rule_id = "IG_CAPTION_REQUIRED" if "requires" in err.lower() else "IG_CAPTION_MAX_LENGTH"
            field = "caption"
        elif "description" in err.lower():
            rule_id = (
                "FB_DESCRIPTION_REQUIRED"
                if "requires" in err.lower()
                else ("YT_DESCRIPTION_MAX_LENGTH" if platform == "youtube" else "FB_DESCRIPTION_MAX_LENGTH")
            )
            field = "description"
        elif "hashtag" in err.lower():
            rule_id = "YT_HASHTAG_OVER_TAGGING" if platform == "youtube" else "IG_HASHTAG_RECOMMENDATION"
            field = "hashtags"
        issues.append(
            _make_issue(
                rule_id=rule_id,
                code=rule_id,
                category="technical",
                severity="blocked",
                platform=plat_typed,
                affected_field=field,
                short_explanation=err,
                reason="Hard platform character or required-field constraint was not met.",
                suggested_remediation=get_policy_rule(rule_id).remediation if get_policy_rule(rule_id) else "Fix the flagged field to meet platform limits.",
                confidence="high",
                human_review_recommended=False,
                is_uncertain_risk=False,
            )
        )

    raw_hashtags = metadata.get("hashtags") or []
    hashtags_list = raw_hashtags if isinstance(raw_hashtags, list) else [str(raw_hashtags)]
    deduped_tags = normalize_hashtags(hashtags_list)

    for warn in base.warnings:
        field = "hashtags" if "hashtag" in warn.lower() else ("title" if "title" in warn.lower() else ("caption" if "caption" in warn.lower() else "description"))
        rule_id = "TECHNICAL_ADVISORY"
        replacement = None
        if "duplicate hashtags" in warn.lower():
            rule_id = "YT_HASHTAG_OVER_TAGGING" if platform == "youtube" else "IG_HASHTAG_RECOMMENDATION"
            replacement = " ".join(deduped_tags)
        elif "70 characters" in warn.lower():
            rule_id = "YT_TITLE_MOBILE_FOLD"
        elif "125 characters" in warn.lower():
            rule_id = "IG_CAPTION_FOLD_ADVISORY"
        elif "480 characters" in warn.lower():
            rule_id = "FB_DESCRIPTION_FOLD_ADVISORY"
        issues.append(
            _make_issue(
                rule_id=rule_id,
                code=rule_id,
                category="hashtags" if field == "hashtags" else "platform_policy",
                severity="warning",
                platform=plat_typed,
                affected_field=field,
                short_explanation=warn,
                reason="Advisory platform formatting or hashtag best-practice check.",
                suggested_remediation=get_policy_rule(rule_id).remediation if get_policy_rule(rule_id) else "Adjust text for cleaner feed display.",
                suggested_replacement=replacement,
                confidence="high",
                human_review_recommended=False,
                is_uncertain_risk=False,
            )
        )

    # 2. Assemble metadata field map and clip-scoped evidence corpus
    field_map: Dict[str, str] = {
        k: str(metadata.get(k) or "").strip()
        for k in ("title", "description", "caption", "pinned_comment_suggestion", "accessibility_description")
        if str(metadata.get(k) or "").strip()
    }
    combined_text = " ".join(field_map.values()).strip()

    transcript_text = " ".join(str(s.get("text") or "") for s in evidence.transcript_segments).strip()
    scene_text = " ".join(str(s.get("description") or "") for s in evidence.scene_descriptions).strip()
    evidence_text = " ".join(
        [
            evidence.export_title or "",
            evidence.candidate_title or "",
            evidence.candidate_description or "",
            evidence.highlight_reason or "",
            transcript_text,
            scene_text,
            " ".join(evidence.detected_entities),
        ]
    ).lower()

    def _find_field_for_match(snippet: str) -> str:
        low = snippet.lower()
        for fk, fv in field_map.items():
            if low in fv.lower():
                return fk
        return "description" if "description" in field_map else ("caption" if "caption" in field_map else "title")

    # 3. Keyword stuffing / repetitive wording check
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", combined_text)]
    if words:
        top_word, top_count = Counter(words).most_common(1)[0]
        if top_count >= 5:
            issues.append(
                _make_issue(
                    rule_id="YT_MISLEADING_METADATA" if platform == "youtube" else "KEYWORD_STUFFING_HEURISTIC",
                    code="KEYWORD_STUFFING",
                    category="platform_policy",
                    severity="warning",
                    platform=plat_typed,
                    affected_field=_find_field_for_match(top_word),
                    matched_text=top_word,
                    short_explanation=f"The word '{top_word}' is repeated {top_count} times, which may look like keyword stuffing.",
                    reason="Repetitive keywords can trigger spam filters on short-form feeds.",
                    suggested_remediation="Write natural sentences and vary phrasing instead of repeating keywords.",
                    confidence="medium",
                    is_uncertain_risk=False,
                )
            )

    # 4. Sensational / virality claims
    virality_match = _VIRALITY_OR_CLICKBAIT_RE.search(combined_text)
    if virality_match:
        phrase = virality_match.group(0)
        issues.append(
            _make_issue(
                rule_id="YT_MISLEADING_METADATA" if platform == "youtube" else "SENSATIONAL_PHRASING",
                code="MISLEADING_OR_SENSATIONAL_CLAIM",
                category="accuracy",
                severity="needs_review",
                platform=plat_typed,
                affected_field=_find_field_for_match(phrase),
                matched_text=phrase,
                short_explanation=f"Sensational or virality-guarantee phrasing detected: '{phrase}'.",
                reason="Exaggerated promises that are not demonstrated in the clip can be flagged as misleading metadata.",
                suggested_remediation="Replace exaggerated claims with a grounded summary of what happens in the clip.",
                suggested_replacement=re.sub(re.escape(phrase), "", field_map.get(_find_field_for_match(phrase), "")).strip() or None,
                confidence="high",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    # 5. Endorsement / sponsorship claims
    endorsement_match = _ENDORSEMENT_RE.search(combined_text)
    if endorsement_match and not _ENDORSEMENT_RE.search(evidence_text):
        phrase = endorsement_match.group(0)
        rule_id = "IG_BRANDED_CONTENT_DISCLOSURE" if platform == "instagram" else "UNSUPPORTED_ENDORSEMENT_CLAIM"
        issues.append(
            _make_issue(
                rule_id=rule_id,
                code="UNSUPPORTED_ENDORSEMENT_CLAIM",
                category="accuracy",
                severity="needs_review",
                platform=plat_typed,
                affected_field=_find_field_for_match(phrase),
                matched_text=phrase,
                evidence_reference="Not found in clip transcript or scene evidence",
                short_explanation=f"Promotional or endorsement phrase '{phrase}' is not supported by clip evidence.",
                reason="Implied sponsorships or official partnerships require creator confirmation and platform Paid Partnership disclosure where applicable.",
                suggested_remediation="Remove the endorsement claim unless confirmed, or enable the platform's Paid Partnership label when publishing.",
                confidence="high",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    # 6. Quoted dialogue verification (unsupported vs contradicted)
    for quote_match in _QUOTED_SPEECH_RE.finditer(combined_text):
        quoted = quote_match.group(1).strip()
        if not evidence.transcript_segments:
            issues.append(
                _make_issue(
                    rule_id="EVIDENCE_UNVERIFIED_QUOTE",
                    code="UNVERIFIED_QUOTED_DIALOGUE",
                    category="accuracy",
                    severity="needs_review",
                    platform=plat_typed,
                    affected_field=_find_field_for_match(quoted),
                    matched_text=f'"{quoted}"',
                    evidence_reference="Clip transcript unavailable; cannot verify quoted speech",
                    short_explanation=f'Quoted text "{quoted}" cannot be verified because no clip transcript is available.',
                    reason="Absent transcript does not prove the quote was not spoken, so human verification is needed.",
                    suggested_remediation="Confirm the quote matches spoken dialogue or rephrase without quotation marks.",
                    confidence="uncertain",
                    human_review_recommended=True,
                    is_uncertain_risk=True,
                )
            )
            break
        elif quoted.lower() not in transcript_text.lower():
            issues.append(
                _make_issue(
                    rule_id="EVIDENCE_QUOTE_MISMATCH",
                    code="UNVERIFIED_QUOTED_DIALOGUE",
                    category="accuracy",
                    severity="needs_review",
                    platform=plat_typed,
                    affected_field=_find_field_for_match(quoted),
                    matched_text=f'"{quoted}"',
                    evidence_reference="Clip transcript segments do not contain this exact quote",
                    short_explanation=f'Quoted text "{quoted}" was not found verbatim in the clip transcript.',
                    reason="Misquoting dialogue can mislead viewers; verify whether transcription missed a word or edit the quote.",
                    suggested_remediation="Align the quote with the clip's actual dialogue or remove quotation marks.",
                    confidence="medium",
                    human_review_recommended=True,
                    is_uncertain_risk=True,
                )
            )
            break

    # 7. Numeric / statistic claims
    num_match = _NUMERIC_CLAIM_RE.search(combined_text)
    if num_match:
        num_str = num_match.group(0).strip()
        if num_str.lower() not in evidence_text:
            issues.append(
                _make_issue(
                    rule_id="EVIDENCE_UNSUPPORTED_NUMERIC_CLAIM",
                    code="UNSUPPORTED_NUMERIC_CLAIM",
                    category="accuracy",
                    severity="needs_review",
                    platform=plat_typed,
                    affected_field=_find_field_for_match(num_str),
                    matched_text=num_str,
                    evidence_reference="Numeric figure not found in clip transcript or scene evidence",
                    short_explanation=f"Numeric or statistical claim '{num_str}' is not supported by the clip evidence.",
                    reason="Unsupported statistics or monetary figures require creator verification (distinguished from confirmed falsehoods).",
                    suggested_remediation="Verify the figure against the clip or replace it with qualitative wording.",
                    confidence="medium",
                    human_review_recommended=True,
                    is_uncertain_risk=True,
                )
            )

    # 8. Unverified demonstration / tutorial claims when visuals/transcript lack support
    demo_match = _DEMO_CLAIM_RE.search(combined_text)
    if demo_match and not (evidence.transcript_segments or evidence.scene_descriptions):
        phrase = demo_match.group(0)
        issues.append(
            _make_issue(
                rule_id="EVIDENCE_UNSUPPORTED_DEMO_CLAIM",
                code="UNSUPPORTED_DEMONSTRATION_CLAIM",
                category="accuracy",
                severity="warning",
                platform=plat_typed,
                affected_field=_find_field_for_match(phrase),
                matched_text=phrase,
                evidence_reference="No clip transcript or visual scene observations available to confirm demonstration",
                short_explanation=f"Metadata promises '{phrase}', but clip analysis has no supporting transcript or visual observations.",
                reason="Promising a full tutorial or step-by-step guide when the clip only shows a brief excerpt can confuse viewers.",
                suggested_remediation="Verify that the exported clip actually demonstrates what the caption promises.",
                confidence="low",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    # 9. Sensitive content & PII (context-aware)
    hard_harm = _HARD_BLOCK_HARM_RE.search(combined_text)
    if hard_harm:
        phrase = hard_harm.group(0)
        issues.append(
            _make_issue(
                rule_id="SENSITIVE_DANGEROUS_INSTRUCTION",
                code="DANGEROUS_OR_HARMFUL_INSTRUCTION",
                category="sensitive_content",
                severity="blocked",
                platform=plat_typed,
                affected_field=_find_field_for_match(phrase),
                matched_text=phrase,
                short_explanation="Metadata contains explicit self-harm or dangerous weapon/explosive instruction phrasing.",
                reason="Application safety policy blocks publishing metadata containing explicit self-harm or dangerous-instruction phrasing.",
                suggested_remediation="Remove dangerous instructional phrasing before publishing.",
                confidence="high",
                human_review_recommended=True,
                is_uncertain_risk=False,
            )
        )
    else:
        sens_match = _SENSITIVE_TOPIC_RE.search(combined_text)
        if sens_match:
            phrase = sens_match.group(0)
            has_context = bool(_EDUCATIONAL_OR_REPORTING_CONTEXT_RE.search(combined_text)) or bool(
                _QUOTED_SPEECH_RE.search(combined_text)
            )
            issues.append(
                _make_issue(
                    rule_id="SENSITIVE_TOPIC_SIGNAL",
                    code="SENSITIVE_TOPIC_SIGNAL",
                    category="sensitive_content",
                    severity="needs_review",
                    platform=plat_typed,
                    affected_field=_find_field_for_match(phrase),
                    matched_text=phrase,
                    short_explanation=(
                        f"Sensitive topic term '{phrase}' detected in educational/quoted/reporting context."
                        if has_context
                        else f"Sensitive topic term '{phrase}' detected in metadata."
                    ),
                    reason=(
                        "Discussion, reporting, or quotation is not treated as endorsement, but platforms may still apply age or sensitivity review."
                        if has_context
                        else "Potentially sensitive wording may trigger platform moderation or age-gating; human review is recommended."
                    ),
                    suggested_remediation="Confirm accurate, non-harmful framing and add appropriate viewer context if needed.",
                    confidence="medium",
                    human_review_recommended=True,
                    is_uncertain_risk=True,
                )
            )

    scam_match = _SCAM_OR_MISLEADING_CLAIMS_RE.search(combined_text)
    if scam_match:
        phrase = scam_match.group(0)
        issues.append(
            _make_issue(
                rule_id="SENSITIVE_SCAM_OR_HEALTH_FINANCIAL",
                code="MISLEADING_HEALTH_OR_FINANCIAL_CLAIM",
                category="sensitive_content",
                severity="needs_review",
                platform=plat_typed,
                affected_field=_find_field_for_match(phrase),
                matched_text=phrase,
                short_explanation=f"Potentially deceptive financial or unverified health claim detected: '{phrase}'.",
                reason="Guaranteed financial returns or medical cure claims are frequently restricted by platform policies.",
                suggested_remediation="Remove unverified financial/medical guarantees or include accurate disclaimers.",
                confidence="high",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    pii_match = _PII_EMAIL_RE.search(combined_text) or _PII_PHONE_RE.search(combined_text) or _PII_SSN_RE.search(combined_text)
    if pii_match:
        raw_pii = pii_match.group(0)
        masked = raw_pii[:2] + "***" + raw_pii[-2:] if len(raw_pii) > 4 else "***"
        issues.append(
            _make_issue(
                rule_id="PRIVACY_PII_DETECTED",
                code="PRIVACY_PII_DETECTED",
                category="sensitive_content",
                severity="needs_review",
                platform=plat_typed,
                affected_field=_find_field_for_match(raw_pii),
                matched_text=masked,
                short_explanation=f"Possible personal contact or identity information ({masked}) detected in metadata.",
                reason="Publishing emails, phone numbers, or sensitive IDs in public captions can expose private data.",
                suggested_remediation="Remove personal contact details unless intentionally sharing a public business contact.",
                confidence="medium",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    # 10. Copyright & IP risk indicators (evidence + metadata, conservative & non-conclusive)
    if _COPYRIGHT_AUDIO_SIGNAL_RE.search(evidence_text) or _COPYRIGHT_AUDIO_SIGNAL_RE.search(combined_text):
        issues.append(
            _make_issue(
                rule_id="COPYRIGHT_AUDIO_UNRESOLVED",
                code="COPYRIGHT_AUDIO_SIGNAL",
                category="copyright",
                severity="warning",
                platform=plat_typed,
                affected_field="evidence",
                evidence_reference="Audio/music signal referenced in clip evidence or metadata",
                short_explanation="Clip or metadata references music/audio whose licensing status is unknown.",
                reason="ZEZEdit cannot determine copyright ownership or whether a platform will issue a copyright claim.",
                suggested_remediation="Confirm you hold rights or a platform license for any music in this clip before publishing.",
                confidence="uncertain",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    brand_match = _COPYRIGHT_BRAND_OR_REUSE_RE.search(evidence_text) or _COPYRIGHT_BRAND_OR_REUSE_RE.search(combined_text)
    if brand_match:
        rule_id = "FB_UNORIGINAL_CONTENT_SIGNAL" if platform == "facebook" else "COPYRIGHT_BRAND_OR_REUSE_SIGNAL"
        issues.append(
            _make_issue(
                rule_id=rule_id,
                code="COPYRIGHT_OR_REUSE_SIGNAL",
                category="copyright",
                severity="needs_review",
                platform=plat_typed,
                affected_field="evidence",
                matched_text=brand_match.group(0),
                evidence_reference="Third-party watermark, brand, or repost wording detected",
                short_explanation=f"Possible third-party watermark, brand, or reuse indicator detected ('{brand_match.group(0)}').",
                reason="A detected logo or watermark does not prove infringement, but unoriginal or watermarked clips may have reduced reach.",
                suggested_remediation="Confirm you have permission to share this clip or that your edit adds original commentary.",
                confidence="uncertain",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    # 11. Missing clip evidence notice
    if evidence.missing_evidence:
        issues.append(
            _make_issue(
                rule_id="LIMITED_CLIP_EVIDENCE",
                code="LIMITED_CLIP_EVIDENCE",
                category="evidence",
                severity="warning",
                platform=plat_typed,
                affected_field="evidence",
                evidence_reference="; ".join(evidence.missing_evidence),
                short_explanation=f"Review ran with limited clip evidence: {'; '.join(evidence.missing_evidence)}.",
                reason="Missing transcript or scene data limits automated accuracy verification; it does not imply speech or context is absent.",
                suggested_remediation="Review the metadata against the exported video before publishing.",
                confidence="high",
                human_review_recommended=True,
                is_uncertain_risk=True,
            )
        )

    # 12. Optional bounded AI-assisted review (never overrides deterministic blocks)
    review_mode = "deterministic"
    if use_ai_review and base.status != "blocked" and not any(i.severity == "blocked" for i in issues):
        ai_issues, review_mode = _run_optional_ai_review(
            platform=platform,  # type: ignore[arg-type]
            metadata=metadata,
            evidence=evidence,
            settings=settings,
            http_client=http_client,
        )
        issues.extend(ai_issues)

    # 13. Aggregate final status & counts
    blocked_count = sum(1 for i in issues if i.severity == "blocked")
    needs_review_count = sum(1 for i in issues if i.severity == "needs_review")
    warning_count = sum(1 for i in issues if i.severity == "warning")

    if blocked_count > 0 or base.status == "blocked":
        final_status: ReviewStatus = "blocked"
        status_explanation = f"{blocked_count or len(base.errors)} deterministic blocking issue(s) must be resolved."
    elif needs_review_count > 0:
        final_status = "needs_review"
        status_explanation = f"{needs_review_count} item(s) require human judgment before publishing."
    elif warning_count > 0 or base.warnings:
        final_status = "warning"
        status_explanation = f"{warning_count or len(base.warnings)} advisory warning(s) detected."
    else:
        final_status = "passed"
        status_explanation = "No issues were detected by the checks performed."

    # Preserve valid acknowledgement only if metadata_hash has NOT changed
    ack_valid = (
        prior_validation is not None
        and prior_validation.acknowledged_by_user
        and prior_validation.acknowledged_metadata_hash == metadata_hash
    )

    return MetadataValidationResult(
        status=final_status,
        status_explanation=status_explanation,
        is_valid=(blocked_count == 0 and base.is_valid),
        character_counts=base.character_counts,
        character_limits=base.character_limits,
        warnings=base.warnings,
        errors=base.errors,
        risk_issues=issues,
        warning_count=warning_count,
        needs_review_count=needs_review_count,
        blocked_count=blocked_count,
        policy_config_version=POLICY_CONFIG_VERSION,
        metadata_hash=metadata_hash,
        evidence_hash=evidence_hash,
        review_cache_key=cache_key,
        review_mode=review_mode,
        cached=False,
        reviewed_at=datetime.now(timezone.utc).isoformat(),
        acknowledged_by_user=ack_valid,
        acknowledged_at=prior_validation.acknowledged_at if ack_valid and prior_validation else None,
        acknowledged_metadata_hash=metadata_hash if ack_valid else None,
        disclaimer=REVIEW_DISCLAIMER,
    )


def build_platform_review_contract(
    *,
    platform: MetadataPlatform,
    current_metadata: Optional[Dict[str, Any]],
    current_evidence: ClipEvidenceBundle,
    validation: Optional[MetadataValidationResult],
) -> PlatformReviewContract:
    """Build reusable Stage 6 publishing readiness contract for a platform draft."""
    if current_metadata is None or validation is None:
        return PlatformReviewContract(
            platform=platform,
            review_exists=False,
            status="needs_review",
            is_stale=True,
            blocking_reasons=["No metadata draft or review exists for this platform yet."],
            disclaimer=REVIEW_DISCLAIMER,
        )

    current_meta_hash = compute_metadata_hash(platform, current_metadata)
    current_ev_hash = compute_evidence_hash(current_evidence)
    is_stale = (
        validation.metadata_hash != current_meta_hash
        or validation.evidence_hash != current_ev_hash
        or validation.policy_config_version != POLICY_CONFIG_VERSION
    )
    ack_valid = bool(
        validation.acknowledged_by_user
        and validation.acknowledged_metadata_hash == current_meta_hash
        and not is_stale
    )
    blocking_reasons = [
        i.short_explanation for i in validation.risk_issues if i.severity == "blocked"
    ]
    return PlatformReviewContract(
        platform=platform,
        review_exists=True,
        status=validation.status,
        reviewed_metadata_hash=validation.metadata_hash,
        current_metadata_hash=current_meta_hash,
        reviewed_evidence_hash=validation.evidence_hash,
        current_evidence_hash=current_ev_hash,
        is_stale=is_stale,
        unresolved_warnings_count=validation.warning_count,
        needs_review_count=validation.needs_review_count,
        has_blocking_issues=bool(validation.blocked_count > 0 or not validation.is_valid),
        user_acknowledged=validation.acknowledged_by_user,
        acknowledgement_valid=ack_valid,
        blocking_reasons=blocking_reasons,
        disclaimer=REVIEW_DISCLAIMER,
    )
