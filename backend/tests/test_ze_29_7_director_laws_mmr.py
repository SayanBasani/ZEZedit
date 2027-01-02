"""Tests for ZE-29.7 Universal Director Laws & MMR Clip-Selection Engine."""

from __future__ import annotations

from app.services.director_selection_engine import (
    assign_jl_cut_metadata,
    compute_moment_murch_score,
    compute_moment_similarity,
    get_murch_weights,
    order_with_retention_arc,
    select_with_mmr_and_director_laws,
)
from app.services.editing_plan_compiler import EditingPlanSegment
from app.services.universal_moment_index import MomentIndexEntry


def _make_moment(
    idx: int,
    *,
    start: float,
    dur: float = 3.5,
    motion: float = 0.8,
    shot: str = "medium",
    chars: list[str] | None = None,
    actions: dict[str, float] | None = None,
    emotions: dict[str, float] | None = None,
    flashes: list[float] | None = None,
    summary: str = "Dynamic action beat",
) -> MomentIndexEntry:
    return MomentIndexEntry(
        id=f"m_{idx}",
        media_asset_id="ep_01",
        analysis_run_id="run_1",
        scene_index=idx,
        start_time=start,
        end_time=start + dur,
        duration=dur,
        motion_score=motion,
        camera_shot=shot,
        character_count=len(chars or []),
        interaction_mode="action" if motion >= 0.5 else "dialogue",
        character_ids=list(chars or []),
        actions=dict(actions or {"physical_action_combat": motion}),
        emotions=dict(emotions or {"determination": 0.6}),
        flash_timestamps=list(flashes or []),
        summary_text=summary,
    )


def test_murch_weights_sum_to_one_and_specialize_per_style():
    base = get_murch_weights("unknown_style")
    assert abs(sum(base.values()) - 1.0) < 1e-6
    assert base["emotion"] > base["story"] > base["rhythm"] > base["eye_trace"] > base["plane_2d"] > base["space_3d"]

    act = get_murch_weights("velocity_edit")
    story = get_murch_weights("multi_clip_storytelling")
    assert abs(sum(act.values()) - 1.0) < 1e-6
    assert abs(sum(story.values()) - 1.0) < 1e-6
    assert act["rhythm"] > story["rhythm"]
    assert act["eye_trace"] > story["eye_trace"]
    assert story["emotion"] > act["emotion"]
    assert story["story"] > act["story"]


def test_mmr_avoids_redundant_near_temporal_same_scale_cluster():
    # Three nearly identical moments right next to each other (20s, 24s, 28s, medium, same char)
    c1 = _make_moment(1, start=20.0, motion=0.92, shot="medium", chars=["mash"])
    c2 = _make_moment(2, start=24.0, motion=0.91, shot="medium", chars=["mash"])
    c3 = _make_moment(3, start=28.0, motion=0.90, shot="medium", chars=["mash"])
    # Distinct moment far away with contrasting shot scale & character
    d1 = _make_moment(4, start=320.0, motion=0.84, shot="wide", chars=["lance"])
    d2 = _make_moment(5, start=640.0, motion=0.83, shot="closeup", chars=["dot"])

    assert compute_moment_similarity(c1, c2) > compute_moment_similarity(c1, d1)

    scored = [(c1, 0.92), (c2, 0.91), (c3, 0.90), (d1, 0.84), (d2, 0.83)]
    picked = select_with_mmr_and_director_laws(
        scored,
        target_duration_sec=10.5,  # ~3 clips
        style_id="velocity_edit",
        clip_cap_sec=4.0,
        lambda_relevance=0.62,
    )
    picked_ids = {m.id for m in picked}
    assert "m_4" in picked_ids and "m_5" in picked_ids, f"MMR failed to diversify away from cluster: {picked_ids}"


def test_retention_arc_puts_highest_peak_first_and_climax_last():
    low = _make_moment(1, start=10.0, motion=0.40, emotions={"neutral_calm": 0.2})
    mid1 = _make_moment(2, start=100.0, motion=0.65, shot="wide")
    mid2 = _make_moment(3, start=200.0, motion=0.72, shot="closeup")
    climax = _make_moment(4, start=400.0, motion=0.88, flashes=[401.0])
    hook = _make_moment(5, start=600.0, motion=0.96, flashes=[601.5])

    ordered = order_with_retention_arc([low, mid1, mid2, climax, hook], enforce_hook_first=True, enforce_arc=True)
    assert ordered[0].id == "m_5", "Strongest hook must land in t=0..3s slot"
    assert ordered[1].id == "m_1", "Breather shot should follow opening hook"
    assert ordered[-1].id == "m_4", "Second-highest peak should anchor climax"


def test_jl_cut_metadata_only_annotates_dialogue_story_styles():
    segs = [
        EditingPlanSegment(source_media_id="v1", source_in=0.0, source_out=3.0, label="S1", metadata={}),
        EditingPlanSegment(source_media_id="v1", source_in=10.0, source_out=13.0, label="S2", metadata={}),
        EditingPlanSegment(source_media_id="v1", source_in=20.0, source_out=23.0, label="S3", metadata={}),
    ]
    assign_jl_cut_metadata(segs, style_id="velocity_edit")
    assert all("audio_split_edit" not in s.metadata for s in segs)

    assign_jl_cut_metadata(segs, style_id="multi_clip_storytelling")
    assert segs[0].metadata.get("audio_split_edit") == "l_cut"
    assert segs[1].metadata.get("audio_split_edit") == "j_cut"
    assert "audio_split_edit" not in segs[2].metadata  # No L-cut tail after final segment


def test_murch_score_respects_emotional_vs_action_weighting():
    quiet_emo = _make_moment(1, start=10.0, motion=0.2, emotions={"sadness": 0.95}, actions={}, summary="Hero mourns fallen friend")
    loud_act = _make_moment(2, start=50.0, motion=0.95, emotions={"neutral_calm": 0.2}, flashes=[51.0], summary="Explosive clash")

    w_emo = get_murch_weights("emotional_montage")
    w_act = get_murch_weights("velocity_edit")
    assert compute_moment_murch_score(quiet_emo, w_emo) > compute_moment_murch_score(loud_act, w_emo)
    assert compute_moment_murch_score(loud_act, w_act) > compute_moment_murch_score(quiet_emo, w_act)
