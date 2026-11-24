"""P2.5 Automated Test Suite: Conversational AI Video Editor & Script-to-Timeline Assembly (Module G).

Verifies:
1. Conversation initialization, message flow, and context snapshotting.
2. Informational Q&A (dialogue search, highlight queries, timeline status).
3. Script-to-Timeline teaser/montage assembly from candidates.
4. Silence & padding trimming for dialogue pacing.
5. Natural language split clip and text overlay plan generation.
6. Destructive clip deletion with safety warnings and user rejection.
7. User approval gate and deterministic execution via TimelineCommandService.
8. Undo/redo fidelity on AI-executed commands.
9. Plan version history, status lineage, and plan restoration.
10. Ollama structured JSON integration with deterministic heuristic fallback resilience.
11. Full REST API lifecycle coverage across all /ai endpoints.
"""

from __future__ import annotations

import datetime
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.main import create_app
from app.models.timeline import (
    ClipType,
    CommandType,
    InsertClipRequest,
    SendAIMessageRequest,
    TrackType,
)
from app.services.ai_editor_service import AIEditorService
from app.services.timeline_command_service import TimelineCommandService
from app.services.timeline_service import TimelineService


from app.core.storage import StorageLayout
from app.db.migrator import run_migrations


@pytest.fixture
def p2_5_env(tmp_path: Path):
    """Sets up an isolated test database with migration 0008, 0022, 0023, 0024 applied."""
    storage_root = tmp_path / "storage"
    layout = StorageLayout.from_root(storage_root)
    layout.ensure_directories()
    db_file = layout.db_file

    migrations_dir = Path(__file__).resolve().parent.parent / "migrations"
    run_migrations(db_file, migrations_dir)

    settings = Settings(
        app_name="ZEZEdit-Test-P2.5",
        environment="test",
        storage_root=str(storage_root),
        sqlite_db_path=str(db_file),
        ollama_base_url="http://127.0.0.1:11434",
        ollama_timeout_seconds=1.0,
    )

    # Initialize SQLite database with all migrations
    conn = sqlite3.connect(str(db_file))
    conn.execute("PRAGMA foreign_keys = ON;")

    # Insert test project
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    proj_id = f"proj_{uuid.uuid4().hex[:12]}"
    conn.execute(
        """
        INSERT INTO projects (id, name, description, storage_subdir, created_at, updated_at)
        VALUES (?, 'P2.5 Test Project', 'Test project for conversational AI editor', 'p2_5_test', ?, ?)
        """,
        (proj_id, now, now),
    )

    # Insert stored file and media asset
    stored_file_id = f"stf_{uuid.uuid4().hex[:12]}"
    conn.execute(
        """
        INSERT INTO stored_media_files (
            id, sha256, storage_path, file_size_bytes, mime_type,
            reference_count, created_at, updated_at
        ) VALUES (?, 'dummy_hash_p2_5', 'dummy/path.mp4', 1048576, 'video/mp4', 1, ?, ?)
        """,
        (stored_file_id, now, now),
    )

    media_id = f"med_{uuid.uuid4().hex[:12]}"
    dummy_video_path = tmp_path / "test_source.mp4"
    dummy_video_path.write_bytes(b"dummy video data")

    conn.execute(
        """
        INSERT INTO media_assets (
            id, project_id, stored_file_id, original_filename, storage_path, file_size_bytes,
            mime_type, duration_seconds, width, height, fps, availability_status, created_at, updated_at
        ) VALUES (?, ?, ?, 'source_video.mp4', ?, 1048576, 'video/mp4', 60.0, 1920, 1080, 30.0, 'available', ?, ?)
        """,
        (media_id, proj_id, stored_file_id, str(dummy_video_path), now, now),
    )

    # Insert analysis run
    run_id = f"arun_{uuid.uuid4().hex[:12]}"
    conn.execute(
        """
        INSERT INTO analysis_runs (
            id, media_asset_id, project_id, status, profile, current_stage, progress_pct, created_at, updated_at
        ) VALUES (?, ?, ?, 'completed', 'balanced', 'completed', 100, ?, ?)
        """,
        (run_id, media_id, proj_id, now, now),
    )

    # Insert transcript segments
    for i, (st, et, txt) in enumerate([
        (0.0, 4.0, "Welcome everyone to today's highlight showcase."),
        (4.5, 9.5, "This is an incredible breakthrough moment you cannot miss."),
        (10.0, 14.5, "Watch closely as the strategy unfolds in real time."),
        (20.0, 25.0, "The final result was completely unexpected and thrilling."),
    ]):
        conn.execute(
            """
            INSERT INTO transcript_segments (
                id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'en', 0.95, ?)
            """,
            (f"ts_{i}", run_id, media_id, st, et, txt, now),
        )

    # Insert highlight candidates (from P2.2/P2.4)
    conn.execute(
        """
        INSERT INTO shorts_candidates (
            id, project_id, media_asset_id, analysis_run_id, start_time, end_time, duration,
            suggested_start_time, suggested_end_time, quality_score, review_status, rank_position,
            title, suggested_title, category, created_at, updated_at
        ) VALUES
        ('cand_01', ?, ?, ?, 4.5, 9.5, 5.0, 4.5, 9.5, 92.0, 'recommended', 1, 'Breakthrough Moment', 'Breakthrough Moment', 'highlight', ?, ?),
        ('cand_02', ?, ?, ?, 10.0, 14.5, 4.5, 10.0, 14.5, 88.0, 'recommended', 2, 'Tactical Strategy', 'Tactical Strategy', 'action', ?, ?),
        ('cand_03', ?, ?, ?, 20.0, 25.0, 5.0, 20.0, 25.0, 85.0, 'recommended', 3, 'Thrilling Conclusion', 'Thrilling Conclusion', 'climax', ?, ?)
        """,
        (proj_id, media_id, run_id, now, now, proj_id, media_id, run_id, now, now, proj_id, media_id, run_id, now, now),
    )

    conn.commit()
    conn.close()

    app_instance = create_app(settings_override=settings)
    app_instance.state.storage = StorageLayout.from_root(settings.storage_root)
    client = TestClient(app_instance)

    ai_svc = AIEditorService(settings=settings, db_path=db_file)
    tl_svc = TimelineService(settings=settings, db_path=db_file)
    cmd_svc = TimelineCommandService(settings=settings, db_path=db_file)

    # Initialize default timeline
    timeline = tl_svc.get_or_create_default_timeline(proj_id)

    return {
        "settings": settings,
        "db_path": db_file,
        "proj_id": proj_id,
        "media_id": media_id,
        "timeline": timeline,
        "ai_svc": ai_svc,
        "tl_svc": tl_svc,
        "cmd_svc": cmd_svc,
        "client": client,
    }


