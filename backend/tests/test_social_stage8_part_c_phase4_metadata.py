"""Comprehensive tests for Stage 8 Part C, Phase 4: AI Social Metadata Intelligence, Accuracy & Platform Optimization.

Validates:
1. Video-grounded metadata generation across all 4 evidence states (full, transcript-only, scenes-only, metadata-only).
2. Transparent evidence grounding summary tracking.
3. YouTube platform limits (title <= 100, > 70 warning, description <= 5000, tags budget <= 500 chars, pinned comment).
4. Instagram platform limits (caption <= 2200, hashtags <= 30, accessibility description <= 1000).
5. Facebook platform limits (description <= 63206, hashtags <= 15).
6. Creative style variations for YouTube, Instagram, and Facebook.
7. Variant selection and active variant tracking.
8. Single field regeneration preserving non-target fields and platform isolation.
9. Manual edits persistence in SQLite drafts table with is_user_edited flag.
10. Quote verification and deceptive virality phrase sanitization.
11. Ollama model timeout / error handling and deterministic fallback.
"""

import json
import sqlite3
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch
import httpx

from app.core.config import Settings
from app.db.connection import sqlite_session
from app.social.metadata.generator import EvidenceExtractor, MetadataGenerator
from app.social.metadata.policy_review import review_metadata_against_evidence
from app.social.metadata.repository import SocialMetadataRepository
from app.social.metadata.schemas import (
    ClipEvidenceBundle,
    MetadataGenerateRequest,
    MetadataRegenerateRequest,
    MetadataSelectVariantRequest,
    MetadataDraftUpdateRequest,
)
from app.social.metadata.service import SocialMetadataService
from app.social.metadata.validators import PLATFORM_LIMITS, validate_platform_metadata


from app.core.storage import StorageLayout


