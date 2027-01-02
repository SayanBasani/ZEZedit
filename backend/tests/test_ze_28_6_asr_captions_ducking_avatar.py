r"""ZE-28.6 Verification: Whisper VAD/Hinglish/Audio-Probe, Hindi Danda Segmentation,
Devanagari Font Fallback, Silent {\k} Spacers, Safe-Zone Positioning, Speed/xfade/VO Caption
Projection, Multi-Bus Sidechain Ducking, Hindi Emotion Blending, edge-tts Per-Sentence Prosody,
cpu_photo_rig Lip-Rig Animation, and avatar_3d Path Containment.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import sqlite3
import subprocess
import sys
import types
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.db.migrator import run_migrations
from app.models.export import CaptionConfig, STANDARD_EXPORT_PRESETS
from app.models.timeline import (
    CaptionAnimationPreset,
    ClipType,
    ContentProps,
    GenerateCaptionsRequest,
    TimelineClip,
    TimelineRecord,
    TimelineTrack,
    TrackSubtype,
    TrackType,
    WordTiming,
)
from app.services.caption_engine import (
    CaptionEngine,
    _resolve_ass_font,
    resolve_safe_zone_margin_v,
)
from app.services.caption_service import CaptionService
from app.services.speech_segmentation import NormalizedSegment, segment_dialogue_turns
from app.services.timeline_renderer import TimelineRenderer
from app.services.transcription import (
    HINGLISH_INITIAL_PROMPT,
    WhisperTranscriber,
    resolve_transcription_language,
    resolve_whisper_model_size,
)
from app.voice_studio.avatar_3d.service import Avatar3DRenderRequest, render_3d_avatar_video
from app.voice_studio.avatar_generator import _apply_photo_lip_rig
from app.voice_studio.tts_service import (
    EdgeTtsSlotProvider,
    KOKORO_VOICE_CATALOG,
    KokoroOnnxSlotProvider,
    _resolve_kokoro_voice_embedding,
    detect_sentence_emotion,
)


def _setup_env(tmp_path: Path) -> tuple[Settings, Path, StorageLayout]:
    storage = tmp_path / "storage"
    settings = Settings(storage_root=storage)
    layout = StorageLayout.from_root(storage)
    layout.ensure_directories()
    run_migrations(layout.db_file, Path(__file__).resolve().parents[1] / "migrations", layout.backups)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(layout.db_file) as conn:
        conn.execute(
            "INSERT INTO projects (id, name, storage_subdir, created_at, updated_at) VALUES ('p_286', 'ZE-28.6', 'p_286', ?, ?)",
            (now, now),
        )
        conn.commit()
    return settings, layout.db_file, layout


def test_whisper_model_allowlist_language_probe_vad_and_hinglish_prompt(tmp_path: Path):
    assert resolve_whisper_model_size("small") == "small"
    assert resolve_whisper_model_size("medium") == "medium"
    assert resolve_whisper_model_size("invalid_huge") == "tiny"

    # Untrusted MKV "eng" container tag returns None so Whisper probes real spoken audio
    assert resolve_transcription_language("en", trust_container_tag=False) is None
    assert resolve_transcription_language("en", trust_container_tag=True) == "en"
    assert resolve_transcription_language("en", explicit_language="hinglish") == "hi"

    wav = tmp_path / "dummy.wav"
    with wave.open(str(wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(np.zeros(16000, dtype=np.int16).tobytes())

    captured = {}

    class _FakeModel:
        def transcribe(self, path, **kwargs):
            captured.update(kwargs)
            seg = SimpleNamespace(
                start=0.0,
                end=1.0,
                text="यह कमाल है।",
                avg_logprob=-0.2,
                words=[],
            )
            info = SimpleNamespace(language="hi", language_probability=0.92, duration=1.0)
            return [seg], info

    tr = WhisperTranscriber(model_size="small")
    tr._get_model = lambda: _FakeModel()  # type: ignore[method-assign]
    res = tr.transcribe(wav, language="hinglish")
    assert res.detected_language == "hi"
    assert captured["vad_filter"] is True
    assert captured["beam_size"] == 2
    assert captured["language"] == "hi"
    assert captured["initial_prompt"] == HINGLISH_INITIAL_PROMPT


def test_hindi_danda_speech_segmentation():
    segs = [
        NormalizedSegment(start_time=0.0, end_time=1.2, text="यह बहुत अच्छा सीन है।", language="hi", confidence=0.9, words=[]),
        NormalizedSegment(start_time=1.8, end_time=2.9, text="आगे क्या होगा?", language="hi", confidence=0.9, words=[]),
    ]
    turns = segment_dialogue_turns(segs, pause_threshold_seconds=0.8)
    assert len(turns) == 2
    assert turns[0].turn_type == "statement"
    assert turns[1].turn_type == "question"


def test_caption_engine_devanagari_font_silent_spacers_and_safe_zones(tmp_path: Path):
    font_hi = _resolve_ass_font("Inter", "यह हिंदी कैप्शन है")
    assert font_hi in ("Nirmala UI", "Noto Sans Devanagari")
    assert _resolve_ass_font("Inter", "English text only") == "Inter"

    m_base = resolve_safe_zone_margin_v(1920, is_vertical_shorts=True)
    m_split = resolve_safe_zone_margin_v(1920, layout_template="split_50_50", is_vertical_shorts=True)
    m_pip = resolve_safe_zone_margin_v(1920, has_pip_bottom=True, is_vertical_shorts=True)
    assert m_base >= int(1920 * 0.18)
    assert m_split > m_base
    assert m_pip > m_split

    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    clip = TimelineClip(
        id="cap_1",
        timeline_id="tl_1",
        track_id="tr_cap",
        clip_type=ClipType.CAPTION,
        name="Hindi Karaoke",
        timeline_start=0.0,
        timeline_end=2.5,
        source_in=0.0,
        source_out=0.0,
        content_props=ContentProps(
            text="नमस्ते दोस्त",
            font_family="Inter",
            font_size=48,
            color="#FFFFFF",
            highlight_color="#FFD700",
            animation_preset=CaptionAnimationPreset.KARAOKE_HIGHLIGHT,
            words=[
                WordTiming(word="नमस्ते", start=0.1, end=0.5),
                # 0.40s pause gap -> MUST emit silent {\k40} spacer before "दोस्त"!
                WordTiming(word="दोस्त", start=0.9, end=1.4),
            ],
        ),
        created_at=now,
        updated_at=now,
    )
    out_ass = tmp_path / "hindi_karaoke.ass"
    eng = CaptionEngine(CaptionConfig(mode="karaoke_highlight"))
    eng.generate_ass_file_from_timeline_clips([clip], out_ass, canvas_width=1080, canvas_height=1920, layout_template="split_50_50")
    content = out_ass.read_text(encoding="utf-8")
    assert font_hi in content
    # Silent inter-word spacer (~40 cs) & lead-in (~10 cs) present
    assert r"{\k40}{\k50}दोस्त" in content or r"{\k39}{\k50}दोस्त" in content or r"{\k41}{\k50}दोस्त" in content


def test_caption_service_projects_speed_xfade_and_voiceover_tracks(tmp_path: Path):
    settings, db_path, _ = _setup_env(tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite_session(db_path) as conn:
        conn.execute(
            "INSERT INTO timelines (id, project_id, name, duration, fps, canvas_width, canvas_height, revision, created_at, updated_at) VALUES ('tl_p', 'p_286', 'Proj TL', 10.0, 30, 1080, 1920, 1, ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO media_assets (id, project_id, original_filename, storage_path, is_external, media_type, file_size_bytes, duration_seconds, availability_status, metadata_status, proxy_status, created_at, updated_at) VALUES ('v_spd', 'p_286', 'v.mp4', 'v.mp4', 0, 'video', 1000, 10.0, 'available', 'extracted', 'none', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO analysis_runs (id, project_id, media_asset_id, status, created_at, updated_at) VALUES ('r_spd', 'p_286', 'v_spd', 'completed', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO timeline_tracks (id, timeline_id, name, track_type, track_subtype, track_order, created_at, updated_at) VALUES ('tr_v', 'tl_p', 'V1', 'video', 'main_video', 0, ?, ?)",
            (now, now),
        )
        # Clip 1: 0..2s (source 0..2s); Clip 2: starts 2.0s, speed=2.0x (source 4..8s -> 2s output), xfade=0.5s
        conn.execute(
            "INSERT INTO timeline_clips (id, timeline_id, track_id, source_media_id, clip_type, name, timeline_start, timeline_end, source_in, source_out, speed, volume, opacity, created_at, updated_at) VALUES ('c1', 'tl_p', 'tr_v', 'v_spd', 'video', 'C1', 0.0, 2.0, 0.0, 2.0, 1.0, 1.0, 1.0, ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO timeline_clips (id, timeline_id, track_id, source_media_id, clip_type, name, timeline_start, timeline_end, source_in, source_out, speed, volume, opacity, created_at, updated_at) VALUES ('c2', 'tl_p', 'tr_v', 'v_spd', 'video', 'C2', 2.0, 4.0, 4.0, 8.0, 2.0, 1.0, 1.0, ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO timeline_transitions (id, timeline_id, track_id, from_clip_id, to_clip_id, transition_type, duration_seconds, alignment, created_at, updated_at) VALUES ('tx1', 'tl_p', 'tr_v', 'c1', 'c2', 'fade', 0.5, 'center', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO transcript_segments (id, analysis_run_id, media_asset_id, start_time, end_time, text, language, confidence, words_json, created_at) VALUES ('ts1', 'r_spd', 'v_spd', 5.0, 7.0, 'Fast clip word', 'en', 0.95, ?, ?)",
            (
                json.dumps([
                    {"word": "Fast", "start": 5.0, "end": 5.4},
                    {"word": "clip", "start": 6.0, "end": 6.4},
                    {"word": "word", "start": 6.6, "end": 7.0},
                ]),
                now,
            ),
        )
        conn.commit()

    cap_svc = CaptionService(settings=settings, db_path=db_path)
    _tr, cap_clips = cap_svc.generate_caption_track_from_transcript(
        "tl_p",
        GenerateCaptionsRequest(source_media_id="v_spd"),
    )
    assert len(cap_clips) == 1
    # Source 5.0s is 1.0s into C2 (speed=2.0x -> +0.5s timeline), minus 0.5s xfade overlap from 2.0s => 2.0s!
    assert abs(cap_clips[0].content_props.words[0].start - 2.0) <= 0.08
    # Source 7.0s is 3.0s into C2 (speed=2.0x -> +1.5s timeline) => 3.0s!
    assert abs(cap_clips[0].content_props.words[-1].end - 3.0) <= 0.08


def test_multibus_ducking_voiceover_ducks_source_audio_and_sfx(tmp_path: Path):
    settings, db_path, layout = _setup_env(tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    vid_p = tmp_path / "v.mp4"
    aud_p = tmp_path / "a.wav"
    vid_p.write_bytes(b"0" * 64)
    aud_p.write_bytes(b"0" * 64)

    def _tr(tid, name, ttype, sub, order):
        return TimelineTrack(id=tid, timeline_id="tl_d", name=name, track_type=ttype, track_subtype=sub, track_order=order, created_at=now, updated_at=now)

    def _cl(cid, tid, mid, ctype, st, dur):
        return TimelineClip(id=cid, timeline_id="tl_d", track_id=tid, source_media_id=mid, clip_type=ctype, name=cid, timeline_start=st, timeline_end=st + dur, source_in=0.0, source_out=dur, created_at=now, updated_at=now)

    t_v = _tr("tv", "V1", TrackType.VIDEO, TrackSubtype.MAIN_VIDEO, 0)
    t_vo = _tr("tvo", "VO", TrackType.AUDIO, TrackSubtype.VOICEOVER, 1)
    t_src = _tr("tsrc", "SRC", TrackType.AUDIO, TrackSubtype.SOURCE_AUDIO, 2)
    t_sfx = _tr("tsfx", "SFX", TrackType.AUDIO, TrackSubtype.SFX, 3)
    t_v.clips = [_cl("cv", "tv", "mv", ClipType.VIDEO, 0.0, 4.0)]
    t_vo.clips = [_cl("cvo", "tvo", "ma", ClipType.AUDIO, 0.0, 3.0)]
    t_src.clips = [_cl("csrc", "tsrc", "ma", ClipType.AUDIO, 0.0, 4.0)]
    t_sfx.clips = [_cl("csfx", "tsfx", "ma", ClipType.AUDIO, 1.0, 0.8)]

    tl = TimelineRecord(id="tl_d", project_id="p_286", name="Duck", total_duration_seconds=4.0, tracks=[t_v, t_vo, t_src, t_sfx], created_at=now, updated_at=now)
    renderer = TimelineRenderer(settings=settings, db_path=db_path)
    cmd, _ = renderer._compile_ffmpeg_command(
        timeline=tl,
        media_paths={"mv": vid_p, "ma": aud_p},
        media_info={"mv": {"has_audio": False, "width": 320, "height": 240}, "ma": {"has_audio": True, "audio_codec": "pcm_s16le"}},
        output_path=tmp_path / "out.mp4",
        job_temp_dir=tmp_path,
        include_audio=True,
    )
    cmd_str = " ".join(str(x) for x in cmd)
    assert "sidechaincompress=" in cmd_str
    assert "[a_vo_sidechain]" in cmd_str
    assert "[a_vo_bed_ducked]" in cmd_str


def test_hindi_multilingual_emotion_cues_and_kokoro_hindi_blending():
    assert detect_sentence_emotion("अरे भाई यह तो कमाल धमाका था", "storytelling") == "hype"
    assert detect_sentence_emotion("वो अकेला रह गया और बहुत दर्द में था।", "storytelling") == "sad"
    assert detect_sentence_emotion("रुक जाओ, पीछे कोई रहस्य है", "storytelling") == "suspense"
    assert detect_sentence_emotion("ये तो मज़ाक है यार", "storytelling") == "humorous"
    assert detect_sentence_emotion("ab badla lene ka waqt aa gaya hai", "storytelling") == "dramatic"

    # Verify Hindi peer blending shifts embedding strictly when enabled (same-gender Hindi pair only!)
    class _FakeKokoro:
        def get_voice_style(self, vid: str):
            seed_map = {"hf_alpha": 1.0, "hf_beta": 2.0, "hm_omega": 3.0, "hm_psi": 4.0}
            return np.full((4, 1, 8), seed_map[vid], dtype=np.float32)

    valid = {vid for vid, _n, _l, _g in KOKORO_VOICE_CATALOG}
    fk = _FakeKokoro()
    base_hi = _resolve_kokoro_voice_embedding(fk, base_voice="hf_alpha", emotion="dramatic", gender="female", valid_ids=valid, enable_blending=False)
    blend_hi = _resolve_kokoro_voice_embedding(fk, base_voice="hf_alpha", emotion="dramatic", gender="female", valid_ids=valid, enable_blending=True)
    assert np.allclose(base_hi, 1.0)
    assert float(np.mean(blend_hi)) > 1.2  # Blended strictly with hf_beta (2.0), never English voices!


def test_edge_tts_per_sentence_prosody_and_pause_markers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    calls = []

    class _FakeComm:
        def __init__(self, text, voice, rate="+0%", pitch="+0Hz"):
            calls.append((text, voice, rate, pitch))

        async def save(self, dest):
            # Write minimal valid silent MP3 via ffmpeg? Easier: write a WAV and mock ffmpeg conversion
            Path(dest).write_bytes(b"FAKE_MP3_" + b"0" * 300)

    fake_edge = types.SimpleNamespace(Communicate=_FakeComm, __spec__=object())
    monkeypatch.setitem(sys.modules, "edge_tts", fake_edge)

    orig_run = subprocess.run

    def _fake_subproc(cmd, *args, **kwargs):
        if len(cmd) >= 2 and str(cmd[-1]).endswith(".wav"):
            with wave.open(str(cmd[-1]), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(24000)
                wf.writeframes(np.full(2400, 1000, dtype=np.int16).tobytes())
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return orig_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", _fake_subproc)

    prov = EdgeTtsSlotProvider()
    out_wav = tmp_path / "edge_prosody.wav"
    voice, sr = prov.synthesize(
        text="Wait, what is hidden behind that door? [pause 0.5s] That strike was insane!",
        output_wav=out_wav,
        voice_id="hi-IN-SwaraNeural",
        delivery_style="storytelling",
        speaking_rate=1.0,
        pronunciation_map={},
    )
    assert voice == "hi-IN-SwaraNeural" and sr == 24000
    assert len(calls) == 2
    # Different emotions produce distinct rate/pitch prosody per sentence
    assert calls[0][2] != calls[1][2]
    assert calls[0][3] != calls[1][3]
    # Explicit 0.5s silence gap + two 0.1s chunks => ~0.7s total WAV
    with wave.open(str(out_wav), "rb") as wf:
        dur = wf.getnframes() / float(wf.getframerate())
    assert 0.65 <= dur <= 0.78


def test_cpu_photo_lip_rig_and_avatar_3d_path_containment(tmp_path: Path):
    # Lip rig modifies ONLY lower-mouth ROI when energy > 0.08, leaving upper face & silence exact!
    img = np.full((240, 240, 3), 120, dtype=np.uint8)
    # Draw facial contour + lip stripe so remap visibly shifts lower face
    img[145:155, 95:145] = (40, 40, 200)
    face_box = {"x": 60, "y": 40, "w": 120, "h": 140}
    silent = _apply_photo_lip_rig(img, face_box, energy=0.02)
    speaking = _apply_photo_lip_rig(img, face_box, energy=0.85)
    assert np.array_equal(silent, img)
    # Upper face/eyes region (y=40..90) stays 100% pixel-exact
    assert np.array_equal(speaking[40:90, :], img[40:90, :])
    # Mouth/jaw region visibly animates
    assert float(np.mean(np.abs(speaking[130:190, 80:160].astype(np.float32) - img[130:190, 80:160].astype(np.float32)))) > 2.0

    # avatar_3d path containment rejects parent traversal and outside host paths
    settings = Settings(storage_root=tmp_path / "isolated_storage")
    with pytest.raises(ValidationError):
        render_3d_avatar_video(
            Avatar3DRenderRequest(project_id="p_286", audio_path="../../Windows/System32/cmd.exe"),
            settings=settings,
        )
    with pytest.raises(ValidationError):
        render_3d_avatar_video(
            Avatar3DRenderRequest(project_id="p_286", audio_path=r"C:\Windows\System32\drivers\etc\hosts"),
            settings=settings,
        )
