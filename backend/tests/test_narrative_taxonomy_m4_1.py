"""Unit tests for Task 4.1 extensible multimodal narrative taxonomy and signal schema."""

from pathlib import Path

from app.services.narrative_taxonomy import (
    ACTION_TAXONOMY,
    EMOTION_TAXONOMY,
    GENRE_TAXONOMY,
    TAXONOMY_GROUPS,
    SignalClassification,
    classify_text_signals,
    get_direction_affinities,
    infer_interaction_mode,
    register_taxonomy_signal,
)
from app.services.visual_understanding import OllamaVisionAnalyzer


def test_taxonomy_completeness_and_affinities() -> None:
    assert len(EMOTION_TAXONOMY) >= 8
    assert len(ACTION_TAXONOMY) >= 7
    assert len(GENRE_TAXONOMY) >= 8
    for key in ("anger", "joy", "sadness", "fear_tension", "surprise", "confidence_attitude", "compassion", "neutral_calm"):
        assert key in EMOTION_TAXONOMY
    for key in ("action", "dramatic", "emotional", "educational", "suspense", "comedy", "inspirational", "attention_hook"):
        assert key in GENRE_TAXONOMY

    aff = get_direction_affinities("dramatic")
    assert "anger" in aff["emotions"]
    assert "dramatic" in aff["genres"]


def test_multi_label_classification_and_roundtrip() -> None:
    sig = classify_text_signals(
        "Two people argue in a furious confrontation with intense dramatic stakes and tears.",
        character_count=2,
        character_ids=["char_01", "char_02"],
        evidence_source="ollama_vision",
    )
    assert sig.emotions.get("anger", 0.0) > 0.0
    assert sig.emotions.get("sadness", 0.0) > 0.0
    assert sig.actions.get("confrontation_argument", 0.0) > 0.0
    assert sig.genres.get("dramatic", 0.0) > 0.0
    assert sig.interaction_mode == "duo"
    assert sig.character_ids == ["char_01", "char_02"]

    reloaded = SignalClassification.from_dict(sig.to_dict())
    assert reloaded.to_dict() == sig.to_dict()
    assert infer_interaction_mode(0) == "scenery"
    assert infer_interaction_mode(1) == "solo"
    assert infer_interaction_mode(5) == "group"


def test_runtime_taxonomy_extension() -> None:
    try:
        spec = register_taxonomy_signal(
            "emotions",
            "betrayal_shock",
            keywords=["betrayed", "backstab"],
            description="Sudden betrayal shock",
        )
        assert spec.key == "betrayal_shock"
        sig = classify_text_signals("He felt betrayed after the backstab.")
        assert sig.emotions.get("betrayal_shock", 0.0) > 0.45
    finally:
        TAXONOMY_GROUPS["emotions"].pop("betrayal_shock", None)


def test_visual_observation_carries_taxonomy_signals(tmp_path: Path) -> None:
    analyzer = OllamaVisionAnalyzer()
    obs = analyzer._parse_response(
        "- Angry confrontation between two characters\n- Dramatic lighting and tense glare",
        timestamp=12.5,
        frame_id="frame_1",
    )
    assert len(obs) == 2
    assert obs[0].taxonomy_signals["emotions"].get("anger", 0.0) > 0.0
    assert obs[0].taxonomy_signals["actions"].get("confrontation_argument", 0.0) > 0.0

    dummy_img = tmp_path / "frame.jpg"
    dummy_img.write_bytes(b"\xff\xd8\xff\xd9")
    fb = analyzer._heuristic_fallback(dummy_img, timestamp=1.0, frame_id="f0")
    assert fb[0].taxonomy_signals["primary_emotion"] == "neutral_calm"
