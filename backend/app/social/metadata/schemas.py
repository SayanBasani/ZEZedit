"""Pydantic schemas for Stage 4 AI Social Metadata Assistant and Stage 5 Risk Review."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

MetadataPlatform = Literal["youtube", "instagram", "facebook"]
ReviewStatus = Literal["passed", "warning", "needs_review", "blocked"]
IssueCategory = Literal[
    "technical",
    "accuracy",
    "hashtags",
    "sensitive_content",
    "copyright",
    "platform_policy",
    "evidence",
]
RuleSourceType = Literal[
    "technical_requirement",
    "published_policy",
    "advisory_best_practice",
    "internal_heuristic",
]
ConfidenceLevel = Literal["high", "medium", "low", "uncertain"]

REVIEW_DISCLAIMER = (
    "Risk review is informational only and does not constitute legal advice, "
    "copyright clearance, monetization eligibility, or guaranteed platform policy compliance."
)


ParentRelationshipStatus = Literal["verified", "user_confirmed", "unknown", "unavailable"]


class TagCandidateDetail(BaseModel):
    text: str
    category: str
    source: str
    relevance_score: float
    confidence: ConfidenceLevel = "medium"
    reason: str
    is_spelling_variant: bool = False
    included: bool = True


class MetadataQualityIndicators(BaseModel):
    """Transparent, measurable metadata quality indicators (never a ranking/virality prediction)."""

    content_grounding: float = 0.0
    entity_accuracy: float = 0.0
    title_relevance: float = 0.0
    description_factuality: float = 0.0
    tag_relevance: float = 0.0
    language_consistency: float = 0.0
    parent_confidence: float = 0.0
    api_validity: float = 0.0
    overall_score: float = 0.0
    missing_context: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Quality indicators reflect evidence grounding and API validity only; "
        "they do not predict YouTube search ranking, views, or virality."
    )


class ClipEvidenceBundle(BaseModel):
    """Clip-scoped factual evidence extracted from cached ZEZEdit analysis records."""

    export_id: str
    project_id: str
    media_asset_id: str
    candidate_id: Optional[str] = None
    clip_start_time: float = 0.0
    clip_end_time: float = 0.0
    duration_seconds: float = 0.0
    aspect_ratio: str = "9:16"
    export_title: str = ""
    candidate_title: Optional[str] = None
    candidate_description: Optional[str] = None
    highlight_reason: Optional[str] = None
    language: Optional[str] = None
    spoken_language: Optional[str] = None
    spoken_language_confidence: ConfidenceLevel = "uncertain"
    is_short: bool = True
    project_name: Optional[str] = None
    source_media_filename: Optional[str] = None
    source_media_duration: Optional[float] = None
    parent_relationship_status: ParentRelationshipStatus = "unavailable"
    parent_video_title: Optional[str] = None
    parent_video_url: Optional[str] = None
    parent_topic_terms: List[str] = Field(default_factory=list)
    parent_entities: List[str] = Field(default_factory=list)
    parent_relationship_reason: Optional[str] = None
    transcript_segments: List[Dict[str, Any]] = Field(default_factory=list)
    scene_descriptions: List[Dict[str, Any]] = Field(default_factory=list)
    detected_entities: List[str] = Field(default_factory=list)
    thumbnail_ref: Optional[str] = None
    missing_evidence: List[str] = Field(default_factory=list)
    evidence_summary: Optional[str] = None


class MetadataVariant(BaseModel):
    variant_id: str  # recommended | alt_1 | alt_2
    style_label: str
    distinction_note: Optional[str] = None
    metadata: Dict[str, Any]


class RiskReviewIssue(BaseModel):
    """Explainable, structured risk-review finding (Stage 5)."""

    issue_id: str = ""
    rule_id: str = ""
    code: str
    category: IssueCategory = "platform_policy"
    severity: ReviewStatus
    status: ReviewStatus = "warning"
    platform: Optional[MetadataPlatform] = None
    affected_field: Optional[str] = None
    matched_text: Optional[str] = None
    evidence_reference: Optional[str] = None
    message: str
    short_explanation: str = ""
    reason: str = ""
    suggestion: Optional[str] = None
    suggested_remediation: Optional[str] = None
    suggested_replacement: Optional[str] = None
    confidence: ConfidenceLevel = "medium"
    human_review_recommended: bool = False
    is_uncertain_risk: bool = True
    rule_source_type: RuleSourceType = "internal_heuristic"
    source_url: Optional[str] = None
    verified_date: Optional[str] = None


class MetadataValidationResult(BaseModel):
    status: ReviewStatus = "passed"
    status_explanation: str = "No issues were detected by the checks performed."
    is_valid: bool = True
    character_counts: Dict[str, int] = Field(default_factory=dict)
    character_limits: Dict[str, int] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    risk_issues: List[RiskReviewIssue] = Field(default_factory=list)
    warning_count: int = 0
    needs_review_count: int = 0
    blocked_count: int = 0
    policy_config_version: str = "2026-11-25.1"
    metadata_hash: str = ""
    evidence_hash: str = ""
    review_cache_key: str = ""
    review_mode: str = "deterministic"
    cached: bool = False
    reviewed_at: Optional[str] = None
    acknowledged_by_user: bool = False
    acknowledged_at: Optional[str] = None
    acknowledged_metadata_hash: Optional[str] = None
    disclaimer: str = REVIEW_DISCLAIMER


class MetadataGenerateRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    export_id: str = Field(..., min_length=1)
    platforms: List[MetadataPlatform] = Field(default_factory=lambda: ["youtube", "instagram", "facebook"])
    topic: Optional[str] = Field(None, max_length=300)
    tone: Optional[str] = Field(None, max_length=100)
    audience: Optional[str] = Field(None, max_length=150)
    publishing_context: Optional[str] = Field(None, max_length=500)
    metadata_language: Optional[str] = Field(None, max_length=16)
    parent_video_title: Optional[str] = Field(None, max_length=200)
    parent_video_url: Optional[str] = Field(None, max_length=500)
    locked_fields: List[str] = Field(default_factory=list)
    force_overwrite: bool = False


class MetadataDraftUpdateRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    metadata: Dict[str, Any]
    locked_fields: Optional[List[str]] = None


class MetadataSelectVariantRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    variant_id: Literal["recommended", "alt_1", "alt_2", "alt_3"]


class MetadataRegenerateRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    field_name: Optional[str] = Field(None, max_length=60)
    topic: Optional[str] = Field(None, max_length=300)
    tone: Optional[str] = Field(None, max_length=100)
    audience: Optional[str] = Field(None, max_length=150)
    publishing_context: Optional[str] = Field(None, max_length=500)
    metadata_language: Optional[str] = Field(None, max_length=16)
    parent_video_title: Optional[str] = Field(None, max_length=200)
    parent_video_url: Optional[str] = Field(None, max_length=500)
    locked_fields: List[str] = Field(default_factory=list)
    force_overwrite: bool = False


class MetadataReviewRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    run_ai_review: bool = False
    force_refresh: bool = False


class MetadataAcknowledgeRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    acknowledged: bool = True


class PlatformReviewContract(BaseModel):
    """Reusable contract for future Stage 6 publishing readiness checks."""

    platform: MetadataPlatform
    review_exists: bool
    status: ReviewStatus
    reviewed_metadata_hash: str = ""
    current_metadata_hash: str = ""
    reviewed_evidence_hash: str = ""
    current_evidence_hash: str = ""
    is_stale: bool = False
    unresolved_warnings_count: int = 0
    needs_review_count: int = 0
    has_blocking_issues: bool = False
    user_acknowledged: bool = False
    acknowledgement_valid: bool = False
    blocking_reasons: List[str] = Field(default_factory=list)
    disclaimer: str = REVIEW_DISCLAIMER


class ExportReviewContractResponse(BaseModel):
    export_id: str
    project_id: str
    overall_status: ReviewStatus
    any_blocked: bool
    any_needs_review: bool
    any_stale: bool
    platforms: List[PlatformReviewContract] = Field(default_factory=list)
    disclaimer: str = REVIEW_DISCLAIMER


class SocialMetadataDraftResponse(BaseModel):
    id: str
    project_id: str
    export_id: str
    platform: MetadataPlatform
    recommended: Dict[str, Any]
    alternatives: List[MetadataVariant] = Field(default_factory=list)
    current: Dict[str, Any]
    active_variant_id: str
    is_user_edited: bool
    provider_name: Optional[str] = None
    model_name: Optional[str] = None
    generation_mode: str
    generation_latency_ms: Optional[float] = None
    locked_fields: List[str] = Field(default_factory=list)
    quality_indicators: Optional[MetadataQualityIndicators] = None
    tag_details: List[TagCandidateDetail] = Field(default_factory=list)
    evidence: ClipEvidenceBundle
    validation: MetadataValidationResult
    grounding_summary: Optional[str] = None
    created_at: str
    updated_at: str


# --- Phase 10: Unified Canonical Metadata, Inheritance & Bulk Operations ---


class SharedMetadataContext(BaseModel):
    """Canonical shared metadata stored once per export and inherited across platforms."""

    topic: str = ""
    main_subject: str = ""
    creator_identity: str = ""
    source_video_title: str = ""
    source_video_url: str = ""
    clip_context: str = ""
    key_entities: List[str] = Field(default_factory=list)
    language: str = "en"
    content_category: str = ""
    audience_intent: str = ""
    keywords: List[str] = Field(default_factory=list)
    general_description_context: str = ""
    publishing_context: str = ""


class LineageMetadataInfo(BaseModel):
    """Phase 9 asset lineage metadata without claiming blocked/fake AI execution."""

    is_derived_output: bool = False
    original_source_asset_id: Optional[str] = None
    original_source_filename: Optional[str] = None
    pipeline_id: Optional[str] = None
    pipeline_order: Optional[str] = None
    stylizer_applied: bool = False
    voice_applied: bool = False
    note: Optional[str] = None


class SharedMetadataUpdateRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    shared: SharedMetadataContext


class UnifiedMetadataBundleResponse(BaseModel):
    project_id: str
    export_id: str
    shared: SharedMetadataContext
    lineage: LineageMetadataInfo
    platforms: Dict[str, SocialMetadataDraftResponse] = Field(default_factory=dict)
    field_provenance: Dict[str, Dict[str, Literal["generated", "inherited", "manual"]]] = Field(
        default_factory=dict
    )
    quality: Dict[str, Any] = Field(default_factory=dict)


class BulkMetadataTarget(BaseModel):
    project_id: str = Field(..., min_length=1)
    export_id: str = Field(..., min_length=1)


class BulkMetadataGenerateRequest(BaseModel):
    items: List[BulkMetadataTarget] = Field(..., min_length=1)
    platforms: List[MetadataPlatform] = Field(default_factory=lambda: ["youtube", "facebook", "instagram"])
    topic: Optional[str] = Field(None, max_length=300)
    tone: Optional[str] = Field(None, max_length=100)
    audience: Optional[str] = Field(None, max_length=150)
    publishing_context: Optional[str] = Field(None, max_length=500)
    metadata_language: Optional[str] = Field(None, max_length=16)
    force_overwrite: bool = False


class BulkMetadataGenerateItemResult(BaseModel):
    project_id: str
    export_id: str
    success: bool
    error_message: Optional[str] = None
    drafts: Dict[str, SocialMetadataDraftResponse] = Field(default_factory=dict)
    quality: Dict[str, Any] = Field(default_factory=dict)
    field_statuses: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class BulkMetadataGenerateResponse(BaseModel):
    total: int
    succeeded: int
    failed: int
    results: List[BulkMetadataGenerateItemResult] = Field(default_factory=list)


class BulkValidateItemInput(BaseModel):
    export_id: str
    platform: MetadataPlatform
    metadata: Dict[str, Any]


class BulkValidateRequest(BaseModel):
    items: List[BulkValidateItemInput] = Field(..., min_length=1)


class BulkValidateResponse(BaseModel):
    overall_status: Literal["ready", "warning", "needs_edit", "invalid"]
    results: List[Dict[str, Any]] = Field(default_factory=list)


# --- Phase 16: Independent Per-Field Metadata Generation Contract ---

MetadataFieldName = Literal["title", "description", "tags", "thumbnail"]
MetadataFieldStatus = Literal[
    "not_requested",
    "pending",
    "generating",
    "generated",
    "needs_review",
    "failed",
    "manual",
]


class FieldGenerationResult(BaseModel):
    field: MetadataFieldName
    status: MetadataFieldStatus
    value: Any = None
    provenance: Literal["generated", "inherited", "manual", "extracted_frame"] = "generated"
    source_kind: Optional[str] = None
    error_message: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)


class IndependentFieldsGenerateRequest(BaseModel):
    project_id: str = Field(..., min_length=1)
    export_id: str = Field(..., min_length=1)
    platform: MetadataPlatform = "youtube"
    requested_fields: List[MetadataFieldName] = Field(
        default_factory=lambda: ["title", "description", "tags", "thumbnail"]
    )
    topic: Optional[str] = Field(None, max_length=300)
    tone: Optional[str] = Field(None, max_length=100)
    audience: Optional[str] = Field(None, max_length=150)
    publishing_context: Optional[str] = Field(None, max_length=500)
    metadata_language: Optional[str] = Field(None, max_length=16)
    manual_values: Dict[str, Any] = Field(default_factory=dict)
    locked_fields: List[str] = Field(default_factory=list)
    overwrite_manual: bool = False


class IndependentFieldsGenerateResponse(BaseModel):
    project_id: str
    export_id: str
    platform: MetadataPlatform
    overall_ready: bool
    fields: Dict[str, FieldGenerationResult] = Field(default_factory=dict)
    missing_context_notes: List[str] = Field(default_factory=list)
    draft: Optional[SocialMetadataDraftResponse] = None