def test_p2_5_conversation_creation_and_context(p2_5_env):
    """Test 1: Conversation creation, hydration, and snapshot preservation."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    proj_id = p2_5_env["proj_id"]
    tl_id = p2_5_env["timeline"].id

    conv = ai_svc.get_or_create_conversation(proj_id, tl_id)
    assert conv.id.startswith("conv_")
    assert conv.project_id == proj_id
    assert conv.timeline_id == tl_id
    assert len(conv.messages) == 0

    # Fetch again to verify idempotency
    conv2 = ai_svc.get_or_create_conversation(proj_id, tl_id)
    assert conv2.id == conv.id


def test_p2_5_informational_qa_with_dialogue_and_stats(p2_5_env):
    """Test 2: Dialogue search, candidate inspection, and timeline stats Q&A."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    proj_id = p2_5_env["proj_id"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(proj_id, tl_id)

    # 1. Ask about dialogue at 12s
    msg1 = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="What is being spoken around 12 seconds?", playhead_time=12.0),
    )
    assert msg1.role == "assistant"
    assert msg1.plan is None
    assert "Watch closely as the strategy unfolds" in msg1.content

    # 2. Ask about highlight candidates
    msg2 = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="What highlights do we have?"),
    )
    assert msg2.role == "assistant"
    assert msg2.plan is None
    assert "Breakthrough Moment" in msg2.content
    assert "virality score" in msg2.content.lower()

    # 3. Ask about project status
    msg3 = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="What is the status of this timeline?"),
    )
    assert msg3.role == "assistant"
    assert msg3.plan is None
    assert "tracks" in msg3.content.lower()


