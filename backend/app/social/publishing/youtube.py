"""Official YouTube Data API v3 resumable upload & processing-status connector.

References (verified 2026-11-25):
- https://developers.google.com/youtube/data/reference/rest/v3/videos/insert
- https://developers.google.com/youtube/data/guides/uploading_a_video
- https://developers.google.com/youtube/data/guides/implementation/videos
"""

from datetime import datetime, timezone
import re
import time
from typing import Optional, Tuple

import httpx

from app.core.errors import ValidationError

from app.social.metadata.validators import (
    compute_youtube_tags_serialized_length,
    normalize_youtube_tags,
)
from app.social.publishing.base import (
    ProgressCallback,
    PublishContext,
    PublishExecutionResult,
    PublishingConnector,
    StatusSyncResult,
    classify_http_failure,
)
from app.social.publishing.errors import PublishingPlatformError

YOUTUBE_UPLOAD_INIT_URL = (
    "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
)
YOUTUBE_VIDEOS_LIST_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_REQUIRED_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
ALLOWED_PRIVACY_VALUES = {"public", "unlisted", "private"}
_RANGE_RE = re.compile(r"bytes=0-(\d+)")


def validate_and_normalize_publish_at(
    raw_publish_at: Optional[str],
    *,
    now_utc: Optional[datetime] = None,
) -> Optional[str]:
    """Validate an ISO-8601 timezone-aware future timestamp and normalize to UTC (`YYYY-MM-DDTHH:MM:SSZ`)."""
    if raw_publish_at is None or not str(raw_publish_at).strip():
        return None
    text = str(raw_publish_at).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(
            f"Invalid scheduled timestamp '{raw_publish_at}'. Provide an ISO-8601 date/time with timezone offset."
        ) from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValidationError(
            "Scheduled timestamp must include an explicit timezone offset or 'Z' (naive timestamps are rejected)."
        )
    dt_utc = dt.astimezone(timezone.utc)
    ref_now = now_utc.astimezone(timezone.utc) if now_utc else datetime.now(timezone.utc)
    if dt_utc <= ref_now:
        raise ValidationError(
            "Scheduled publication time must be strictly in the future."
        )
    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_schedule_transition(
    *,
    existing_status: Optional[str],
    existing_remote_id: Optional[str],
    publish_at: Optional[str],
) -> None:
    """Reject unsupported scheduling transitions on already-uploaded or published YouTube videos."""
    if not publish_at:
        return
    if existing_remote_id or existing_status == "published":
        raise ValidationError(
            "Cannot schedule an already-uploaded or published YouTube video via videos.insert. "
            "Schedule future videos during initial private upload."
        )


