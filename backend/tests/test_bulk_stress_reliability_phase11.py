"""Phase 11: Bulk Publishing Stress, Reliability, Idempotency, Recovery & Snapshot Tests.

Uses a dedicated temporary SQLite database, temporary test media, and deterministic
fake connectors (never touching live YouTube/Facebook/Instagram accounts or .env).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import threading
import time
import tracemalloc
import uuid
from typing import Any, Dict, List, Optional

import pytest

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.metadata.schemas import (
    BulkMetadataGenerateRequest,
    BulkMetadataTarget,
    MetadataDraftUpdateRequest,
    MetadataGenerateRequest,
    SharedMetadataContext,
    SharedMetadataUpdateRequest,
)
from app.social.metadata.service import SocialMetadataService
from app.social.metadata.validators import strip_incompatible_platform_fields
from app.social.config import SocialSubsystemConfig
from app.social.oauth import SocialCredentialCipher
from app.social.publishing.base import (
    PublishContext,
    PublishExecutionResult,
    PublishingConnector,
    StatusSyncResult,
)
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.errors import PublishingPlatformError
from app.social.publishing.scheduler import (
    BulkBatchCreateRequest,
    BulkScheduleItemInput,
    BulkSchedulerService,
)


class DeterministicFakeConnector(PublishingConnector):
    """Deterministic fake connector recording every attempt and snapshot in memory."""

    def __init__(self, platform: str, behavior_fn) -> None:
        super().__init__()
        self.platform_id = platform
        self.platform = platform
        self.behavior_fn = behavior_fn
        self.lock = threading.Lock()
        self.records: List[Dict[str, Any]] = []
        self.remote_ops: Dict[str, str] = {}

    def validate_capabilities(self, ctx: PublishContext) -> None:
        return None

    def validate_metadata(self, ctx: PublishContext) -> None:
        return None

    def init_upload(self, ctx: PublishContext) -> str:
        return f"sess_{ctx.job_id}"

    def execute_upload(self, ctx: PublishContext, session_id: str, progress_cb=None) -> str:
        if progress_cb:
            progress_cb(ctx.file_size_bytes, ctx.file_size_bytes, 100.0, "uploading")
        return f"media_{ctx.job_id}"

    def complete_publication(
        self, ctx: PublishContext, session_id: str, media_id: str, progress_cb=None
    ) -> PublishExecutionResult:
        started = datetime.now(timezone.utc).isoformat()
        with self.lock:
            attempt = sum(1 for r in self.records if r["job_id"] == ctx.job_id) + 1
        outcome = self.behavior_fn(ctx, attempt)
        rec = {
            "job_id": ctx.job_id,
            "request_id": ctx.request_id,
            "account_id": ctx.account_id,
            "platform": self.platform,
            "attempt": attempt,
            "metadata_snapshot": dict(ctx.metadata),
            "started_at": started,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "outcome": outcome.get("status", "unknown"),
            "remote_media_id": outcome.get("remote_media_id"),
        }
        with self.lock:
            self.records.append(rec)
            if outcome.get("remote_media_id"):
                self.remote_ops[ctx.job_id] = outcome["remote_media_id"]

        if outcome.get("raise_error"):
            raise outcome["raise_error"]

        return PublishExecutionResult(
            status=outcome.get("final_status", "published"),
            remote_session_id=session_id,
            remote_media_id=outcome["remote_media_id"],
            remote_publication_id=outcome["remote_media_id"],
            published_url=f"https://fake.{self.platform}.local/v/{outcome['remote_media_id']}",
            processing_state="succeeded",
            actual_privacy_status=ctx.privacy_status or "private",
        )

    def reconcile_status(self, ctx: PublishContext) -> Optional[PublishExecutionResult]:
        with self.lock:
            rid = self.remote_ops.get(ctx.job_id)
        if rid:
            return PublishExecutionResult(
                status="published",
                remote_media_id=rid,
                remote_publication_id=rid,
                published_url=f"https://fake.{self.platform}.local/v/{rid}",
                processing_state="succeeded",
                actual_privacy_status=ctx.privacy_status or "private",
            )
        return None

    def get_remote_status(self, ctx: PublishContext) -> StatusSyncResult:
        with self.lock:
            rid = self.remote_ops.get(ctx.job_id)
        if rid:
            return StatusSyncResult(
                remote_processing_status="processed",
                remote_publication_status="published",
                visibility_status=ctx.privacy_status or "private",
                remote_media_id=rid,
                remote_publication_id=rid,
                published_url=f"https://fake.{self.platform}.local/v/{rid}",
            )
        return StatusSyncResult(
            remote_processing_status="not_submitted",
            remote_publication_status="not_published",
            visibility_status="unknown",
        )


def _setup_stress_env(tmp_path: Path, video_count: int):
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    db_file = layout.db / "zezedit.db"
    migrations_dir = Path(__file__).resolve().parents[1] / "migrations"
    run_migrations(db_file, migrations_dir)

    settings = Settings(
        storage_root=storage_root,
        social_publishing_enabled=True,
        social_public_base_url="https://cdn.example-test.invalid",
        social_youtube_client_id="fake_yt_cid",
        social_youtube_client_secret="fake_yt_sec",
        social_meta_app_id="fake_meta_cid",
        social_meta_app_secret="fake_meta_sec",
        social_instagram_app_id="fake_ig_cid",
        social_instagram_app_secret="fake_ig_sec",
    )
    cipher = SocialCredentialCipher(SocialSubsystemConfig.from_settings(settings))
    now = "2026-12-03T10:00:00Z"

    dummy_mp4 = layout.exports / "sample_stress.mp4"
    dummy_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 1024)
    rel_path = dummy_mp4.relative_to(storage_root).as_posix()
    sha = hashlib.sha256(dummy_mp4.read_bytes()).hexdigest()

    export_ids: List[str] = []
    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, storage_subdir, created_at, updated_at) VALUES ('proj_s', 'Stress Project', '', 'proj_s', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO media_assets (
                id, project_id, original_filename, storage_path, media_type,
                file_size_bytes, sha256, duration_seconds, width, height, fps, created_at, updated_at
            ) VALUES ('med_s', 'proj_s', 'source_stress.mp4', ?, 'video', ?, ?, 60.0, 1080, 1920, 30.0, ?, ?)
            """,
            (rel_path, dummy_mp4.stat().st_size, sha, now, now),
        )
        for i in range(video_count):
            eid = f"exp_s_{i:03d}"
            export_ids.append(eid)
            conn.execute(
                """
                INSERT INTO exports (
                    id, project_id, media_asset_id, title, target_aspect_ratio,
                    output_filename, output_path, duration_seconds, file_size_bytes, status, created_at
                ) VALUES (?, 'proj_s', 'med_s', ?, '9:16', ?, ?, 20.0, ?, 'completed', ?)
                """,
                (eid, f"Stress Clip {i}", dummy_mp4.name, rel_path, dummy_mp4.stat().st_size, now),
            )
        for plat, aid, name, atype in [
            ("youtube", "acc_yt_1", "Fake YT Channel", "channel"),
            ("facebook", "acc_fb_1", "Fake FB Page", "facebook_page"),
            ("instagram", "acc_ig_1", "Fake IG Pro", "business"),
        ]:
            enc_tok = cipher.encrypt(f"fake_tok_{aid}", account_id=aid, platform=plat)
            conn.execute(
                """
                INSERT INTO social_accounts (
                    id, owner_key, platform, account_id, account_name, account_type,
                    access_token_enc, scopes_json, created_at, updated_at
                ) VALUES (?, 'default', ?, ?, ?, ?, ?, '["publish"]', ?, ?)
                """,
                (aid, plat, f"ext_{aid}", name, atype, enc_tok, now, now),
            )
    import httpx

    fast_fail = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
    SocialMetadataService(settings, db_file, http_client=fast_fail).generate_bulk_metadata(
        BulkMetadataGenerateRequest(
            items=[BulkMetadataTarget(project_id="proj_s", export_id=eid) for eid in export_ids],
            platforms=["youtube", "facebook", "instagram"],
            topic="Stress Test",
        )
    )
    fast_fail.close()
    return settings, db_file, export_ids


