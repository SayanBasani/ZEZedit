"""Phase 5 Persistent Bulk Scheduling Service (BP-01 to BP-10).

Manages publication_batches and scheduled_publications using SQLite persistence,
atomic worker claiming, DST-aware timezone validation, overdue recovery, and
delegation to MultiPublishCoordinator for platform-specific execution.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.db.connection import sqlite_session
from app.social.publishing.coordinator import MultiPublishCoordinator
from app.social.publishing.schemas import MultiPublishSubmitRequest, PublishJobResponse
from app.social.publishing.storage import is_public_https_base_url

logger = logging.getLogger("zezedit.social.scheduler")

SUPPORTED_INTERVAL_MINUTES = (5, 15, 30, 60, 90, 360, 720, 1440, 2880)
YOUTUBE_DAILY_QUOTA_UNITS = 10000
YOUTUBE_UPLOAD_QUOTA_COST = 1600
YOUTUBE_DAILY_UPLOAD_CAP = YOUTUBE_DAILY_QUOTA_UNITS // YOUTUBE_UPLOAD_QUOTA_COST  # 6 uploads/day
ScheduleMode = Literal["immediate", "sequential", "custom"]
ScheduledJobStatus = Literal[
    "scheduled",
    "overdue",
    "paused",
    "publishing",
    "published",
    "scheduled_on_platform",
    "failed",
    "blocked",
    "requires_user_action",
    "outcome_unknown",
    "cancelled",
]


class BulkScheduleItemInput(BaseModel):
    project_id: str
    export_id: str
    account_id: str
    platform: Literal["youtube", "facebook", "instagram"]
    privacy_status: Literal["private", "unlisted", "public"] = "private"
    metadata: Dict[str, Any] = Field(default_factory=dict)
    custom_scheduled_at: Optional[str] = None
    fold: Optional[int] = Field(default=None, ge=0, le=1)


class BulkBatchCreateRequest(BaseModel):
    name: str = ""
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    schedule_mode: ScheduleMode = "immediate"
    interval_minutes: Optional[int] = None
    timezone: str = "UTC"
    start_at: Optional[str] = None
    start_fold: Optional[int] = Field(default=None, ge=0, le=1)
    upload_strategy: Literal["local_queue", "youtube_native_publish_at"] = "local_queue"
    confirmed_by_user: bool = False
    items: List[BulkScheduleItemInput] = Field(..., min_length=1)


class BulkBatchValidateRequest(BaseModel):
    items: List[BulkScheduleItemInput] = Field(..., min_length=1)


class BulkItemEligibility(BaseModel):
    export_id: str
    account_id: str
    platform: str
    eligible: bool
    reason_code: Optional[str] = None
    reason_message: Optional[str] = None


class BulkBatchValidateResponse(BaseModel):
    all_eligible: bool
    items: List[BulkItemEligibility]


class ScheduledPublicationResponse(BaseModel):
    id: str
    batch_id: str
    owner_key: str
    project_id: str
    export_id: str
    account_id: str
    account_name: Optional[str] = None
    export_title: Optional[str] = None
    platform: str
    order_index: int
    schedule_mode: str
    scheduled_at_utc: str
    timezone: str
    privacy_status: str
    metadata_snapshot: Dict[str, Any] = Field(default_factory=dict)
    status: str
    attempt_count: int = 0
    publish_request_id: Optional[str] = None
    publish_job_id: Optional[str] = None
    bytes_uploaded: int = 0
    total_bytes: int = 0
    progress_percent: Optional[float] = None
    upload_stage: Optional[str] = None
    remote_media_id: Optional[str] = None
    published_url: Optional[str] = None
    last_error_code: Optional[str] = None
    last_error_message: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    created_at: str
    updated_at: str


class PublicationBatchResponse(BaseModel):
    id: str
    owner_key: str
    name: str
    idempotency_key: str
    schedule_mode: str
    interval_minutes: Optional[int] = None
    timezone: str
    start_at_utc: Optional[str] = None
    status: str
    created_at: str
    updated_at: str
    jobs: List[ScheduledPublicationResponse] = Field(default_factory=list)


class BulkReorderRequest(BaseModel):
    ordered_job_ids: List[str] = Field(..., min_length=1)


class BulkRescheduleRequest(BaseModel):
    scheduled_at: str
    timezone: str = "UTC"
    fold: Optional[int] = Field(default=None, ge=0, le=1)


class OverdueRecoverRequest(BaseModel):
    action: Literal["publish_now", "reschedule", "cancel"]
    scheduled_at: Optional[str] = None
    timezone: str = "UTC"
    fold: Optional[int] = Field(default=None, ge=0, le=1)


def _nth_sunday(year: int, month: int, nth: int) -> int:
    first_wd = datetime(year, month, 1).weekday()  # Mon=0..Sun=6
    first_sun = 1 + ((6 - first_wd) % 7)
    return first_sun + (nth - 1) * 7


def _last_sunday(year: int, month: int) -> int:
    next_m = datetime(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
    last_day = (next_m - timedelta(days=1)).day
    last_wd = datetime(year, month, last_day).weekday()
    return last_day - ((last_wd + 1) % 7)


class _RuleDSTTz(tzinfo):
    """Lightweight stdlib DST tzinfo fallback for Windows environments without tzdata."""

    def __init__(self, name: str, std_hours: float, dst_hours: float, rule: str) -> None:
        self._name = name
        self._std = timedelta(hours=std_hours)
        self._dst = timedelta(hours=dst_hours)
        self._rule = rule  # "us" | "eu" | "fixed"

    def _is_dst(self, dt: datetime) -> bool:
        if self._rule == "fixed" or self._std == self._dst:
            return False
        y = dt.year
        naive = dt.replace(tzinfo=None)
        if self._rule == "us":
            # 2nd Sunday in March 02:00 -> 1st Sunday in November 02:00
            start = datetime(y, 3, _nth_sunday(y, 3, 2), 2, 0)
            end = datetime(y, 11, _nth_sunday(y, 11, 1), 2, 0)
            if naive < start or naive >= end:
                return False
            # Ambiguous hour 01:00-02:00 on fall-back day
            if end - timedelta(hours=1) <= naive < end:
                return dt.fold == 0
            return True
        if self._rule == "eu":
            start = datetime(y, 3, _last_sunday(y, 3), 1, 0)
            end = datetime(y, 10, _last_sunday(y, 10), 1, 0)
            return start <= naive < end
        return False

    def utcoffset(self, dt: Optional[datetime]) -> timedelta:
        if dt is None:
            return self._std
        return self._dst if self._is_dst(dt) else self._std

    def dst(self, dt: Optional[datetime]) -> timedelta:
        if dt is None:
            return timedelta(0)
        return (self._dst - self._std) if self._is_dst(dt) else timedelta(0)

    def tzname(self, dt: Optional[datetime]) -> str:
        return self._name


_FALLBACK_TZ_RULES: Dict[str, tuple[float, float, str]] = {
    "America/New_York": (-5, -4, "us"),
    "America/Chicago": (-6, -5, "us"),
    "America/Denver": (-7, -6, "us"),
    "America/Los_Angeles": (-8, -7, "us"),
    "Europe/London": (0, 1, "eu"),
    "Europe/Berlin": (1, 2, "eu"),
    "Asia/Kolkata": (5.5, 5.5, "fixed"),
    "Asia/Tokyo": (9, 9, "fixed"),
    "Australia/Sydney": (10, 10, "fixed"),
}


_TIMEZONE_ALIASES: Dict[str, str] = {
    "Asia/Calcutta": "Asia/Kolkata",
    "Calcutta": "Asia/Kolkata",
    "UTC": "UTC",
    "Etc/UTC": "UTC",
    "Z": "UTC",
}
_AMBIGUOUS_TZ_ABBREVS = {"IST", "CL", "CU", "CST", "EST", "PST", "MST", "EDT", "PDT", "CDT", "GMT", "BST"}


def canonicalize_timezone(timezone_name: str) -> str:
    """Normalize legacy IANA aliases (e.g. Asia/Calcutta -> Asia/Kolkata) and reject ambiguous abbreviations."""
    name = (timezone_name or "UTC").strip()
    if not name:
        return "UTC"
    if name.upper() in _AMBIGUOUS_TZ_ABBREVS:
        raise ValidationError(
            f"Ambiguous timezone abbreviation '{timezone_name}' is not supported; use a canonical IANA timezone such as 'Asia/Kolkata'."
        )
    for alias, target in _TIMEZONE_ALIASES.items():
        if name.lower() == alias.lower():
            return target
    _resolve_timezone(name)
    return name


def _resolve_timezone(timezone_name: str) -> tzinfo:
    name = (timezone_name or "UTC").strip()
    if name.upper() in _AMBIGUOUS_TZ_ABBREVS:
        raise ValidationError(
            f"Ambiguous timezone abbreviation '{timezone_name}' is not supported; use a canonical IANA timezone such as 'Asia/Kolkata'."
        )
    for alias, target in _TIMEZONE_ALIASES.items():
        if name.lower() == alias.lower():
            name = target
            break
    if name.upper() in ("UTC", "ETC/UTC", "Z"):
        return timezone.utc
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name in _FALLBACK_TZ_RULES:
            std_h, dst_h, rule = _FALLBACK_TZ_RULES[name]
            return _RuleDSTTz(name, std_h, dst_h, rule)
        raise ValidationError(f"Unknown timezone '{timezone_name}'.")


def parse_local_datetime_to_utc(
    raw_dt: str,
    timezone_name: str = "UTC",
    *,
    fold: Optional[int] = None,
    now_utc: Optional[datetime] = None,
    require_future: bool = True,
) -> str:
    """Parse an ISO-8601 local or offset-aware timestamp into canonical UTC ISO string.

    Rejects nonexistent DST spring-forward times and ambiguous DST fall-back times
    unless `fold` (0 or 1) is explicitly specified.
    """
    text = (raw_dt or "").strip()
    if not text:
        raise ValidationError("Scheduled date/time is required.")
    tz = _resolve_timezone(timezone_name)

    norm = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(norm)
    except ValueError as exc:
        raise ValidationError(f"Invalid ISO-8601 date/time '{raw_dt}'.") from exc

    if parsed.tzinfo is not None:
        dt_utc = parsed.astimezone(timezone.utc)
    else:
        # Naive local wall-clock time: validate against DST gaps and folds
        probe0 = parsed.replace(tzinfo=tz, fold=0)
        probe1 = parsed.replace(tzinfo=tz, fold=1)
        utc0 = probe0.astimezone(timezone.utc)
        utc1 = probe1.astimezone(timezone.utc)

        # Nonexistent DST gap check: round-trip back to tz must match wall-clock
        rt0 = utc0.astimezone(tz).replace(tzinfo=None)
        if rt0 != parsed:
            raise ValidationError(
                f"Local time '{raw_dt}' does not exist in timezone '{timezone_name}' due to daylight saving transition."
            )
        # Ambiguous DST fall-back check: utc0 != utc1
        if utc0 != utc1:
            if fold is None:
                raise ValidationError(
                    f"Local time '{raw_dt}' is ambiguous in timezone '{timezone_name}' due to daylight saving fallback. "
                    "Explicitly specify fold=0 or fold=1."
                )
            dt_utc = utc0 if fold == 0 else utc1
        else:
            dt_utc = utc0

    ref_now = now_utc or datetime.now(timezone.utc)
    if require_future and dt_utc <= ref_now:
        raise ValidationError("Scheduled date/time must be in the future.")

    return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def compute_sequential_schedule_utc(
    start_at: str,
    timezone_name: str,
    count: int,
    interval_minutes: int,
    *,
    fold: Optional[int] = None,
    now_utc: Optional[datetime] = None,
) -> List[str]:
    if interval_minutes < 1 or interval_minutes > 43200:
        raise ValidationError(
            f"Invalid interval '{interval_minutes}' minutes. Must be between 1 and 43200 minutes (30 days)."
        )
    start_utc_iso = parse_local_datetime_to_utc(
        start_at, timezone_name, fold=fold, now_utc=now_utc, require_future=True
    )
    start_dt = datetime.fromisoformat(start_utc_iso.replace("Z", "+00:00"))
    return [
        (start_dt + timedelta(minutes=idx * interval_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for idx in range(count)
    ]


def derive_batch_status(job_statuses: List[str]) -> str:
    if not job_statuses:
        return "queued"
    s_set = set(job_statuses)
    if s_set == {"cancelled"}:
        return "cancelled"
    if s_set <= {"published", "scheduled_on_platform"}:
        return "completed"
    if "publishing" in s_set:
        return "running"
    if "paused" in s_set and not (s_set & {"scheduled", "overdue"}):
        return "paused"
    if s_set & {"failed", "blocked", "requires_user_action", "outcome_unknown", "overdue"}:
        if s_set & {"scheduled", "paused"}:
            return "partially_failed"
        return "partially_failed" if len(s_set) > 1 or ("published" in s_set) else next(iter(s_set))
    return "scheduled"


class BulkSchedulerService:
    """Persistent bulk scheduling & atomic execution service."""

    def __init__(
        self,
        settings: Settings,
        db_path: Path,
        *,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self.settings = settings
        self.db_path = db_path
        self.http_client = http_client

    def _coordinator(self) -> MultiPublishCoordinator:
        return MultiPublishCoordinator(self.settings, self.db_path, http_client=self.http_client)

    def _row_to_job(self, row: Any) -> ScheduledPublicationResponse:
        keys = row.keys()
        bytes_uploaded = 0
        total_bytes = 0
        progress_percent: Optional[float] = None
        upload_stage: Optional[str] = None
        pub_job_id = row["publish_job_id"]
        if pub_job_id:
            try:
                with sqlite_session(self.db_path) as conn:
                    jrow = conn.execute(
                        "SELECT upload_bytes_sent, upload_total_bytes, current_stage, status FROM social_publish_jobs WHERE id = ?",
                        (pub_job_id,),
                    ).fetchone()
                    if jrow:
                        bytes_uploaded = int(jrow["upload_bytes_sent"] or 0)
                        total_bytes = int(jrow["upload_total_bytes"] or 0)
                        upload_stage = str(jrow["current_stage"] or jrow["status"] or "") or None
                        if total_bytes > 0:
                            progress_percent = round(min(100.0, (bytes_uploaded / total_bytes) * 100.0), 1)
            except Exception:
                pass
        return ScheduledPublicationResponse(
            id=row["id"],
            batch_id=row["batch_id"],
            owner_key=row["owner_key"],
            project_id=row["project_id"],
            export_id=row["export_id"],
            account_id=row["account_id"],
            account_name=row["account_name"] if "account_name" in keys else None,
            export_title=row["export_title"] if "export_title" in keys else None,
            platform=row["platform"],
            order_index=row["order_index"],
            schedule_mode=row["schedule_mode"],
            scheduled_at_utc=row["scheduled_at_utc"],
            timezone=row["timezone"],
            privacy_status=row["privacy_status"],
            metadata_snapshot=json.loads(row["metadata_snapshot_json"] or "{}"),
            status=row["status"],
            attempt_count=row["attempt_count"],
            publish_request_id=row["publish_request_id"],
            publish_job_id=pub_job_id,
            bytes_uploaded=bytes_uploaded,
            total_bytes=total_bytes,
            progress_percent=progress_percent,
            upload_stage=upload_stage,
            remote_media_id=row["remote_media_id"],
            published_url=row["published_url"],
            last_error_code=row["last_error_code"],
            last_error_message=row["last_error_message"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _refresh_batch_status(self, conn: Any, batch_id: str, now_iso: str) -> None:
        rows = conn.execute(
            "SELECT status FROM scheduled_publications WHERE batch_id = ?",
            (batch_id,),
        ).fetchall()
        new_status = derive_batch_status([r["status"] for r in rows])
        conn.execute(
            "UPDATE publication_batches SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, now_iso, batch_id),
        )

    def validate_items(
        self, req: BulkBatchValidateRequest, *, owner_key: str = "default"
    ) -> BulkBatchValidateResponse:
        results: List[BulkItemEligibility] = []
        with sqlite_session(self.db_path) as conn:
            for item in req.items:
                exp = conn.execute(
                    "SELECT id FROM exports WHERE id = ? AND project_id = ?",
                    (item.export_id, item.project_id),
                ).fetchone()
                if not exp:
                    results.append(
                        BulkItemEligibility(
                            export_id=item.export_id,
                            account_id=item.account_id,
                            platform=item.platform,
                            eligible=False,
                            reason_code="EXPORT_NOT_FOUND",
                            reason_message="Export file record was not found in this project.",
                        )
                    )
                    continue
                acc = conn.execute(
                    "SELECT id, platform, account_type FROM social_accounts WHERE id = ? AND owner_key = ?",
                    (item.account_id, owner_key),
                ).fetchone()
                if not acc or acc["platform"] != item.platform:
                    results.append(
                        BulkItemEligibility(
                            export_id=item.export_id,
                            account_id=item.account_id,
                            platform=item.platform,
                            eligible=False,
                            reason_code="ACCOUNT_NOT_CONNECTED",
                            reason_message=f"Selected {item.platform} account is not connected.",
                        )
                    )
                    continue
                if item.platform == "instagram":
                    if (acc["account_type"] or "").lower() == "personal":
                        results.append(
                            BulkItemEligibility(
                                export_id=item.export_id,
                                account_id=item.account_id,
                                platform=item.platform,
                                eligible=False,
                                reason_code="IG_PERSONAL_ACCOUNT_UNSUPPORTED",
                                reason_message="Personal Instagram accounts are not supported; Business or Creator account required.",
                            )
                        )
                        continue
                    if not is_public_https_base_url(self.settings.social_public_base_url):
                        results.append(
                            BulkItemEligibility(
                                export_id=item.export_id,
                                account_id=item.account_id,
                                platform=item.platform,
                                eligible=False,
                                reason_code="MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY",
                                reason_message="Instagram Reels API requires a public HTTPS media origin (ZEZEDIT_SOCIAL_PUBLIC_BASE_URL).",
                            )
                        )
                        continue
                results.append(
                    BulkItemEligibility(
                        export_id=item.export_id,
                        account_id=item.account_id,
                        platform=item.platform,
                        eligible=True,
                    )
                )
        return BulkBatchValidateResponse(
            all_eligible=all(r.eligible for r in results),
            items=results,
        )

    def get_youtube_daily_quota_status(
        self,
        *,
        owner_key: str = "default",
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Return YouTube Data API v3 daily upload budget (10,000 units/day, ~1,600/upload = 6/day)."""
        ref = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        # YouTube Data API quota resets at midnight Pacific Time (~08:00 UTC).
        if ref.hour < 8:
            window_start = (ref - timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        else:
            window_start = ref.replace(hour=8, minute=0, second=0, microsecond=0)
        next_reset = window_start + timedelta(days=1)
        win_start_iso = window_start.strftime("%Y-%m-%dT%H:%M:%SZ")
        next_reset_iso = next_reset.strftime("%Y-%m-%dT%H:%M:%SZ")

        used_today = 0
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM scheduled_publications
                WHERE owner_key = ? AND platform = 'youtube'
                  AND status IN ('published', 'scheduled_on_platform', 'publishing', 'scheduled')
                  AND scheduled_at_utc >= ? AND scheduled_at_utc < ?
                """,
                (owner_key, win_start_iso, next_reset_iso),
            ).fetchone()
            sched_cnt = int(row["cnt"] or 0) if row else 0
            try:
                pub_row = conn.execute(
                    """
                    SELECT COUNT(*) AS cnt FROM social_publications
                    WHERE owner_key = ? AND platform = 'youtube'
                      AND status IN ('published', 'publishing', 'processing', 'uploading')
                      AND created_at >= ? AND created_at < ?
                      AND id NOT IN (
                          SELECT COALESCE(publish_job_id, '') FROM scheduled_publications
                          WHERE owner_key = ? AND platform = 'youtube'
                      )
                    """,
                    (owner_key, win_start_iso, next_reset_iso, owner_key),
                ).fetchone()
                pub_cnt = int(pub_row["cnt"] or 0) if pub_row else 0
            except Exception:
                pub_cnt = 0
            used_today = sched_cnt + pub_cnt

        remaining_today = max(0, YOUTUBE_DAILY_UPLOAD_CAP - used_today)
        used_units = min(YOUTUBE_DAILY_QUOTA_UNITS, used_today * YOUTUBE_UPLOAD_QUOTA_COST)
        return {
            "daily_upload_cap": YOUTUBE_DAILY_UPLOAD_CAP,
            "units_per_upload": YOUTUBE_UPLOAD_QUOTA_COST,
            "daily_quota_units": YOUTUBE_DAILY_QUOTA_UNITS,
            "used_today": used_today,
            "remaining_today": remaining_today,
            "used_units": used_units,
            "remaining_units": max(0, YOUTUBE_DAILY_QUOTA_UNITS - used_units),
            "window_start_utc": win_start_iso,
            "next_reset_utc": next_reset_iso,
        }

    def create_batch(
        self,
        req: BulkBatchCreateRequest,
        *,
        owner_key: str = "default",
        now_utc: Optional[datetime] = None,
    ) -> PublicationBatchResponse:
        if not req.confirmed_by_user:
            raise ValidationError("Explicit user confirmation is required before scheduling a batch.")

        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        canonical_tz = canonicalize_timezone(req.timezone)

        # Idempotent return if batch already exists
        existing = self.get_batch_by_idempotency(req.idempotency_key, owner_key=owner_key)
        if existing:
            return existing

        # Compute scheduled timestamps deterministically
        if req.schedule_mode == "immediate":
            scheduled_times = [now_iso for _ in req.items]
            start_at_utc = now_iso
        elif req.schedule_mode == "sequential":
            if not req.start_at or req.interval_minutes is None:
                raise ValidationError("Sequential scheduling requires start_at and interval_minutes.")
            scheduled_times = compute_sequential_schedule_utc(
                req.start_at,
                canonical_tz,
                len(req.items),
                req.interval_minutes,
                fold=req.start_fold,
                now_utc=ref_now,
            )
            start_at_utc = scheduled_times[0]
        else:
            scheduled_times = []
            for item in req.items:
                if not item.custom_scheduled_at:
                    raise ValidationError("Custom scheduling requires custom_scheduled_at on every item.")
                scheduled_times.append(
                    parse_local_datetime_to_utc(
                        item.custom_scheduled_at,
                        canonical_tz,
                        fold=item.fold,
                        now_utc=ref_now,
                        require_future=True,
                    )
                )
            start_at_utc = min(scheduled_times)

        batch_id = f"spbatch_{uuid.uuid4().hex[:12]}"
        quota_info = self.get_youtube_daily_quota_status(owner_key=owner_key, now_utc=ref_now)
        next_reset_dt = datetime.strptime(quota_info["next_reset_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        yt_slot_idx = 0

        with sqlite_session(self.db_path) as conn:
            # Validate all exports and accounts inside the transaction
            for item in req.items:
                exp = conn.execute(
                    "SELECT id FROM exports WHERE id = ? AND project_id = ?",
                    (item.export_id, item.project_id),
                ).fetchone()
                if not exp:
                    raise NotFoundError(f"Export '{item.export_id}' not found in project '{item.project_id}'.")
                acc = conn.execute(
                    "SELECT id, platform FROM social_accounts WHERE id = ? AND owner_key = ?",
                    (item.account_id, owner_key),
                ).fetchone()
                if not acc:
                    raise NotFoundError(f"Social account '{item.account_id}' not found.")
                if acc["platform"] != item.platform:
                    raise ValidationError(
                        f"Account '{item.account_id}' belongs to '{acc['platform']}', not '{item.platform}'."
                    )

            conn.execute(
                """
                INSERT INTO publication_batches (
                    id, owner_key, name, idempotency_key, schedule_mode,
                    interval_minutes, timezone, start_at_utc, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', ?, ?)
                """,
                (
                    batch_id,
                    owner_key,
                    req.name.strip() or f"Batch {now_iso[:10]}",
                    req.idempotency_key,
                    req.schedule_mode,
                    req.interval_minutes,
                    canonical_tz,
                    start_at_utc,
                    now_iso,
                    now_iso,
                ),
            )
            for idx, (item, sched_utc) in enumerate(zip(req.items, scheduled_times)):
                job_id = f"sched_{uuid.uuid4().hex[:12]}"
                item_meta = dict(item.metadata or {})
                effective_sched_utc = sched_utc
                effective_privacy = item.privacy_status
                if (
                    req.upload_strategy == "youtube_native_publish_at"
                    and item.platform == "youtube"
                    and req.schedule_mode in ("sequential", "custom")
                ):
                    item_meta["publish_at"] = sched_utc
                    if yt_slot_idx < quota_info["remaining_today"]:
                        effective_sched_utc = now_iso
                    else:
                        overflow_idx = yt_slot_idx - quota_info["remaining_today"]
                        day_offset = overflow_idx // YOUTUBE_DAILY_UPLOAD_CAP
                        slot_dt = next_reset_dt + timedelta(days=day_offset, minutes=5 + (overflow_idx % YOUTUBE_DAILY_UPLOAD_CAP))
                        effective_sched_utc = slot_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                    yt_slot_idx += 1
                    effective_privacy = "private"
                conn.execute(
                    """
                    INSERT INTO scheduled_publications (
                        id, batch_id, owner_key, project_id, export_id, account_id,
                        platform, order_index, schedule_mode, scheduled_at_utc, timezone,
                        privacy_status, metadata_snapshot_json, status, attempt_count,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'scheduled', 0, ?, ?)
                    """,
                    (
                        job_id,
                        batch_id,
                        owner_key,
                        item.project_id,
                        item.export_id,
                        item.account_id,
                        item.platform,
                        idx,
                        req.schedule_mode,
                        effective_sched_utc,
                        canonical_tz,
                        effective_privacy,
                        json.dumps(item_meta),
                        now_iso,
                        now_iso,
                    ),
                )
        created = self.get_batch(batch_id, owner_key=owner_key)
        assert created is not None
        return created

    def get_batch_by_idempotency(
        self, idempotency_key: str, *, owner_key: str = "default"
    ) -> Optional[PublicationBatchResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT id FROM publication_batches WHERE owner_key = ? AND idempotency_key = ?",
                (owner_key, idempotency_key),
            ).fetchone()
        if not row:
            return None
        return self.get_batch(row["id"], owner_key=owner_key)

    def get_batch(self, batch_id: str, *, owner_key: str = "default") -> Optional[PublicationBatchResponse]:
        with sqlite_session(self.db_path) as conn:
            b = conn.execute(
                "SELECT * FROM publication_batches WHERE id = ? AND owner_key = ?",
                (batch_id, owner_key),
            ).fetchone()
            if not b:
                return None
            j_rows = conn.execute(
                """
                SELECT sp.*, sa.account_name, e.title AS export_title
                FROM scheduled_publications sp
                LEFT JOIN social_accounts sa ON sa.id = sp.account_id
                LEFT JOIN exports e ON e.id = sp.export_id
                WHERE sp.batch_id = ? AND sp.owner_key = ?
                ORDER BY sp.order_index ASC, sp.scheduled_at_utc ASC
                """,
                (batch_id, owner_key),
            ).fetchall()
        return PublicationBatchResponse(
            id=b["id"],
            owner_key=b["owner_key"],
            name=b["name"],
            idempotency_key=b["idempotency_key"],
            schedule_mode=b["schedule_mode"],
            interval_minutes=b["interval_minutes"],
            timezone=b["timezone"],
            start_at_utc=b["start_at_utc"],
            status=b["status"],
            created_at=b["created_at"],
            updated_at=b["updated_at"],
            jobs=[self._row_to_job(r) for r in j_rows],
        )

    def list_batches(self, *, owner_key: str = "default", limit: int = 25) -> List[PublicationBatchResponse]:
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id FROM publication_batches WHERE owner_key = ? ORDER BY created_at DESC LIMIT ?",
                (owner_key, limit),
            ).fetchall()
        return [b for r in rows if (b := self.get_batch(r["id"], owner_key=owner_key)) is not None]

    def get_job(self, job_id: str, *, owner_key: str = "default") -> Optional[ScheduledPublicationResponse]:
        with sqlite_session(self.db_path) as conn:
            row = conn.execute(
                """
                SELECT sp.*, sa.account_name, e.title AS export_title
                FROM scheduled_publications sp
                LEFT JOIN social_accounts sa ON sa.id = sp.account_id
                LEFT JOIN exports e ON e.id = sp.export_id
                WHERE sp.id = ? AND sp.owner_key = ?
                """,
                (job_id, owner_key),
            ).fetchone()
        return self._row_to_job(row) if row else None

    def recover_on_startup(self, *, now_utc: Optional[datetime] = None) -> Dict[str, int]:
        """Recover interrupted 'publishing' jobs and expose past-due 'scheduled' jobs as 'overdue'."""
        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            interrupted = conn.execute(
                """
                UPDATE scheduled_publications
                SET status = 'overdue',
                    worker_claim_token = NULL,
                    claimed_at = NULL,
                    last_error_code = 'INTERRUPTED_BY_RESTART',
                    last_error_message = 'Job was interrupted by backend restart before completion. Reconcile or reschedule before retrying.',
                    updated_at = ?
                WHERE status = 'publishing'
                """,
                (now_iso,),
            ).rowcount

            overdue = conn.execute(
                """
                UPDATE scheduled_publications
                SET status = 'overdue',
                    worker_claim_token = NULL,
                    claimed_at = NULL,
                    updated_at = ?
                WHERE status = 'scheduled' AND scheduled_at_utc <= ?
                """,
                (now_iso, now_iso),
            ).rowcount

            batch_rows = conn.execute("SELECT id FROM publication_batches").fetchall()
            for br in batch_rows:
                self._refresh_batch_status(conn, br["id"], now_iso)

        return {"interrupted_recovered": interrupted, "marked_overdue": overdue}

    def claim_next_due_job(
        self, *, now_utc: Optional[datetime] = None
    ) -> Optional[tuple[ScheduledPublicationResponse, str]]:
        """Atomically claim one due 'scheduled' job; returns (job, claim_token) or None."""
        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        claim_token = uuid.uuid4().hex
        with sqlite_session(self.db_path) as conn:
            candidate = conn.execute(
                """
                SELECT id FROM scheduled_publications
                WHERE status = 'scheduled' AND scheduled_at_utc <= ? AND worker_claim_token IS NULL
                ORDER BY scheduled_at_utc ASC, order_index ASC
                LIMIT 1
                """,
                (now_iso,),
            ).fetchone()
            if not candidate:
                return None
            cur = conn.execute(
                """
                UPDATE scheduled_publications
                SET status = 'publishing',
                    worker_claim_token = ?,
                    claimed_at = ?,
                    started_at = COALESCE(started_at, ?),
                    attempt_count = attempt_count + 1,
                    updated_at = ?
                WHERE id = ? AND status = 'scheduled' AND worker_claim_token IS NULL
                """,
                (claim_token, now_iso, now_iso, now_iso, candidate["id"]),
            )
            if cur.rowcount != 1:
                return None
        job = self.get_job(candidate["id"])
        assert job is not None
        return job, claim_token

    def execute_claimed_job(self, job_id: str, claim_token: str) -> ScheduledPublicationResponse:
        """Execute a claimed scheduled job via MultiPublishCoordinator."""
        job = self.get_job(job_id)
        if not job:
            raise NotFoundError(f"Scheduled job '{job_id}' not found.")

        coord = self._coordinator()
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        pub_job: Optional[PublishJobResponse] = None

        try:
            if job.publish_job_id:
                existing_pub = coord.repo.get_job(job_id=job.publish_job_id, owner_key=job.owner_key)
                if existing_pub and existing_pub.status == "outcome_unknown":
                    pub_job = coord.reconcile_job(existing_pub.id, owner_key=job.owner_key)
                elif existing_pub and existing_pub.status in ("published", "scheduled"):
                    pub_job = existing_pub
                else:
                    pub_job = coord.retry_job(job.publish_job_id, owner_key=job.owner_key, run_async=False)
            else:
                req = coord.submit_publish_request(
                    MultiPublishSubmitRequest(
                        project_id=job.project_id,
                        export_id=job.export_id,
                        selected_account_ids=[job.account_id],
                        idempotency_key=f"sched_{job.id}_att_{job.attempt_count}",
                        confirmed_by_user=True,
                        privacy_settings={job.account_id: job.privacy_status},
                        allow_reupload=True,
                        publish_at=job.metadata_snapshot.get("publish_at") if job.metadata_snapshot else None,
                    ),
                    owner_key=job.owner_key,
                    run_async=False,
                )
                if job.metadata_snapshot and req.jobs:
                    with sqlite_session(self.db_path) as conn:
                        existing_snap = json.loads(
                            conn.execute(
                                "SELECT metadata_snapshot_json FROM social_publish_jobs WHERE id = ?",
                                (req.jobs[0].id,),
                            ).fetchone()["metadata_snapshot_json"]
                            or "{}"
                        )
                        existing_snap.update(job.metadata_snapshot)
                        conn.execute(
                            "UPDATE social_publish_jobs SET metadata_snapshot_json = ? WHERE id = ?",
                            (json.dumps(existing_snap), req.jobs[0].id),
                        )
                executed = coord.execute_request_jobs(req.id, owner_key=job.owner_key)
                pub_job = executed.jobs[0] if executed.jobs else None
        except Exception as exc:
            err_msg = str(exc)
            with sqlite_session(self.db_path) as conn:
                conn.execute(
                    """
                    UPDATE scheduled_publications
                    SET status = 'failed',
                        last_error_code = 'SCHEDULER_EXECUTION_ERROR',
                        last_error_message = ?,
                        worker_claim_token = NULL,
                        claimed_at = NULL,
                        updated_at = ?
                    WHERE id = ? AND worker_claim_token = ?
                    """,
                    (err_msg[:500], now_iso, job.id, claim_token),
                )
                self._refresh_batch_status(conn, job.batch_id, now_iso)
            updated = self.get_job(job.id, owner_key=job.owner_key)
            assert updated is not None
            return updated

        if pub_job is None:
            mapped_status = "failed"
            err_code = "PUBLISH_JOB_MISSING"
            err_msg = "Publishing coordinator returned no job record."
        else:
            err_code = pub_job.error_code
            err_msg = pub_job.error_message
            if pub_job.status == "published":
                mapped_status = "published"
            elif pub_job.status == "scheduled":
                mapped_status = "scheduled_on_platform"
            elif pub_job.status == "outcome_unknown":
                mapped_status = "outcome_unknown"
            elif pub_job.status == "requires_user_action":
                if err_code in (
                    "MISSING_PUBLIC_HTTPS_MEDIA_DELIVERY",
                    "IG_PERSONAL_ACCOUNT_UNSUPPORTED",
                    "FB_PAGE_REQUIRED",
                    "FACEBOOK_PERMISSION_DENIED",
                    "IG_MISSING_PUBLISH_SCOPE",
                ):
                    mapped_status = "blocked"
                else:
                    mapped_status = "requires_user_action"
            else:
                mapped_status = "failed"

        completed_at = now_iso if mapped_status in ("published", "scheduled_on_platform") else None
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE scheduled_publications
                SET status = ?,
                    publish_request_id = ?,
                    publish_job_id = ?,
                    remote_media_id = ?,
                    published_url = ?,
                    last_error_code = ?,
                    last_error_message = ?,
                    completed_at = COALESCE(completed_at, ?),
                    worker_claim_token = NULL,
                    claimed_at = NULL,
                    updated_at = ?
                WHERE id = ? AND worker_claim_token = ?
                """,
                (
                    mapped_status,
                    pub_job.request_id if pub_job else None,
                    pub_job.id if pub_job else None,
                    pub_job.remote_media_id if pub_job else None,
                    pub_job.published_url if pub_job else None,
                    err_code,
                    err_msg,
                    completed_at,
                    now_iso,
                    job.id,
                    claim_token,
                ),
            )
            self._refresh_batch_status(conn, job.batch_id, now_iso)

        updated = self.get_job(job.id, owner_key=job.owner_key)
        assert updated is not None
        return updated

    def pause_job(self, job_id: str, *, owner_key: str = "default") -> ScheduledPublicationResponse:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            job = conn.execute(
                "SELECT * FROM scheduled_publications WHERE id = ? AND owner_key = ?", (job_id, owner_key)
            ).fetchone()
            if not job:
                raise NotFoundError(f"Scheduled job '{job_id}' not found.")
            if job["status"] not in ("scheduled", "overdue"):
                raise ValidationError(f"Job in status '{job['status']}' cannot be paused.")
            conn.execute(
                "UPDATE scheduled_publications SET status = 'paused', updated_at = ? WHERE id = ?",
                (now_iso, job_id),
            )
            self._refresh_batch_status(conn, job["batch_id"], now_iso)
        res = self.get_job(job_id, owner_key=owner_key)
        assert res is not None
        return res

    def resume_job(
        self, job_id: str, *, owner_key: str = "default", now_utc: Optional[datetime] = None
    ) -> ScheduledPublicationResponse:
        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            job = conn.execute(
                "SELECT * FROM scheduled_publications WHERE id = ? AND owner_key = ?", (job_id, owner_key)
            ).fetchone()
            if not job:
                raise NotFoundError(f"Scheduled job '{job_id}' not found.")
            if job["status"] != "paused":
                raise ValidationError(f"Only paused jobs can be resumed (current status: '{job['status']}').")
            sched_dt = datetime.fromisoformat(job["scheduled_at_utc"].replace("Z", "+00:00"))
            target_status = "scheduled" if sched_dt > ref_now else "overdue"
            conn.execute(
                "UPDATE scheduled_publications SET status = ?, updated_at = ? WHERE id = ?",
                (target_status, now_iso, job_id),
            )
            self._refresh_batch_status(conn, job["batch_id"], now_iso)
        res = self.get_job(job_id, owner_key=owner_key)
        assert res is not None
        return res

    def cancel_job(self, job_id: str, *, owner_key: str = "default") -> ScheduledPublicationResponse:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            job = conn.execute(
                "SELECT * FROM scheduled_publications WHERE id = ? AND owner_key = ?", (job_id, owner_key)
            ).fetchone()
            if not job:
                raise NotFoundError(f"Scheduled job '{job_id}' not found.")
            if job["status"] in ("publishing", "published", "scheduled_on_platform", "cancelled"):
                raise ValidationError(f"Job in status '{job['status']}' cannot be cancelled.")
            conn.execute(
                "UPDATE scheduled_publications SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (now_iso, job_id),
            )
            self._refresh_batch_status(conn, job["batch_id"], now_iso)
        res = self.get_job(job_id, owner_key=owner_key)
        assert res is not None
        return res

    def pause_batch(self, batch_id: str, *, owner_key: str = "default") -> PublicationBatchResponse:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            b = conn.execute(
                "SELECT id FROM publication_batches WHERE id = ? AND owner_key = ?", (batch_id, owner_key)
            ).fetchone()
            if not b:
                raise NotFoundError(f"Batch '{batch_id}' not found.")
            conn.execute(
                "UPDATE scheduled_publications SET status = 'paused', updated_at = ? WHERE batch_id = ? AND status IN ('scheduled', 'overdue')",
                (now_iso, batch_id),
            )
            self._refresh_batch_status(conn, batch_id, now_iso)
        res = self.get_batch(batch_id, owner_key=owner_key)
        assert res is not None
        return res

    def resume_batch(
        self, batch_id: str, *, owner_key: str = "default", now_utc: Optional[datetime] = None
    ) -> PublicationBatchResponse:
        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            b = conn.execute(
                "SELECT id FROM publication_batches WHERE id = ? AND owner_key = ?", (batch_id, owner_key)
            ).fetchone()
            if not b:
                raise NotFoundError(f"Batch '{batch_id}' not found.")
            rows = conn.execute(
                "SELECT id, scheduled_at_utc FROM scheduled_publications WHERE batch_id = ? AND status = 'paused'",
                (batch_id,),
            ).fetchall()
            for r in rows:
                sched_dt = datetime.fromisoformat(r["scheduled_at_utc"].replace("Z", "+00:00"))
                st = "scheduled" if sched_dt > ref_now else "overdue"
                conn.execute(
                    "UPDATE scheduled_publications SET status = ?, updated_at = ? WHERE id = ?",
                    (st, now_iso, r["id"]),
                )
            self._refresh_batch_status(conn, batch_id, now_iso)
        res = self.get_batch(batch_id, owner_key=owner_key)
        assert res is not None
        return res

    def reorder_batch_jobs(
        self, batch_id: str, ordered_job_ids: List[str], *, owner_key: str = "default"
    ) -> PublicationBatchResponse:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with sqlite_session(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, status FROM scheduled_publications WHERE batch_id = ? AND owner_key = ?",
                (batch_id, owner_key),
            ).fetchall()
            if not rows:
                raise NotFoundError(f"Batch '{batch_id}' not found.")
            status_map = {r["id"]: r["status"] for r in rows}
            for jid in ordered_job_ids:
                if jid not in status_map:
                    raise ValidationError(f"Job '{jid}' does not belong to batch '{batch_id}'.")
                if status_map[jid] in ("publishing", "published", "scheduled_on_platform"):
                    raise ValidationError(f"Cannot reorder job '{jid}' in status '{status_map[jid]}'.")
            for idx, jid in enumerate(ordered_job_ids):
                conn.execute(
                    "UPDATE scheduled_publications SET order_index = ?, updated_at = ? WHERE id = ?",
                    (idx, now_iso, jid),
                )
        res = self.get_batch(batch_id, owner_key=owner_key)
        assert res is not None
        return res

    def reschedule_job(
        self,
        job_id: str,
        req: BulkRescheduleRequest,
        *,
        owner_key: str = "default",
        now_utc: Optional[datetime] = None,
    ) -> ScheduledPublicationResponse:
        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        new_utc = parse_local_datetime_to_utc(
            req.scheduled_at, req.timezone, fold=req.fold, now_utc=ref_now, require_future=True
        )
        with sqlite_session(self.db_path) as conn:
            job = conn.execute(
                "SELECT * FROM scheduled_publications WHERE id = ? AND owner_key = ?", (job_id, owner_key)
            ).fetchone()
            if not job:
                raise NotFoundError(f"Scheduled job '{job_id}' not found.")
            if job["status"] in ("publishing", "published", "scheduled_on_platform", "cancelled"):
                raise ValidationError(f"Job in status '{job['status']}' cannot be rescheduled.")
            conn.execute(
                """
                UPDATE scheduled_publications
                SET scheduled_at_utc = ?, timezone = ?, status = 'scheduled',
                    last_error_code = NULL, last_error_message = NULL, updated_at = ?
                WHERE id = ?
                """,
                (new_utc, req.timezone, now_iso, job_id),
            )
            self._refresh_batch_status(conn, job["batch_id"], now_iso)
        res = self.get_job(job_id, owner_key=owner_key)
        assert res is not None
        return res

    def recover_overdue_job(
        self,
        job_id: str,
        req: OverdueRecoverRequest,
        *,
        owner_key: str = "default",
        now_utc: Optional[datetime] = None,
    ) -> ScheduledPublicationResponse:
        ref_now = now_utc or datetime.now(timezone.utc)
        now_iso = ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        job = self.get_job(job_id, owner_key=owner_key)
        if not job:
            raise NotFoundError(f"Scheduled job '{job_id}' not found.")
        if job.status != "overdue":
            raise ValidationError(f"Job '{job_id}' is not overdue (status: '{job.status}').")

        if req.action == "cancel":
            return self.cancel_job(job_id, owner_key=owner_key)
        if req.action == "reschedule":
            if not req.scheduled_at:
                raise ValidationError("Rescheduling an overdue job requires scheduled_at.")
            return self.reschedule_job(
                job_id,
                BulkRescheduleRequest(scheduled_at=req.scheduled_at, timezone=req.timezone, fold=req.fold),
                owner_key=owner_key,
                now_utc=ref_now,
            )

        # publish_now (explicit user confirmation)
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE scheduled_publications
                SET scheduled_at_utc = ?, status = 'scheduled',
                    last_error_code = NULL, last_error_message = NULL, updated_at = ?
                WHERE id = ? AND status = 'overdue'
                """,
                (now_iso, now_iso, job_id),
            )
            self._refresh_batch_status(conn, job.batch_id, now_iso)
        res = self.get_job(job_id, owner_key=owner_key)
        assert res is not None
        return res

    def retry_job(self, job_id: str, *, owner_key: str = "default") -> ScheduledPublicationResponse:
        job = self.get_job(job_id, owner_key=owner_key)
        if not job:
            raise NotFoundError(f"Scheduled job '{job_id}' not found.")
        if job.status not in ("failed", "blocked", "requires_user_action", "outcome_unknown"):
            raise ValidationError(f"Job in status '{job.status}' cannot be retried.")

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        claim_token = uuid.uuid4().hex
        with sqlite_session(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE scheduled_publications
                SET status = 'publishing', worker_claim_token = ?, claimed_at = ?,
                    attempt_count = attempt_count + 1, updated_at = ?
                WHERE id = ? AND status IN ('failed', 'blocked', 'requires_user_action', 'outcome_unknown')
                """,
                (claim_token, now_iso, now_iso, job_id),
            )
            if cur.rowcount != 1:
                raise ValidationError(f"Job '{job_id}' could not be claimed for retry.")
        return self.execute_claimed_job(job_id, claim_token)
