"""Visual understanding for sampled frames and multi-frame scene strips using local Ollama (qwen3-vl:4b-instruct) with motion-aware fallback."""

import base64
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import get_settings
from app.services.narrative_taxonomy import (
    ACTION_TAXONOMY,
    EMOTION_TAXONOMY,
    GENRE_TAXONOMY,
    SignalClassification,
    classify_text_signals,
    infer_interaction_mode,
)

logger = logging.getLogger("zezedit.visual_understanding")


@dataclass
class VisualObservation:
    timestamp: float
    frame_id: Optional[str]
    category: str  # scene_setting, subjects, activity, on_screen_text, aesthetic_note
    description: str
    provider_model: str
    confidence: float = 1.0
    taxonomy_signals: Dict[str, Any] = field(default_factory=dict)


def _encode_image_b64(image_path: Path) -> str:
    return base64.b64encode(image_path.read_bytes()).decode("utf-8")


def _try_repair_json_dict(raw_text: str) -> Optional[Dict[str, Any]]:
    """Parse strict JSON or repair lightly truncated VLM JSON objects (unclosed strings/arrays/braces)."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("```"):
        lines = [ln for ln in cleaned.splitlines() if not ln.strip().startswith("```")]
        cleaned = "\n".join(lines).strip()
    brace_pos = cleaned.find("{")
    if brace_pos < 0:
        return None
    candidate = cleaned[brace_pos:]
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass

    # Repair truncated JSON output by balancing quotes and open brackets/braces
    repaired = candidate.rstrip()
    # Drop trailing dangling key-colon without value if present
    repaired = re.sub(r',\s*"[^"]*"\s*:\s*$', "", repaired)
    repaired = re.sub(r',\s*$', "", repaired)

    in_str = False
    escaped = False
    stack: List[str] = []
    for ch in repaired:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_str:
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in ("}", "]") and stack and stack[-1] == ch:
            stack.pop()

    if in_str:
        repaired += '"'
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    repaired = repaired.rstrip()
    repaired = re.sub(r",\s*$", "", repaired)
    # Remove any bare trailing key left inside object after quote closure
    repaired = re.sub(r',\s*"[^"]*"\s*$', "", repaired)
    repaired = re.sub(r':\s*$', ': ""', repaired)
    repaired += "".join(reversed(stack))
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    try:
        parsed = json.loads(repaired)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


class OllamaVisionAnalyzer:
    """Queries local Ollama qwen3-vl:4b-instruct for single-frame and multi-frame strip understanding."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen3-vl:4b-instruct",
        timeout_seconds: float = 45.0,
        max_consecutive_failures: int = 3,
        cooldown_strips: int = 5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._disabled = False
        self._consecutive_failures = 0
        self._max_consecutive_failures = max(1, int(max_consecutive_failures))
        self._cooldown_duration = max(1, int(cooldown_strips))
        self._cooldown_remaining = 0
        self._connect_failures = 0
        self._max_connect_failures = 2

    def reset(self) -> None:
        """Reset disabled state, cooldown, and failure counters for a new analysis run."""
        self._disabled = False
        self._consecutive_failures = 0
        self._cooldown_remaining = 0
        self._connect_failures = 0

    def _should_skip_ollama(self) -> bool:
        """Honor hard disable or circuit-breaker cooldown (automatically re-probing after cooldown expires)."""
        if self._disabled:
            return True
        if self._cooldown_remaining > 0:
            self._cooldown_remaining -= 1
            return True
        return False

    async def is_available(self) -> bool:
        """Check if Ollama service is reachable."""
        if self._disabled:
            return False
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                res = await client.get(f"{self.base_url}/api/tags")
                return res.status_code == 200
        except Exception:
            return False

    async def analyze_frame(
        self,
        image_path: Path,
        timestamp: float,
        frame_id: Optional[str] = None,
    ) -> List[VisualObservation]:
        """Send frame to Ollama vision model and return structured observations."""
        if not image_path.exists():
            return []

        if self._should_skip_ollama():
            return self._heuristic_fallback(image_path, timestamp, frame_id)

        prompt = (
            "Analyze this video frame concisely and factually for video editing. "
            "Report only what is clearly visible without inventing off-screen events. "
            "Respond in 4 brief bullet points:\n"
            "- Scene & setting (environment, indoor/outdoor, lighting, visual style/mood)\n"
            "- Subjects & expression (people/characters, posture, confident/attitude/sad/tense expression)\n"
            "- Action & intensity (calm dialogue, fighting/combat, chase, stunt, gesture, visible objects)\n"
            "- Visible on-screen text or framing highlights"
        )

        payload = {
            "model": self.model,
            "prompt": prompt,
            "images": [_encode_image_b64(image_path)],
            "stream": False,
            "keep_alive": "10m",
            "options": {"temperature": 0.2, "num_predict": 150},
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(f"{self.base_url}/api/generate", json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    response_text = data.get("response", "").strip()
                    if response_text:
                        self._consecutive_failures = 0
                        self._connect_failures = 0
                        return self._parse_response(response_text, timestamp, frame_id)
                self._record_failure(f"HTTP {resp.status_code}")
        except httpx.ConnectError as exc:
            self._record_connect_error(str(exc))
        except Exception as exc:
            self._record_failure(str(exc))

        return self._heuristic_fallback(image_path, timestamp, frame_id)

    def _record_connect_error(self, reason: str) -> None:
        """Enter cooldown on first connection drop; hard-disable only after repeated unreachable errors."""
        self._connect_failures += 1
        if self._connect_failures >= self._max_connect_failures:
            logger.warning(
                "Ollama service unreachable (%s; %d/%d); disabling vision for remainder of run",
                reason,
                self._connect_failures,
                self._max_connect_failures,
            )
            self._disabled = True
        else:
            self._cooldown_remaining = self._cooldown_duration
            logger.warning(
                "Ollama service unreachable (%s; %d/%d); cooling down for %d items before re-probing",
                reason,
                self._connect_failures,
                self._max_connect_failures,
                self._cooldown_duration,
            )

    def _record_failure(self, reason: str) -> None:
        """Track consecutive vision errors and open a recoverable cooldown window when threshold is reached."""
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._max_consecutive_failures:
            self._cooldown_remaining = self._cooldown_duration
            self._consecutive_failures = 0
            logger.warning(
                "Ollama vision failed %d consecutive times (%s); pausing for %d strips before retrying",
                self._max_consecutive_failures,
                reason,
                self._cooldown_duration,
            )
        else:
            logger.warning(
                "Ollama vision attempt failed (%s; failure %d/%d); using fallback for this scene only",
                reason,
                self._consecutive_failures,
                self._max_consecutive_failures,
            )

    async def analyze_scene_strip(
        self,
        strip_path: Path,
        scene_start: float,
        scene_end: float,
        timestamps: Optional[List[float]] = None,
        frame_id: Optional[str] = None,
        motion_score: float = 0.0,
        transcript_snippet: str = "",
        camera_pan_suspect: bool = False,
    ) -> List[VisualObservation]:
        """Analyze a left-to-right multi-frame scene contact strip using Ollama vision with structured JSON output."""
        mid_ts = round((scene_start + scene_end) * 0.5, 2)
        if not strip_path.exists():
            return []

        if self._should_skip_ollama():
            return self._strip_heuristic_fallback(
                strip_path=strip_path,
                timestamp=mid_ts,
                frame_id=frame_id,
                motion_score=motion_score,
                transcript_snippet=transcript_snippet,
                camera_pan_suspect=camera_pan_suspect,
            )

        emotion_keys = ", ".join(sorted(EMOTION_TAXONOMY.keys()))
        action_keys = ", ".join(sorted(ACTION_TAXONOMY.keys()))
        genre_keys = ", ".join(sorted(GENRE_TAXONOMY.keys()))
        ts_label = ", ".join(f"{t:.1f}s" for t in (timestamps or [scene_start, mid_ts, scene_end]))
        spoken_ctx = (
            f'\nSpoken transcript during this shot: "{transcript_snippet[:220]}"'
            if transcript_snippet.strip()
            else ""
        )
        prompt = (
            "This image shows a chronological left-to-right contact strip (F1, F2, F3...) of ONE continuous video scene "
            f"covering [{ts_label}]. Analyze what happens across the frames like a senior video editor.{spoken_ctx}\n"
            "Return STRICT JSON with keys:\n"
            '  "setting": concise environment string,\n'
            '  "camera_shot": one of ["wide", "medium", "closeup", "over_shoulder"],\n'
            '  "character_count": integer count of visible people,\n'
            '  "characters_summary": who is visible and how they interact,\n'
            f'  "emotions": array choosing from [{emotion_keys}],\n'
            f'  "actions": array choosing from [{action_keys}],\n'
            f'  "genres": array choosing from [{genre_keys}],\n'
            '  "movement_progression": concise summary of motion/expression change from F1 to last frame,\n'
            '  "narrative_role_hint": one of ["setup", "escalation", "climax", "reaction", "payoff", "transition"],\n'
            '  "on_screen_text": visible text or empty string\n'
        )

        payload = {
            "model": self.model,
            "prompt": prompt,
            "images": [_encode_image_b64(strip_path)],
            "stream": False,
            "keep_alive": "10m",
            "format": "json",
            "options": {"temperature": 0.15, "num_predict": 420},
        }
        strip_timeout = max(float(self.timeout_seconds), 45.0)
        attempts = 2 if self._consecutive_failures == 0 else 1
        for attempt_idx in range(attempts):
            req_timeout = strip_timeout if attempt_idx == 0 else max(strip_timeout, 60.0)
            try:
                async with httpx.AsyncClient(timeout=req_timeout) as client:
                    resp = await client.post(f"{self.base_url}/api/generate", json=payload)
                    if resp.status_code == 200:
                        response_text = resp.json().get("response", "").strip()
                        if response_text:
                            self._consecutive_failures = 0
                            self._connect_failures = 0
                            return self._parse_strip_json_response(
                                response_text,
                                timestamp=mid_ts,
                                frame_id=frame_id,
                                motion_score=motion_score,
                                transcript_snippet=transcript_snippet,
                                camera_pan_suspect=camera_pan_suspect,
                            )
                    self._record_failure(f"HTTP {resp.status_code}")
                    break
            except httpx.ConnectError as exc:
                self._record_connect_error(str(exc))
                break
            except httpx.TimeoutException as exc:
                if attempt_idx + 1 < attempts:
                    logger.info("Ollama vision cold-start timed out at %.0fs; retrying once with extended warm-up timeout", req_timeout)
                    continue
                self._record_failure(f"timeout ({exc})")
            except Exception as exc:
                self._record_failure(str(exc))
                break

        return self._strip_heuristic_fallback(
            strip_path=strip_path,
            timestamp=mid_ts,
            frame_id=frame_id,
            motion_score=motion_score,
            transcript_snippet=transcript_snippet,
            camera_pan_suspect=camera_pan_suspect,
        )

    def _parse_strip_json_response(
        self,
        text: str,
        *,
        timestamp: float,
        frame_id: Optional[str],
        motion_score: float = 0.0,
        transcript_snippet: str = "",
        camera_pan_suspect: bool = False,
    ) -> List[VisualObservation]:
        """Parse structured JSON (with truncated-JSON repair) contact-strip output into VisualObservations."""
        parsed = _try_repair_json_dict(text)
        if not isinstance(parsed, dict):
            return self._parse_response(text, timestamp, frame_id)

        char_count = max(0, int(parsed.get("character_count") or 0))
        combined_text = " ".join(
            str(parsed.get(k) or "")
            for k in ("setting", "characters_summary", "movement_progression", "on_screen_text")
        )
        if transcript_snippet:
            combined_text = f"{combined_text} {transcript_snippet}".strip()
        lex_sig = classify_text_signals(
            combined_text,
            character_count=char_count,
            evidence_source="ollama_strip_json",
        )

        for em in parsed.get("emotions") or []:
            k = str(em).strip().lower()
            if k in EMOTION_TAXONOMY:
                lex_sig.emotions[k] = max(lex_sig.emotions.get(k, 0.0), 0.85)
        for act in parsed.get("actions") or []:
            k = str(act).strip().lower()
            if k in ACTION_TAXONOMY:
                lex_sig.actions[k] = max(lex_sig.actions.get(k, 0.0), 0.85)
        for gen in parsed.get("genres") or []:
            k = str(gen).strip().lower()
            if k in GENRE_TAXONOMY:
                lex_sig.genres[k] = max(lex_sig.genres.get(k, 0.0), 0.85)

        if camera_pan_suspect and not lex_sig.actions:
            lex_sig.actions["camera_pan"] = round(max(0.55, min(1.0, motion_score)), 4)
        elif motion_score >= 0.35 and not camera_pan_suspect and not lex_sig.actions:
            lex_sig.actions["physical_action_combat" if motion_score >= 0.65 else "chase_motion"] = round(min(1.0, motion_score), 4)

        if lex_sig.emotions:
            lex_sig.primary_emotion = max(lex_sig.emotions, key=lex_sig.emotions.get)
        if lex_sig.actions:
            lex_sig.primary_action = max(lex_sig.actions, key=lex_sig.actions.get)
        if lex_sig.genres:
            lex_sig.primary_genre = max(lex_sig.genres, key=lex_sig.genres.get)

        sig_dict = lex_sig.to_dict()
        sig_dict["camera_shot"] = str(parsed.get("camera_shot") or "medium").lower()
        sig_dict["narrative_role_hint"] = str(parsed.get("narrative_role_hint") or "escalation").lower()
        sig_dict["motion_score"] = round(float(motion_score), 4)

        observations: List[VisualObservation] = []
        setting_txt = str(parsed.get("setting") or "").strip()
        chars_txt = str(parsed.get("characters_summary") or "").strip()
        move_txt = str(parsed.get("movement_progression") or "").strip()

        if setting_txt:
            observations.append(
                VisualObservation(
                    timestamp=timestamp,
                    frame_id=frame_id,
                    category="scene_setting",
                    description=f"[{sig_dict['camera_shot']}] {setting_txt}",
                    provider_model=self.model,
                    confidence=0.9,
                    taxonomy_signals=sig_dict,
                )
            )
        if chars_txt or char_count > 0:
            observations.append(
                VisualObservation(
                    timestamp=timestamp,
                    frame_id=frame_id,
                    category="subjects",
                    description=chars_txt or f"{char_count} character(s) ({infer_interaction_mode(char_count)})",
                    provider_model=self.model,
                    confidence=0.9,
                    taxonomy_signals=sig_dict,
                )
            )
        if move_txt:
            observations.append(
                VisualObservation(
                    timestamp=timestamp,
                    frame_id=frame_id,
                    category="action_intensity" if motion_score >= 0.25 else "mood_expression",
                    description=move_txt,
                    provider_model=self.model,
                    confidence=0.88,
                    taxonomy_signals=sig_dict,
                )
            )

        if not observations:
            observations.append(
                VisualObservation(
                    timestamp=timestamp,
                    frame_id=frame_id,
                    category="scene_setting",
                    description=text[:200],
                    provider_model=self.model,
                    confidence=0.8,
                    taxonomy_signals=sig_dict,
                )
            )
        return observations

    def _strip_heuristic_fallback(
        self,
        *,
        strip_path: Path,
        timestamp: float,
        frame_id: Optional[str],
        motion_score: float = 0.0,
        transcript_snippet: str = "",
        camera_pan_suspect: bool = False,
    ) -> List[VisualObservation]:
        """Motion- and transcript-aware fallback when Ollama strip vision is unavailable."""
        sig: SignalClassification = classify_text_signals(
            transcript_snippet,
            evidence_source="strip_heuristic_fallback",
        )
        if camera_pan_suspect:
            sig.actions["camera_pan"] = max(sig.actions.get("camera_pan", 0.0), round(max(0.55, min(1.0, motion_score)), 4))
        elif motion_score >= 0.55:
            sig.actions["physical_action_combat"] = max(sig.actions.get("physical_action_combat", 0.0), round(motion_score, 4))
            sig.genres["action"] = max(sig.genres.get("action", 0.0), round(motion_score, 4))
        elif motion_score >= 0.25:
            sig.actions["reaction_gesture"] = max(sig.actions.get("reaction_gesture", 0.0), round(motion_score, 4))
        if sig.actions:
            sig.primary_action = max(sig.actions, key=sig.actions.get)
        if sig.genres:
            sig.primary_genre = max(sig.genres, key=sig.genres.get)

        sig_dict = sig.to_dict()
        sig_dict["motion_score"] = round(float(motion_score), 4)
        sig_dict["camera_pan_suspect"] = bool(camera_pan_suspect)
        sig_dict["camera_shot"] = "wide" if camera_pan_suspect else "medium"
        sig_dict["narrative_role_hint"] = (
            "transition" if camera_pan_suspect else ("climax" if motion_score >= 0.6 else "escalation")
        )
        size_kb = strip_path.stat().st_size / 1024.0
        act_label = sig.primary_action if sig.primary_action not in ("unclassified", "reaction_gesture") else "minimal_motion"
        return [
            VisualObservation(
                timestamp=timestamp,
                frame_id=frame_id,
                category="action_intensity" if motion_score >= 0.50 else "scene_setting",
                description=(
                    f"Multi-frame strip ({size_kb:.1f} KB, motion={motion_score:.2f}, "
                    f"emotion={sig.primary_emotion}, activity={act_label})."
                ),
                provider_model="heuristic_fallback",
                confidence=0.65 if (motion_score > 0.0 or transcript_snippet) else 0.5,
                taxonomy_signals=sig_dict,
            )
        ]

    def _parse_response(
        self,
        text: str,
        timestamp: float,
        frame_id: Optional[str],
    ) -> List[VisualObservation]:
        observations: List[VisualObservation] = []
        lines = [line.strip().lstrip("-*• ") for line in text.splitlines() if line.strip()]

        for line in lines:
            lower = line.lower()
            category = "activity"
            if any(k in lower for k in ("fight", "combat", "punch", "kick", "action", "chase", "stunt", "battle", "attack", "skill")):
                category = "action_intensity"
            elif any(k in lower for k in ("attitude", "confident", "sad", "cry", "tears", "mood", "emotion", "tense", "dramatic", "grief", "smirk", "glare")):
                category = "mood_expression"
            elif any(k in lower for k in ("cinematic", "aesthetic", "neon", "noir", "palette", "style", "silhouette", "lighting mood")):
                category = "artistic_style"
            elif any(k in lower for k in ("scene", "setting", "environment", "indoor", "outdoor", "room", "lighting")):
                category = "scene_setting"
            elif any(k in lower for k in ("subject", "person", "people", "man", "woman", "face", "posture", "character")):
                category = "subjects"
            elif any(k in lower for k in ("text", "sign", "title", "caption", "word", "letter", "overlay")):
                category = "on_screen_text"

            observations.append(
                VisualObservation(
                    timestamp=timestamp,
                    frame_id=frame_id,
                    category=category,
                    description=line,
                    provider_model=self.model,
                    confidence=0.85,
                    taxonomy_signals=classify_text_signals(line, evidence_source="ollama_vision").to_dict(),
                )
            )

        if not observations:
            observations.append(
                VisualObservation(
                    timestamp=timestamp,
                    frame_id=frame_id,
                    category="scene_setting",
                    description=text[:200],
                    provider_model=self.model,
                    confidence=0.8,
                    taxonomy_signals=classify_text_signals(text[:200], evidence_source="ollama_vision").to_dict(),
                )
            )

        return observations

    def _heuristic_fallback(
        self,
        image_path: Path,
        timestamp: float,
        frame_id: Optional[str],
    ) -> List[VisualObservation]:
        """Deterministic heuristic fallback when local AI vision is unavailable."""
        size_kb = image_path.stat().st_size / 1024.0
        return [
            VisualObservation(
                timestamp=timestamp,
                frame_id=frame_id,
                category="scene_setting",
                description=f"Visual frame captured (file size: {size_kb:.1f} KB). AI vision service offline; heuristic baseline applied.",
                provider_model="heuristic_fallback",
                confidence=0.5,
                taxonomy_signals=classify_text_signals("", evidence_source="heuristic_fallback").to_dict(),
            )
        ]
