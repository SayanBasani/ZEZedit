"""Phase 8 ZEZ Voice Studio Tests.

Tests real FFmpeg audio extraction, inspection, loudness normalization, remuxing,
provider capability gates, voice-owner authorization enforcement, and job lifecycle
(using a clearly labeled FakeTestVoiceProvider for conversion orchestration only).
"""

from pathlib import Path
import shutil
import subprocess
from typing import Tuple

import pytest

from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.services.hardware_capabilities import HostHardwareSummary
from app.voice_studio.providers import (
    CancelFn,
    ProgressFn,
    VoiceExecutionContext,
    VoiceProviderAdapter,
)
from app.voice_studio.schemas import (
    VoiceJobCreateRequest,
    VoicePreflightRequest,
    VoiceProfileCreateRequest,
    VoiceProviderInfo,
)
from app.voice_studio.service import VoiceStudioService


class FakeTestVoiceProvider(VoiceProviderAdapter):
    """Test-only fake voice conversion provider for orchestration tests."""

    provider_id = "fake_test_voice"
    model_id = "test-only/fake-vc"
    model_version = "0.0-test"
    display_name = "Test-Only Fake Voice Provider"
    capability = "voice_conversion"
    description = "Non-production test provider."
    license_name = "Test"
    required_env = "test"
    experimental = True

    def __init__(self, settings: Settings, *, cancel_during_proc: bool = False) -> None:
        super().__init__(settings)
        self.cancel_during_proc = cancel_during_proc

    def detect_capability(self, hw: HostHardwareSummary) -> VoiceProviderInfo:
        return VoiceProviderInfo(
            provider_id=self.provider_id,
            model_id=self.model_id,
            display_name=self.display_name,
            capability=self.capability,
            description=self.description,
            license_name=self.license_name,
            required_env=self.required_env,
            required_python=">=3.10",
            weights_installed=True,
            env_ready=True,
            hardware_compatible=True,
            availability_status="available_verified",
            availability_reason="Test-only provider.",
            experimental=True,
        )

    def process(
        self, ctx: VoiceExecutionContext, progress_cb: ProgressFn, cancel_check: CancelFn
    ) -> Path:
        progress_cb(65.0, "converting_test_voice")
        if self.cancel_during_proc:
            with sqlite_session(self.settings.storage_root / "db" / "zezedit.db") as conn:
                conn.execute("UPDATE voice_studio_jobs SET cancel_requested = 1 WHERE id = ?", (ctx.job_id,))
        shutil.copy2(ctx.extracted_wav_path, ctx.converted_voice_path)
        return ctx.converted_voice_path


def _setup_voice_env(tmp_path: Path) -> Tuple[Settings, Path]:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    run_migrations(storage.db_file, Path(__file__).resolve().parents[1] / "migrations")
    settings = Settings(environment="test", storage_root=storage.root)

    ffmpeg_bin = shutil.which("ffmpeg")
    assert ffmpeg_bin, "FFmpeg is required for Phase 8 audio tests"

    vid_audio = storage.media / "speaker.mp4"
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "libx264", "-c:a", "aac", "-shortest", str(vid_audio),
        ],
        capture_output=True, check=True,
    )

    vid_silent = storage.media / "silent.mp4"
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=30",
            "-c:v", "libx264", str(vid_silent),
        ],
        capture_output=True, check=True,
    )

    corrupt = storage.media / "corrupt.mp4"
    corrupt.write_bytes(b"NOT_MEDIA")

    with sqlite_session(storage.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) "
            "VALUES ('p1', 'Proj', 'p1', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')"
        )
        for mid, fname, fpath in [
            ("m_ok", "speaker.mp4", "speaker.mp4"),
            ("m_silent", "silent.mp4", "silent.mp4"),
            ("m_corrupt", "corrupt.mp4", "corrupt.mp4"),
        ]:
            sz = (storage.media / fpath).stat().st_size
            conn.execute(
                "INSERT INTO media_assets (id, project_id, original_filename, storage_path, media_type, file_size_bytes, created_at, updated_at) "
                "VALUES (?, 'p1', ?, ?, 'video', ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (mid, fname, fpath, sz),
            )
    return settings, storage.db_file


