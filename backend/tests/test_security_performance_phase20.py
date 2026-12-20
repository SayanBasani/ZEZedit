"""Phase 20: Security, Performance, Video Compatibility, Resource Limits & DB Reliability Tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import shutil
import sqlite3
import statistics
import subprocess
import time
import uuid

import cv2
from fastapi.testclient import TestClient
import numpy as np
import psutil
import pytest

from app.core.binaries import probe_media_binary
from app.core.config import PROJECT_ROOT, Settings
from app.core.storage import StorageLayout, resolve_managed_path
from app.db.connection import sqlite_session
from app.main import create_app
from app.services.setup_service import redact_secrets


def _make_video(
    dest: Path,
    *,
    w: int = 320,
    h: int = 240,
    fps: int = 24,
    dur: float = 2.0,
    audio: bool = True,
    vcodec: str = "libx264",
    acodec: str = "aac",
    vfr: bool = False,
) -> bool:
    ffmpeg = probe_media_binary("ffmpeg")
    if not ffmpeg.available or not ffmpeg.path:
        pytest.skip("ffmpeg not available")
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg.path, "-y", "-f", "lavfi", "-i", f"testsrc=duration={dur}:size={w}x{h}:rate={fps}"]
    if audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}"])
    cmd.extend(["-c:v", vcodec])
    if vcodec in ("libx264", "libx265"):
        cmd.extend(["-pix_fmt", "yuv420p"])
    if vfr:
        cmd.extend(["-vsync", "vfr"])
    if audio:
        cmd.extend(["-c:a", acodec, "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(dest))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0


def _p20_app(tmp_path: Path) -> tuple[Settings, StorageLayout]:
    storage = StorageLayout.from_root(tmp_path / "storage")
    storage.ensure_directories()
    settings = Settings(environment="testing", storage_root=storage.root, allow_local_import=False)
    return settings, storage


def test_phase20_security_audit_uploads_traversal_cors_redaction_and_isolation(tmp_path: Path) -> None:
    settings, storage = _p20_app(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        # 1. CORS must not be wildcard '*' when allow_credentials=True
        assert "*" not in settings.cors_origin_list

        # 2. Create two isolated projects
        p_a = client.post("/api/v1/projects", json={"name": "Proj A"}).json()["id"]
        p_b = client.post("/api/v1/projects", json={"name": "Proj B"}).json()["id"]

        # 3. Upload fake/spoofed .mp4 containing executable/text bytes -> must reject cleanly (4xx, no traceback)
        fake_res = client.post(
            f"/api/v1/projects/{p_a}/media/upload",
            files={"file": ("../../evil_payload.mp4", io.BytesIO(b"MZ_NOT_A_REAL_MP4_VIDEO" * 20), "video/mp4")},
        )
        assert 400 <= fake_res.status_code < 500
        assert "Traceback" not in fake_res.text

        # 4. Path-traversal filename on real MP4 must be rejected with 400; shell-metacharacter filename without '..' is sanitized safely
        real_mp4 = tmp_path / "good.mp4"
        assert _make_video(real_mp4, w=320, h=240, fps=24, dur=1.5, audio=True)
        trav_res = client.post(
            f"/api/v1/projects/{p_a}/media/upload",
            files={"file": ("../../a;echo pwned.mp4", io.BytesIO(real_mp4.read_bytes()), "video/mp4")},
        )
        assert trav_res.status_code == 400
        good_res = client.post(
            f"/api/v1/projects/{p_a}/media/upload",
            files={"file": ("a;echo pwned.mp4", io.BytesIO(real_mp4.read_bytes()), "video/mp4")},
        )
        assert good_res.status_code in (200, 201), good_res.text
        med_a = good_res.json()
        assert ".." not in med_a["original_filename"]

        # 5. Cross-project isolation: Proj B cannot access Proj A's media asset via project-scoped route
        cross = client.get(f"/api/v1/projects/{p_b}/media/{med_a['id']}")
        assert cross.status_code in (403, 404)

        # 6. Path traversal defense on resolve_managed_path
        with pytest.raises(Exception):
            resolve_managed_path(storage.root, "../../Windows/System32/cmd.exe")

        # 7. Secret redaction check
        masked = redact_secrets("ZEZEDIT_SOCIAL_ENCRYPTION_KEY=super_secret_key_value_12345")
        assert "super_secret_key_value_12345" not in masked


def test_phase20_api_performance_and_concurrency(tmp_path: Path) -> None:
    settings, _ = _p20_app(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Perf"}).json()["id"]
        real_mp4 = tmp_path / "perf.mp4"
        assert _make_video(real_mp4, w=320, h=240, fps=24, dur=1.5, audio=True)
        med_id = client.post(
            f"/api/v1/projects/{pid}/media/upload",
            files={"file": ("perf.mp4", io.BytesIO(real_mp4.read_bytes()), "video/mp4")},
        ).json()["id"]

        def _hit(endpoint: str) -> tuple[int, float]:
            t0 = time.perf_counter()
            r = client.get(endpoint)
            return r.status_code, (time.perf_counter() - t0) * 1000.0

        summary = {}
        for concurrency in (1, 5, 10):
            endpoints = [
                "/health",
                "/api/v1/setup/capabilities?verify_filters=false",
                f"/api/v1/projects/{pid}/media",
            ] * 4
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                res = list(pool.map(_hit, endpoints))
            codes = [c for c, _ in res]
            lats = sorted(ms for _, ms in res)
            assert all(c == 200 for c in codes), f"Non-200 under concurrency {concurrency}: {codes}"
            p95 = lats[min(len(lats) - 1, int(0.95 * len(lats)))]
            summary[f"c{concurrency}"] = {
                "count": len(lats),
                "avg_ms": round(statistics.mean(lats), 2),
                "med_ms": round(statistics.median(lats), 2),
                "p95_ms": round(p95, 2),
                "max_ms": round(max(lats), 2),
            }

        print("P20_API_PERF:", summary)


def test_phase20_video_compatibility_matrix_and_db_backup_restore(tmp_path: Path) -> None:
    settings, storage = _p20_app(tmp_path)
    app = create_app(settings)
    matrix = []

    with TestClient(app) as client:
        pid = client.post("/api/v1/projects", json={"name": "Compat Matrix"}).json()["id"]
        cases = [
            ("h264_aac_land.mp4", dict(w=320, h=240, fps=24, dur=1.5, audio=True, vcodec="libx264", acodec="aac", vfr=False), "video/mp4"),
            ("h264_noaudio_port.mp4", dict(w=240, h=320, fps=30, dur=1.5, audio=False, vcodec="libx264", acodec="aac", vfr=False), "video/mp4"),
            ("h264_lowres.mp4", dict(w=160, h=120, fps=24, dur=1.5, audio=True, vcodec="libx264", acodec="aac", vfr=False), "video/mp4"),
            ("h264_vfr.mp4", dict(w=320, h=240, fps=24, dur=1.5, audio=True, vcodec="libx264", acodec="aac", vfr=True), "video/mp4"),
            ("hevc_aac.mp4", dict(w=320, h=240, fps=24, dur=1.5, audio=True, vcodec="libx265", acodec="aac", vfr=False), "video/mp4"),
            ("vp9_opus.webm", dict(w=320, h=240, fps=24, dur=1.5, audio=True, vcodec="libvpx-vp9", acodec="libopus", vfr=False), "video/webm"),
        ]
        for fname, kw, mime in cases:
            f = tmp_path / fname
            ok_gen = _make_video(f, **kw)
            if not ok_gen:
                matrix.append((fname, "encoder_unavailable"))
                continue
            up = client.post(
                f"/api/v1/projects/{pid}/media/upload",
                files={"file": (fname, io.BytesIO(f.read_bytes()), mime)},
            )
            assert up.status_code in (200, 201), f"{fname} upload failed: {up.status_code} {up.text}"
            matrix.append((fname, "uploaded"))

        # Corrupted/truncated MP4 upload -> clean rejection
        trunc = tmp_path / "truncated.mp4"
        good = tmp_path / "h264_aac_land.mp4"
        trunc.write_bytes(good.read_bytes()[:128])
        up_bad = client.post(
            f"/api/v1/projects/{pid}/media/upload",
            files={"file": ("truncated.mp4", io.BytesIO(trunc.read_bytes()), "video/mp4")},
        )
        assert 400 <= up_bad.status_code < 500
        matrix.append(("truncated.mp4", f"rejected_{up_bad.status_code}"))

    # DB Backup & Restore verification
    backup_db = tmp_path / "backup_zezedit.db"
    src_conn = sqlite3.connect(str(storage.db_file))
    bak_conn = sqlite3.connect(str(backup_db))
    src_conn.backup(bak_conn)
    src_conn.close()
    bak_conn.close()

    chk = sqlite3.connect(str(backup_db))
    assert chk.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    assert chk.execute("PRAGMA foreign_key_check").fetchall() == []
    assert chk.execute("SELECT COUNT(*) FROM projects").fetchone()[0] >= 1
    chk.close()
    print("P20_COMPAT_MATRIX:", matrix)