def _build_scheduler_with_fakes(settings: Settings, db_file: Path, connectors: Dict[str, DeterministicFakeConnector]):
    import httpx

    fast_fail = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))

    class TestCoordinator(MultiPublishCoordinator):
        def _connector_for(self, platform: str):
            return connectors[platform]

    class TestBulkScheduler(BulkSchedulerService):
        def _coordinator(self) -> MultiPublishCoordinator:
            return TestCoordinator(self.settings, self.db_path, http_client=fast_fail)

    return TestBulkScheduler(settings, db_file)


def test_phase11_36_video_stress_mixed_platform_outcomes(tmp_path: Path):
    settings, db_file, export_ids = _setup_stress_env(tmp_path, 36)

    def yt_beh(ctx: PublishContext, att: int):
        return {"status": "published", "remote_media_id": f"yt_{ctx.job_id}"}

    def fb_beh(ctx: PublishContext, att: int):
        # Every 6th FB job fails transiently on attempt 1, then succeeds on manual retry (attempt 2)
        if ctx.metadata.get("clip_index", 0) % 6 == 0 and att == 1:
            return {
                "status": "transient_fail",
                "raise_error": PublishingPlatformError(
                    category="network_error",
                    code="FB_503",
                    message="Simulated transient 503",
                    retry_strategy="safe_automatic_retry",
                    retry_after_seconds=0.01,
                ),
            }
        return {"status": "published", "remote_media_id": f"fb_{ctx.job_id}"}

    def ig_beh(ctx: PublishContext, att: int):
        # Every 9th IG job fails permanently
        if ctx.metadata.get("clip_index", 0) % 9 == 0:
            return {
                "status": "perm_fail",
                "raise_error": PublishingPlatformError(
                    category="permission_denied",
                    code="IG_PERM_DENIED",
                    message="Simulated permanent permission failure",
                    retry_strategy="manual_intervention_required",
                ),
            }
        return {"status": "published", "remote_media_id": f"ig_{ctx.job_id}"}

    connectors = {
        "youtube": DeterministicFakeConnector("youtube", yt_beh),
        "facebook": DeterministicFakeConnector("facebook", fb_beh),
        "instagram": DeterministicFakeConnector("instagram", ig_beh),
    }
    sched = _build_scheduler_with_fakes(settings, db_file, connectors)

    items: List[BulkScheduleItemInput] = []
    for idx, eid in enumerate(export_ids):
        for plat, aid in [("youtube", "acc_yt_1"), ("facebook", "acc_fb_1"), ("instagram", "acc_ig_1")]:
            items.append(
                BulkScheduleItemInput(
                    project_id="proj_s",
                    export_id=eid,
                    account_id=aid,
                    platform=plat,  # type: ignore[arg-type]
                    privacy_status="private",
                    metadata={"title": f"Clip {idx} ({plat})", "clip_index": idx},
                )
            )

    batch = sched.create_batch(
        BulkBatchCreateRequest(
            name="36-Video Stress",
            idempotency_key="stress_36_key",
            schedule_mode="immediate",
            confirmed_by_user=True,
            items=items,
        )
    )
    assert len(batch.jobs) == 108  # 36 * 3

    # Claim and execute all 108 jobs
    future_now = datetime.now(timezone.utc) + timedelta(seconds=5)
    while True:
        claimed = sched.claim_next_due_job(now_utc=future_now)
        if not claimed:
            break
        job, token = claimed
        sched.execute_claimed_job(job.id, token)

    after_pass1 = sched.get_batch(batch.id)
    assert after_pass1 is not None
    fb_failed = [j for j in after_pass1.jobs if j.platform == "facebook" and j.status == "failed"]
    assert len(fb_failed) == 6
    for j in fb_failed:
        sched.retry_job(j.id)

    final_batch = sched.get_batch(batch.id)
    assert final_batch is not None
    assert final_batch.status == "partially_failed"
    yt_pub = [j for j in final_batch.jobs if j.platform == "youtube" and j.status == "published"]
    fb_pub = [j for j in final_batch.jobs if j.platform == "facebook" and j.status == "published"]
    ig_pub = [j for j in final_batch.jobs if j.platform == "instagram" and j.status == "published"]
    ig_blk = [j for j in final_batch.jobs if j.platform == "instagram" and j.status == "requires_user_action"]
    assert len(yt_pub) == 36
    assert len(fb_pub) == 36
    assert len(ig_pub) == 32
    assert len(ig_blk) == 4
    # Zero duplicate YT or IG remote operations
    assert len(connectors["youtube"].records) == 36
    assert len(connectors["instagram"].records) == 36