class YouTubePublishingConnector(PublishingConnector):
    platform_id = "youtube"

    def validate_capabilities(self, ctx: PublishContext) -> None:
        if not ctx.account_external_id:
            raise PublishingPlatformError(
                category="account_ineligible",
                code="YT_CHANNEL_ID_MISSING",
                message="Connected YouTube account is missing a channel ID. Please reconnect your channel.",
                retry_strategy="manual_intervention_required",
            )
        if ctx.scopes and YOUTUBE_REQUIRED_SCOPE not in ctx.scopes and "https://www.googleapis.com/auth/youtube" not in ctx.scopes:
            raise PublishingPlatformError(
                category="permission_denied",
                code="YT_UPLOAD_SCOPE_MISSING",
                message="YouTube upload permission (youtube.upload scope) is missing. Reconnect and grant upload access.",
                retry_strategy="manual_intervention_required",
            )

    def validate_metadata(self, ctx: PublishContext) -> None:
        title = str(ctx.metadata.get("title") or "").strip()
        if not title:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_TITLE_REQUIRED",
                message="YouTube Shorts requires a non-empty title.",
                retry_strategy="permanent_failure",
            )
        if len(title) > 100:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_TITLE_TOO_LONG",
                message=f"YouTube title exceeds 100 characters ({len(title)} chars).",
                retry_strategy="permanent_failure",
            )
        if "<" in title or ">" in title:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_TITLE_INVALID_CHARS",
                message="YouTube title cannot contain '<' or '>' characters.",
                retry_strategy="permanent_failure",
            )

        desc = str(ctx.metadata.get("description") or "").strip()
        try:
            desc_bytes = len(desc.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_DESCRIPTION_INVALID_UTF8",
                message=f"YouTube description contains invalid UTF-8 bytes: {exc}",
                retry_strategy="permanent_failure",
            ) from exc
        if desc_bytes > 5000:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_DESCRIPTION_TOO_LONG",
                message=f"YouTube description ({desc_bytes} UTF-8 bytes) exceeds 5,000-byte limit.",
                retry_strategy="permanent_failure",
            )

        # Validate video search tags combined 500-character serialized budget
        raw_tags = ctx.metadata.get("tags")
        if raw_tags is None:
            raw_tags = ctx.metadata.get("hashtags") or []
        tags_list = normalize_youtube_tags(raw_tags)
        tags_total_chars = compute_youtube_tags_serialized_length(tags_list)
        if tags_total_chars > 500:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_TAGS_BUDGET_EXCEEDED",
                message=f"Combined YouTube tags ({tags_total_chars} serialized chars) exceed 500-character budget.",
                retry_strategy="permanent_failure",
            )

        if ctx.privacy_status not in ALLOWED_PRIVACY_VALUES:
            raise PublishingPlatformError(
                category="invalid_metadata",
                code="YT_INVALID_PRIVACY",
                message=f"Unsupported YouTube privacy status '{ctx.privacy_status}'.",
                retry_strategy="permanent_failure",
            )

        raw_publish_at = ctx.publish_at or ctx.metadata.get("publish_at")
        if raw_publish_at:
            try:
                validate_and_normalize_publish_at(str(raw_publish_at))
            except ValidationError as exc:
                raise PublishingPlatformError(
                    category="invalid_metadata",
                    code="YT_INVALID_PUBLISH_AT",
                    message=str(exc),
                    retry_strategy="permanent_failure",
                ) from exc
            if ctx.privacy_status != "private":
                raise PublishingPlatformError(
                    category="invalid_metadata",
                    code="YT_SCHEDULE_REQUIRES_PRIVATE",
                    message="YouTube scheduled publishing (publishAt) requires privacyStatus to be 'private' during upload.",
                    retry_strategy="permanent_failure",
                )

    def init_upload(self, ctx: PublishContext) -> str:
        if ctx.remote_session_id:
            return ctx.remote_session_id

        title = str(ctx.metadata.get("title") or "").strip()
        desc = str(ctx.metadata.get("description") or "").strip()

        raw_tags = ctx.metadata.get("tags")
        if raw_tags is None:
            raw_tags = ctx.metadata.get("hashtags") or []
        tags = normalize_youtube_tags(raw_tags)

        category_id = str(ctx.metadata.get("category_id") or "22").strip() or "22"
        default_lang = str(ctx.metadata.get("default_language") or "").strip() or None
        default_audio_lang = str(ctx.metadata.get("default_audio_language") or default_lang or "").strip() or None
        made_for_kids = bool(ctx.metadata.get("made_for_kids", False))
        embeddable = bool(ctx.metadata.get("embeddable", True))
        yt_license = str(ctx.metadata.get("license") or "youtube").strip()
        if yt_license not in ("youtube", "creativeCommon"):
            yt_license = "youtube"

        snippet: dict = {
            "title": title,
            "description": desc,
            "tags": tags,
            "categoryId": category_id,
        }
        if default_lang:
            snippet["defaultLanguage"] = default_lang
        if default_audio_lang:
            snippet["defaultAudioLanguage"] = default_audio_lang

        status_obj: dict = {
            "privacyStatus": ctx.privacy_status,
            "selfDeclaredMadeForKids": made_for_kids,
            "embeddable": embeddable,
            "license": yt_license,
        }
        raw_publish_at = ctx.publish_at or ctx.metadata.get("publish_at")
        if raw_publish_at:
            normalized_pa = validate_and_normalize_publish_at(str(raw_publish_at))
            if normalized_pa:
                status_obj["publishAt"] = normalized_pa
        if ctx.metadata.get("contains_synthetic_media") is not None:
            status_obj["containsSyntheticMedia"] = bool(ctx.metadata.get("contains_synthetic_media"))

        payload = {
            "snippet": snippet,
            "status": status_obj,
        }
        headers = {
            "Authorization": f"Bearer {ctx.access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(ctx.file_size_bytes),
            "X-Upload-Content-Type": "video/mp4",
        }

        client = self._client()
        try:
            resp = client.post(YOUTUBE_UPLOAD_INIT_URL, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise PublishingPlatformError(
                category="network_error",
                code="YT_INIT_TIMEOUT",
                message="YouTube resumable upload initialization timed out.",
                retry_strategy="safe_automatic_retry",
            ) from exc
        except httpx.HTTPError as exc:
            raise PublishingPlatformError(
                category="network_error",
                code="YT_INIT_NETWORK_ERROR",
                message=f"Network error initializing YouTube upload: {type(exc).__name__}",
                retry_strategy="safe_automatic_retry",
            ) from exc
        finally:
            self._close_if_owned(client)

        if resp.status_code not in (200, 201):
            raise classify_http_failure(
                platform="youtube",
                status_code=resp.status_code,
                body_text=resp.text,
                headers=resp.headers,
                api_operation="videos.insert (resumable init)",
            )

        location = resp.headers.get("Location") or resp.headers.get("location")
        if not location:
            raise PublishingPlatformError(
                category="platform_unavailable",
                code="YT_MISSING_UPLOAD_LOCATION",
                message="YouTube did not return a resumable upload Location URI.",
                retry_strategy="safe_automatic_retry",
            )
        return location

    @staticmethod
    def _parse_range_next_offset(range_header: Optional[str], fallback: int = 0) -> int:
        if not range_header:
            return fallback
        m = _RANGE_RE.search(range_header)
        if not m:
            return fallback
        return int(m.group(1)) + 1

    def _probe_upload_session(
        self,
        client: httpx.Client,
        ctx: PublishContext,
        session_id: str,
    ) -> Tuple[int, Optional[str]]:
        """Query Google resumable upload session using `Content-Range: bytes */<total>`."""
        headers = {
            "Authorization": f"Bearer {ctx.access_token}",
            "Content-Length": "0",
            "Content-Range": f"bytes */{ctx.file_size_bytes}",
        }
        try:
            resp = client.put(session_id, content=b"", headers=headers)
        except httpx.TimeoutException as exc:
            raise PublishingPlatformError(
                category="outcome_unknown",
                code="YT_SESSION_PROBE_TIMEOUT",
                message="Timed out querying YouTube resumable upload session status.",
                retry_strategy="reconcile_remote_status_first",
                remote_session_id=session_id,
            ) from exc
        except httpx.HTTPError as exc:
            raise PublishingPlatformError(
                category="upload_interrupted",
                code="YT_SESSION_PROBE_ERROR",
                message=f"Network error querying YouTube upload session: {type(exc).__name__}",
                retry_strategy="resume_upload",
                remote_session_id=session_id,
            ) from exc

        if resp.status_code in (200, 201):
            try:
                vid = resp.json().get("id")
            except Exception:
                vid = None
            return ctx.file_size_bytes, vid
        if resp.status_code == 308:
            range_hdr = resp.headers.get("Range") or resp.headers.get("range")
            confirmed_offset = self._parse_range_next_offset(range_hdr, fallback=0)
            return min(confirmed_offset, ctx.file_size_bytes), None
        if resp.status_code in (404, 410):
            raise PublishingPlatformError(
                category="upload_interrupted",
                code="YT_UPLOAD_SESSION_EXPIRED",
                message="YouTube resumable upload session expired or is invalid. Please start a fresh upload.",
                retry_strategy="manual_intervention_required",
                remote_session_id=None,
            )
        raise classify_http_failure(
            platform="youtube",
            status_code=resp.status_code,
            body_text=resp.text,
            during_final_commit=False,
            remote_session_id=session_id,
        )

    def execute_upload(
        self,
        ctx: PublishContext,
        session_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> str:
        if ctx.remote_media_id:
            return ctx.remote_media_id

        total = ctx.file_size_bytes
        chunk_size = max(256 * 1024, ctx.chunk_size_bytes)
        offset = 0
        video_id: Optional[str] = None

        client = self._client()
        try:
            # If resuming an existing session, query server-confirmed byte offset first
            if ctx.remote_session_id:
                offset, recovered_id = self._probe_upload_session(client, ctx, session_id)
                if progress_cb and offset > 0:
                    pct = round((offset / total) * 100.0, 1) if total > 0 else None
                    progress_cb(offset, total, pct, "uploading")
                if recovered_id:
                    return recovered_id

            with open(ctx.video_file, "rb") as fh:
                fh.seek(offset)
                while offset < total:
                    if ctx.cancel_check and ctx.cancel_check():
                        raise PublishingPlatformError(
                            category="cancelled",
                            code="YT_UPLOAD_CANCELLED",
                            message="YouTube upload cancelled by user.",
                            retry_strategy="manual_intervention_required",
                            remote_session_id=session_id,
                        )
                    chunk = fh.read(chunk_size)
                    if not chunk:
                        break
                    end = offset + len(chunk) - 1
                    is_final = (end + 1) >= total
                    headers = {
                        "Authorization": f"Bearer {ctx.access_token}",
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{end}/{total}",
                        "Content-Type": "video/mp4",
                    }
                    try:
                        resp = client.put(session_id, content=chunk, headers=headers)
                    except httpx.TimeoutException as exc:
                        if is_final:
                            raise PublishingPlatformError(
                                category="outcome_unknown",
                                code="YT_FINAL_CHUNK_TIMEOUT",
                                message="YouTube upload timed out on the final chunk; remote video may already be created.",
                                retry_strategy="reconcile_remote_status_first",
                                remote_session_id=session_id,
                            ) from exc
                        raise PublishingPlatformError(
                            category="upload_interrupted",
                            code="YT_CHUNK_TIMEOUT",
                            message="YouTube upload chunk timed out; session can be resumed.",
                            retry_strategy="resume_upload",
                            remote_session_id=session_id,
                        ) from exc
                    except httpx.HTTPError as exc:
                        if is_final:
                            raise PublishingPlatformError(
                                category="outcome_unknown",
                                code="YT_FINAL_CHUNK_NETWORK_ERROR",
                                message=f"Network error on final chunk ({type(exc).__name__}); reconcile upload session before retrying.",
                                retry_strategy="reconcile_remote_status_first",
                                remote_session_id=session_id,
                            ) from exc
                        raise PublishingPlatformError(
                            category="upload_interrupted",
                            code="YT_UPLOAD_NETWORK_ERROR",
                            message=f"Network error during YouTube upload: {type(exc).__name__}",
                            retry_strategy="resume_upload",
                            remote_session_id=session_id,
                        ) from exc

                    if resp.status_code == 308:
                        range_hdr = resp.headers.get("Range") or resp.headers.get("range")
                        offset = self._parse_range_next_offset(range_hdr, fallback=end + 1)
                        if offset != end + 1:
                            fh.seek(offset)
                        if progress_cb:
                            pct = round((offset / total) * 100.0, 1) if total > 0 else None
                            progress_cb(offset, total, pct, "uploading")
                        continue
                    elif resp.status_code in (200, 201):
                        offset = end + 1
                        if progress_cb:
                            progress_cb(offset, total, 100.0, "uploading")
                        try:
                            data = resp.json()
                            video_id = data.get("id")
                        except Exception:
                            video_id = None
                        break
                    elif resp.status_code in (404, 410):
                        raise PublishingPlatformError(
                            category="upload_interrupted",
                            code="YT_UPLOAD_SESSION_EXPIRED",
                            message="YouTube resumable upload session expired or is invalid.",
                            retry_strategy="manual_intervention_required",
                            remote_session_id=None,
                        )
                    else:
                        raise classify_http_failure(
                            platform="youtube",
                            status_code=resp.status_code,
                            body_text=resp.text,
                            during_final_commit=is_final,
                            remote_session_id=session_id,
                        )
        finally:
            self._close_if_owned(client)

        if not video_id:
            raise PublishingPlatformError(
                category="outcome_unknown",
                code="YT_MISSING_VIDEO_ID",
                message="YouTube upload completed without a confirmed video ID.",
                retry_strategy="reconcile_remote_status_first",
                remote_session_id=session_id,
            )
        return video_id

    def complete_publication(
        self,
        ctx: PublishContext,
        session_id: str,
        media_id: str,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> PublishExecutionResult:
        """Poll YouTube `videos.list` `processingDetails,status` with bounded backoff and privacy verification."""
        client = self._client()
        last_proc = "processing"
        started_at = time.monotonic()
        try:
            for attempt in range(ctx.max_poll_attempts):
                if ctx.cancel_check and ctx.cancel_check():
                    raise PublishingPlatformError(
                        category="cancelled",
                        code="YT_POLL_CANCELLED",
                        message="YouTube processing poll cancelled.",
                        retry_strategy="manual_intervention_required",
                        remote_session_id=session_id,
                        remote_media_id=media_id,
                    )
                if attempt > 0 and ctx.poll_interval_seconds > 0:
                    delay = min(
                        ctx.max_poll_interval_seconds,
                        ctx.poll_interval_seconds * (1.5 ** min(attempt - 1, 6)),
                    )
                    if ctx.poll_timeout_seconds is not None:
                        remaining = ctx.poll_timeout_seconds - (time.monotonic() - started_at)
                        if remaining <= 0:
                            break
                        delay = min(delay, remaining)
                    if delay > 0:
                        time.sleep(delay)
                try:
                    resp = client.get(
                        YOUTUBE_VIDEOS_LIST_URL,
                        params={"id": media_id, "part": "processingDetails,status"},
                        headers={"Authorization": f"Bearer {ctx.access_token}"},
                    )
                except httpx.HTTPError as exc:
                    if attempt < ctx.max_poll_attempts - 1 and ctx.poll_interval_seconds > 0:
                        continue
                    raise PublishingPlatformError(
                        category="outcome_unknown",
                        code="YT_STATUS_POLL_ERROR",
                        message=f"YouTube upload succeeded (id={media_id}), but status polling failed: {type(exc).__name__}",
                        retry_strategy="reconcile_remote_status_first",
                        remote_session_id=session_id,
                        remote_media_id=media_id,
                    ) from exc

                if resp.status_code in (429, 500, 502, 503, 504) and attempt < ctx.max_poll_attempts - 1:
                    continue
                if resp.status_code != 200:
                    raise classify_http_failure(
                        platform="youtube",
                        status_code=resp.status_code,
                        body_text=resp.text,
                        during_final_commit=True,
                        remote_session_id=session_id,
                        remote_media_id=media_id,
                    )

                items = resp.json().get("items") or []
                if not items:
                    continue
                item = items[0]
                proc = item.get("processingDetails") or {}
                status_obj = item.get("status") or {}
                proc_status = proc.get("processingStatus") or "processing"
                upload_status = status_obj.get("uploadStatus") or "uploaded"
                last_proc = proc_status

                if progress_cb:
                    progress_cb(ctx.file_size_bytes, ctx.file_size_bytes, None, "processing")

                if proc_status == "succeeded" or upload_status == "processed":
                    actual_privacy = str(status_obj.get("privacyStatus") or "").lower() or None
                    privacy_mismatch = bool(actual_privacy and actual_privacy != ctx.privacy_status)
                    remote_publish_at = status_obj.get("publishAt") or ctx.publish_at or ctx.metadata.get("publish_at")
                    final_status = "scheduled" if (remote_publish_at and actual_privacy != "public") else "published"
                    return PublishExecutionResult(
                        status=final_status,
                        remote_session_id=session_id,
                        remote_media_id=media_id,
                        remote_publication_id=media_id,
                        published_url=f"https://www.youtube.com/watch?v={media_id}",
                        processing_state="succeeded",
                        actual_privacy_status=actual_privacy,
                        privacy_mismatch=privacy_mismatch,
                        publish_at=str(remote_publish_at) if remote_publish_at else None,
                    )
                if proc_status in ("failed", "terminated") or upload_status in ("failed", "rejected"):
                    reason = proc.get("processingFailureReason") or status_obj.get("rejectionReason") or proc_status
                    raise PublishingPlatformError(
                        category="processing_failed",
                        code="YT_PROCESSING_FAILED",
                        message=f"YouTube rejected or failed to process the video ({reason}).",
                        retry_strategy="permanent_failure",
                        remote_session_id=session_id,
                        remote_media_id=media_id,
                    )
        finally:
            self._close_if_owned(client)

        # Timed out polling while upload already succeeded -> outcome_unknown (reconcile later)
        return PublishExecutionResult(
            status="outcome_unknown",
            remote_session_id=session_id,
            remote_media_id=media_id,
            remote_publication_id=None,
            published_url=None,
            processing_state=last_proc,
        )

    def reconcile_status(self, ctx: PublishContext) -> Optional[PublishExecutionResult]:
        if ctx.remote_media_id:
            return self.complete_publication(ctx, ctx.remote_session_id or "", ctx.remote_media_id)
        if ctx.remote_session_id:
            client = self._client()
            try:
                _, recovered_id = self._probe_upload_session(client, ctx, ctx.remote_session_id)
            finally:
                self._close_if_owned(client)
            if recovered_id:
                return self.complete_publication(ctx, ctx.remote_session_id, recovered_id)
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
                YOUTUBE_VIDEOS_LIST_URL,
                params={"id": ctx.remote_media_id, "part": "snippet,status,processingDetails"},
                headers={"Authorization": f"Bearer {ctx.access_token}"},
            )
            if resp.status_code == 404:
                return StatusSyncResult(
                    remote_processing_status="unknown",
                    remote_publication_status="deleted",
                    visibility_status="unknown",
                    remote_media_id=ctx.remote_media_id,
                )
            if resp.status_code != 200:
                err_detail = resp.text[:200]
                return StatusSyncResult(
                    remote_processing_status="unknown",
                    remote_publication_status="unknown",
                    visibility_status="unknown",
                    remote_media_id=ctx.remote_media_id,
                    sync_error=f"HTTP {resp.status_code}: {err_detail}",
                )
            items = resp.json().get("items") or []
            if not items:
                return StatusSyncResult(
                    remote_processing_status="unknown",
                    remote_publication_status="not_published",
                    visibility_status="unknown",
                    remote_media_id=ctx.remote_media_id,
                    sync_error="Video ID not found in YouTube account",
                )
            item = items[0]
            proc = item.get("processingDetails") or {}
            st = item.get("status") or {}
            proc_status_raw = str(proc.get("processingStatus") or "").lower()
            upload_status_raw = str(st.get("uploadStatus") or "").lower()
            privacy_raw = str(st.get("privacyStatus") or "").lower()

            if proc_status_raw == "succeeded" or upload_status_raw == "processed":
                remote_proc = "processed"
            elif proc_status_raw in ("processing", "") and upload_status_raw in ("uploaded", ""):
                remote_proc = "processing"
            elif proc_status_raw in ("failed", "terminated") or upload_status_raw in ("failed", "rejected"):
                remote_proc = "processing_failed"
            else:
                remote_proc = "processing"

            remote_publish_at = st.get("publishAt")
            if upload_status_raw == "rejected":
                remote_pub = "rejected"
            elif upload_status_raw == "deleted":
                remote_pub = "deleted"
            elif remote_publish_at and privacy_raw == "private" and (remote_proc == "processed" or upload_status_raw == "processed"):
                remote_pub = "scheduled"
            elif remote_proc == "processed" or upload_status_raw == "processed":
                remote_pub = "published"
            elif upload_status_raw in ("uploaded",):
                remote_pub = "not_published"
            else:
                remote_pub = "published" if remote_proc == "processed" else "not_published"

            if privacy_raw in ("private", "unlisted", "public"):
                vis = privacy_raw
            else:
                vis = "unknown"

            pub_url = f"https://www.youtube.com/watch?v={ctx.remote_media_id}"
            return StatusSyncResult(
                remote_processing_status=remote_proc,
                remote_publication_status=remote_pub,
                visibility_status=vis,
                remote_session_id=ctx.remote_session_id,
                remote_media_id=ctx.remote_media_id,
                remote_publication_id=ctx.remote_media_id,
                published_url=pub_url,
                details={
                    "processingStatus": proc_status_raw,
                    "uploadStatus": upload_status_raw,
                    "privacyStatus": privacy_raw,
                    "publishAt": remote_publish_at,
                },
            )
        except Exception as exc:
            return StatusSyncResult(
                remote_processing_status="unknown",
                remote_publication_status="unknown",
                visibility_status="unknown",
                remote_media_id=ctx.remote_media_id,
                sync_error=f"Network error querying YouTube API: {type(exc).__name__}",
            )
        finally:
            self._close_if_owned(client)

