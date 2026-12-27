"""Tests for ZE-18.2: Emotion-Aware Kokoro Delivery, Style-Embedding Blending & Avatar Gender Auto-Match."""

from __future__ import annotations

import sqlite3
import wave
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.creative_style_planner import CoreStylePlannerService, CreativeGenerateRequest
from app.voice_studio.avatar_presenter import PRESENTER_PRESETS, AvatarPresenterService
from app.voice_studio.tts_service import (
    KOKORO_VOICE_CATALOG,
    KokoroOnnxSlotProvider,
    TtsSynthesizeRequest,
    TtsVoiceService,
    _parse_voice_blend_spec,
    _resolve_kokoro_voice_embedding,
    detect_sentence_emotion,
    resolve_gender_matched_voice,
)


def _wav_duration_rms(path: Path) -> tuple[float, int, float]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(arr * arr))) if arr.size else 0.0
    return n / float(max(1, sr)), sr, rms


def test_sentence_emotion_classification():
    assert detect_sentence_emotion("He stood alone after losing everything.", "storytelling") == "sad"
    assert detect_sentence_emotion("What was hiding in the shadows?", "storytelling") == "suspense"
    assert detect_sentence_emotion("No way, that punch was insane!", "storytelling") == "hype"
    assert detect_sentence_emotion("The final blade clash decided their destiny.", "storytelling") == "dramatic"
    assert detect_sentence_emotion("That awkward joke was ridiculous.", "storytelling") == "humorous"
    assert detect_sentence_emotion("And then they walked into town.", "explanatory") == "explanatory"


def test_parse_voice_blend_spec():
    valid = {vid for vid, _n, _l, _g in KOKORO_VOICE_CATALOG}
    p1 = _parse_voice_blend_spec("am_michael+am_fenrir", valid)
    assert len(p1) == 2 and abs(p1[0][1] - 0.5) < 1e-6 and abs(p1[1][1] - 0.5) < 1e-6

    p2 = _parse_voice_blend_spec("af_heart:0.7+af_bella:0.3+invalid:9", valid)
    assert [(v, round(w, 2)) for v, w in p2] == [("af_heart", 0.7), ("af_bella", 0.3)]


def test_presenter_presets_expose_gender_and_kokoro_defaults():
    svc = AvatarPresenterService()
    items = {p["presenter_id"]: p for p in svc.list_presets()}
    assert items["alex_studio"]["gender"] == "male"
    assert items["alex_studio"]["default_kokoro_voice"] == "am_michael"
    assert items["maya_creator"]["gender"] == "female"
    assert items["maya_creator"]["default_kokoro_voice"] == "af_heart"
    assert items["nova_cyber"]["gender"] == "female"
    assert items["nova_cyber"]["default_kokoro_voice"] == "af_nova"


def test_real_kokoro_embedding_blend_and_multi_emotion_synthesis(tmp_path: Path):
    settings = Settings(storage_root=r"D:\ZezEdit\storage")
    prov = KokoroOnnxSlotProvider(settings)
    kokoro = prov._get_engine()
    valid = {vid for vid, _n, _l, _g in KOKORO_VOICE_CATALOG}

    base_vec = np.asarray(kokoro.get_voice_style("am_michael"), dtype=np.float32)
    blended_vec = _resolve_kokoro_voice_embedding(
        kokoro,
        base_voice="am_michael",
        emotion="dramatic",
        gender="male",
        valid_ids=valid,
        enable_blending=True,
    )
    assert blended_vec.shape == base_vec.shape == (510, 1, 256)
    assert blended_vec.dtype == np.float32
    # Emotion blending must genuinely shift the style vector relative to raw base voice
    assert float(np.mean(np.abs(blended_vec - base_vec))) > 1e-4

    # Multi-emotion script synthesized sentence-by-sentence offline
    out_wav = tmp_path / "multi_emotion.wav"
    voice_used, sr = prov.synthesize(
        text="Wait... what is hidden in the shadow? That strike was insane! He finally stood alone.",
        output_wav=out_wav,
        voice_id="af_heart",
        speaking_rate=1.0,
        delivery_style="storytelling",
        pronunciation_map={},
        emotion_blending=True,
    )
    dur, f_sr, rms = _wav_stats(out_wav)
    assert voice_used == "af_heart" and sr == 24000 and f_sr == 24000
    assert dur > 3.5 and rms > 0.02

    # Direct weighted voice blend syntax
    blend_wav = tmp_path / "direct_blend.wav"
    b_used, b_sr = prov.synthesize(
        text="This custom blended voice sounds warm and confident.",
        output_wav=blend_wav,
        voice_id="am_michael:0.6+am_fenrir:0.4",
        speaking_rate=1.0,
        delivery_style="storytelling",
        pronunciation_map={},
    )
    b_dur, _, b_rms = _wav_stats(blend_wav)
    assert b_used == "am_michael:0.6+am_fenrir:0.4" and b_sr == 24000
    assert b_dur > 1.8 and b_rms > 0.02