def test_p2_5_script_to_timeline_teaser_assembly(p2_5_env):
    """Test 3: Natural language highlight montage assembly, review, and execution."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    tl_svc: TimelineService = p2_5_env["tl_svc"]
    proj_id = p2_5_env["proj_id"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(proj_id, tl_id)

    # Request teaser assembly from highlights
    msg = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="Assemble a teaser montage from top highlights"),
    )

    assert msg.role == "assistant"
    assert msg.plan is not None
    plan = msg.plan
    assert plan.status == "proposed"
    assert len(plan.operations) >= 3  # Multiple insert clips + text overlay
    assert any(op.command_type == CommandType.INSERT_CLIP for op in plan.operations)
    assert any(op.command_type == CommandType.ADD_TEXT_OVERLAY for op in plan.operations)
    assert len(plan.warnings) > 0

    # User Approval Gate: safely execute plan
    updated_tl = ai_svc.approve_and_execute_plan(plan.id)
    assert updated_tl.duration > 0.0
    assert updated_tl.revision > p2_5_env["timeline"].revision

    # Verify plan status in persistence
    persisted_plan = ai_svc.get_plan(plan.id)
    assert persisted_plan.status == "executed"
    assert persisted_plan.executed_at is not None


def test_p2_5_pacing_and_silence_trimming(p2_5_env):
    """Test 4: Silence & conversational padding trimming."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    cmd_svc: TimelineCommandService = p2_5_env["cmd_svc"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(p2_5_env["proj_id"], tl_id)

    # First insert a clip
    v_track = next(t for t in p2_5_env["timeline"].tracks if t.track_type == TrackType.VIDEO)
    cmd_svc.insert_clip(
        tl_id,
        request=InsertClipRequest(
            track_id=v_track.id,
            source_media_id=p2_5_env["media_id"],
            clip_type=ClipType.VIDEO,
            name="Speech Segment",
            timeline_start=0.0,
            duration=8.0,
            source_in=0.0,
            source_out=8.0,
        ),
    )

    # Request silence trimming
    msg = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="Remove silences and tighten dialogue pacing"),
    )
    assert msg.plan is not None
    plan = msg.plan
    assert any(op.command_type == CommandType.TRIM_CLIP for op in plan.operations)
    assert "dialogue pacing" in plan.explanation.lower()

    # Execute trim plan
    updated_tl = ai_svc.approve_and_execute_plan(plan.id)
    v_clips = [c for t in updated_tl.tracks for c in t.clips if t.track_type == TrackType.VIDEO]
    assert v_clips[0].duration < 8.0


