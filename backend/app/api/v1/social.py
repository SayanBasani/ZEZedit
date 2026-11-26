"""Compatibility adapter re-exporting isolated social API router."""

from app.social.router import get_social_service, router

__all__ = [
    "get_social_service",
    "router",
]
