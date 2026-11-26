"""Background job coordination boundary for the isolated Social Publishing subsystem.

When `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED` is False, or when
`ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is missing/invalid, credential-related
background processing does not initialize (`is_initialized` remains False),
while ZEZEdit core startup proceeds normally.
"""

import logging
from typing import Optional

from app.core.config import Settings
from app.social.config import SocialSubsystemConfig, SocialEncryptionConfigError

logger = logging.getLogger("zezedit.social.jobs")


class SocialJobCoordinator:
    """Manages optional social publishing background workers."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._config = SocialSubsystemConfig.from_settings(settings)
        self._initialized = False
        self._init_error: Optional[str] = None

    @property
    def is_initialized(self) -> bool:
        return self._initialized

    @property
    def init_error(self) -> Optional[str]:
        return self._init_error

    def start(self) -> bool:
        """Initialize social background integration only if enabled AND securely configured."""
        if not self._config.enabled:
            self._initialized = False
            self._init_error = "Social publishing feature flag is disabled."
            return False

        try:
            self._config.get_master_key_bytes()
        except SocialEncryptionConfigError as exc:
            self._initialized = False
            self._init_error = exc.message
            logger.warning(
                "Social background worker skipped initialization: %s",
                exc.code,
            )
            return False

        self._initialized = True
        self._init_error = None
        try:
            from app.core.storage import StorageLayout
            from app.social.publishing.repository import SocialPublishingRepository

            layout = StorageLayout.from_root(self._settings.storage_root)
            if layout.db_file.exists():
                recovered = SocialPublishingRepository(layout.db_file).recover_interrupted_jobs()
                if recovered:
                    logger.info("Recovered %d interrupted social publishing job(s) on startup.", recovered)
        except Exception as exc:
            logger.warning("Social publishing recovery skipped: %s", type(exc).__name__)
        return True

    def stop(self) -> None:
        self._initialized = False