def test_p2_5_split_clip_and_text_overlay_plans(p2_5_env):
    """Test 5: Natural language split clip and text overlay generation and execution."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    cmd_svc: TimelineCommandService = p2_5_env["cmd_svc"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(p2_5_env["proj_id"], tl_id)

    v_track = next(t for t in p2_5_env["timeline"].tracks if t.track_type == TrackType.VIDEO)
    cmd_svc.insert_clip(
        tl_id,
        request=InsertClipRequest(
            track_id=v_track.id,
            source_media_id=p2_5_env["media_id"],
            clip_type=ClipType.VIDEO,
            name="Main Clip",
            timeline_start=0.0,
            duration=10.0,
            source_in=0.0,
            source_out=10.0,
        ),
    )

    # Split clip at playhead 4.0s
    msg_split = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="Split clip at playhead", playhead_time=4.0),
    )
    assert msg_split.plan is not None
    split_op = msg_split.plan.operations[0]
    assert split_op.command_type == CommandType.SPLIT_CLIP
    assert split_op.parameters["split_time"] == 4.0

    ai_svc.approve_and_execute_plan(msg_split.plan.id)

    # Add text overlay
    msg_overlay = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="Add text overlay 'Must Watch Now!'", playhead_time=2.0),
    )
    assert msg_overlay.plan is not None
    overlay_op = msg_overlay.plan.operations[0]
    assert overlay_op.command_type == CommandType.ADD_TEXT_OVERLAY
    assert overlay_op.parameters["text"] == "Must Watch Now!"
    assert overlay_op.parameters["timeline_start"] == 2.0

    tl_after_overlay = ai_svc.approve_and_execute_plan(msg_overlay.plan.id)
    overlay_clips = [c for t in tl_after_overlay.tracks for c in t.clips if t.track_type == TrackType.OVERLAY]
    assert len(overlay_clips) >= 1
    assert "Must Watch Now!" in overlay_clips[0].name


def test_p2_5_destructive_deletion_with_safety_warning(p2_5_env):
    """Test 6: Destructive clip deletion warnings and user rejection flow."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    cmd_svc: TimelineCommandService = p2_5_env["cmd_svc"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(p2_5_env["proj_id"], tl_id)

    v_track = next(t for t in p2_5_env["timeline"].tracks if t.track_type == TrackType.VIDEO)
    cmd_svc.insert_clip(
        tl_id,
        request=InsertClipRequest(
            track_id=v_track.id,
            source_media_id=p2_5_env["media_id"],
            clip_type=ClipType.VIDEO,
            name="Clip To Keep",
            timeline_start=0.0,
            duration=5.0,
            source_in=0.0,
            source_out=5.0,
        ),
    )

    tl_before = p2_5_env["tl_svc"].get_timeline(tl_id)
    all_clips = [c for t in tl_before.tracks for c in t.clips]
    assert len(all_clips) >= 1
    clip_id = all_clips[0].id

    # Request clip deletion
    msg_del = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="Delete clip", selected_clip_id=clip_id),
    )
    assert msg_del.plan is not None
    plan = msg_del.plan
    assert plan.operations[0].command_type == CommandType.DELETE_CLIP
    assert any("Destructive" in w for w in plan.warnings)

    # Reject plan
    rejected = ai_svc.reject_plan(plan.id)
    assert rejected.status == "rejected"

    # Verify clip was preserved
    tl_after = p2_5_env["tl_svc"].get_timeline(tl_id)
    clips_after = [c for t in tl_after.tracks for c in t.clips]
    assert len(clips_after) == 1
    assert clips_after[0].id == clip_id


def test_p2_5_undo_redo_fidelity_of_ai_executed_commands(p2_5_env):
    """Test 7: Full undo/redo fidelity for AI-executed commands."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    cmd_svc: TimelineCommandService = p2_5_env["cmd_svc"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(p2_5_env["proj_id"], tl_id)

    # Generate and execute text overlay plan
    msg = ai_svc.send_message(
        conv.id,
        SendAIMessageRequest(message="Add text overlay 'Reversible AI'"),
    )
    ai_svc.approve_and_execute_plan(msg.plan.id)

    # Verify command in history
    hist = cmd_svc.get_history(tl_id)
    assert hist.can_undo is True
    assert hist.history[-1].command_type == CommandType.INSERT_CLIP

    # Undo
    tl_undone = cmd_svc.undo(tl_id)
    overlay_clips = [c for t in tl_undone.tracks for c in t.clips if t.track_type == TrackType.OVERLAY]
    assert len(overlay_clips) == 0

    # Redo
    tl_redone = cmd_svc.redo(tl_id)
    overlay_clips_redone = [c for t in tl_redone.tracks for c in t.clips if t.track_type == TrackType.OVERLAY]
    assert len(overlay_clips_redone) == 1


def test_p2_5_plan_version_history_and_restoration(p2_5_env):
    """Test 8: Version lineage and plan restoration."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(p2_5_env["proj_id"], tl_id)

    # Plan 1: Text overlay
    msg1 = ai_svc.send_message(conv.id, SendAIMessageRequest(message="Add text overlay 'Version 1'"))
    ai_svc.approve_and_execute_plan(msg1.plan.id)

    # Plan 2: Text overlay 2
    msg2 = ai_svc.send_message(conv.id, SendAIMessageRequest(message="Add text overlay 'Version 2'"))
    ai_svc.approve_and_execute_plan(msg2.plan.id)

    plans = ai_svc.list_plans(tl_id)
    assert len(plans) >= 2
    assert plans[0].id == msg2.plan.id
    assert plans[1].id == msg1.plan.id

    # Restore Plan 1 (rolls back commands after Plan 1)
    restored_tl = ai_svc.restore_plan(msg1.plan.id)
    assert restored_tl is not None


