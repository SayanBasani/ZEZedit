"""Compatibility adapter re-exporting isolated social service."""

from app.social.connectors import PLATFORM_SPECS
from app.social.service import SocialService

__all__ = [
    "PLATFORM_SPECS",
    "SocialService",
]
