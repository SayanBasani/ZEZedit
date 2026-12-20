"""Phase 10 Unified Metadata Quality Diagnostics (never a virality/ranking prediction)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.social.metadata.schemas import ClipEvidenceBundle
from app.social.metadata.validators import (
    PLATFORM_API_FIELDS,
    compute_youtube_tags_serialized_length,
    validate_platform_metadata,
)

UnifiedQualityStatus = Literal["ready", "warning", "needs_edit", "invalid"]


class QualityIssue(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"]
    field: Optional[str] = None
    message: str


class UnifiedQualityDiagnostics(BaseModel):
    platform: str
    status: UnifiedQualityStatus = "ready"
    issues: List[QualityIssue] = Field(default_factory=list)
    character_counts: Dict[str, int] = Field(default_factory=dict)
    character_limits: Dict[str, int] = Field(default_factory=dict)
    insufficient_evidence: bool = False
    disclaimer: str = (
        "Quality diagnostics check API limits, formatting, and evidence grounding only; "
        "they do not predict search ranking, views, or virality."
    )


def evaluate_platform_quality(
    *,
    platform: str,
    metadata: Dict[str, Any],
    evidence: Optional[ClipEvidenceBundle] = None,
    duplicate_descriptions: Optional[set[str]] = None,
) -> UnifiedQualityDiagnostics:
    """Evaluate a single platform metadata payload for API compliance, completeness, and evidence."""
    val = validate_platform_metadata(platform, metadata)
    issues: List[QualityIssue] = []

    for err in val.errors:
        issues.append(QualityIssue(code="API_VALIDATION_ERROR", severity="error", message=err))
    for warn in val.warnings:
        issues.append(QualityIssue(code="EDITORIAL_WARNING", severity="warning", message=warn))

    # Check platform-incompatible fields
    allowed = PLATFORM_API_FIELDS.get(platform)
    if allowed is not None:
        for k in metadata.keys():
            if k not in allowed:
                issues.append(
                    QualityIssue(
                        code="INCOMPATIBLE_PLATFORM_FIELD",
                        severity="warning",
                        field=k,
                        message=f"Field '{k}' is not used by {platform} API and will be stripped on submission.",
                    )
                )

    # Check empty description / caption
    if platform == "youtube":
        desc = str(metadata.get("description") or "").strip()
        if not desc:
            issues.append(
                QualityIssue(
                    code="EMPTY_DESCRIPTION",
                    severity="warning",
                    field="description",
                    message="YouTube description is empty; add clip context or summary.",
                )
            )
        tags = metadata.get("tags") or []
        if isinstance(tags, list):
            lowers = [str(t).strip().lower() for t in tags if str(t).strip()]
            if len(lowers) != len(set(lowers)):
                issues.append(
                    QualityIssue(
                        code="DUPLICATE_TAGS",
                        severity="warning",
                        field="tags",
                        message="Repeated tags detected in YouTube tags list.",
                    )
                )
            if compute_youtube_tags_serialized_length(lowers) > 500:
                issues.append(
                    QualityIssue(
                        code="YOUTUBE_TAGS_OVER_500",
                        severity="error",
                        field="tags",
                        message="Serialized YouTube tags exceed the 500-character API limit.",
                    )
                )
        if duplicate_descriptions and desc and desc.lower() in duplicate_descriptions:
            issues.append(
                QualityIssue(
                    code="DUPLICATE_DESCRIPTION_ACROSS_CLIPS",
                    severity="warning",
                    field="description",
                    message="Description matches another selected clip; customize per-clip context.",
                )
            )
    elif platform in ("facebook", "instagram"):
        body_key = "caption" if platform == "instagram" else "description"
        body = str(metadata.get(body_key) or "").strip()
        if duplicate_descriptions and body and body.lower() in duplicate_descriptions:
            issues.append(
                QualityIssue(
                    code="DUPLICATE_DESCRIPTION_ACROSS_CLIPS",
                    severity="warning",
                    field=body_key,
                    message=f"{platform.title()} {body_key} matches another selected clip.",
                )
            )

    insufficient_evidence = False
    if evidence and not evidence.transcript_segments and not evidence.scene_descriptions:
        insufficient_evidence = True
        issues.append(
            QualityIssue(
                code="INSUFFICIENT_EVIDENCE",
                severity="warning",
                message="Generated with limited evidence (no transcript or scene observations for this clip).",
            )
        )

    has_error = any(i.severity == "error" for i in issues)
    has_needs_edit = any(i.code in ("EMPTY_DESCRIPTION", "INSUFFICIENT_EVIDENCE") for i in issues)
    has_warning = any(i.severity == "warning" for i in issues)

    if has_error:
        status: UnifiedQualityStatus = "invalid"
    elif has_needs_edit:
        status = "needs_edit"
    elif has_warning:
        status = "warning"
    else:
        status = "ready"

    return UnifiedQualityDiagnostics(
        platform=platform,
        status=status,
        issues=issues,
        character_counts=val.character_counts,
        character_limits=val.character_limits,
        insufficient_evidence=insufficient_evidence,
    )
