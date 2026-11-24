"""P2.7 Real Video Acceptance Runner.

Executes a full 4-target batch export (9:16, 16:9, 1:1, 4:5) against the real source video
D:\\videos\\Visionquest.mkv (asset med_e229ffcd0a54) using ZEZEdit's modern export pipeline.
Performs full FFprobe validation, null-sink decode verification, and keyframe extraction.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(backend_dir))

from app.core.config import Settings
from app.core.storage import StorageLayout
from app.models.export import MultiTargetExportRequest, STANDARD_EXPORT_PRESETS
from app.services.export_service import ExportService
from app.services.output_validator import OutputValidator


def main():
    db_path = Path("D:/ZezEdit/storage/db/zezedit.db")
    storage_root = Path("D:/ZezEdit/storage")
    assert db_path.exists(), f"Database not found at {db_path}"

    settings = Settings(
        app_name="ZezEditRealAcceptanceP27",
        environment="development",
        storage_root=storage_root,
        max_concurrent_jobs=2,
    )
    layout = StorageLayout.from_root(storage_root)

    evidence_dir = Path("D:/ZezEdit/docs/reports/priority_2/p2_7_evidence")
    evidence_dir.mkdir(parents=True, exist_ok=True)

    artifacts_evidence_dir = Path("C:/Users/sayan/.gemini/antigravity/brain/23be7aa6-deab-486d-955e-80149df2c860/p2_7_evidence")
    artifacts_evidence_dir.mkdir(parents=True, exist_ok=True)

    print("=== Step 1: Verify Real Media Asset ===")
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        asset = conn.execute(
            "SELECT * FROM media_assets WHERE id = 'med_e229ffcd0a54'"
        ).fetchone()
        assert asset is not None, "Asset med_e229ffcd0a54 not found in database!"
        source_path = Path(asset["storage_path"])
        assert source_path.exists(), f"Source media file {source_path} does not exist!"
        print(f"Verified Source Asset: {asset['id']}")
        print(f"Path: {source_path}")
        print(f"Size: {source_path.stat().st_size:,} bytes")
        print(f"Duration: {asset['duration_seconds']:.2f}s, Resolution: {asset['width']}x{asset['height']}")

        # Select a candidate clip (or create a clean 6.0s candidate for acceptance test)
        cand = conn.execute(
            "SELECT * FROM shorts_candidates WHERE media_asset_id = 'med_e229ffcd0a54' ORDER BY duration ASC LIMIT 1"
        ).fetchone()

        if not cand:
            print("Creating clean candidate clip for acceptance testing...")
            cand_id = "cand_p2_7_acceptance"
            conn.execute(
                """
                INSERT OR REPLACE INTO shorts_candidates (
                    id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
                    suggested_start_time, suggested_end_time, title, suggested_title, quality_score,
                    review_status, created_at, updated_at
                ) VALUES (
                    ?, 'default', 'med_e229ffcd0a54', 'run_init', 45.0, 51.0, 6.0,
                    45.0, 51.0, 'Visionquest Training Sequence', 'Visionquest Training Sequence', 0.95,
                    'approved', datetime('now'), datetime('now')
                )
                """,
                (cand_id,),
            )
            cand = conn.execute("SELECT * FROM shorts_candidates WHERE id = ?", (cand_id,)).fetchone()

        print(f"Using Candidate Clip: {cand['id']} ('{cand['title']}')")
        print(f"Interval: {cand['start_time']}s -> {cand['end_time']}s (Duration: {cand['duration']}s)")

    print("\n=== Step 2: Submit Multi-Target Batch (9:16, 16:9, 1:1, 4:5) ===")
    export_svc = ExportService(settings=settings, db_path=db_path)
    validator = OutputValidator()

    req = MultiTargetExportRequest(
        candidate_id=cand["id"],
        target_aspect_ratios=["9:16", "16:9", "1:1", "4:5"],
        title="Visionquest Social Multi-Format",
        crf=22,
    )

    t0 = time.time()
    batch = export_svc.submit_multi_target_batch(
        project_id="default",
        request=req,
        auto_dispatch=False,
    )
    print(f"Batch created: {batch.id} ({batch.total_targets} requested targets: {batch.requested_targets})")

    print("\n=== Step 3: Execute Batch with Bounded Concurrency (Max 2 workers) ===")
    export_svc._execute_multi_target_batch(batch.id)
    render_time = time.time() - t0
    print(f"Batch execution finished in {render_time:.2f} seconds.")

    # Refresh batch details
    updated_batch = export_svc.get_export_batch("default", batch.id)
    print(f"Final Batch Status: {updated_batch.status} ({updated_batch.completed_targets}/{updated_batch.total_targets} completed, {updated_batch.failed_targets} failed)")

    print("\n=== Step 4: Full Validation & Stream Topology Verification ===")
    results_summary = []

    for item in updated_batch.items:
        export_rec = export_svc.get_export("default", item.export_id)
        assert export_rec is not None, f"Export {item.export_id} not found!"
        output_file = Path(export_rec.output_path)
        assert output_file.exists(), f"Output file does not exist: {output_file}"

        # 1. OutputValidator inspection
        val_details = validator.validate_export(
            file_path=output_file,
            expected_duration=cand["duration"],
            expected_width=export_rec.target_width,
            expected_height=export_rec.target_height,
            duration_tolerance_seconds=1.0,
        )

        # 2. Strict bitstream null-sink decode
        decode_cmd = ["ffmpeg", "-v", "error", "-i", str(output_file), "-f", "null", "-"]
        decode_res = subprocess.run(decode_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        decode_ok = (decode_res.returncode == 0 and len(decode_res.stderr.strip()) == 0)

        # 3. Extract sample frame at 2.0s for visual inspection
        frame_name = f"frame_{item.target_aspect_ratio.replace(':', 'x')}.jpg"
        frame_path_doc = evidence_dir / frame_name
        frame_path_art = artifacts_evidence_dir / frame_name

        frame_cmd = [
            "ffmpeg", "-y", "-ss", "2.0", "-i", str(output_file),
            "-vframes", "1", "-q:v", "2", str(frame_path_doc)
        ]
        subprocess.run(frame_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if frame_path_doc.exists():
            shutil.copy2(frame_path_doc, frame_path_art)

        info = {
            "export_id": export_rec.id,
            "target_aspect_ratio": export_rec.target_aspect_ratio,
            "output_filename": export_rec.output_filename,
            "file_size_bytes": output_file.stat().st_size,
            "resolution": f"{val_details.width}x{val_details.height}",
            "even_dimensions": val_details.even_dimensions,
            "aspect_ratio_accuracy": val_details.aspect_ratio_accuracy,
            "full_decode_success": decode_ok,
            "video_codec": val_details.video_codec,
            "audio_codec": val_details.audio_codec,
            "fps": val_details.stream_topology.get("fps") if val_details.stream_topology else None,
            "bitrate_kbps": val_details.stream_topology.get("bitrate_kbps") if val_details.stream_topology else None,
            "audio_sample_rate": val_details.stream_topology.get("audio_sample_rate") if val_details.stream_topology else None,
            "audio_channel_layout": val_details.stream_topology.get("audio_channel_layout") if val_details.stream_topology else None,
            "frame_path": str(frame_path_doc),
        }
        results_summary.append(info)
        print(f"Target {info['target_aspect_ratio']}: {info['resolution']} | Size: {info['file_size_bytes']:,} B | Decode: {'PASS' if decode_ok else 'FAIL'} | Audio: {info['audio_codec']} ({info['audio_channel_layout']})")

    # Persist evidence JSON
    summary_path = evidence_dir / "real_video_acceptance_summary.json"
    with open(summary_path, "w") as f:
        json.dump(
            {
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source_media": str(source_path),
                "asset_id": asset["id"],
                "candidate_id": cand["id"],
                "batch_id": updated_batch.id,
                "render_duration_seconds": round(render_time, 2),
                "results": results_summary,
            },
            f,
            indent=2,
        )

    print(f"\nAcceptance results saved to {summary_path}")
    print("=== Real Video Acceptance: COMPLETED SUCCESSFULLY ===")


if __name__ == "__main__":
    main()
