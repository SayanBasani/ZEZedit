"""Official Instagram Reels Content Publishing API connector.

Reference (verified 2026-11-25):
- https://developers.facebook.com/docs/instagram-platform/content-publishing/
"""

import time
from typing import Optional

import httpx

from app.social.publishing.base import (
    ProgressCallback,
    PublishContext,
    PublishExecutionResult,
    PublishingConnector,
    StatusSyncResult,
    classify_http_failure,
)
from app.social.publishing.errors import PublishingPlatformError

META_GRAPH_BASE = "https://graph.facebook.com/v21.0"
MAX_INSTAGRAM_REELS_BYTES = 1024 * 1024 * 1024  # 1 GB


class InstagramPublishingConnector(PublishingConnector):
    platform_id = "instagram"

    def validate_capabilities(self, ctx: PublishContext) -> None:
        if not ctx.account_external_id:
            raise PublishingPlatformError(
                category="account_ineligible",
                code="IG_ACCOUNT_ID_MISSING",
                message="Connected Instagram account is missing an IG Professional account ID.",
                retry_strategy="manual_intervention_required",
            )
        if (ctx.account_type or "").lower() == "personal":
            raise PublishingPlatformError(
                category="account_ineligible",
                code="IG_PERSONAL_ACCOUNT_UNSUPPORTED",
                message="Instagram API publishing only supports Business or Creator accounts. Use Manual Upload Fallback.",
                retry_strategy="manual_intervention_required",
            )
        if ctx.file_size_bytes > MAX_INSTAGRAM_REELS_BYTES:
            raise PublishingPlatformError(
                category="invalid_media",
                code="IG_FILE_TOO_LARGE",
                message="Video exceeds Instagram Reels' 1 GB API file size limit.",
                retry_strategy="permanent_failure",
            )
        if not ctx.media_url or not ctx.media_url.startswith("https://"):
            raise PublishingPlatformError(
                category="platform_unavailable",
                code="MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY",
                message=(
                    "Instagram Content Publishing API requires a publicly accessible HTTPS video URL. "
                    "Configure ZEZEDIT_SOCIAL_PUBLIC_BASE_URL or use Manual Upload Fallback."
                ),
                retry_strategy="manual_intervention_required",
            )

    def validate_metadata(self, ctx: PublishContext) -> None:
        caption = str(ctx.metadata.get("caption") or "").strip()
        if not caption:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="IG_CAPTION_REQUIRED",
                message="Instagram Reels requires a non-empty caption.",
                retry_strategy="permanent_failure",
            )
        if len(caption) > 2200:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="IG_CAPTION_TOO_LONG",
                message="Instagram Reels caption exceeds 2,200 characters.",
                retry_strategy="permanent_failure",
            )

    def init_upload(self, ctx: PublishContext) -> str:
        """Create Instagram Reels media container with signed HTTPS video_url."""
        if ctx.remote_session_id:
            return ctx.remote_session_id

        caption = str(ctx.metadata.get("caption") or "").strip()
        hashtags = [str(t).strip() for t in (ctx.metadata.get("hashtags") or []) if str(t).strip()]
        full_caption = f"{caption}\n\n{' '.join(hashtags)}".strip() if hashtags else caption
        if len(full_caption) > 2200:
            full_caption = full_caption[:2200]

        url = f"{META_GRAPH_BASE}/{ctx.account_external_id}/media"
        payload = {
            "media_type": "REELS",
            "video_url": ctx.media_url,
            "caption": full_caption,
            "share_to_feed": "true",
            "access_token": ctx.access_token,
        }

        client = self._client()
        try:
            resp = client.post(url, data=payload)
        except httpx.TimeoutException as exc:
            raise PublishingPlatformError(
                category="network_error",
                code="IG_CONTAINER_TIMEOUT",
                message="Instagram container creation timed out.",
                retry_strategy="safe_automatic_retry",
            ) from exc
        except httpx.HTTPError as exc:
            raise PublishingPlatformError(
                category="network_error",
                code="IG_CONTAINER_NETWORK_ERROR",
                message=f"Network error creating Instagram media container: {type(exc).__name__}",
                retry_strategy="safe_automatic_retry",
            ) from exc
        finally:
            self._close_if_owned(client)

        if resp.status_code not in (200, 201):
            raise classify_http_failure(platform="instagram", status_code=resp.status_code, body_text=resp.text)

        container_id = resp.json().get("id")
        if not container_id:
            raise PublishingPlatformError(
                category="platform_unavailable",
                code="IG_MISSING_CONTAINER_ID",
                message="Instagram did not return a media container ID.",
                retry_strategy="safe_automatic_retry",
            )
        return str(container_id)

    def execute_upload(
        self,
        ctx: PublishContext,
        session_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> str:
        """Monitor container processing (`status_code == FINISHED`) while Meta fetches video_url."""
        client = self._client()
        try:
            for attempt in range(ctx.max_poll_attempts):
                if attempt > 0 and ctx.poll_interval_seconds > 0:
                    time.sleep(ctx.poll_interval_seconds)
                try:
                    resp = client.get(
                        f"{META_GRAPH_BASE}/{session_id}",
                        params={"fields": "status_code,status", "access_token": ctx.access_token},
                    )
                except httpx.HTTPError as exc:
                    raise PublishingPlatformError(
                        category="network_error",
                        code="IG_CONTAINER_STATUS_ERROR",
                        message=f"Failed checking Instagram container status: {type(exc).__name__}",
                        retry_strategy="reconcile_remote_status_first",
                        remote_session_id=session_id,
                    ) from exc

                if resp.status_code != 200:
                    raise classify_http_failure(
                        platform="instagram",
                        status_code=resp.status_code,
                        body_text=resp.text,
                        remote_session_id=session_id,
                    )

                data = resp.json()
                code = str(data.get("status_code") or "IN_PROGRESS").upper()
                if progress_cb:
                    progress_cb(0, ctx.file_size_bytes, None, "processing")

                if code == "FINISHED":
                    return session_id
                if code in ("ERROR", "EXPIRED"):
                    raise PublishingPlatformError(
                        category="processing_failed",
                        code=f"IG_CONTAINER_{code}",
                        message=f"Instagram failed to process the Reel container ({code}).",
                        retry_strategy="permanent_failure" if code == "ERROR" else "safe_automatic_retry",
                        remote_session_id=session_id,
                    )
        finally:
            self._close_if_owned(client)

        raise PublishingPlatformError(
            category="outcome_unknown",
            code="IG_CONTAINER_POLL_TIMEOUT",
            message="Instagram container is still processing; reconcile status before retrying.",
            retry_strategy="reconcile_remote_status_first",
            remote_session_id=session_id,
        )

    def complete_publication(
        self,
        ctx: PublishContext,
        session_id: str,
        media_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> PublishExecutionResult:
        """Call `media_publish` on the finished container and retrieve the published permalink."""
        client = self._client()
        try:
            if progress_cb:
                progress_cb(ctx.file_size_bytes, ctx.file_size_bytes, None, "publishing")
            try:
                pub_resp = client.post(
                    f"{META_GRAPH_BASE}/{ctx.account_external_id}/media_publish",
                    data={"creation_id": session_id, "access_token": ctx.access_token},
                )
            except httpx.TimeoutException as exc:
                raise PublishingPlatformError(
                    category="outcome_unknown",
                    code="IG_PUBLISH_TIMEOUT",
                    message="Instagram media_publish timed out; publication may have completed remotely.",
                    retry_strategy="reconcile_remote_status_first",
                    remote_session_id=session_id,
                ) from exc
            except httpx.HTTPError as exc:
                raise PublishingPlatformError(
                    category="outcome_unknown",
                    code="IG_PUBLISH_NETWORK_ERROR",
                    message=f"Network error during Instagram media_publish: {type(exc).__name__}",
                    retry_strategy="reconcile_remote_status_first",
                    remote_session_id=session_id,
                ) from exc

            if pub_resp.status_code not in (200, 201):
                raise classify_http_failure(
                    platform="instagram",
                    status_code=pub_resp.status_code,
                    body_text=pub_resp.text,
                    during_final_commit=True,
                    remote_session_id=session_id,
                )

            published_media_id = str(pub_resp.json().get("id") or "")
            if not published_media_id:
                raise PublishingPlatformError(
                    category="outcome_unknown",
                    code="IG_MISSING_PUBLISHED_ID",
                    message="Instagram media_publish returned no published media ID.",
                    retry_strategy="reconcile_remote_status_first",
                    remote_session_id=session_id,
                )

            permalink: Optional[str] = None
            try:
                link_resp = client.get(
                    f"{META_GRAPH_BASE}/{published_media_id}",
                    params={"fields": "id,permalink", "access_token": ctx.access_token},
                )
                if link_resp.status_code == 200:
                    permalink = link_resp.json().get("permalink")
            except httpx.HTTPError:
                permalink = None

            return PublishExecutionResult(
                status="published",
                remote_session_id=session_id,
                remote_media_id=published_media_id,
                remote_publication_id=published_media_id,
                published_url=permalink,
                processing_state="FINISHED",
            )
        finally:
            self._close_if_owned(client)

    def reconcile_status(self, ctx: PublishContext) -> Optional[PublishExecutionResult]:
        if ctx.remote_media_id:
            client = self._client()
            try:
                resp = client.get(
                    f"{META_GRAPH_BASE}/{ctx.remote_media_id}",
                    params={"fields": "id,permalink", "access_token": ctx.access_token},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return PublishExecutionResult(
                        status="published",
                        remote_session_id=ctx.remote_session_id,
                        remote_media_id=ctx.remote_media_id,
                        remote_publication_id=ctx.remote_media_id,
                        published_url=data.get("permalink"),
                        processing_state="FINISHED",
                    )
            finally:
                self._close_if_owned(client)
        if ctx.remote_session_id:
            media_id = self.execute_upload(ctx, ctx.remote_session_id)
            return self.complete_publication(ctx, ctx.remote_session_id, media_id)
        return None

    def get_remote_status(self, ctx: PublishContext) -> StatusSyncResult:
        client = self._client()
        try:
            if ctx.remote_media_id:
                try:
                    resp = client.get(
                        f"{META_GRAPH_BASE}/{ctx.remote_media_id}",
                        params={"fields": "id,permalink", "access_token": ctx.access_token},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        return StatusSyncResult(
                            remote_processing_status="processed",
                            remote_publication_status="published",
                            visibility_status="public",
                            remote_session_id=ctx.remote_session_id,
                            remote_media_id=ctx.remote_media_id,
                            remote_publication_id=ctx.remote_media_id,
                            published_url=data.get("permalink"),
                        )
                    if resp.status_code in (400, 404):
                        return StatusSyncResult(
                            remote_processing_status="unknown",
                            remote_publication_status="deleted",
                            visibility_status="unknown",
                            remote_media_id=ctx.remote_media_id,
                            sync_error=f"Remote media ID not found (HTTP {resp.status_code})",
                        )
                    return StatusSyncResult(
                        remote_processing_status="unknown",
                        remote_publication_status="unknown",
                        visibility_status="unknown",
                        remote_media_id=ctx.remote_media_id,
                        sync_error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                    )
                except Exception as exc:
                    return StatusSyncResult(
                        remote_processing_status="unknown",
                        remote_publication_status="unknown",
                        visibility_status="unknown",
                        remote_media_id=ctx.remote_media_id,
                        sync_error=f"Network error querying Instagram API: {type(exc).__name__}",
                    )

            if ctx.remote_session_id:
                try:
                    resp = client.get(
                        f"{META_GRAPH_BASE}/{ctx.remote_session_id}",
                        params={"fields": "status_code,status", "access_token": ctx.access_token},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        sc = str(data.get("status_code") or "").upper()
                        if sc == "FINISHED":
                            return StatusSyncResult(
                                remote_processing_status="processed",
                                remote_publication_status="not_published",
                                visibility_status="unknown",
                                remote_session_id=ctx.remote_session_id,
                            )
                        if sc == "IN_PROGRESS":
                            return StatusSyncResult(
                                remote_processing_status="processing",
                                remote_publication_status="not_published",
                                visibility_status="unknown",
                                remote_session_id=ctx.remote_session_id,
                            )
                        if sc in ("ERROR", "EXPIRED"):
                            return StatusSyncResult(
                                remote_processing_status="processing_failed",
                                remote_publication_status="rejected",
                                visibility_status="unknown",
                                remote_session_id=ctx.remote_session_id,
                                sync_error=data.get("status") or sc,
                            )
                        return StatusSyncResult(
                            remote_processing_status="processing",
                            remote_publication_status="not_published",
                            visibility_status="unknown",
                            remote_session_id=ctx.remote_session_id,
                        )
                    return StatusSyncResult(
                        remote_processing_status="unknown",
                        remote_publication_status="unknown",
                        visibility_status="unknown",
                        remote_session_id=ctx.remote_session_id,
                        sync_error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                    )
                except Exception as exc:
                    return StatusSyncResult(
                        remote_processing_status="unknown",
                        remote_publication_status="unknown",
                        visibility_status="unknown",
                        remote_session_id=ctx.remote_session_id,
                        sync_error=f"Network error querying Instagram container: {type(exc).__name__}",
                    )

            return StatusSyncResult(
                remote_processing_status="not_submitted",
                remote_publication_status="not_published",
                visibility_status="unknown",
            )
        finally:
            self._close_if_owned(client)

