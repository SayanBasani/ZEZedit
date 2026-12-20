"""Background job coordination boundary for the isolated Social Publishing subsystem.

When `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED` is False, or when
`ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is missing/invalid, credential-related
background processing does not initialize (`is_initialized` remains False),
while ZEZEdit core startup proceeds normally.
"""

import logging
import threading
from typing import Optional

from app.core.config import Settings
from app.social.config import SocialSubsystemConfig, SocialEncryptionConfigError

logger = logging.getLogger("zezedit.social.jobs")


class SocialJobCoordinator:
    """Manages optional social publishing background workers."""

    def __init__(self, settings: Settings, *, poll_interval_seconds: float = 2.0) -> None:
        self._settings = settings
        self._config = SocialSubsystemConfig.from_settings(settings)
        self._initialized = False
        self._init_error: Optional[str] = None
        self._poll_interval = max(0.5, float(poll_interval_seconds))
        self._stop_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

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
        self._stop_event.clear()
        try:
            from app.core.storage import StorageLayout
            from app.social.publishing.repository import SocialPublishingRepository
            from app.social.publishing.scheduler import BulkSchedulerService

            layout = StorageLayout.from_root(self._settings.storage_root)
            if layout.db_file.exists():
                recovered = SocialPublishingRepository(layout.db_file).recover_interrupted_jobs()
                if recovered:
                    logger.info("Recovered %d interrupted social publishing job(s) on startup.", recovered)
                sched_rec = BulkSchedulerService(self._settings, layout.db_file).recover_on_startup()
                if sched_rec["interrupted_recovered"] or sched_rec["marked_overdue"]:
                    logger.info(
                        "Bulk scheduler startup recovery: interrupted=%d overdue=%d",
                        sched_rec["interrupted_recovered"],
                        sched_rec["marked_overdue"],
                    )
        except Exception as exc:
            logger.warning("Social publishing recovery skipped: %s", type(exc).__name__)

        self._worker_thread = threading.Thread(target=self._poll_loop, daemon=True, name="zezedit-social-scheduler")
        self._worker_thread.start()
        return True

    def _poll_loop(self) -> None:
        from app.core.storage import StorageLayout
        from app.social.publishing.scheduler import BulkSchedulerService

        while not self._stop_event.is_set():
            if self._initialized:
                try:
                    layout = StorageLayout.from_root(self._settings.storage_root)
                    if layout.db_file.exists():
                        svc = BulkSchedulerService(self._settings, layout.db_file)
                        claimed = svc.claim_next_due_job()
                        if claimed is not None:
                            job, token = claimed
                            svc.execute_claimed_job(job.id, token)
                            continue
                except Exception as exc:
                    logger.warning("Social bulk scheduler poll tick error: %s", type(exc).__name__)
            self._stop_event.wait(self._poll_interval)

    def stop(self) -> None:
        self._initialized = False
        self._stop_event.set()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=5.0)
        self._worker_thread = None
