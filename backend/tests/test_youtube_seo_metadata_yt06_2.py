"""YT-06.2 Context-Aware YouTube SEO Metadata Engine benchmark and regression tests."""

import pytest

from app.core.config import get_settings
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.social.metadata.schemas import (
    ClipEvidenceBundle,
    MetadataDraftUpdateRequest,
    MetadataGenerateRequest,
    MetadataRegenerateRequest,
)
from app.social.metadata.seo_engine import (
    rank_youtube_tags,
    truncate_utf8_safe,
)
from app.social.metadata.service import SocialMetadataService
from app.social.metadata.validators import compute_youtube_tags_serialized_length


@pytest.fixture
def seo_db(tmp_path):
    settings = get_settings()
    settings.social_publishing_enabled = True
    layout = StorageLayout.from_root(tmp_path / "storage")
    layout.ensure_directories()
    run_migrations(layout.db_file, settings.migrations_dir, layout.backups)
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, storage_subdir, created_at, updated_at) VALUES ('p_seo', 'GTA VI Gameplay Walkthrough', 'Gaming series', 'p_seo', datetime('now'), datetime('now'))"
        )
    return layout.db_file, settings


def _seed_export(
    db_file,
    *,
    export_id: str,
    media_id: str,
    title: str,
    duration: float,
    aspect: str = "9:16",
    source_duration: float = 0.0,
    filename: str = "clip.mp4",
    candidate_id: str | None = None,
    transcripts: list[tuple[float, float, str, str]] | None = None,
    scenes: list[tuple[float, str, str]] | None = None,
    entities: list[str] | None = None,
):
    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO media_assets (id, project_id, original_filename, storage_path, availability_status, duration_seconds, created_at, updated_at) VALUES (?, 'p_seo', ?, 'dummy.mp4', 'online', ?, datetime('now'), datetime('now'))",
            (media_id, filename, source_duration or duration),
        )
        conn.execute(
            "INSERT OR IGNORE INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, 'p_seo', ?, 'completed', datetime('now'), datetime('now'))",
            (f"run_{media_id}", media_id),
        )
        if candidate_id:
            conn.execute(
                """
                INSERT INTO shorts_candidates (
                    id, project_id, media_asset_id, analysis_run_id,
                    start_time, end_time, duration, suggested_start_time, suggested_end_time,
                    title, suggested_title, description, created_at, updated_at
                ) VALUES (?, 'p_seo', ?, ?, 10.0, ?, ?, 10.0, ?, ?, ?, ?, datetime('now'), datetime('now'))
                """,
                (candidate_id, media_id, f"run_{media_id}", 10.0 + duration, duration, 10.0 + duration, title, title, f"Clip highlight: {title}"),
            )
        conn.execute(
            "INSERT INTO exports (id, project_id, media_asset_id, candidate_id, output_path, output_filename, duration_seconds, target_aspect_ratio, title, status, created_at) VALUES (?, 'p_seo', ?, ?, ?, ?, ?, ?, ?, 'completed', datetime('now'))",
            (export_id, media_id, candidate_id, f"/{export_id}.mp4", f"{export_id}.mp4", duration, aspect, title),
        )
        for idx, (st, et, txt, lang) in enumerate(transcripts or []):
            conn.execute(
                "INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))",
                (f"ts_{export_id}_{idx}", f"run_{media_id}", media_id, st, et, txt, lang),
            )
        for idx, (ts, cat, desc) in enumerate(scenes or []):
            conn.execute(
                "INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at) VALUES (?, ?, ?, ?, ?, ?, 'qwen', 0.9, datetime('now'))",
                (f"vo_{export_id}_{idx}", f"run_{media_id}", media_id, ts, cat, desc),
            )
        if entities:
            conn.execute(
                "INSERT OR IGNORE INTO character_extraction_jobs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES (?, 'p_seo', ?, 'completed', datetime('now'), datetime('now'))",
                (f"cej_{media_id}", media_id),
            )
        for idx, ent in enumerate(entities or []):
            cc_id = f"cc_{export_id}_{idx}"
            conn.execute(
                "INSERT INTO character_candidates (id, project_id, job_id, label, created_at, updated_at) VALUES (?, 'p_seo', ?, ?, datetime('now'), datetime('now'))",
                (cc_id, f"cej_{media_id}", ent),
            )
            conn.execute(
                "INSERT INTO character_observations (id, project_id, job_id, media_asset_id, candidate_id, timestamp, detection_type, thumbnail_path, bounding_box, confidence, created_at) VALUES (?, 'p_seo', ?, ?, ?, 12.0, 'face', '/thumb.jpg', '{}', 0.9, datetime('now'))",
                (f"co_{export_id}_{idx}", f"cej_{media_id}", media_id, cc_id),
            )