def test_phase11_100_video_stress_concurrency_and_db_integrity(tmp_path: Path):
    settings, db_file, export_ids = _setup_stress_env(tmp_path, 100)
    db_size_before = db_file.stat().st_size
    tracemalloc.start()

    def ok_beh(ctx: PublishContext, att: int):
        return {"status": "published", "remote_media_id": f"{ctx.account_id}_{ctx.job_id}"}

    connectors = {
        "youtube": DeterministicFakeConnector("youtube", ok_beh),
        "facebook": DeterministicFakeConnector("facebook", ok_beh),
        "instagram": DeterministicFakeConnector("instagram", ok_beh),
    }
    sched = _build_scheduler_with_fakes(settings, db_file, connectors)

    items = [
        BulkScheduleItemInput(
            project_id="proj_s",
            export_id=eid,
            account_id=aid,
            platform=plat,  # type: ignore[arg-type]
            privacy_status="private",
            metadata={"title": f"100-Clip {idx} ({plat})"},
        )
        for idx, eid in enumerate(export_ids)
        for plat, aid in [("youtube", "acc_yt_1"), ("facebook", "acc_fb_1"), ("instagram", "acc_ig_1")]
    ]
    t0 = time.perf_counter()
    batch = sched.create_batch(
        BulkBatchCreateRequest(
            name="100-Video Stress",
            idempotency_key="stress_100_key",
            schedule_mode="immediate",
            confirmed_by_user=True,
            items=items,
        )
    )
    submit_sec = time.perf_counter() - t0
    assert len(batch.jobs) == 300

    # Controlled 4-worker concurrent claiming & execution
    future_now = datetime.now(timezone.utc) + timedelta(seconds=5)
    lock_errors: List[str] = []

    def worker_loop():
        while True:
            try:
                claimed = sched.claim_next_due_job(now_utc=future_now)
                if not claimed:
                    break
                job, token = claimed
                sched.execute_claimed_job(job.id, token)
            except Exception as exc:
                lock_errors.append(str(exc))
                break

    t1 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(worker_loop) for _ in range(4)]
        for f in futs:
            f.result()
    exec_sec = time.perf_counter() - t1
    _, peak_mem_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert lock_errors == []
    final_batch = sched.get_batch(batch.id)
    assert final_batch is not None
    assert final_batch.status == "completed"
    assert all(j.status == "published" for j in final_batch.jobs)
    assert len(connectors["youtube"].records) == 100
    assert len(connectors["facebook"].records) == 100
    assert len(connectors["instagram"].records) == 100

    with sqlite_session(db_file) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        fk_check = conn.execute("PRAGMA foreign_key_check").fetchall()
    db_size_after = db_file.stat().st_size
    print(
        f"\n[100-VIDEO METRICS] submit_sec={submit_sec:.3f} exec_sec={exec_sec:.3f} "
        f"peak_mem_kb={peak_mem_bytes/1024:.1f} db_before={db_size_before} db_after={db_size_after}"
    )
    assert tuple(integrity) == ("ok",)
    assert fk_check == []
    assert submit_sec >= 0 and exec_sec >= 0 and peak_mem_bytes > 0 and db_size_after >= db_size_before