def _wav_stats(path: Path) -> tuple[float, int, float]:
    return _wav_duration_rms(path)


def test_gender_auto_match_prioritizes_kokoro_over_sapi(tmp_path: Path):
    # Share read-only real Kokoro weights inside an isolated temp storage root using a directory junction or copy?
    # Better: test resolve_gender_matched_voice directly against real settings (no DB writes!)
    # AND test planner end-to-end with isolated DB using real kokoro weights dir symlinked/pointed via monkeypatch.
    settings = Settings(storage_root=r"D:\ZezEdit\storage")
    tts = TtsVoiceService(settings=settings, db_path=tmp_path / "unused.db")

    p_m, v_m, r_m = resolve_gender_matched_voice(
        tts,
        gender=PRESENTER_PRESETS["alex_studio"]["gender"],
        preferred_voice_id=PRESENTER_PRESETS["alex_studio"]["default_kokoro_voice"],
    )
    assert p_m == "kokoro_onnx" and v_m == "am_michael"
    assert "Michael" in r_m

    p_f, v_f, r_f = resolve_gender_matched_voice(
        tts,
        gender=PRESENTER_PRESETS["maya_creator"]["gender"],
        preferred_voice_id=PRESENTER_PRESETS["maya_creator"]["default_kokoro_voice"],
    )
    assert p_f == "kokoro_onnx" and v_f == "af_heart"
    assert "Heart" in r_f

    p_n, v_n, r_n = resolve_gender_matched_voice(
        tts,
        gender=PRESENTER_PRESETS["nova_cyber"]["gender"],
        preferred_voice_id=PRESENTER_PRESETS["nova_cyber"]["default_kokoro_voice"],
    )
    assert p_n == "kokoro_onnx" and v_n == "af_nova"
    assert "Nova" in r_n

    # Verify full planner auto-matches presenter gender cleanly in an isolated DB (no prod writes!)
    st = tmp_path / "iso_st"
    st.mkdir()
    iso_settings = Settings(storage_root=str(st))
    app = create_app(settings_override=iso_settings)
    with TestClient(app):
        db = st / "db" / "zezedit.db"
        now = "2026-12-27T00:00:00+00:00"
        dummy = tmp_path / "vid.mp4"
        dummy.write_bytes(b"\x00" * 512)
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO projects (id, name, description, created_at, updated_at, storage_subdir) VALUES ('p1','T','',?,?,'p1')", (now, now))
            conn.execute(
                """INSERT INTO media_assets (id, project_id, original_filename, storage_path, is_external, media_type, file_size_bytes, duration_seconds, width, height, fps, video_codec, audio_codec, availability_status, metadata_status, metadata_json, proxy_status, created_at, updated_at)
                   VALUES ('m1','p1','vid.mp4',?,0,'video',512,9.0,640,360,24.0,'h264','aac','available','extracted','{}','none',?,?)""",
                (str(dummy), now, now),
            )
            conn.execute("INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r1','p1','m1','completed',?,?)", (now, now))
            for i in range(3):
                conn.execute(
                    "INSERT INTO video_scenes (id, analysis_run_id, media_asset_id, scene_index, start_time, end_time, representative_timestamp, change_score, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (f"s{i}", "r1", "m1", i, i * 3.0, i * 3.0 + 2.8, i * 3.0 + 1.4, 0.8, now),
                )
            conn.commit()

        planner = CoreStylePlannerService(settings=iso_settings, db_path=db)
        # Point Kokoro provider in isolated planner at real read-only weights (outputs still go to iso_st!)
        for p in planner.tts_service.providers:
            if isinstance(p, KokoroOnnxSlotProvider):
                p.weights_dir = Path(r"D:\ZezEdit\storage\models\tts\kokoro")

        res_maya = planner.generate(
            CreativeGenerateRequest(
                project_id="p1",
                media_asset_ids=["m1"],
                primary_style_id="split_commentary_presenter",
                presenter_id="maya_creator",
                script_text="Watch this brilliant moment unfold right before your eyes!",
                avatar_enabled=True,
                target_duration_sec=5.0,
                avoid_prior_segments=False,
                compile_timeline=False,
                save_to_db=False,
            )
        )
        assert res_maya.voiceover_asset_id is not None
        with sqlite3.connect(db) as conn:
            meta = conn.execute("SELECT metadata_json FROM media_assets WHERE id=?", (res_maya.voiceover_asset_id,)).fetchone()[0]
        assert "kokoro_onnx" in meta and "af_heart" in meta
        assert any("Maya" in w and "Heart" in w for w in res_maya.warnings)
