"""Domain orchestration service for Stage 4 AI Social Metadata Assistant."""

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.config import is_social_publishing_enabled, SocialSubsystemDisabledError
from app.social.metadata.generator import EvidenceExtractor, MetadataGenerator
from app.social.metadata.policy_review import (
    build_platform_review_contract,
    compute_metadata_hash,
    review_metadata_against_evidence,
)
from app.social.metadata.repository import SocialMetadataRepository
from app.social.metadata.schemas import (
    REVIEW_DISCLAIMER,
    BulkMetadataGenerateItemResult,
    BulkMetadataGenerateRequest,
    BulkMetadataGenerateResponse,
    BulkValidateRequest,
    BulkValidateResponse,
    ClipEvidenceBundle,
    ExportReviewContractResponse,
    FieldGenerationResult,
    IndependentFieldsGenerateRequest,
    IndependentFieldsGenerateResponse,
    LineageMetadataInfo,
    MetadataAcknowledgeRequest,
    MetadataDraftUpdateRequest,
    MetadataGenerateRequest,
    MetadataPlatform,
    MetadataRegenerateRequest,
    MetadataSelectVariantRequest,
    PlatformReviewContract,
    ReviewStatus,
    SharedMetadataContext,
    SharedMetadataUpdateRequest,
    SocialMetadataDraftResponse,
    UnifiedMetadataBundleResponse,
)
from app.social.metadata.quality import evaluate_platform_quality
from app.social.metadata.seo_engine import score_metadata_quality
from app.social.metadata.validators import strip_incompatible_platform_fields

SUPPORTED_METADATA_PLATFORMS = ("youtube", "instagram", "facebook")


