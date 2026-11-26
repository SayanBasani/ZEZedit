"""Isolated Social Publishing subsystem boundary.

Core ZEZEdit modules must not depend on this package for startup, rendering,
analysis, project management, or media storage.
"""

from app.social.config import SocialSubsystemConfig, is_social_publishing_enabled

__all__ = [
    "SocialSubsystemConfig",
    "is_social_publishing_enabled",
]