@pytest.fixture
def test_db_setup(isolated_storage: StorageLayout):
    """Sets up an isolated SQLite database with migrations and sample evidence."""
    db_file = isolated_storage.db_file

    project_id = "proj_c4_test"
    media_asset_id = "media_c4_01"
    export_id = "exp_c4_01"
    candidate_id = "cand_c4_01"

    with sqlite_session(db_file) as conn:
        # Seed project
        conn.execute(
            """
            INSERT INTO projects (id, name, storage_subdir, status, created_at, updated_at)
            VALUES (?, ?, ?, 'active', datetime('now'), datetime('now'))
            """,
            (project_id, "Test Coffee Brewing Project", "proj_c4_test"),
        )
        # Seed media asset
        conn.execute(
            """
            INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, duration_seconds, created_at, updated_at)
            VALUES (?, ?, 'coffee_brewing.mp4', 'dummy.mp4', 'online', 45.0, datetime('now'), datetime('now'))
            """,
            (media_asset_id, project_id),
        )
        # Seed analysis run
        conn.execute(
            """
            INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at)
            VALUES ('run_c4_01', ?, ?, 'completed', datetime('now'), datetime('now'))
            """,
            (project_id, media_asset_id),
        )
        # Seed candidate
        conn.execute(
            """
            INSERT INTO shorts_candidates (
                id, project_id, media_asset_id, analysis_run_id, start_time, end_time,
                suggested_start_time, suggested_end_time, duration,
                title, suggested_title, description, created_at, updated_at
            ) VALUES (?, ?, ?, 'run_c4_01', 10.0, 35.0, 10.0, 35.0, 25.0,
                      'V60 Pour Technique', 'Mastering the V60 Pour',
                      'Step-by-step pour over coffee extraction', datetime('now'), datetime('now'))
            """,
            (candidate_id, project_id, media_asset_id),
        )
        # Seed export
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, candidate_id, output_path,
                output_filename, duration_seconds, target_aspect_ratio, title,
                status, created_at
            ) VALUES (?, ?, ?, ?, '/exports/exp_c4_01.mp4', 'exp_c4_01.mp4', 25.0, '9:16',
                      'Mastering the V60 Pour', 'completed', datetime('now'))
            """,
            (export_id, project_id, media_asset_id, candidate_id),
        )
        # Seed transcript segments within [10.0, 35.0]
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_c4_1', 'run_c4_01', ?, 10.5, 15.0, 'First pour 50 grams of water for the bloom.', 'en', datetime('now'))
            """,
            (media_asset_id,),
        )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_c4_2', 'run_c4_01', ?, 15.5, 22.0, 'Wait exactly 30 seconds for bubbles to release.', 'en', datetime('now'))
            """,
            (media_asset_id,),
        )
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_c4_3', 'run_c4_01', ?, 22.5, 30.0, 'Continue with circular pours keeping water level steady.', 'en', datetime('now'))
            """,
            (media_asset_id,),
        )
        # Seed transcript segment outside clip range (should NOT be extracted)
        conn.execute(
            """
            INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, created_at)
            VALUES ('ts_c4_out', 'run_c4_01', ?, 40.0, 44.0, 'Thanks for watching this coffee guide.', 'en', datetime('now'))
            """,
            (media_asset_id,),
        )
        # Seed visual observations within [10.0, 35.0]
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_c4_1', 'run_c4_01', ?, 12.0, 'action', 'Close-up of hot water pouring from gooseneck kettle onto coffee grounds', 'qwen3-vl:8b', 0.9, datetime('now'))
            """,
            (media_asset_id,),
        )
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_c4_2', 'run_c4_01', ?, 25.0, 'object', 'Clear glass server filling with brewed coffee', 'qwen3-vl:8b', 0.9, datetime('now'))
            """,
            (media_asset_id,),
        )
        # Seed visual observation outside clip range
        conn.execute(
            """
            INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at)
            VALUES ('vo_c4_out', 'run_c4_01', ?, 42.0, 'object', 'Final cup sitting on wooden table', 'qwen3-vl:8b', 0.9, datetime('now'))
            """,
            (media_asset_id,),
        )

    settings = Settings(
        storage_root=isolated_storage.root,
        social_publishing_enabled=True,
        ollama_base_url="http://127.0.0.1:19999",
        ollama_timeout_seconds=0.2,
    )
    return db_file, settings, project_id, export_id, media_asset_id