def test_phase11_idempotency_retries_quota_and_crash_recovery(tmp_path: Path):
    settings, db_file, export_ids = _setup_stress_env(tmp_path, 4)

    attempt_log: Dict[str, int] = {}

    def complex_beh(ctx: PublishContext, att: int):
        attempt_log[ctx.job_id] = att
        mode = ctx.metadata.get("sim_mode", "ok")
        if mode == "rate_limit_then_ok" and att == 1:
            return {
                "status": "rate_limited",
                "raise_error": PublishingPlatformError(
                    category="rate_limited",
                    code="HTTP_429",
                    message="Rate limited",
                    retry_strategy="safe_automatic_retry",
                    retry_after_seconds=0.01,
                ),
            }
        if mode == "quota_exceeded":
            return {
                "status": "quota_exceeded",
                "raise_error": PublishingPlatformError(
                    category="quota_exceeded",
                    code="YT_QUOTA_EXCEEDED",
                    message="Daily quota exhausted",
                    retry_strategy="manual_intervention_required",
                    quota_reset_required=True,
                ),
            }
        if mode == "timeout_after_remote":
            if att == 1:
                # Record remote op first, then raise outcome_unknown
                return {
                    "status": "outcome_unknown",
                    "remote_media_id": f"remote_ok_{ctx.job_id}",
                    "raise_error": PublishingPlatformError(
                        category="outcome_unknown",
                        code="READ_TIMEOUT",
                        message="Timed out after remote upload",
                        retry_strategy="reconcile_remote_status_first",
                    ),
                }
        return {"status": "published", "remote_media_id": f"ok_{ctx.job_id}"}

    connectors = {
        "youtube": DeterministicFakeConnector("youtube", complex_beh),
        "facebook": DeterministicFakeConnector("facebook", complex_beh),
        "instagram": DeterministicFakeConnector("instagram", complex_beh),
    }
    sched = _build_scheduler_with_fakes(settings, db_file, connectors)

    # 1. Batch idempotency
    req = BulkBatchCreateRequest(
        name="Idempotency Batch",
        idempotency_key="idem_batch_1",
        schedule_mode="immediate",
        confirmed_by_user=True,
        items=[
            BulkScheduleItemInput(
                project_id="proj_s",
                export_id=export_ids[0],
                account_id="acc_yt_1",
                platform="youtube",
                metadata={"sim_mode": "rate_limit_then_ok"},
            ),
            BulkScheduleItemInput(
                project_id="proj_s",
                export_id=export_ids[1],
                account_id="acc_yt_1",
                platform="youtube",
                metadata={"sim_mode": "quota_exceeded"},
            ),
            BulkScheduleItemInput(
                project_id="proj_s",
                export_id=export_ids[2],
                account_id="acc_fb_1",
                platform="facebook",
                metadata={"sim_mode": "timeout_after_remote"},
            ),
        ],
    )
    b1 = sched.create_batch(req)
    b2 = sched.create_batch(req)
    assert b1.id == b2.id and len(b1.jobs) == 3

    future_now = datetime.now(timezone.utc) + timedelta(seconds=5)
    for _ in range(3):
        c = sched.claim_next_due_job(now_utc=future_now)
        assert c is not None
        sched.execute_claimed_job(c[0].id, c[1])

    after = sched.get_batch(b1.id)
    assert after is not None
    j_429, j_quota, j_unk = after.jobs
    # Coordinator automatically retried HTTP 429 once and succeeded
    assert j_429.status == "published"
    assert len([r for r in connectors["youtube"].records if r["job_id"] == j_429.publish_job_id]) == 2
    assert j_quota.status == "requires_user_action"

    # Reconcile outcome_unknown job -> resolves to published without duplicate upload
    assert j_unk.status == "outcome_unknown"
    reconciled = sched.retry_job(j_unk.id)
    assert reconciled.status == "published"
    assert len(connectors["facebook"].records) == 1  # No duplicate upload!

    # Respects Retry-After in backoff calculation (bounded by max_seconds=30.0)
    from app.social.publishing.coordinator import compute_backoff_delay_seconds

    assert compute_backoff_delay_seconds(0, retry_after_seconds=12) == 12.0
    assert compute_backoff_delay_seconds(0, retry_after_seconds=45) == 30.0

    # Crash recovery: simulate interrupted 'publishing' job + due 'scheduled' job
    with sqlite_session(db_file) as conn:
        conn.execute(
            "UPDATE scheduled_publications SET status = 'publishing', worker_claim_token = 'stale_tok' WHERE id = ?",
            (j_quota.id,),
        )
    rec_res = sched.recover_on_startup(now_utc=future_now)
    assert rec_res["interrupted_recovered"] == 1
    assert sched.get_job(j_quota.id).status == "overdue"
    assert sched.get_job(j_429.id).status == "published"  # Completed job untouched!


