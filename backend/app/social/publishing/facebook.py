"""Official Facebook Page Video Reels API connector.

Reference (verified 2026-11-25):
- https://developers.facebook.com/docs/graph-api/reference/page/video_reels
"""

from typing import Optional, Tuple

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


class FacebookPublishingConnector(PublishingConnector):
    platform_id = "facebook"

    def validate_capabilities(self, ctx: PublishContext) -> None:
        if not ctx.account_external_id:
            raise PublishingPlatformError(
                category="account_ineligible",
                code="FB_PAGE_ID_MISSING",
                message="Connected Facebook account is missing a Page ID.",
                retry_strategy="manual_intervention_required",
            )
        if (ctx.account_type or "").lower() not in ("", "page", "facebook_page"):
            raise PublishingPlatformError(
                category="account_ineligible",
                code="FB_PAGE_REQUIRED",
                message="Facebook Reels API publishing only supports Facebook Pages, not personal profiles or groups.",
                retry_strategy="manual_intervention_required",
            )
        if ctx.scopes:
            scope_set = {s.strip() for s in ctx.scopes if s and s.strip()}
            if "pages_manage_posts" not in scope_set and "publish_video" not in scope_set:
                raise PublishingPlatformError(
                    category="permission_denied",
                    code="FB_MISSING_PUBLISH_SCOPE",
                    message=(
                        "Connected Facebook Page is missing required publishing permissions "
                        "(pages_manage_posts / publish_video). Reconnect the Page and grant permissions."
                    ),
                    retry_strategy="manual_intervention_required",
                )

    def validate_metadata(self, ctx: PublishContext) -> None:
        desc = str(ctx.metadata.get("description") or "").strip()
        if not desc:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="FB_DESCRIPTION_REQUIRED",
                message="Facebook Reels requires a non-empty description.",
                retry_strategy="permanent_failure",
            )
        if len(desc) > 63206:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="FB_DESCRIPTION_TOO_LONG",
                message="Facebook Reels description exceeds 63,206 characters.",
                retry_strategy="permanent_failure",
            )

    def init_upload(self, ctx: PublishContext) -> str:
        """Phase 1 (`start`): initialize Facebook Page Reels upload session."""
        if ctx.remote_session_id and "|" in ctx.remote_session_id:
            return ctx.remote_session_id

        client = self._client()
        try:
            resp = client.post(
                f"{META_GRAPH_BASE}/{ctx.account_external_id}/video_reels",
                data={"upload_phase": "start", "access_token": ctx.access_token},
            )
        except httpx.TimeoutException as exc:
            raise PublishingPlatformError(
                category="network_error",
                code="FB_START_TIMEOUT",
                message="Facebook Reels upload initialization timed out.",
                retry_strategy="safe_automatic_retry",
            ) from exc
        except httpx.HTTPError as exc:
            raise PublishingPlatformError(
                category="network_error",
                code="FB_START_NETWORK_ERROR",
                message=f"Network error initializing Facebook Reels upload: {type(exc).__name__}",
                retry_strategy="safe_automatic_retry",
            ) from exc
        finally:
            self._close_if_owned(client)

        if resp.status_code not in (200, 201):
            raise classify_http_failure(
                platform="facebook",
                status_code=resp.status_code,
                body_text=resp.text,
                headers=resp.headers,
                api_operation="facebook.video_reels.start",
            )

        data = resp.json()
        video_id = data.get("video_id")
        upload_url = data.get("upload_url")
        if not video_id or not upload_url:
            raise PublishingPlatformError(
                category="platform_unavailable",
                code="FB_MISSING_UPLOAD_SESSION",
                message="Facebook did not return video_id and upload_url.",
                retry_strategy="safe_automatic_retry",
            )
        return f"{video_id}|{upload_url}"

    @staticmethod
    def _split_session(session_id: str) -> Tuple[str, str]:
        if "|" not in session_id:
            raise PublishingPlatformError(
                category="upload_interrupted",
                code="FB_INVALID_SESSION",
                message="Facebook Reels upload session ID is malformed; reinitializing upload.",
                retry_strategy="safe_automatic_retry",
            )
        video_id, upload_url = session_id.split("|", 1)
        return video_id, upload_url

    def execute_upload(
        self,
        ctx: PublishContext,
        session_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> str:
        """Phase 2 (`upload`): stream binary to `rupload.facebook.com` using `Authorization: OAuth <token>`."""
        video_id, upload_url = self._split_session(session_id)
        if ctx.remote_media_id == video_id:
            return video_id

        total = ctx.file_size_bytes
        headers = {
            "Authorization": f"OAuth {ctx.access_token}",
            "offset": "0",
            "file_size": str(total),
            "Content-Type": "application/octet-stream",
        }

        def _iter_file():
            sent = 0
            chunk_sz = max(256 * 1024, ctx.chunk_size_bytes)
            with open(ctx.video_file, "rb") as fh:
                while True:
                    chunk = fh.read(chunk_sz)
                    if not chunk:
                        break
                    sent += len(chunk)
                    if progress_cb:
                        pct = round((sent / total) * 100.0, 1) if total > 0 else None
                        progress_cb(sent, total, pct, "uploading")
                    yield chunk

        client = self._client()
        try:
            resp = client.post(upload_url, headers=headers, content=_iter_file())
        except httpx.TimeoutException as exc:
            raise PublishingPlatformError(
                category="upload_interrupted",
                code="FB_UPLOAD_TIMEOUT",
                message="Facebook Reels binary upload timed out.",
                retry_strategy="safe_automatic_retry",
                remote_session_id=session_id,
            ) from exc
        except httpx.HTTPError as exc:
            raise PublishingPlatformError(
                category="upload_interrupted",
                code="FB_UPLOAD_NETWORK_ERROR",
                message=f"Network error during Facebook Reels upload: {type(exc).__name__}",
                retry_strategy="safe_automatic_retry",
                remote_session_id=session_id,
            ) from exc
        finally:
            self._close_if_owned(client)

        if resp.status_code not in (200, 201):
            raise classify_http_failure(
                platform="facebook",
                status_code=resp.status_code,
                body_text=resp.text,
                remote_session_id=session_id,
                headers=resp.headers,
                api_operation="facebook.video_reels.upload",
            )

        return str(video_id)

    def complete_publication(
        self,
        ctx: PublishContext,
        session_id: str,
        media_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> PublishExecutionResult:
        """Phase 3 (`finish`): publish uploaded Reel and retrieve permalink."""
        video_id, _ = self._split_session(session_id) if "|" in session_id else (media_id, "")
        desc = str(ctx.metadata.get("description") or "").strip()
        hashtags = [str(t).strip() for t in (ctx.metadata.get("hashtags") or []) if str(t).strip()]
        full_desc = f"{desc}\n\n{' '.join(hashtags)}".strip() if hashtags else desc

        video_state = "DRAFT" if ctx.privacy_status == "private" else "PUBLISHED"

        client = self._client()
        try:
            if progress_cb:
                progress_cb(ctx.file_size_bytes, ctx.file_size_bytes, None, "publishing")
            try:
                resp = client.post(
                    f"{META_GRAPH_BASE}/{ctx.account_external_id}/video_reels",
                    data={
                        "upload_phase": "finish",
                        "video_id": video_id,
                        "video_state": video_state,
                        "description": full_desc,
                        "access_token": ctx.access_token,
                    },
                )
            except httpx.TimeoutException as exc:
                raise PublishingPlatformError(
                    category="outcome_unknown",
                    code="FB_FINISH_TIMEOUT",
                    message="Facebook Reels finish phase timed out; video may already be published.",
                    retry_strategy="reconcile_remote_status_first",
                    remote_session_id=session_id,
                    remote_media_id=video_id,
                ) from exc
            except httpx.HTTPError as exc:
                raise PublishingPlatformError(
                    category="outcome_unknown",
                    code="FB_FINISH_NETWORK_ERROR",
                    message=f"Network error during Facebook Reels finish: {type(exc).__name__}",
                    retry_strategy="reconcile_remote_status_first",
                    remote_session_id=session_id,
                    remote_media_id=video_id,
                ) from exc

            if resp.status_code not in (200, 201):
                raise classify_http_failure(
                    platform="facebook",
                    status_code=resp.status_code,
                    body_text=resp.text,
                    during_final_commit=True,
                    remote_session_id=session_id,
                    remote_media_id=video_id,
                    headers=resp.headers,
                    api_operation="facebook.video_reels.finish",
                )

            data = resp.json()
            if data.get("success") is False:
                raise PublishingPlatformError(
                    category="publication_rejected",
                    code="FB_FINISH_REJECTED",
                    message="Facebook Reels finish call returned success=false.",
                    retry_strategy="manual_intervention_required",
                    remote_session_id=session_id,
                    remote_media_id=video_id,
                )

            post_id = str(data.get("post_id") or video_id)
            permalink: Optional[str] = None
            try:
                info_resp = client.get(
                    f"{META_GRAPH_BASE}/{video_id}",
                    params={"fields": "status,permalink_url", "access_token": ctx.access_token},
                )
                if info_resp.status_code == 200:
                    plink = info_resp.json().get("permalink_url")
                    if plink:
                        permalink = plink if str(plink).startswith("http") else f"https://www.facebook.com{plink}"
            except httpx.HTTPError:
                permalink = None

            return PublishExecutionResult(
                status="published",
                remote_session_id=session_id,
                remote_media_id=video_id,
                remote_publication_id=post_id,
                published_url=permalink or f"https://www.facebook.com/reel/{video_id}",
                processing_state=video_state,
            )
        finally:
            self._close_if_owned(client)

    def reconcile_status(self, ctx: PublishContext) -> Optional[PublishExecutionResult]:
        if not ctx.remote_media_id:
            return None
        client = self._client()
        try:
            resp = client.get(
                f"{META_GRAPH_BASE}/{ctx.remote_media_id}",
                params={"fields": "status,published,permalink_url", "access_token": ctx.access_token},
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            st = data.get("status") or {}
            video_status = str(st.get("video_status") or "").lower()
            if video_status in ("error", "failed", "processing", "uploading"):
                return None
            is_published = bool(data.get("published", True))
            plink = data.get("permalink_url")
            if plink or (video_status in ("ready", "complete") and is_published):
                full_url = (
                    plink
                    if (plink and str(plink).startswith("http"))
                    else (f"https://www.facebook.com{plink}" if plink else f"https://www.facebook.com/reel/{ctx.remote_media_id}")
                )
                return PublishExecutionResult(
                    status="published",
                    remote_session_id=ctx.remote_session_id,
                    remote_media_id=ctx.remote_media_id,
                    remote_publication_id=ctx.remote_media_id,
                    published_url=full_url,
                    processing_state="PUBLISHED" if is_published else "DRAFT",
                )
        except httpx.HTTPError:
            return None
        finally:
            self._close_if_owned(client)
        return None

    def get_remote_status(self, ctx: PublishContext) -> StatusSyncResult:
        if not ctx.remote_media_id:
            return StatusSyncResult(
                remote_processing_status="not_submitted",
                remote_publication_status="not_published",
                visibility_status="unknown",
                remote_session_id=ctx.remote_session_id,
            )
        client = self._client()
        try:
            resp = client.get(
                f"{META_GRAPH_BASE}/{ctx.remote_media_id}",
                params={"fields": "status,published,permalink_url", "access_token": ctx.access_token},
            )
            if resp.status_code in (400, 404):
                return StatusSyncResult(
                    remote_processing_status="unknown",
                    remote_publication_status="deleted",
                    visibility_status="unknown",
                    remote_media_id=ctx.remote_media_id,
                    sync_error=f"Remote video ID not found (HTTP {resp.status_code})",
                )
            if resp.status_code != 200:
                return StatusSyncResult(
                    remote_processing_status="unknown",
                    remote_publication_status="unknown",
                    visibility_status="unknown",
                    remote_media_id=ctx.remote_media_id,
                    sync_error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                )
            data = resp.json()
            st = data.get("status") or {}
            video_status = str(st.get("video_status") or "").lower()
            uploading_phase = str(st.get("uploading_phase") or {}).lower()
            is_published = bool(data.get("published", True))
            plink = data.get("permalink_url")
            full_url = None
            if plink:
                full_url = plink if str(plink).startswith("http") else f"https://www.facebook.com{plink}"

            if video_status in ("ready", "complete"):
                remote_proc = "processed"
                remote_pub = "published" if is_published else "not_published"
            elif video_status in ("processing", "uploading") or "processing" in uploading_phase:
                remote_proc = "processing"
                remote_pub = "not_published"
            elif video_status in ("error", "failed"):
                remote_proc = "processing_failed"
                remote_pub = "rejected"
            else:
                remote_proc = "processed" if full_url else "processing"
                remote_pub = "published" if full_url else "not_published"

            vis_status = "public" if remote_pub == "published" else ("private" if (remote_proc == "processed" and not is_published) else "unknown")
            return StatusSyncResult(
                remote_processing_status=remote_proc,
                remote_publication_status=remote_pub,
                visibility_status=vis_status,
                remote_session_id=ctx.remote_session_id,
                remote_media_id=ctx.remote_media_id,
                remote_publication_id=ctx.remote_media_id,
                published_url=full_url or (f"https://www.facebook.com/reel/{ctx.remote_media_id}" if remote_pub == "published" else None),
                details={"video_status": video_status, "published": is_published},
            )
        except Exception as exc:
            return StatusSyncResult(
                remote_processing_status="unknown",
                remote_publication_status="unknown",
                visibility_status="unknown",
                remote_media_id=ctx.remote_media_id,
                sync_error=f"Network error querying Facebook API: {type(exc).__name__}",
            )
        finally:
            self._close_if_owned(client)

