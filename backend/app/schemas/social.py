"""Compatibility adapter re-exporting isolated social schemas."""

from app.social.schemas import (
    ManualFallbackDataRequest,
    ManualFallbackDataResponse,
    SocialAccountConnectRequest,
    SocialAccountResponse,
    SocialPlatformInfo,
    SocialPlatformSpecs,
    SocialPlatformType,
    SocialPublicationRecordResponse,
    SocialPublishRequest,
    SocialPublishResponse,
)

__all__ = [
    "ManualFallbackDataRequest",
    "ManualFallbackDataResponse",
    "SocialAccountConnectRequest",
    "SocialAccountResponse",
    "SocialPlatformInfo",
    "SocialPlatformSpecs",
    "SocialPlatformType",
    "SocialPublicationRecordResponse",
    "SocialPublishRequest",
    "SocialPublishResponse",
]
