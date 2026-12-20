"""Official Instagram Reels Content Publishing API connector.

Reference (verified 2026-11-25):
- https://developers.facebook.com/docs/instagram-platform/content-publishing/
"""

import time
from typing import Optional

import httpx

from app.core.errors import AppError
from app.services.media_probe import probe_media_file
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
IG_LOGIN_GRAPH_BASE = "https://graph.instagram.com/v21.0"
MAX_INSTAGRAM_REELS_BYTES = 1024 * 1024 * 1024  # 1 GB
MIN_IG_REELS_DURATION_SEC = 3.0
MAX_IG_REELS_DURATION_SEC = 900.0  # 15 minutes


class InstagramPublishingConnector(PublishingConnector):
    platform_id = "instagram"

    @staticmethod
    def _graph_base(ctx: PublishContext) -> str:
        scopes = {s.strip() for s in (ctx.scopes or []) if s and s.strip()}
        if "instagram_business_content_publish" in scopes or "instagram_business_basic" in scopes:
            return IG_LOGIN_GRAPH_BASE
        return META_GRAPH_BASE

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
        if ctx.scopes:
            scope_set = {s.strip() for s in ctx.scopes if s and s.strip()}
            if "instagram_content_publish" not in scope_set and "instagram_business_content_publish" not in scope_set:
                raise PublishingPlatformError(
                    category="permission_denied",
                    code="IG_MISSING_PUBLISH_SCOPE",
                    message=(
                        "Connected Instagram account is missing required publishing permissions "
                        "(instagram_content_publish / instagram_business_content_publish). Reconnect and grant permissions."
                    ),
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
        self._validate_video_specs_if_readable(ctx)

    @staticmethod
    def _validate_video_specs_if_readable(ctx: PublishContext) -> None:
        """Validate Reels specs via ffprobe when a real video container is present on disk."""
        if not ctx.video_file or not ctx.video_file.exists() or not ctx.video_file.is_file():
            return
        try:
            probe = probe_media_file(ctx.video_file)
        except AppError:
            # Dummy test files or environments without ffprobe skip deep container probing
            return
        if probe.media_type != "video" or probe.video_stream_count < 1:
            raise PublishingPlatformError(
                category="invalid_media",
                code="IG_NOT_A_VIDEO",
                message="Export file does not contain a valid video stream for Instagram Reels.",
                retry_strategy="permanent_failure",
            )
        fmt = (probe.container_format or "").lower()
        if fmt and not any(ext in fmt for ext in ("mp4", "mov", "m4a")):
            raise PublishingPlatformError(
                category="invalid_media",
                code="IG_UNSUPPORTED_CONTAINER",
                message=f"Unsupported container '{probe.container_format}'. Instagram Reels requires MP4 or MOV.",
                retry_strategy="permanent_failure",
            )
        v_codec = (probe.video_codec or "").lower()
        if v_codec and v_codec not in ("h264", "hevc", "h265"):
            raise PublishingPlatformError(
                category="invalid_media",
                code="IG_UNSUPPORTED_VIDEO_CODEC",
                message=f"Unsupported video codec '{probe.video_codec}'. Instagram Reels requires H.264 or HEVC.",
                retry_strategy="permanent_failure",
            )
        a_codec = (probe.audio_codec or "").lower()
        if probe.audio_stream_count > 0 and a_codec and a_codec != "aac":
            raise PublishingPlatformError(
                category="invalid_media",
                code="IG_UNSUPPORTED_AUDIO_CODEC",
                message=f"Unsupported audio codec '{probe.audio_codec}'. Instagram Reels requires AAC audio.",
                retry_strategy="permanent_failure",
            )
        if probe.duration_seconds is not None:
            if probe.duration_seconds < MIN_IG_REELS_DURATION_SEC or probe.duration_seconds > MAX_IG_REELS_DURATION_SEC:
                raise PublishingPlatformError(
                    category="invalid_media",
                    code="IG_UNSUPPORTED_DURATION",
                    message=(
                        f"Video duration ({probe.duration_seconds:.1f}s) is outside Instagram Reels' "
                        "3s to 15-minute supported range."
                    ),
                    retry_strategy="permanent_failure",
                )
        if probe.fps is not None and (probe.fps < 23.0 or probe.fps > 60.5):
            raise PublishingPlatformError(
                category="invalid_media",
                code="IG_UNSUPPORTED_FPS",
                message=f"Video frame rate ({probe.fps:.2f} fps) is outside Instagram Reels' 23–60 fps range.",
                retry_strategy="permanent_failure",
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

        url = f"{self._graph_base(ctx)}/{ctx.account_external_id}/media"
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
            raise classify_http_failure(
                platform="instagram",
                status_code=resp.status_code,
                body_text=resp.text,
                headers=resp.headers,
                api_operation="instagram.media.create",
            )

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
        graph_base = self._graph_base(ctx)
        started_monotonic = time.monotonic()
        try:
            for attempt in range(ctx.max_poll_attempts):
                if attempt > 0 and ctx.poll_interval_seconds > 0:
                    delay = min(
                        ctx.max_poll_interval_seconds,
                        ctx.poll_interval_seconds * (1.5 ** (attempt - 1)),
                    )
                    if ctx.poll_timeout_seconds is not None:
                        elapsed = time.monotonic() - started_monotonic
                        remaining = ctx.poll_timeout_seconds - elapsed
                        if remaining <= 0:
                            break
                        delay = min(delay, remaining)
                    time.sleep(delay)
                try:
                    resp = client.get(
                        f"{graph_base}/{session_id}",
                        params={"fields": "status_code,status,copyright_check_status", "access_token": ctx.access_token},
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
                        headers=resp.headers,
                        api_operation="instagram.media.status",
                    )

                data = resp.json()
                code = str(data.get("status_code") or "IN_PROGRESS").upper()
                if progress_cb:
                    progress_cb(0, ctx.file_size_bytes, None, "processing")

                if code in ("FINISHED", "PUBLISHED"):
                    return session_id
                if code in ("ERROR", "EXPIRED"):
                    copyright_info = data.get("copyright_check_status") or {}
                    detail_msg = str(data.get("status") or "").strip()
                    if isinstance(copyright_info, dict) and copyright_info.get("matches_found"):
                        detail_msg = f"Copyright match detected ({detail_msg})".strip()
                    raise PublishingPlatformError(
                        category="processing_failed",
                        code=f"IG_CONTAINER_{code}",
                        message=(
                            f"Instagram failed to process the Reel container ({code}): {detail_msg}"
                            if detail_msg
                            else f"Instagram failed to process the Reel container ({code})."
                        ),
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
        graph_base = self._graph_base(ctx)
        try:
            if progress_cb:
                progress_cb(ctx.file_size_bytes, ctx.file_size_bytes, None, "publishing")
            try:
                pub_resp = client.post(
                    f"{graph_base}/{ctx.account_external_id}/media_publish",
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
                    headers=pub_resp.headers,
                    api_operation="instagram.media_publish",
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
                    f"{graph_base}/{published_media_id}",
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
        graph_base = self._graph_base(ctx)
        if ctx.remote_media_id:
            client = self._client()
            try:
                resp = client.get(
                    f"{graph_base}/{ctx.remote_media_id}",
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
            except httpx.HTTPError:
                return None
            finally:
                self._close_if_owned(client)
        if ctx.remote_session_id:
            client = self._client()
            try:
                resp = client.get(
                    f"{graph_base}/{ctx.remote_session_id}",
                    params={"fields": "status_code,status", "access_token": ctx.access_token},
                )
                if resp.status_code != 200:
                    return None
                sc = str(resp.json().get("status_code") or "").upper()
                if sc in ("ERROR", "EXPIRED", "PUBLISHED"):
                    # Do not call media_publish on an errored, expired, or already-published container
                    return None
            except httpx.HTTPError:
                return None
            finally:
                self._close_if_owned(client)
            media_id = self.execute_upload(ctx, ctx.remote_session_id)
            return self.complete_publication(ctx, ctx.remote_session_id, media_id)
        return None

    def get_remote_status(self, ctx: PublishContext) -> StatusSyncResult:
        client = self._client()
        graph_base = self._graph_base(ctx)
        try:
            if ctx.remote_media_id:
                try:
                    resp = client.get(
                        f"{graph_base}/{ctx.remote_media_id}",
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
                        f"{graph_base}/{ctx.remote_session_id}",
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

