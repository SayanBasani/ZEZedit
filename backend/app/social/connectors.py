"""Platform connector interfaces and adapters isolated to the Social Publishing subsystem."""

import json
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.errors import AppError, ValidationError
from app.social.schemas import SocialPlatformSpecs

PLATFORM_SPECS: Dict[str, Dict[str, Any]] = {
    "youtube": {
        "name": "YouTube Shorts",
        "description": "Publish directly to YouTube channel as Shorts (9:16) or standard video using YouTube Data API v3.",
        "icon": "Youtube",
        "manual_upload_url": "https://studio.youtube.com/channel/upload",
        "specs": SocialPlatformSpecs(
            max_duration_seconds=60,
            aspect_ratios=["9:16", "1:1", "16:9"],
            max_file_size_mb=256000,
            recommended_codecs="H.264 / AAC",
            rate_limits="10,000 quota units / day (~6 uploads on standard default quota)",
            requirements=[
                "Google/YouTube Account with active channel",
                "OAuth 2.0 scope https://www.googleapis.com/auth/youtube.upload",
                "Video under 60 seconds with 9:16 ratio indexed as Short",
            ],
        ),
    },
    "instagram": {
        "name": "Instagram Reels",
        "description": "Publish vertical Reels to Instagram Professional/Creator accounts via Meta Content Publishing API.",
        "icon": "Instagram",
        "manual_upload_url": "https://www.instagram.com/",
        "specs": SocialPlatformSpecs(
            max_duration_seconds=90,
            aspect_ratios=["9:16", "4:5", "1:1"],
            max_file_size_mb=1024,
            recommended_codecs="H.264 / AAC (4:2:0 chroma)",
            rate_limits="50 posts per 24 hours per Instagram account",
            requirements=[
                "Instagram Business or Creator Account",
                "Connected to a Facebook Page",
                "Meta Graph API scopes: instagram_content_publish, instagram_basic",
            ],
        ),
    },
    "facebook": {
        "name": "Facebook Reels",
        "description": "Publish short-form video Reels to managed Facebook Pages via Meta Graph API.",
        "icon": "Facebook",
        "manual_upload_url": "https://www.facebook.com/reels/create",
        "specs": SocialPlatformSpecs(
            max_duration_seconds=60,
            aspect_ratios=["9:16", "1:1", "16:9"],
            max_file_size_mb=10240,
            recommended_codecs="H.264 / AAC",
            rate_limits="200 calls / hour per user",
            requirements=[
                "Facebook Page with publishing permissions",
                "Page Access Token with publish_video and pages_manage_posts",
            ],
        ),
    },
}


class BasePlatformConnector(ABC):
    """Abstract connector boundary for official social platform APIs."""

    platform_id: str

    @abstractmethod
    def publish(
        self,
        video_file: Path,
        *,
        title: str,
        caption: str,
        tags: List[str],
        privacy_status: str,
        account_external_id: Optional[str],
        access_token: str,
    ) -> Tuple[str, str]:
        """Execute official platform upload and return (external_post_id, post_url)."""