class SocialMetadataService:
    """Manages clip-grounded metadata generation, editing, regeneration, and risk review."""

    def __init__(
        self,
        settings: Settings,
        db_path: Path,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.settings = settings
        self.db_path = db_path
        self.extractor = EvidenceExtractor(db_path)
        self.generator = MetadataGenerator(settings, http_client=http_client)
        self.repo = SocialMetadataRepository(db_path)

    def _require_enabled(self) -> None:
        if not is_social_publishing_enabled(self.settings):
            raise SocialSubsystemDisabledError()

    def _verify_export_relationship(self, project_id: str, export_id: str) -> None:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT id FROM exports WHERE id = ? AND project_id = ?",
                (export_id, project_id),
            ).fetchone()
        if not row:
            raise NotFoundError(f"Export '{export_id}' does not belong to project '{project_id}'.")

    @staticmethod
    def _apply_parent_override(
        evidence: ClipEvidenceBundle,
        parent_video_title: Optional[str],
        parent_video_url: Optional[str],
    ) -> ClipEvidenceBundle:
        from urllib.parse import urlparse

        title_clean = (parent_video_title or "").strip()
        raw_url = (parent_video_url or "").strip()
        url_clean: Optional[str] = None
        if raw_url:
            parsed = urlparse(raw_url)
            if parsed.scheme in ("http", "https") and parsed.netloc:
                url_clean = raw_url
        if not title_clean:
            return evidence
        updated = evidence.model_copy(deep=True)
        if updated.parent_relationship_status in ("unavailable", "unknown"):
            updated.parent_relationship_status = "user_confirmed"
            updated.parent_relationship_reason = "User-confirmed original/parent video title."
        updated.parent_video_title = title_clean
        if url_clean:
            updated.parent_video_url = url_clean
        elif raw_url:
            # Invalid URL must never be emitted into descriptions
            updated.parent_video_url = None
        if title_clean not in updated.parent_topic_terms:
            updated.parent_topic_terms = [title_clean, *updated.parent_topic_terms][:5]
        return updated

    def generate_metadata(
        self,
        req: MetadataGenerateRequest,
        *,
        owner_key: str = "default",
    ) -> List[SocialMetadataDraftResponse]:
        self._require_enabled()
        self._verify_export_relationship(req.project_id, req.export_id)
        evidence = self._apply_parent_override(
            self.extractor.extract(req.project_id, req.export_id),
            req.parent_video_title,
            req.parent_video_url,
        )

        results: List[SocialMetadataDraftResponse] = []
        for plat in dict.fromkeys(req.platforms):
            existing = self.repo.get_draft(owner_key=owner_key, export_id=req.export_id, platform=plat)
            if existing and existing.is_user_edited and not req.force_overwrite:
                # Preserve user-edited draft unless explicit overwrite is requested
                results.append(existing)
                continue

            locked = list(dict.fromkeys([*(existing.locked_fields if existing else []), *(req.locked_fields or [])]))
            t0 = time.perf_counter()
            rec, alts, mode, provider_name, model_name = self.generator.generate_for_platform(
                platform=plat,
                evidence=evidence,
                topic=req.topic,
                tone=req.tone,
                audience=req.audience,
                publishing_context=req.publishing_context,
                metadata_language=req.metadata_language,
            )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            current_payload = dict(rec)
            if existing and locked:
                for lf in locked:
                    if lf in existing.current:
                        current_payload[lf] = existing.current[lf]

            validation = review_metadata_against_evidence(plat, current_payload, evidence)
            tag_details = list(self.generator._last_tag_details) if plat == "youtube" else []
            lang_used = req.metadata_language or current_payload.get("default_language") or evidence.spoken_language or "en"
            quality = (
                score_metadata_quality(
                    evidence=evidence,
                    metadata=current_payload,
                    validation=validation,
                    metadata_language=lang_used,
                    tag_details=tag_details,
                )
                if plat == "youtube"
                else None
            )
            draft = self.repo.upsert_draft(
                owner_key=owner_key,
                project_id=req.project_id,
                export_id=req.export_id,
                platform=plat,
                recommended=rec,
                alternatives=alts,
                current=current_payload,
                active_variant_id="recommended",
                is_user_edited=False,
                provider_name=provider_name,
                model_name=model_name,
                generation_mode=mode,
                evidence=evidence,
                validation=validation,
                locked_fields=locked,
                quality_indicators=quality,
                tag_details=tag_details,
                generation_latency_ms=latency_ms,
            )
            results.append(draft)
        return results

    def list_drafts(
        self,
        export_id: str,
        *,
        owner_key: str = "default",
    ) -> List[SocialMetadataDraftResponse]:
        self._require_enabled()
        return self.repo.list_drafts_for_export(owner_key=owner_key, export_id=export_id)

    def update_draft(
        self,
        export_id: str,
        platform: str,
        req: MetadataDraftUpdateRequest,
        *,
        owner_key: str = "default",
    ) -> SocialMetadataDraftResponse:
        self._require_enabled()
        if platform not in SUPPORTED_METADATA_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")
        self._verify_export_relationship(req.project_id, export_id)
        existing = self.repo.get_draft(owner_key=owner_key, export_id=export_id, platform=platform)
        if not existing:
            raise NotFoundError(f"No metadata draft found for export '{export_id}' on '{platform}'.")

        evidence = self.extractor.extract(req.project_id, export_id)
        merged = {**existing.current, **req.metadata}
        validation = review_metadata_against_evidence(platform, merged, evidence)
        locked = req.locked_fields if req.locked_fields is not None else existing.locked_fields
        quality = (
            score_metadata_quality(
                evidence=evidence,
                metadata=merged,
                validation=validation,
                metadata_language=str(merged.get("default_language") or evidence.spoken_language or "en"),
                tag_details=existing.tag_details,
            )
            if platform == "youtube"
            else existing.quality_indicators
        )

        return self.repo.upsert_draft(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=export_id,
            platform=platform,
            recommended=existing.recommended,
            alternatives=existing.alternatives,
            current=merged,
            active_variant_id="custom",
            is_user_edited=True,
            provider_name=existing.provider_name,
            model_name=existing.model_name,
            generation_mode=existing.generation_mode,
            evidence=evidence,
            validation=validation,
            locked_fields=locked,
            quality_indicators=quality,
            tag_details=existing.tag_details,
            generation_latency_ms=existing.generation_latency_ms,
        )

    def select_variant(
        self,
        export_id: str,
        platform: str,
        req: MetadataSelectVariantRequest,
        *,
        owner_key: str = "default",
    ) -> SocialMetadataDraftResponse:
        self._require_enabled()
        if platform not in SUPPORTED_METADATA_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")
        self._verify_export_relationship(req.project_id, export_id)
        existing = self.repo.get_draft(owner_key=owner_key, export_id=export_id, platform=platform)
        if not existing:
            raise NotFoundError(f"No metadata draft found for export '{export_id}' on '{platform}'.")

        chosen: Optional[Dict] = None
        if req.variant_id == "recommended":
            chosen = existing.recommended
        else:
            for alt in existing.alternatives:
                if alt.variant_id == req.variant_id:
                    chosen = alt.metadata
                    break
        if chosen is None:
            raise NotFoundError(f"Variant '{req.variant_id}' is not available on this draft.")

        evidence = self.extractor.extract(req.project_id, export_id)
        validation = review_metadata_against_evidence(platform, chosen, evidence)
        return self.repo.upsert_draft(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=export_id,
            platform=platform,
            recommended=existing.recommended,
            alternatives=existing.alternatives,
            current=chosen,
            active_variant_id=req.variant_id,
            is_user_edited=False,
            provider_name=existing.provider_name,
            model_name=existing.model_name,
            generation_mode=existing.generation_mode,
            evidence=evidence,
            validation=validation,
        )

    def regenerate(
        self,
        export_id: str,
        platform: str,
        req: MetadataRegenerateRequest,
        *,
        owner_key: str = "default",
    ) -> SocialMetadataDraftResponse:
        self._require_enabled()
        if platform not in SUPPORTED_METADATA_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")
        self._verify_export_relationship(req.project_id, export_id)
        existing = self.repo.get_draft(owner_key=owner_key, export_id=export_id, platform=platform)
        evidence = self._apply_parent_override(
            self.extractor.extract(req.project_id, export_id),
            req.parent_video_title,
            req.parent_video_url,
        )
        locked = list(dict.fromkeys([*(existing.locked_fields if existing else []), *(req.locked_fields or [])]))

        if req.field_name:
            if not existing:
                raise NotFoundError(f"No metadata draft found for '{platform}' to regenerate field '{req.field_name}'.")
            if req.field_name in locked:
                return existing
            t0 = time.perf_counter()
            updated_meta, mode = self.generator.regenerate_single_field(
                platform=platform,
                field_name=req.field_name,
                current_metadata=existing.current,
                evidence=evidence,
                topic=req.topic,
                tone=req.tone,
                audience=req.audience,
                publishing_context=req.publishing_context,
                metadata_language=req.metadata_language,
            )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            validation = review_metadata_against_evidence(platform, updated_meta, evidence)
            tag_details = list(self.generator._last_tag_details) if platform == "youtube" and req.field_name == "tags" else existing.tag_details
            quality = (
                score_metadata_quality(
                    evidence=evidence,
                    metadata=updated_meta,
                    validation=validation,
                    metadata_language=req.metadata_language or str(updated_meta.get("default_language") or "en"),
                    tag_details=tag_details,
                )
                if platform == "youtube"
                else existing.quality_indicators
            )
            return self.repo.upsert_draft(
                owner_key=owner_key,
                project_id=req.project_id,
                export_id=export_id,
                platform=platform,
                recommended=existing.recommended,
                alternatives=existing.alternatives,
                current=updated_meta,
                active_variant_id=existing.active_variant_id,
                is_user_edited=existing.is_user_edited,
                provider_name=existing.provider_name,
                model_name=existing.model_name,
                generation_mode=mode,
                evidence=evidence,
                validation=validation,
                locked_fields=locked,
                quality_indicators=quality,
                tag_details=tag_details,
                generation_latency_ms=latency_ms,
            )

        if existing and existing.is_user_edited and not req.force_overwrite:
            raise AppError(
                code="USER_EDITS_EXIST",
                message="This draft has manual user edits. Set force_overwrite=true to replace it.",
                status_code=409,
            )

        t0 = time.perf_counter()
        rec, alts, mode, provider_name, model_name = self.generator.generate_for_platform(
            platform=platform,
            evidence=evidence,
            topic=req.topic,
            tone=req.tone,
            audience=req.audience,
            publishing_context=req.publishing_context,
            metadata_language=req.metadata_language,
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        current_payload = dict(rec)
        if existing and locked:
            for lf in locked:
                if lf in existing.current:
                    current_payload[lf] = existing.current[lf]
        validation = review_metadata_against_evidence(platform, current_payload, evidence)
        tag_details = list(self.generator._last_tag_details) if platform == "youtube" else []
        quality = (
            score_metadata_quality(
                evidence=evidence,
                metadata=current_payload,
                validation=validation,
                metadata_language=req.metadata_language or str(current_payload.get("default_language") or "en"),
                tag_details=tag_details,
            )
            if platform == "youtube"
            else None
        )
        return self.repo.upsert_draft(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=export_id,
            platform=platform,
            recommended=rec,
            alternatives=alts,
            current=current_payload,
            active_variant_id="recommended",
            is_user_edited=False,
            provider_name=provider_name,
            model_name=model_name,
            generation_mode=mode,
            evidence=evidence,
            validation=validation,
            locked_fields=locked,
            quality_indicators=quality,
            tag_details=tag_details,
            generation_latency_ms=latency_ms,
        )

    def restore_recommended(
        self,
        export_id: str,
        platform: str,
        project_id: str,
        *,
        owner_key: str = "default",
    ) -> SocialMetadataDraftResponse:
        return self.select_variant(
            export_id,
            platform,
            MetadataSelectVariantRequest(project_id=project_id, variant_id="recommended"),
            owner_key=owner_key,
        )

    def review_draft(
        self,
        export_id: str,
        platform: str,
        project_id: str,
        *,
        run_ai_review: bool = False,
        force_refresh: bool = False,
        owner_key: str = "default",
    ) -> SocialMetadataDraftResponse:
        self._require_enabled()
        if platform not in SUPPORTED_METADATA_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")
        self._verify_export_relationship(project_id, export_id)
        existing = self.repo.get_draft(owner_key=owner_key, export_id=export_id, platform=platform)
        if not existing:
            raise NotFoundError(f"No metadata draft found for export '{export_id}' on '{platform}'.")
        evidence = self.extractor.extract(project_id, export_id)
        validation = review_metadata_against_evidence(
            platform,
            existing.current,
            evidence,
            settings=self.settings,
            http_client=self.generator.http_client,
            use_ai_review=run_ai_review,
            prior_validation=existing.validation,
            force_refresh=force_refresh,
        )
        return self.repo.upsert_draft(
            owner_key=owner_key,
            project_id=project_id,
            export_id=export_id,
            platform=platform,
            recommended=existing.recommended,
            alternatives=existing.alternatives,
            current=existing.current,
            active_variant_id=existing.active_variant_id,
            is_user_edited=existing.is_user_edited,
            provider_name=existing.provider_name,
            model_name=existing.model_name,
            generation_mode=existing.generation_mode,
            evidence=evidence,
            validation=validation,
        )

    def acknowledge_review(
        self,
        export_id: str,
        platform: str,
        req: MetadataAcknowledgeRequest,
        *,
        owner_key: str = "default",
    ) -> SocialMetadataDraftResponse:
        """Record or clear user acknowledgement for the current reviewed metadata version."""
        self._require_enabled()
        if platform not in SUPPORTED_METADATA_PLATFORMS:
            raise ValidationError(f"Unsupported platform '{platform}'.")
        self._verify_export_relationship(req.project_id, export_id)
        existing = self.repo.get_draft(owner_key=owner_key, export_id=export_id, platform=platform)
        if not existing:
            raise NotFoundError(f"No metadata draft found for export '{export_id}' on '{platform}'.")
        evidence = self.extractor.extract(req.project_id, export_id)
        current_hash = compute_metadata_hash(platform, existing.current)
        validation = existing.validation
        if validation.metadata_hash != current_hash:
            validation = review_metadata_against_evidence(
                platform,
                existing.current,
                evidence,
                settings=self.settings,
                http_client=self.generator.http_client,
            )
        updated_validation = validation.model_copy(
            update={
                "acknowledged_by_user": bool(req.acknowledged),
                "acknowledged_at": datetime.now(timezone.utc).isoformat() if req.acknowledged else None,
                "acknowledged_metadata_hash": current_hash if req.acknowledged else None,
            }
        )
        return self.repo.upsert_draft(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=export_id,
            platform=platform,
            recommended=existing.recommended,
            alternatives=existing.alternatives,
            current=existing.current,
            active_variant_id=existing.active_variant_id,
            is_user_edited=existing.is_user_edited,
            provider_name=existing.provider_name,
            model_name=existing.model_name,
            generation_mode=existing.generation_mode,
            evidence=evidence,
            validation=updated_validation,
        )

    def get_review_contract(
        self,
        export_id: str,
        project_id: str,
        *,
        platforms: Optional[List[MetadataPlatform]] = None,
        owner_key: str = "default",
    ) -> ExportReviewContractResponse:
        """Reusable backend contract for Stage 6 publishing readiness inspection."""
        self._require_enabled()
        self._verify_export_relationship(project_id, export_id)
        evidence = self.extractor.extract(project_id, export_id)
        target_platforms: List[MetadataPlatform] = platforms or list(SUPPORTED_METADATA_PLATFORMS)  # type: ignore[arg-type]

        contracts: List[PlatformReviewContract] = []
        for plat in target_platforms:
            draft = self.repo.get_draft(owner_key=owner_key, export_id=export_id, platform=plat)
            contracts.append(
                build_platform_review_contract(
                    platform=plat,
                    current_metadata=draft.current if draft else None,
                    current_evidence=evidence,
                    validation=draft.validation if draft else None,
                )
            )

        any_blocked = any(c.has_blocking_issues for c in contracts)
        any_needs_review = any(c.status == "needs_review" or c.needs_review_count > 0 for c in contracts)
        any_warning = any(c.status == "warning" or c.unresolved_warnings_count > 0 for c in contracts)
        any_stale = any(c.is_stale for c in contracts)

        overall: ReviewStatus = "passed"
        if any_blocked:
            overall = "blocked"
        elif any_needs_review:
            overall = "needs_review"
        elif any_warning:
            overall = "warning"

        return ExportReviewContractResponse(
            export_id=export_id,
            project_id=project_id,
            overall_status=overall,
            any_blocked=any_blocked,
            any_needs_review=any_needs_review,
            any_stale=any_stale,
            platforms=contracts,
            disclaimer=REVIEW_DISCLAIMER,
        )

    # --- Phase 10: Unified Canonical Metadata, Lineage Inheritance & Bulk Workflows ---

    def _extract_lineage_info(self, export_id: str) -> LineageMetadataInfo:
        """Inspect Phase 9 asset_lineage/production_pipelines without claiming blocked/fake AI."""
        with sqlite_session(self.db_path) as conn:
            exp = conn.execute("SELECT media_asset_id FROM exports WHERE id = ?", (export_id,)).fetchone()
            if not exp:
                return LineageMetadataInfo()
            media_asset_id = exp["media_asset_id"]
            try:
                lin = conn.execute(
                    "SELECT * FROM asset_lineage WHERE derived_export_id = ? OR derived_asset_id = ? ORDER BY created_at DESC LIMIT 1",
                    (export_id, media_asset_id),
                ).fetchone()
            except Exception:
                return LineageMetadataInfo()
            if not lin:
                return LineageMetadataInfo()
            src_row = conn.execute(
                "SELECT original_filename FROM media_assets WHERE id = ?",
                (lin["source_asset_id"],),
            ).fetchone()
            pipe_order = None
            stylizer_applied = False
            voice_applied = False
            if lin["pipeline_id"]:
                p_row = conn.execute(
                    "SELECT pipeline_order, stylizer_job_id, voice_job_id, status FROM production_pipelines WHERE id = ?",
                    (lin["pipeline_id"],),
                ).fetchone()
                if p_row and p_row["status"] == "completed":
                    pipe_order = p_row["pipeline_order"]
                    stylizer_applied = bool(p_row["stylizer_job_id"])
                    voice_applied = bool(p_row["voice_job_id"])
            return LineageMetadataInfo(
                is_derived_output=True,
                original_source_asset_id=lin["source_asset_id"],
                original_source_filename=src_row["original_filename"] if src_row else None,
                pipeline_id=lin["pipeline_id"],
                pipeline_order=pipe_order,
                stylizer_applied=stylizer_applied,
                voice_applied=voice_applied,
                note="Derived via Phase 9 Production Pipeline; original source context preserved separately.",
            )

    def get_unified_bundle(
        self,
        export_id: str,
        *,
        project_id: Optional[str] = None,
        owner_key: str = "default",
    ) -> UnifiedMetadataBundleResponse:
        self._require_enabled()
        with sqlite_session(self.db_path) as conn:
            exp = conn.execute("SELECT project_id FROM exports WHERE id = ?", (export_id,)).fetchone()
            if not exp:
                raise NotFoundError(f"Export '{export_id}' not found.")
            eff_project_id = project_id or exp["project_id"]
            if exp["project_id"] != eff_project_id:
                raise NotFoundError(f"Export '{export_id}' does not belong to project '{eff_project_id}'.")

        evidence = self.extractor.extract(eff_project_id, export_id)
        lineage = self._extract_lineage_info(export_id)
        saved_ctx = self.repo.get_shared_context(owner_key=owner_key, export_id=export_id)
        if saved_ctx and saved_ctx.get("shared"):
            shared = SharedMetadataContext(**saved_ctx["shared"])
        else:
            shared = SharedMetadataContext(
                topic=", ".join(evidence.parent_topic_terms[:2]),
                main_subject=evidence.detected_entities[0] if evidence.detected_entities else "",
                source_video_title=evidence.parent_video_title or "",
                source_video_url=evidence.parent_video_url or "",
                clip_context=evidence.candidate_description or evidence.export_title or "",
                key_entities=list(evidence.detected_entities[:5]),
                language=evidence.spoken_language or "en",
                keywords=list(evidence.parent_topic_terms[:6]),
            )

        drafts_list = self.repo.list_drafts_for_export(owner_key=owner_key, export_id=export_id)
        platforms_map = {d.platform: d for d in drafts_list}
        provenance: Dict[str, Dict[str, str]] = {}
        quality_map: Dict[str, Any] = {}
        for plat, d in platforms_map.items():
            prov: Dict[str, str] = {}
            for k in d.current.keys():
                if k in d.locked_fields or d.is_user_edited:
                    prov[k] = "manual"
                elif shared.source_video_title and k in ("description", "tags") and d.current.get(k):
                    prov[k] = "inherited"
                else:
                    prov[k] = "generated"
            provenance[plat] = prov  # type: ignore[assignment]
            quality_map[plat] = evaluate_platform_quality(
                platform=plat,
                metadata=strip_incompatible_platform_fields(plat, d.current),
                evidence=evidence,
            ).model_dump()

        return UnifiedMetadataBundleResponse(
            project_id=eff_project_id,
            export_id=export_id,
            shared=shared,
            lineage=lineage,
            platforms=platforms_map,
            field_provenance=provenance,  # type: ignore[arg-type]
            quality=quality_map,
        )

    def update_shared_context(
        self,
        export_id: str,
        req: SharedMetadataUpdateRequest,
        *,
        owner_key: str = "default",
    ) -> UnifiedMetadataBundleResponse:
        self._require_enabled()
        self._verify_export_relationship(req.project_id, export_id)
        lineage = self._extract_lineage_info(export_id)
        self.repo.upsert_shared_context(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=export_id,
            shared_dict=req.shared.model_dump(),
            lineage_dict=lineage.model_dump(),
        )
        return self.get_unified_bundle(export_id, project_id=req.project_id, owner_key=owner_key)

    def generate_bulk_metadata(
        self,
        req: BulkMetadataGenerateRequest,
        *,
        owner_key: str = "default",
    ) -> BulkMetadataGenerateResponse:
        """Generate metadata for multiple exports with partial-failure isolation and cross-clip quality checks."""
        self._require_enabled()
        results: List[BulkMetadataGenerateItemResult] = []
        succeeded = 0
        failed = 0

        for item in req.items:
            try:
                drafts = self.generate_metadata(
                    MetadataGenerateRequest(
                        project_id=item.project_id,
                        export_id=item.export_id,
                        platforms=req.platforms,
                        topic=req.topic,
                        tone=req.tone,
                        audience=req.audience,
                        publishing_context=req.publishing_context,
                        metadata_language=req.metadata_language,
                        force_overwrite=req.force_overwrite,
                    ),
                    owner_key=owner_key,
                )
                # Persist shared context snapshot if topic/context provided
                if req.topic or req.publishing_context:
                    bundle = self.get_unified_bundle(
                        item.export_id, project_id=item.project_id, owner_key=owner_key
                    )
                    updated_shared = bundle.shared.model_copy(
                        update={
                            "topic": req.topic or bundle.shared.topic,
                            "publishing_context": req.publishing_context or bundle.shared.publishing_context,
                            "language": req.metadata_language or bundle.shared.language,
                        }
                    )
                    self.repo.upsert_shared_context(
                        owner_key=owner_key,
                        project_id=item.project_id,
                        export_id=item.export_id,
                        shared_dict=updated_shared.model_dump(),
                        lineage_dict=bundle.lineage.model_dump(),
                    )
                drafts_map = {d.platform: d for d in drafts}
                qual_map = {
                    d.platform: evaluate_platform_quality(
                        platform=d.platform,
                        metadata=strip_incompatible_platform_fields(d.platform, d.current),
                        evidence=d.evidence,
                    ).model_dump()
                    for d in drafts
                }
                field_status_map: Dict[str, Dict[str, Any]] = {}
                for d in drafts:
                    cur = d.current or {}
                    locked_set = set(d.locked_fields or [])
                    fs: Dict[str, Any] = {}
                    title_val = str(cur.get("title") or "").strip()
                    desc_val = str(cur.get("description") or cur.get("caption") or "").strip()
                    tags_val = cur.get("tags") or []
                    thumb_val = cur.get("thumbnail_ref") or cur.get("cover_frame_ref") or d.evidence.thumbnail_ref
                    fs["title"] = {
                        "status": "manual" if "title" in locked_set else ("generated" if title_val else "failed"),
                        "error_message": None if title_val else "Title is empty.",
                    }
                    fs["description"] = {
                        "status": "manual" if "description" in locked_set else ("generated" if len(desc_val) >= 10 else "failed"),
                        "error_message": None if len(desc_val) >= 10 else "Description missing or too short.",
                    }
                    fs["tags"] = {
                        "status": "manual" if "tags" in locked_set else ("generated" if isinstance(tags_val, list) else "needs_review"),
                        "error_message": None,
                    }
                    fs["thumbnail"] = {
                        "status": "generated" if thumb_val else "needs_review",
                        "source_kind": "extracted_frame" if thumb_val else None,
                        "error_message": None if thumb_val else "No thumbnail frame available.",
                    }
                    field_status_map[d.platform] = fs

                results.append(
                    BulkMetadataGenerateItemResult(
                        project_id=item.project_id,
                        export_id=item.export_id,
                        success=True,
                        drafts=drafts_map,
                        quality=qual_map,
                        field_statuses=field_status_map,
                    )
                )
                succeeded += 1
            except Exception as exc:
                failed += 1
                results.append(
                    BulkMetadataGenerateItemResult(
                        project_id=item.project_id,
                        export_id=item.export_id,
                        success=False,
                        error_message=str(exc)[:300],
                    )
                )

        return BulkMetadataGenerateResponse(
            total=len(req.items),
            succeeded=succeeded,
            failed=failed,
            results=results,
        )

    def validate_bulk_metadata(self, req: BulkValidateRequest) -> BulkValidateResponse:
        self._require_enabled()
        seen_bodies: Dict[tuple[str, str], int] = {}
        for it in req.items:
            key = "caption" if it.platform == "instagram" else "description"
            body = str(it.metadata.get(key) or "").strip().lower()
            if body:
                seen_bodies[(it.platform, body)] = seen_bodies.get((it.platform, body), 0) + 1

        results: List[Dict[str, Any]] = []
        worst_rank = 0
        rank_map = {"ready": 0, "warning": 1, "needs_edit": 2, "invalid": 3}
        inv_rank = {0: "ready", 1: "warning", 2: "needs_edit", 3: "invalid"}

        for it in req.items:
            dup_set = {
                body
                for (plat, body), cnt in seen_bodies.items()
                if plat == it.platform and cnt > 1
            }
            diag = evaluate_platform_quality(
                platform=it.platform,
                metadata=it.metadata,
                duplicate_descriptions=dup_set,
            )
            worst_rank = max(worst_rank, rank_map.get(diag.status, 0))
            results.append({"export_id": it.export_id, **diag.model_dump()})

        return BulkValidateResponse(
            overall_status=inv_rank[worst_rank],  # type: ignore[arg-type]
            results=results,
        )

    def generate_fields(
        self,
        req: IndependentFieldsGenerateRequest,
        *,
        owner_key: str = "default",
    ) -> IndependentFieldsGenerateResponse:
        """Generate and validate requested metadata fields independently while preserving manual edits."""
        self._require_enabled()
        self._verify_export_relationship(req.project_id, req.export_id)
        evidence = self.extractor.extract(req.project_id, req.export_id)

        missing_notes: List[str] = []
        if not evidence.transcript_segments:
            missing_notes.append("No transcript segments available for this clip; grounded in title/context only.")
        if not evidence.scene_descriptions:
            missing_notes.append("No visual scene descriptions available; visual assumptions omitted.")

        existing = self.repo.get_draft(owner_key=owner_key, export_id=req.export_id, platform=req.platform)
        base_current = dict(existing.current) if existing else {}
        locked = set(req.locked_fields or (existing.locked_fields if existing else []))
        requested = set(req.requested_fields)

        # Call generator once for any non-manual fields needed
        rec: Dict[str, Any] = {}
        gen_error: Optional[str] = None
        provider_name = "deterministic"
        model_name = "grounded_seo_v2"
        mode = "deterministic_fallback"
        alts: List[Any] = []
        if requested - {"thumbnail"}:
            try:
                rec, alts, mode, provider_name, model_name = self.generator.generate_for_platform(
                    platform=req.platform,
                    evidence=evidence,
                    topic=req.topic,
                    tone=req.tone,
                    audience=req.audience,
                    publishing_context=req.publishing_context,
                    metadata_language=req.metadata_language,
                )
            except Exception as exc:
                gen_error = str(exc)[:240]

        fields_out: Dict[str, FieldGenerationResult] = {}
        merged = dict(base_current)

        def _is_protected(fname: str) -> bool:
            if req.overwrite_manual:
                return False
            return fname in locked or (fname in req.manual_values and str(req.manual_values.get(fname) or "").strip() != "")

        # 1. Title
        if "title" in requested:
            if _is_protected("title"):
                val = req.manual_values.get("title", base_current.get("title", ""))
                merged["title"] = val
                fields_out["title"] = FieldGenerationResult(
                    field="title", status="manual", value=val, provenance="manual"
                )
            elif gen_error and not rec.get("title"):
                fields_out["title"] = FieldGenerationResult(
                    field="title", status="failed", value=base_current.get("title", ""), error_message=gen_error
                )
            else:
                val = str(rec.get("title") or "").strip()
                if not val or len(val) > 100 or "<" in val or ">" in val:
                    fields_out["title"] = FieldGenerationResult(
                        field="title",
                        status="failed",
                        value=val,
                        error_message="Generated title is empty or violates YouTube limits (1..100 chars, no < or >).",
                    )
                else:
                    merged["title"] = val
                    fields_out["title"] = FieldGenerationResult(
                        field="title", status="generated", value=val, provenance="generated", warnings=missing_notes
                    )

        # 2. Description (strictly validated: empty/short is NEVER marked generated)
        if "description" in requested:
            if _is_protected("description"):
                val = req.manual_values.get("description", base_current.get("description", ""))
                merged["description"] = val
                fields_out["description"] = FieldGenerationResult(
                    field="description", status="manual", value=val, provenance="manual"
                )
            elif gen_error and not rec.get("description"):
                fields_out["description"] = FieldGenerationResult(
                    field="description",
                    status="failed",
                    value=base_current.get("description", ""),
                    error_message=gen_error,
                )
            else:
                val = str(rec.get("description") or "").strip()
                if len(val) < 10:
                    fields_out["description"] = FieldGenerationResult(
                        field="description",
                        status="failed",
                        value=val,
                        error_message="Description generation returned empty or insufficient text (<10 chars).",
                    )
                else:
                    merged["description"] = val
                    fields_out["description"] = FieldGenerationResult(
                        field="description", status="generated", value=val, provenance="generated", warnings=missing_notes
                    )

        # 3. Tags
        if "tags" in requested:
            if _is_protected("tags"):
                val = req.manual_values.get("tags", base_current.get("tags", []))
                merged["tags"] = val
                fields_out["tags"] = FieldGenerationResult(
                    field="tags", status="manual", value=val, provenance="manual"
                )
            elif gen_error and not rec.get("tags"):
                fields_out["tags"] = FieldGenerationResult(
                    field="tags", status="failed", value=base_current.get("tags", []), error_message=gen_error
                )
            else:
                val = rec.get("tags") or []
                merged["tags"] = val
                fields_out["tags"] = FieldGenerationResult(
                    field="tags",
                    status="generated" if val else "needs_review",
                    value=val,
                    provenance="generated",
                    warnings=[] if val else ["No tags generated."],
                )

        # 4. Thumbnail (extracted video frame)
        if "thumbnail" in requested:
            if _is_protected("thumbnail"):
                val = req.manual_values.get("thumbnail", base_current.get("thumbnail_ref"))
                merged["thumbnail_ref"] = val
                fields_out["thumbnail"] = FieldGenerationResult(
                    field="thumbnail", status="manual", value=val, provenance="manual"
                )
            else:
                thumb_ref = rec.get("thumbnail_ref") or evidence.thumbnail_ref
                if thumb_ref:
                    merged["thumbnail_ref"] = thumb_ref
                    fields_out["thumbnail"] = FieldGenerationResult(
                        field="thumbnail",
                        status="generated",
                        value=thumb_ref,
                        provenance="extracted_frame",
                        source_kind="extracted_frame",
                    )
                else:
                    fields_out["thumbnail"] = FieldGenerationResult(
                        field="thumbnail",
                        status="needs_review",
                        value=None,
                        provenance="extracted_frame",
                        source_kind="extracted_frame",
                        warnings=["No extracted frame thumbnail available for this export."],
                    )

        if "hashtags" in rec and "hashtags" not in merged:
            merged["hashtags"] = rec["hashtags"]

        validation = review_metadata_against_evidence(req.platform, merged, evidence)
        draft = self.repo.upsert_draft(
            owner_key=owner_key,
            project_id=req.project_id,
            export_id=req.export_id,
            platform=req.platform,
            recommended=rec or (existing.recommended if existing else merged),
            alternatives=alts or (existing.alternatives if existing else []),
            current=merged,
            active_variant_id="recommended",
            is_user_edited=bool(locked or req.manual_values),
            provider_name=provider_name,
            model_name=model_name,
            generation_mode=mode,
            evidence=evidence,
            validation=validation,
            locked_fields=sorted(locked),
            quality_indicators=(
                score_metadata_quality(
                    evidence=evidence,
                    metadata=merged,
                    validation=validation,
                    metadata_language=req.metadata_language or evidence.spoken_language or "en",
                    tag_details=list(self.generator._last_tag_details) if req.platform == "youtube" else [],
                )
                if req.platform == "youtube"
                else None
            ),
            tag_details=list(self.generator._last_tag_details) if req.platform == "youtube" else [],
        )

        overall_ready = all(
            f.status in ("generated", "manual")
            for k, f in fields_out.items()
            if k in ("title", "description")
        ) and not any(f.status == "failed" for f in fields_out.values())

        return IndependentFieldsGenerateResponse(
            project_id=req.project_id,
            export_id=req.export_id,
            platform=req.platform,
            overall_ready=overall_ready,
            fields=fields_out,
            missing_context_notes=missing_notes,
            draft=draft,
        )