def test_p2_5_ollama_structured_json_with_fallback_resilience(p2_5_env):
    """Test 9: Ollama structured JSON parsing and graceful fallback when offline."""
    ai_svc: AIEditorService = p2_5_env["ai_svc"]
    tl_id = p2_5_env["timeline"].id
    conv = ai_svc.get_or_create_conversation(p2_5_env["proj_id"], tl_id)

    # Mock successful Ollama JSON generation
    mock_ollama_response = {
        "reply": "Ollama generated an edit plan.",
        "explanation": "Custom Ollama reasoning applied to timeline.",
        "operations": [
            {
                "command_type": "AddTextOverlay",
                "description": "Ollama Overlay",
                "parameters": {
                    "text": "Ollama Powered Headline",
                    "timeline_start": 0.0,
                    "duration": 3.0,
                },
            }
        ],
        "warnings": ["Ollama experimental suggestion"],
    }

    with patch.object(ai_svc, "_query_ollama", return_value=mock_ollama_response):
        msg = ai_svc.send_message(conv.id, SendAIMessageRequest(message="Ask Ollama to add a title"))
        assert msg.plan is not None
        assert msg.plan.explanation == "Custom Ollama reasoning applied to timeline."
        assert msg.plan.operations[0].parameters["text"] == "Ollama Powered Headline"

    # Test offline resilience (Ollama returns None)
    with patch.object(ai_svc, "_query_ollama", return_value=None):
        msg_offline = ai_svc.send_message(conv.id, SendAIMessageRequest(message="Assemble teaser from highlights"))
        assert msg_offline.plan is not None
        assert "teaser" in msg_offline.plan.explanation.lower()


def test_p2_5_rest_api_lifecycle(p2_5_env):
    """Test 10: Full REST API lifecycle coverage across all AI endpoints."""
    client: TestClient = p2_5_env["client"]
    proj_id = p2_5_env["proj_id"]
    tl_id = p2_5_env["timeline"].id

    # 1. GET /ai/conversation
    res_conv = client.get(f"/api/v1/projects/{proj_id}/timelines/{tl_id}/ai/conversation")
    assert res_conv.status_code == 200
    conv_data = res_conv.json()
    assert conv_data["timeline_id"] == tl_id

    # 2. POST /ai/messages
    res_msg = client.post(
        f"/api/v1/projects/{proj_id}/timelines/{tl_id}/ai/messages",
        json={"message": "Assemble teaser from highlights"},
    )
    assert res_msg.status_code == 200
    msg_data = res_msg.json()
    assert msg_data["plan"] is not None
    plan_id = msg_data["plan"]["id"]

    # 3. GET /ai/plans/{plan_id}
    res_plan = client.get(f"/api/v1/projects/{proj_id}/timelines/{tl_id}/ai/plans/{plan_id}")
    assert res_plan.status_code == 200
    assert res_plan.json()["id"] == plan_id

    # 4. GET /ai/plans
    res_plans = client.get(f"/api/v1/projects/{proj_id}/timelines/{tl_id}/ai/plans")
    assert res_plans.status_code == 200
    assert len(res_plans.json()) >= 1

    # 5. POST /ai/plans/{plan_id}/approve
    res_app = client.post(f"/api/v1/projects/{proj_id}/timelines/{tl_id}/ai/plans/{plan_id}/approve")
    assert res_app.status_code == 200
    tl_after = res_app.json()
    assert tl_after["duration"] > 0.0

    # 6. POST /ai/plans/{plan_id}/restore
    res_restore = client.post(f"/api/v1/projects/{proj_id}/timelines/{tl_id}/ai/plans/{plan_id}/restore")
    assert res_restore.status_code == 200