class YouTubeConnector(BasePlatformConnector):
    platform_id = "youtube"

    def __init__(self, http_client: Optional[httpx.Client] = None) -> None:
        self.http_client = http_client

    def publish(
        self,
        video_file: Path,
        *,
        title: str,
        caption: str,
        tags: List[str],
        privacy_status: str,
        account_external_id: Optional[str],
        access_token: str,
    ) -> Tuple[str, str]:
        from app.core.errors import ValidationError
        from app.social.publishing.youtube import YouTubePublishingConnector
        from app.social.publishing.base import PublishContext
        from app.social.publishing.errors import PublishingPlatformError

        connector = YouTubePublishingConnector(http_client=self.http_client)
        raw_privacy = (privacy_status or "").strip().lower()
        if not raw_privacy:
            effective_privacy = "private"
        elif raw_privacy in ("public", "unlisted", "private"):
            effective_privacy = raw_privacy
        else:
            raise ValidationError(
                f"Unsupported YouTube privacy status '{privacy_status}'. Must be private, unlisted, or public."
            )
        file_size = video_file.stat().st_size if video_file.exists() else 0
        ctx = PublishContext(
            job_id=f"direct_{uuid.uuid4().hex[:8]}",
            request_id=f"direct_req_{uuid.uuid4().hex[:8]}",
            owner_key="default",
            account_id=account_external_id or "direct",
            account_external_id=account_external_id or "channel",
            account_type="youtube_channel",
            scopes=["https://www.googleapis.com/auth/youtube.upload"],
            access_token=access_token,
            video_file=video_file,
            file_size_bytes=file_size,
            metadata={
                "title": title,
                "description": caption,
                "tags": [str(t).lstrip("#").strip() for t in tags if str(t).strip()],
                "hashtags": [str(t).strip() for t in tags if str(t).startswith("#")],
            },
            privacy_status=effective_privacy,
            max_poll_attempts=2,
            poll_interval_seconds=0.5,
        )
        try:
            connector.validate_metadata(ctx)
            session_id = connector.init_upload(ctx)
            video_id = connector.execute_upload(ctx, session_id)
            return video_id, f"https://youtube.com/shorts/{video_id}"
        except PublishingPlatformError as err:
            raise AppError(
                code=err.code,
                message=err.message,
                status_code=502 if err.category in ("network_error", "platform_unavailable") else 400,
            ) from err


class InstagramConnector(BasePlatformConnector):
    platform_id = "instagram"

    def publish(
        self,
        video_file: Path,
        *,
        title: str,
        caption: str,
        tags: List[str],
        privacy_status: str,
        account_external_id: Optional[str],
        access_token: str,
    ) -> Tuple[str, str]:
        if not account_external_id:
            raise ValidationError("Instagram publishing requires a connected Instagram Account ID.")

        url = f"https://graph.facebook.com/v19.0/{account_external_id}/media"
        params = {
            "media_type": "REELS",
            "caption": caption[:2200],
            "access_token": access_token,
        }
        with httpx.Client(timeout=60.0) as client:
            res = client.post(url, params=params)
            if res.status_code >= 400:
                raise AppError(
                    code="INSTAGRAM_API_ERROR",
                    message=f"Instagram API container creation failed (HTTP {res.status_code}).",
                    status_code=502,
                )
            container_id = res.json().get("id")
            pub_url = f"https://graph.facebook.com/v19.0/{account_external_id}/media_publish"
            pub_res = client.post(pub_url, params={"creation_id": container_id, "access_token": access_token})
            if pub_res.status_code >= 400:
                raise AppError(
                    code="INSTAGRAM_PUBLISH_ERROR",
                    message=f"Instagram media publish failed (HTTP {pub_res.status_code}).",
                    status_code=502,
                )
            media_id = pub_res.json().get("id", container_id)
            return media_id, f"https://instagram.com/reel/{media_id}"


class FacebookConnector(BasePlatformConnector):
    platform_id = "facebook"

    def publish(
        self,
        video_file: Path,
        *,
        title: str,
        caption: str,
        tags: List[str],
        privacy_status: str,
        account_external_id: Optional[str],
        access_token: str,
    ) -> Tuple[str, str]:
        target_id = account_external_id or "me"
        url = f"https://graph.facebook.com/v19.0/{target_id}/videos"
        with open(video_file, "rb") as vf:
            files = {"source": (video_file.name, vf, "video/mp4")}
            data = {
                "title": title[:100],
                "description": caption[:5000],
                "access_token": access_token,
            }
            with httpx.Client(timeout=120.0) as client:
                res = client.post(url, data=data, files=files)
                if res.status_code >= 400:
                    raise AppError(
                        code="FACEBOOK_API_ERROR",
                        message=f"Facebook API upload failed (HTTP {res.status_code}).",
                        status_code=502,
                    )
                vid = res.json().get("id", "fb_video")
                return vid, f"https://facebook.com/watch/?v={vid}"


CONNECTOR_REGISTRY: Dict[str, BasePlatformConnector] = {
    "youtube": YouTubeConnector(),
    "instagram": InstagramConnector(),
    "facebook": FacebookConnector(),
}


def get_connector(platform: str) -> BasePlatformConnector:
    connector = CONNECTOR_REGISTRY.get(platform)
    if not connector:
        raise ValidationError(f"Unsupported social platform '{platform}'.")
    return connector