def test_01_english_gaming_short_ranked_tags_and_no_spam(seo_db):
    db_file, settings = seo_db
    _seed_export(
        db_file,
        export_id="exp_game",
        media_id="med_game",
        title="GTA VI Night Car Cutscene",
        duration=19.0,
        source_duration=600.0,
        candidate_id="cand_game",
        transcripts=[(10.0, 22.0, "I am Jason and we are heading into Vice City tonight.", "en")],
        scenes=[(12.0, "action", "Neon street night car chase in GTA VI")],
        entities=["Jason"],
    )
    svc = SocialMetadataService(settings, db_file)
    draft = svc.generate_metadata(MetadataGenerateRequest(project_id="p_seo", export_id="exp_game", platforms=["youtube"]))[0]
    tags = draft.current["tags"]
    low_tags = {t.lower() for t in tags}

    assert "jason" in low_tags
    assert not (low_tags & {"viral", "fyp", "trending", "popular", "best video"})
    assert compute_youtube_tags_serialized_length(tags) <= 500
    assert draft.evidence.parent_relationship_status == "verified"
    assert draft.quality_indicators is not None
    assert draft.quality_indicators.content_grounding >= 90.0
    assert draft.generation_latency_ms is not None


def test_02_bengali_and_hindi_multilingual_preservation(seo_db):
    db_file, settings = seo_db
    _seed_export(
        db_file,
        export_id="exp_bn",
        media_id="med_bn",
        title="কলকাতার স্ট্রিট ফুড",
        duration=25.0,
        transcripts=[(1.0, 10.0, "আজকে আমরা কলকাতার সেরা ফুচকা আর চা টেস্ট করব।", "bn")],
    )
    _seed_export(
        db_file,
        export_id="exp_hi",
        media_id="med_hi",
        title="जयपुर का किला टूर",
        duration=25.0,
        transcripts=[(1.0, 10.0, "आज हम जयपुर के आमेर किले का पूरा इतिहास देखेंगे।", "hi")],
    )
    svc = SocialMetadataService(settings, db_file)
    bn = svc.generate_metadata(MetadataGenerateRequest(project_id="p_seo", export_id="exp_bn", platforms=["youtube"]))[0]
    hi = svc.generate_metadata(MetadataGenerateRequest(project_id="p_seo", export_id="exp_hi", platforms=["youtube"]))[0]

    assert bn.evidence.spoken_language == "bn"
    assert bn.current["default_language"] == "bn"
    assert "কলকাতার" in bn.current["title"]
    assert len(bn.current["description"].encode("utf-8")) <= 5000

    assert hi.evidence.spoken_language == "hi"
    assert hi.current["default_language"] == "hi"
    assert "जयपुर" in hi.current["title"]


def test_03_parent_never_inferred_from_filename_and_longform_chapters(seo_db):
    db_file, settings = seo_db
    _seed_export(
        db_file,
        export_id="exp_orphan",
        media_id="med_orphan",
        title="Coffee Pour Over",
        filename="GTA_VI_Part_2_copy.mp4",
        duration=20.0,
        source_duration=20.0,
        candidate_id=None,
        transcripts=[(0.0, 8.0, "First pour fifty grams of hot water.", "en")],
    )
    _seed_export(
        db_file,
        export_id="exp_long",
        media_id="med_long",
        title="Python Asyncio Deep Dive",
        duration=480.0,
        aspect="16:9",
        scenes=[
            (0.0, "intro", "Event loop overview"),
            (120.0, "demo", "Coroutines and tasks"),
            (300.0, "summary", "Cancellation safety"),
        ],
    )
    svc = SocialMetadataService(settings, db_file)
    orphan = svc.generate_metadata(MetadataGenerateRequest(project_id="p_seo", export_id="exp_orphan", platforms=["youtube"]))[0]
    long_v = svc.generate_metadata(MetadataGenerateRequest(project_id="p_seo", export_id="exp_long", platforms=["youtube"]))[0]

    assert orphan.evidence.parent_relationship_status == "unavailable"
    assert "GTA" not in orphan.current["description"]
    assert "Chapters:" in long_v.current["description"]
    assert "02:00 Coroutines and tasks" in long_v.current["description"]


