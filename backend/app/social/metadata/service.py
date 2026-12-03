"""Domain orchestration service for Stage 4 AI Social Metadata Assistant."""

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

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
    ClipEvidenceBundle,
    ExportReviewContractResponse,
    MetadataAcknowledgeRequest,
    MetadataDraftUpdateRequest,
    MetadataGenerateRequest,
    MetadataPlatform,
    MetadataRegenerateRequest,
    MetadataSelectVariantRequest,
    PlatformReviewContract,
    ReviewStatus,
    SocialMetadataDraftResponse,
)
from app.social.metadata.seo_engine import score_metadata_quality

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
