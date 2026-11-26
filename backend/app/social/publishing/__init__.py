"""Stage 6 Multi-Destination Social Publishing package."""

from app.social.publishing.base import PublishingConnector, PublishContext, PublishExecutionResult
from app.social.publishing.errors import ErrorCategory, PublishingPlatformError, RetryStrategy

__all__ = [
    "ErrorCategory",
    "PublishContext",
    "PublishExecutionResult",
    "PublishingConnector",
    "PublishingPlatformError",
    "RetryStrategy",
]