def test_audio_inspection_provider_gates_and_authorization(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, db_path = _setup_voice_env(tmp_path)
    svc = VoiceStudioService(settings, db_path)

    # 1. Inspect valid audio, silent video, and corrupted media
    info_ok = svc.inspect_audio(project_id="p1", source_asset_id="m_ok")
    assert info_ok.has_audio is True
    assert info_ok.duration_seconds > 0.5

    info_silent = svc.inspect_audio(project_id="p1", source_asset_id="m_silent")
    assert info_silent.has_audio is False

    with pytest.raises(ValidationError, match="Unsupported or corrupted"):
        svc.inspect_audio(project_id="p1", source_asset_id="m_corrupt")

    # 2. Provider capability gates on CPU-only host
    monkeypatch.setattr("app.services.hardware_capabilities._probe_nvidia_smi", lambda: (False, None, None))
    provs = {p.provider_id: p for p in svc.list_providers()}
    assert provs["rvc_v2"].availability_status == "unsupported_hardware"
    assert provs["seed_vc"].availability_status == "unsupported_hardware"
    assert provs["demucs_htdemucs"].availability_status == "missing_dependencies"
    assert provs["pyannote_diarization"].availability_status == "missing_dependencies"

    # 3. Authorization enforcement on profile creation & conversion preflight
    with pytest.raises(ValidationError, match="authorization"):
        svc.create_voice_profile(
            VoiceProfileCreateRequest(project_id="p1", name="Unauth Voice", owner_authorized=False)
        )
    vp = svc.create_voice_profile(
        VoiceProfileCreateRequest(
            project_id="p1",
            name="My Own Voice",
            owner_authorized=True,
            authorization_note="Speaker is the project owner.",
        )
    )
    assert vp.owner_authorized is True

    pf_no_auth = svc.preflight(
        VoicePreflightRequest(
            project_id="p1",
            source_asset_id="m_ok",
            provider_id="rvc_v2",
            mode="preview",
            voice_profile_id=vp.id,
            authorization_confirmed=False,
        )
    )
    assert pf_no_auth.eligible is False
    assert pf_no_auth.blocker_code == "VOICE_AUTHORIZATION_REQUIRED"


def test_voice_studio_execution_idempotency_cancellation_and_recovery(tmp_path: Path) -> None:
    settings, db_path = _setup_voice_env(tmp_path)
    fake_vc = FakeTestVoiceProvider(settings)
    svc = VoiceStudioService(settings, db_path, providers={fake_vc.provider_id: fake_vc})

    # 1. Run authorized voice conversion job + remux to new MP4
    job = svc.create_job(
        VoiceJobCreateRequest(
            project_id="p1",
            source_asset_id="m_ok",
            provider_id=fake_vc.provider_id,
            mode="preview",
            authorization_confirmed=True,
            authorization_statement="Owner voice",
            remux_to_video=True,
            idempotency_key="idem_vs_1",
        ),
        run_async=False,
    )
    assert job.status == "completed"
    assert job.output_asset_id is not None
    assert job.output_export_id is not None
    assert job.validation_report.get("validated") is True
    assert job.validation_report.get("remuxed_video") is True
    assert not (settings.storage_root / "temp" / f"voice_{job.id}").exists()

    # Idempotent repeat returns same job
    dup = svc.create_job(
        VoiceJobCreateRequest(
            project_id="p1",
            source_asset_id="m_ok",
            provider_id=fake_vc.provider_id,
            mode="preview",
            authorization_confirmed=True,
            idempotency_key="idem_vs_1",
        ),
        run_async=False,
    )
    assert dup.id == job.id

    # 2. Cancellation prevents partial output registration & cleans up temp workspace
    cancel_vc = FakeTestVoiceProvider(settings, cancel_during_proc=True)
    svc_cancel = VoiceStudioService(settings, db_path, providers={cancel_vc.provider_id: cancel_vc})
    c_job = svc_cancel.create_job(
        VoiceJobCreateRequest(
            project_id="p1",
            source_asset_id="m_ok",
            provider_id=cancel_vc.provider_id,
            mode="preview",
            authorization_confirmed=True,
        ),
        run_async=False,
    )
    assert c_job.status == "cancelled"
    assert c_job.output_asset_id is None
    assert not (settings.storage_root / "temp" / f"voice_{c_job.id}").exists()

    # 3. Startup recovery marks stuck 'converting' job as failed
    with sqlite_session(db_path) as conn:
        conn.execute("UPDATE voice_studio_jobs SET status = 'converting' WHERE id = ?", (c_job.id,))
    assert svc_cancel.recover_interrupted_jobs() == 1
    recovered = svc_cancel.get_job(c_job.id)
    assert recovered is not None and recovered.status == "failed" and recovered.error_code == "INTERRUPTED_BY_RESTART"