# ---------------------------------------------------------------------------
# Test 1: Grounded metadata generation with full evidence
# ---------------------------------------------------------------------------
def test_01_grounded_generation_with_full_evidence(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    req = MetadataGenerateRequest(
        project_id=project_id,
        export_id=export_id,
        platforms=["youtube", "instagram", "facebook"],
    )
    drafts = service.generate_metadata(req)
    assert len(drafts) == 3

    yt = next(d for d in drafts if d.platform == "youtube")
    assert "Mastering the V60 Pour" in yt.current["title"]
    assert len(yt.evidence.transcript_segments) == 3
    assert len(yt.evidence.scene_descriptions) == 2
    assert "Transcript: 3 segment(s)" in yt.evidence.evidence_summary
    assert yt.grounding_summary is not None


# ---------------------------------------------------------------------------
# Test 2: Grounded metadata generation with transcript-only evidence
# ---------------------------------------------------------------------------
def test_02_grounded_generation_transcript_only(test_db_setup):
    db_file, settings, project_id, _, media_asset_id = test_db_setup
    export_id_to = "exp_transcript_only"

    with sqlite_session(db_file) as conn:
        conn.execute(
            """
            INSERT INTO exports (
                id, project_id, media_asset_id, output_path, output_filename,
                duration_seconds, target_aspect_ratio, title, status, created_at
            ) VALUES (?, ?, ?, '/exports/exp_to.mp4', 'exp_to.mp4', 15.0, '9:16', 'Transcript Only Clip', 'completed', datetime('now'))
            """,
            (export_id_to, project_id, media_asset_id),
        )

    extractor = EvidenceExtractor(db_file)
    evidence = extractor.extract(project_id, export_id_to)
    assert len(evidence.transcript_segments) > 0
    assert "Transcript:" in evidence.evidence_summary

    gen = MetadataGenerator(settings)
    rec, alts = gen._deterministic_fallback(
        platform="youtube",
        evidence=evidence,
        topic=None,
        tone=None,
        audience=None,
        publishing_context=None,
    )
    assert rec["title"] == "Transcript Only Clip"
    assert "First pour 50 grams of water for the bloom." in rec["description"]


# ---------------------------------------------------------------------------
# Test 3: Grounded metadata generation with visual scenes-only evidence
# ---------------------------------------------------------------------------
def test_03_grounded_generation_scenes_only(test_db_setup):
    db_file, settings, project_id, _, _ = test_db_setup
    media_so = "media_scenes_only"
    export_so = "exp_scenes_only"

    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, duration_seconds, created_at, updated_at) VALUES (?, ?, 'so.mp4', 'dummy.mp4', 'online', 20.0, datetime('now'), datetime('now'))",
            (media_so, project_id),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('run_so', ?, ?, 'completed', datetime('now'), datetime('now'))",
            (project_id, media_so),
        )
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, output_path, output_filename, duration_seconds, target_aspect_ratio, title, status, created_at)
            VALUES (?, ?, ?, '/exp_so.mp4', 'exp_so.mp4', 20.0, '9:16', 'Visual Scenes Only', 'completed', datetime('now'))
            """,
            (export_so, project_id, media_so),
        )
        conn.execute(
            "INSERT INTO visual_observations (id, analysis_run_id, media_asset_id, timestamp, category, description, provider_model, confidence, created_at) VALUES ('vo_so_1', 'run_so', ?, 5.0, 'action', 'Artisan kneading dough on marble counter', 'qwen3-vl:8b', 0.9, datetime('now'))",
            (media_so,),
        )

    extractor = EvidenceExtractor(db_file)
    evidence = extractor.extract(project_id, export_so)
    assert len(evidence.transcript_segments) == 0
    assert len(evidence.scene_descriptions) == 1
    assert "Visual summary:" in evidence.evidence_summary or "Scenes: 1" in evidence.evidence_summary

    gen = MetadataGenerator(settings)
    rec, _ = gen._deterministic_fallback(
        platform="youtube",
        evidence=evidence,
        topic=None,
        tone=None,
        audience=None,
        publishing_context=None,
    )
    assert "Artisan kneading dough on marble counter" in rec["description"]


# ---------------------------------------------------------------------------
# Test 4: Grounded metadata generation with metadata-only evidence
# ---------------------------------------------------------------------------
def test_04_grounded_generation_metadata_only(test_db_setup):
    db_file, settings, project_id, _, _ = test_db_setup
    media_mo = "media_meta_only"
    export_mo = "exp_meta_only"

    with sqlite_session(db_file) as conn:
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, availability_status, duration_seconds, created_at, updated_at) VALUES (?, ?, 'mo.mp4', 'dummy.mp4', 'online', 18.0, datetime('now'), datetime('now'))",
            (media_mo, project_id),
        )
        conn.execute(
            """
            INSERT INTO exports (id, project_id, media_asset_id, output_path, output_filename, duration_seconds, target_aspect_ratio, title, status, created_at)
            VALUES (?, ?, ?, '/exp_mo.mp4', 'exp_mo.mp4', 18.0, '9:16', 'Minimal Highlight', 'completed', datetime('now'))
            """,
            (export_mo, project_id, media_mo),
        )

    extractor = EvidenceExtractor(db_file)
    evidence = extractor.extract(project_id, export_mo)
    assert len(evidence.transcript_segments) == 0
    assert len(evidence.scene_descriptions) == 0
    assert "Title & duration only" in evidence.evidence_summary

    gen = MetadataGenerator(settings)
    rec, _ = gen._deterministic_fallback(
        platform="youtube",
        evidence=evidence,
        topic="Minimalism",
        tone=None,
        audience=None,
        publishing_context=None,
    )
    assert "Minimal Highlight" in rec["title"]
    assert "Topic: Minimalism" in rec["description"]


# ---------------------------------------------------------------------------
# Test 5: Grounding summary is transparently populated in response
# ---------------------------------------------------------------------------
def test_05_grounding_summary_transparency(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    req = MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube"])
    drafts = service.generate_metadata(req)
    assert len(drafts) == 1
    d = drafts[0]
    assert d.grounding_summary is not None
    assert "Transcript: 3" in d.grounding_summary
    assert "Scenes: 2" in d.grounding_summary


# ---------------------------------------------------------------------------
# Test 6: Clip timestamp filtering strictly enforces boundaries
# ---------------------------------------------------------------------------
def test_06_clip_timestamp_filtering(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    extractor = EvidenceExtractor(db_file)
    bundle = extractor.extract(project_id, export_id)

    # Candidate was 10.0 to 35.0. Segments at 40.0s and 42.0s must NOT be included
    for seg in bundle.transcript_segments:
        assert seg["start_time"] >= 9.5
        assert seg["end_time"] <= 35.5
        assert "Thanks for watching" not in seg["text"]

    for scene in bundle.scene_descriptions:
        assert scene["timestamp"] <= 35.5
        assert "Final cup sitting" not in scene["description"]


# ---------------------------------------------------------------------------
# Test 7: YouTube title length limit <= 100 chars and no '< >'
# ---------------------------------------------------------------------------
def test_07_youtube_title_limits():
    valid = validate_platform_metadata("youtube", {"title": "A" * 100, "description": "desc"})
    assert valid.is_valid

    invalid_long = validate_platform_metadata("youtube", {"title": "A" * 101, "description": "desc"})
    assert not invalid_long.is_valid
    assert any("exceeds YouTube's 100-character limit" in e for e in invalid_long.errors)

    invalid_chars = validate_platform_metadata("youtube", {"title": "Watch <Now>!", "description": "desc"})
    assert not invalid_chars.is_valid
    assert any("cannot contain '<' or '>'" in e for e in invalid_chars.errors)


# ---------------------------------------------------------------------------
# Test 8: YouTube title > 70 chars triggers advisory warning
# ---------------------------------------------------------------------------
def test_08_youtube_title_mobile_truncation_warning():
    res = validate_platform_metadata("youtube", {"title": "A" * 71, "description": "valid"})
    assert res.is_valid
    assert any("exceeds 70 characters and may truncate in mobile" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# Test 9: YouTube description length limit <= 5000 chars
# ---------------------------------------------------------------------------
def test_09_youtube_description_limits():
    valid = validate_platform_metadata("youtube", {"title": "Valid Title", "description": "D" * 5000})
    assert valid.is_valid

    invalid = validate_platform_metadata("youtube", {"title": "Valid Title", "description": "D" * 5001})
    assert not invalid.is_valid
    assert any("exceeds YouTube's 5000-character limit" in e for e in invalid.errors)


# ---------------------------------------------------------------------------
# Test 10: YouTube tags budget <= 500 chars total length
# ---------------------------------------------------------------------------
def test_10_youtube_tags_budget():
    tags_ok = ["coffee", "v60", "brewing"]
    res_ok = validate_platform_metadata("youtube", {"title": "Title", "tags": tags_ok})
    assert res_ok.is_valid
    assert res_ok.character_counts["tags_total_chars"] == len(",".join(tags_ok))

    # 51 tags of 10 chars each = 510 chars > 500
    tags_over = ["abcdefghij" for _ in range(51)]
    res_over = validate_platform_metadata("youtube", {"title": "Title", "tags": tags_over})
    assert not res_over.is_valid
    assert any("exceed 500-character budget" in e for e in res_over.errors)


# ---------------------------------------------------------------------------
# Test 11: YouTube tags are sanitized and separated from hashtags
# ---------------------------------------------------------------------------
def test_11_youtube_tags_sanitization(test_db_setup):
    db_file, settings, _, _, _ = test_db_setup
    gen = MetadataGenerator(settings)
    mock_bundle = ClipEvidenceBundle(
        export_id="exp_0", project_id="p0", media_asset_id="m0", duration_seconds=10.0,
        export_title="Test", transcript_segments=[], scene_descriptions=[], missing_evidence=[]
    )
    raw_payload = {
        "title": "Clean Title",
        "tags": ["#coffee", "#brewing", "pour-over", "barista"],
    }
    sanitized = gen._sanitize_platform_payload("youtube", raw_payload, mock_bundle)
    assert sanitized["tags"] == ["coffee", "brewing", "pour-over", "barista"]
    assert all(not t.startswith("#") for t in sanitized["tags"])


# ---------------------------------------------------------------------------
# Test 12: YouTube pinned comment suggestion generated and <= 1000 chars
# ---------------------------------------------------------------------------
def test_12_youtube_pinned_comment_suggestion():
    res = validate_platform_metadata(
        "youtube",
        {"title": "Title", "pinned_comment_suggestion": "P" * 1001}
    )
    assert any("exceeds 1,000 characters" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# Test 13: Instagram caption limit <= 2200 chars
# ---------------------------------------------------------------------------
def test_13_instagram_caption_limits():
    valid = validate_platform_metadata("instagram", {"caption": "C" * 2200})
    assert valid.is_valid

    invalid = validate_platform_metadata("instagram", {"caption": "C" * 2201})
    assert not invalid.is_valid
    assert any("exceeds Instagram's 2200-character limit" in e for e in invalid.errors)


# ---------------------------------------------------------------------------
# Test 14: Instagram hashtags recommended <= 5, max <= 30
# ---------------------------------------------------------------------------
def test_14_instagram_hashtags_limits():
    tags_warn = [f"#tag{i}" for i in range(6)]
    res_warn = validate_platform_metadata("instagram", {"caption": "Caption", "hashtags": tags_warn})
    assert res_warn.is_valid
    assert any("best practice is 5 or fewer" in w for w in res_warn.warnings)

    tags_err = [f"#tag{i}" for i in range(31)]
    res_err = validate_platform_metadata("instagram", {"caption": "Caption", "hashtags": tags_err})
    assert not res_err.is_valid
    assert any("Maximum allowed for instagram is 30" in e for e in res_err.errors)


# ---------------------------------------------------------------------------
# Test 15: Instagram accessibility alt description <= 1000 chars
# ---------------------------------------------------------------------------
def test_15_instagram_accessibility_description():
    res = validate_platform_metadata(
        "instagram",
        {"caption": "Valid Caption", "accessibility_description": "A" * 1001}
    )
    assert any("exceeds 1,000 characters" in w for w in res.warnings)


# ---------------------------------------------------------------------------
# Test 16: Instagram caption format distinct from YouTube
# ---------------------------------------------------------------------------
def test_16_instagram_distinct_format(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    req = MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube", "instagram"])
    drafts = service.generate_metadata(req)

    yt = next(d for d in drafts if d.platform == "youtube")
    ig = next(d for d in drafts if d.platform == "instagram")

    # YouTube has title and description; Instagram has caption and accessibility
    assert "title" in yt.current
    assert "description" in yt.current
    assert "caption" in ig.current
    assert "accessibility_description" in ig.current
    assert ig.current["caption"] != yt.current["description"]


# ---------------------------------------------------------------------------
# Test 17: Facebook description limit <= 63206 chars
# ---------------------------------------------------------------------------
def test_17_facebook_description_limits():
    valid = validate_platform_metadata("facebook", {"description": "F" * 63206})
    assert valid.is_valid

    invalid = validate_platform_metadata("facebook", {"description": "F" * 63207})
    assert not invalid.is_valid
    assert any("exceeds Facebook's 63206-character limit" in e for e in invalid.errors)


# ---------------------------------------------------------------------------
# Test 18: Facebook hashtags recommended <= 3, max <= 15
# ---------------------------------------------------------------------------
def test_18_facebook_hashtags_limits():
    tags_warn = ["#coffee", "#brew", "#barista", "#v60"]
    res_warn = validate_platform_metadata("facebook", {"description": "Desc", "hashtags": tags_warn})
    assert res_warn.is_valid
    assert any("best practice is 3 or fewer" in w for w in res_warn.warnings)

    tags_err = [f"#tag{i}" for i in range(16)]
    res_err = validate_platform_metadata("facebook", {"description": "Desc", "hashtags": tags_err})
    assert not res_err.is_valid
    assert any("Maximum allowed for facebook is 15" in e for e in res_err.errors)


# ---------------------------------------------------------------------------
# Test 19: YouTube creative variations (Direct & Descriptive, Curiosity-Driven / Factual, Informative / Key Takeaway)
# ---------------------------------------------------------------------------
def test_19_youtube_creative_variations(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    drafts = service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube"]))
    yt = drafts[0]

    alt_labels = [a.style_label for a in yt.alternatives]
    assert "Curiosity-Driven / Factual" in alt_labels
    assert "Informative / Key Takeaway" in alt_labels
    # Ensure titles are distinct
    titles = [yt.current["title"]] + [a.metadata["title"] for a in yt.alternatives]
    assert len(set(titles)) >= 3


# ---------------------------------------------------------------------------
# Test 20: Instagram creative variations (Engaging & Conversational, Direct & Visual, Story Hook)
# ---------------------------------------------------------------------------
def test_20_instagram_creative_variations(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    drafts = service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["instagram"]))
    ig = drafts[0]

    alt_labels = [a.style_label for a in ig.alternatives]
    assert "Direct & Visual" in alt_labels
    assert "Story Hook" in alt_labels


# ---------------------------------------------------------------------------
# Test 21: Facebook creative variations (Conversational Reel, Factual Highlight, Direct Headline)
# ---------------------------------------------------------------------------
def test_21_facebook_creative_variations(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    drafts = service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["facebook"]))
    fb = drafts[0]

    alt_labels = [a.style_label for a in fb.alternatives]
    assert "Factual Highlight" in alt_labels
    assert "Direct Headline" in alt_labels


# ---------------------------------------------------------------------------
# Test 22: Selecting a variant updates current without touching other platforms
# ---------------------------------------------------------------------------
def test_22_select_variant(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube", "instagram"]))
    updated_yt = service.select_variant(
        export_id=export_id,
        platform="youtube",
        req=MetadataSelectVariantRequest(project_id=project_id, variant_id="alt_1"),
    )
    assert updated_yt.active_variant_id == "alt_1"
    alt_1_entry = next(a for a in updated_yt.alternatives if a.variant_id == "alt_1")
    assert updated_yt.current["title"] == alt_1_entry.metadata["title"]

    # Verify Instagram draft was untouched
    ig_draft = service.repo.get_draft(owner_key="default", export_id=export_id, platform="instagram")
    assert ig_draft.active_variant_id == "recommended"


# ---------------------------------------------------------------------------
# Test 23: Independent field regeneration for YouTube title leaves other fields unchanged
# ---------------------------------------------------------------------------
def test_23_regenerate_youtube_title_isolation(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube"]))
    # Add manual custom edits to description and tags
    service.update_draft(
        export_id=export_id,
        platform="youtube",
        req=MetadataDraftUpdateRequest(
            project_id=project_id,
            metadata={
                "title": "Original Title",
                "description": "My custom preserved description text.",
                "tags": ["custom_tag_1", "custom_tag_2"],
                "pinned_comment_suggestion": "Custom preserved pin",
                "hashtags": ["#Shorts"],
            },
        ),
    )

    # Regenerate ONLY title
    regen = service.regenerate(
        export_id=export_id,
        platform="youtube",
        req=MetadataRegenerateRequest(project_id=project_id, field_name="title"),
    )
    assert regen.current["title"] != "Original Title"
    assert regen.current["description"] == "My custom preserved description text."
    assert regen.current["tags"] == ["custom_tag_1", "custom_tag_2"]
    assert regen.current["pinned_comment_suggestion"] == "Custom preserved pin"


# ---------------------------------------------------------------------------
# Test 24: Independent field regeneration for YouTube description
# ---------------------------------------------------------------------------
def test_24_regenerate_youtube_description_isolation(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube"]))
    service.update_draft(
        export_id=export_id,
        platform="youtube",
        req=MetadataDraftUpdateRequest(
            project_id=project_id,
            metadata={
                "title": "Preserved Title",
                "description": "Old description",
                "tags": ["tagA", "tagB"],
                "hashtags": ["#Shorts"],
            },
        ),
    )

    regen = service.regenerate(
        export_id=export_id,
        platform="youtube",
        req=MetadataRegenerateRequest(project_id=project_id, field_name="description"),
    )
    assert regen.current["title"] == "Preserved Title"
    assert regen.current["description"] != "Old description"
    assert regen.current["tags"] == ["tagA", "tagB"]


# ---------------------------------------------------------------------------
# Test 25: Independent field regeneration for YouTube tags
# ---------------------------------------------------------------------------
def test_25_regenerate_youtube_tags_isolation(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube"]))
    service.update_draft(
        export_id=export_id,
        platform="youtube",
        req=MetadataDraftUpdateRequest(
            project_id=project_id,
            metadata={
                "title": "Preserved Title",
                "description": "Preserved Description",
                "tags": ["old_tag"],
                "hashtags": ["#Shorts"],
            },
        ),
    )

    regen = service.regenerate(
        export_id=export_id,
        platform="youtube",
        req=MetadataRegenerateRequest(project_id=project_id, field_name="tags"),
    )
    assert regen.current["title"] == "Preserved Title"
    assert regen.current["description"] == "Preserved Description"
    assert "old_tag" not in regen.current["tags"]
    assert len(regen.current["tags"]) > 0


# ---------------------------------------------------------------------------
# Test 26: Platform isolation on regeneration
# ---------------------------------------------------------------------------
def test_26_platform_isolation_on_regeneration(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube", "instagram"]))
    yt_before = service.repo.get_draft(owner_key="default", export_id=export_id, platform="youtube").current

    # Regenerate Instagram
    service.regenerate(
        export_id=export_id,
        platform="instagram",
        req=MetadataRegenerateRequest(project_id=project_id, force_overwrite=True),
    )

    yt_after = service.repo.get_draft(owner_key="default", export_id=export_id, platform="youtube").current
    assert yt_before == yt_after


# ---------------------------------------------------------------------------
# Test 27: Manual edits persistence in SQLite drafts table
# ---------------------------------------------------------------------------
def test_27_manual_edits_persistence(test_db_setup):
    db_file, settings, project_id, export_id, _ = test_db_setup
    service = SocialMetadataService(settings, db_file)

    service.generate_metadata(MetadataGenerateRequest(project_id=project_id, export_id=export_id, platforms=["youtube"]))
    updated = service.update_draft(
        export_id=export_id,
        platform="youtube",
        req=MetadataDraftUpdateRequest(
            project_id=project_id,
            metadata={"title": "Manually Edited Title", "description": "Edited desc", "tags": ["test"]},
        ),
    )
    assert updated.is_user_edited is True
    assert updated.current["title"] == "Manually Edited Title"

    # Reload from fresh service instance
    reloaded_service = SocialMetadataService(settings, db_file)
    drafts = reloaded_service.list_drafts(export_id)
    yt = next(d for d in drafts if d.platform == "youtube")
    assert yt.is_user_edited is True
    assert yt.current["title"] == "Manually Edited Title"


# ---------------------------------------------------------------------------
# Test 28: Deceptive virality phrases stripped
# ---------------------------------------------------------------------------
def test_28_deceptive_virality_phrases_stripped(test_db_setup):
    db_file, settings, _, _, _ = test_db_setup
    gen = MetadataGenerator(settings)
    mock_bundle = ClipEvidenceBundle(
        export_id="exp_0", project_id="p0", media_asset_id="m0", duration_seconds=10.0,
        export_title="Test", transcript_segments=[], scene_descriptions=[], missing_evidence=[]
    )

    dirty = {
        "title": "This secret trick will go viral guaranteed viral!",
        "description": "100% proven method that you must watch.",
    }
    cleaned = gen._sanitize_platform_payload("youtube", dirty, mock_bundle)
    assert "will go viral" not in cleaned["title"].lower()
    assert "guaranteed viral" not in cleaned["title"].lower()
    assert "100% proven" not in cleaned["description"].lower()
    assert "must watch" not in cleaned["description"].lower()


# ---------------------------------------------------------------------------
# Test 29: Unverified dialogue quotes sanitized
# ---------------------------------------------------------------------------
def test_29_unverified_dialogue_quotes_sanitized(test_db_setup):
    db_file, settings, _, _, _ = test_db_setup
    gen = MetadataGenerator(settings)

    # Transcript contains bloom text, but does NOT contain "coffee was invented in 1980"
    mock_bundle = ClipEvidenceBundle(
        export_id="exp_0", project_id="p0", media_asset_id="m0", duration_seconds=10.0,
        export_title="Test",
        transcript_segments=[{"start_time": 0.0, "end_time": 5.0, "text": "Pour 50 grams for bloom"}],
        scene_descriptions=[], missing_evidence=[]
    )

    payload = {
        "title": 'He said "coffee was invented in 1980" to everyone',
        "description": 'As spoken: "Pour 50 grams for bloom" during extraction.',
    }
    cleaned = gen._sanitize_platform_payload("youtube", payload, mock_bundle)

    # Unverified quote should have surrounding quotes stripped
    assert '"coffee was invented in 1980"' not in cleaned["title"]
    assert "coffee was invented in 1980" in cleaned["title"]

    # Verified quote present in transcript should retain quotes
    assert '"Pour 50 grams for bloom"' in cleaned["description"]


# ---------------------------------------------------------------------------
# Test 30: Ollama timeout / error handling falls back to deterministic mode
# ---------------------------------------------------------------------------
def test_30_ollama_timeout_fallback(test_db_setup):
    db_file, settings, _, _, _ = test_db_setup
    mock_bundle = ClipEvidenceBundle(
        export_id="exp_0", project_id="p0", media_asset_id="m0", duration_seconds=15.0,
        export_title="Offline Fallback Clip",
        transcript_segments=[{"start_time": 0.0, "end_time": 5.0, "text": "Brewing coffee"}],
        scene_descriptions=[], missing_evidence=[]
    )

    # Mock client that raises httpx.TimeoutException
    mock_client = MagicMock()
    mock_client.post.side_effect = httpx.TimeoutException("Ollama model execution timed out after 8.0s")

    gen = MetadataGenerator(settings, http_client=mock_client)
    rec, alts, mode, provider_name, model_name = gen.generate_for_platform(
        platform="youtube",
        evidence=mock_bundle,
    )

    assert mode == "deterministic_fallback"
    assert provider_name == "deterministic"
    assert rec["title"] == "Offline Fallback Clip"
    assert len(alts) == 3