def test_phase11_metadata_snapshot_immutability_and_isolation(tmp_path: Path):
    settings, db_file, export_ids = _setup_stress_env(tmp_path, 2)
    meta_svc = SocialMetadataService(settings, db_file)

    # Generate independent metadata for exp_0 and exp_1
    meta_svc.generate_metadata(
        MetadataGenerateRequest(
            project_id="proj_s",
            export_id=export_ids[0],
            platforms=["youtube", "facebook", "instagram"],
            topic="Topic Zero",
        )
    )
    meta_svc.update_draft(
        export_ids[0],
        "youtube",
        MetadataDraftUpdateRequest(
            project_id="proj_s",
            metadata={"title": "Locked Snapshot Title 0", "tags": ["clip0", "gaming"]},
            locked_fields=["title"],
        ),
    )

    connectors = {
        "youtube": DeterministicFakeConnector(
            "youtube", lambda ctx, att: {"status": "published", "remote_media_id": f"yt_{ctx.job_id}"}
        ),
        "facebook": DeterministicFakeConnector(
            "facebook", lambda ctx, att: {"status": "published", "remote_media_id": f"fb_{ctx.job_id}"}
        ),
        "instagram": DeterministicFakeConnector(
            "instagram", lambda ctx, att: {"status": "published", "remote_media_id": f"ig_{ctx.job_id}"}
        ),
    }
    sched = _build_scheduler_with_fakes(settings, db_file, connectors)

    submitted_yt_meta = {"title": "Locked Snapshot Title 0", "description": "Original Snap Desc", "tags": ["clip0"]}
    submitted_fb_meta = strip_incompatible_platform_fields(
        "facebook", {"description": "FB Snap Desc", "tags": ["should_strip"], "hashtags": ["#FB"]}
    )
    assert "tags" not in submitted_fb_meta

    batch = sched.create_batch(
        BulkBatchCreateRequest(
            name="Snapshot Immutability",
            idempotency_key="snap_immut_1",
            schedule_mode="immediate",
            confirmed_by_user=True,
            items=[
                BulkScheduleItemInput(
                    project_id="proj_s",
                    export_id=export_ids[0],
                    account_id="acc_yt_1",
                    platform="youtube",
                    metadata=submitted_yt_meta,
                ),
                BulkScheduleItemInput(
                    project_id="proj_s",
                    export_id=export_ids[0],
                    account_id="acc_fb_1",
                    platform="facebook",
                    metadata=submitted_fb_meta,
                ),
            ],
        )
    )

    # Mutate metadata draft AFTER batch submission
    meta_svc.update_shared_context(
        export_ids[0],
        SharedMetadataUpdateRequest(
            project_id="proj_s",
            shared=SharedMetadataContext(topic="Post-Submit Mutated Topic"),
        ),
    )
    meta_svc.update_draft(
        export_ids[0],
        "youtube",
        MetadataDraftUpdateRequest(
            project_id="proj_s",
            metadata={"title": "Post-Submit Edited Title", "description": "Post-Submit Edited Desc"},
        ),
    )

    # Execute submitted jobs -> fake connector must receive original submitted snapshot!
    future_now = datetime.now(timezone.utc) + timedelta(seconds=5)
    while True:
        c = sched.claim_next_due_job(now_utc=future_now)
        if not c:
            break
        sched.execute_claimed_job(c[0].id, c[1])

    yt_rec = connectors["youtube"].records[0]
    fb_rec = connectors["facebook"].records[0]
    assert yt_rec["metadata_snapshot"]["title"] == "Locked Snapshot Title 0"
    assert yt_rec["metadata_snapshot"]["description"] == "Original Snap Desc"
    assert "tags" not in fb_rec["metadata_snapshot"]