def test_04_field_locking_and_unicode_safe_truncation(seo_db):
    db_file, settings = seo_db
    _seed_export(
        db_file,
        export_id="exp_lock",
        media_id="med_lock",
        title="Original Title",
        duration=20.0,
        transcripts=[(0.0, 8.0, "Testing field locks in metadata regeneration.", "en")],
    )
    svc = SocialMetadataService(settings, db_file)
    svc.generate_metadata(MetadataGenerateRequest(project_id="p_seo", export_id="exp_lock", platforms=["youtube"]))
    svc.update_draft(
        export_id="exp_lock",
        platform="youtube",
        req=MetadataDraftUpdateRequest(
            project_id="p_seo",
            metadata={"title": "Locked Custom Title", "tags": ["customtag"]},
            locked_fields=["title", "tags"],
        ),
    )
    regen = svc.regenerate(
        export_id="exp_lock",
        platform="youtube",
        req=MetadataRegenerateRequest(project_id="p_seo", topic="New Topic", force_overwrite=True),
    )
    assert regen.current["title"] == "Locked Custom Title"
    assert regen.current["tags"] == ["customtag"]
    assert "Topic: New Topic" in regen.current["description"]

    # Unicode + URL boundary truncation safety
    text = ("বাংলা " * 40) + "https://example.com/watch?v=123456"
    cut = truncate_utf8_safe(text, 120)
    assert len(cut.encode("utf-8")) <= 120
    assert "https://example.com/watch?v=12" not in cut  # URL not left half-cut


def test_05_negative_spam_and_deterministic_tag_ranking():
    ev = ClipEvidenceBundle(export_id="e1", project_id="p1", media_asset_id="m1", duration_seconds=20.0)
    tags1, _ = rank_youtube_tags(
        evidence=ev,
        title="Blender 3D Lighting Tutorial",
        transcript="How to set up three point lighting in Blender viral fyp trending",
        scenes_text="3D viewport lighting setup",
        topic="Blender Lighting",
    )
    tags2, _ = rank_youtube_tags(
        evidence=ev,
        title="Blender 3D Lighting Tutorial",
        transcript="How to set up three point lighting in Blender viral fyp trending",
        scenes_text="3D viewport lighting setup",
        topic="Blender Lighting",
    )
    assert tags1 == tags2
    assert not ({t.lower() for t in tags1} & {"viral", "fyp", "trending", "shorts"})
    assert compute_youtube_tags_serialized_length(tags1) <= 500


def test_06_invalid_parent_url_rejected_and_mixed_language(seo_db):
    db_file, settings = seo_db
    _seed_export(
        db_file,
        export_id="exp_mixed",
        media_id="med_mixed",
        title="Kolkata Tech Meetup",
        duration=22.0,
        transcripts=[(0.0, 10.0, "Today we are in কলকাতা discussing AI tools and React.", "en")],
    )
    svc = SocialMetadataService(settings, db_file)
    draft = svc.generate_metadata(
        MetadataGenerateRequest(
            project_id="p_seo",
            export_id="exp_mixed",
            platforms=["youtube"],
            parent_video_title="Full Meetup Stream",
            parent_video_url="javascript:alert(1)",
        )
    )[0]
    assert draft.evidence.spoken_language == "en"
    assert draft.evidence.parent_relationship_status == "user_confirmed"
    assert draft.evidence.parent_video_url is None
    assert "javascript:" not in draft.current["description"]
