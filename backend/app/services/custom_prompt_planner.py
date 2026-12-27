"""Phase 8 Service: ZE-8.1 Custom Prompt-Driven Edit & Saved Presets (Style 25).

Translates natural-language editing instructions into structured Style 25
plans (delegate style + compatible modifiers + taxonomy filters + pacing +
color mood + opt-in captions) and persists reusable creative presets in SQLite.
"""

from __future__ import annotations

import datetime
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.storage import StorageLayout
from app.db.connection import sqlite_session
from app.services.advanced_visual_planner import CINEMATIC_MOOD_PRESETS, EMOTIONAL_THEMES
from app.services.narrative_taxonomy import ACTION_TAXONOMY, EMOTION_TAXONOMY, GENRE_TAXONOMY
from app.services.style_registry import ResolvedStyleConfig, StyleRegistry, StyleResolutionRequest

# Keywords mapping NL mood phrasing -> CINEMATIC_MOOD_PRESETS keys
_MOOD_PHRASE_MAP: List[Tuple[Tuple[str, ...], str]] = [
    (("dark cinematic", "dark moody", "dark film", "batman", "shadowy", "noir", "black and white", "monochrome"), "dark_cinematic"),
    (("warm cinematic", "golden cinematic", "warm film", "golden hour", "sunset glow"), "warm_cinematic"),
    (("cool cinematic", "teal and orange", "icy", "cold blue"), "cool_cinematic"),
    (("moody", "desaturated", "bleak"), "moody"),
    (("dreamy", "pastel", "soft glow", "ethereal"), "dreamy"),
    (("dramatic", "intense", "high stakes"), "dramatic"),
    (("suspenseful", "thriller", "tense"), "suspenseful"),
    (("nostalgic", "memories", "throwback"), "nostalgic"),
    (("romantic", "love", "warm embrace"), "romantic"),
    (("epic", "high contrast", "blockbuster", "punchy"), "epic"),
    (("minimal", "clean", "subtle"), "minimal"),
    (("vintage", "retro", "film grain", "90s", "80s", "old film"), "vintage"),
    (("futuristic", "cyberpunk", "neon", "synthwave", "sci-fi"), "futuristic"),
    (("documentary", "natural look"), "documentary"),
    (("atmospheric", "foggy", "hazy"), "atmospheric"),
]

# Style routing rules ordered from most structurally specific content styles to technique modifiers
_STYLE_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    ("parallel_comparison", ("split screen", "split-screen", "side by side", "side-by-side", "comparison", "compare", "before and after")),
    ("ai_avatar_presenter", ("avatar", "presenter", "virtual host", "talking head")),
    ("ai_voice_commentary", ("voiceover", "voice-over", "narrate", "narration", "commentary", "voice commentary")),
    ("trailer_teaser", ("trailer", "teaser", "coming soon", "preview reel")),
    ("anime_cartoon_action", ("anime", "amv", "sakuga", "cartoon")),
    ("sports_highlight", ("sports", "football", "soccer", "basketball", "cricket", "goal", "match", "race", "athlete")),
    ("gaming_montage", ("gaming", "gameplay", "esports", "clutch", "headshot", "boss fight", "stream highlight")),
    ("travel_aesthetic", ("travel", "scenic", "landscape", "cityscape", "vlog", "sunset", "ocean", "mountain", "aesthetic reel")),
    ("comedy_meme", ("comedy", "meme", "funny", "punchline", "skit", "blooper", "hilarious")),
    ("educational_explainer", ("educational", "tutorial", "how to", "lesson", "explainer", "study", "teach")),
    ("transcript_based", ("interview", "podcast", "speech", "quote", "dialogue only", "talking clip", "clean speech")),
    ("action_music_sync", ("action music", "fight sync", "combat sync", "sync fights", "sync action")),
    ("action_compilation", ("action", "fight", "combat", "stunt", "brawl", "battle", "chase", "explosion")),
    ("character_edit", ("character edit", "character tribute", "sigma", "tribute", "hero edit", "villain edit", "protagonist")),
    ("emotional_montage", ("emotional", "heartbreak", "sad", "melancholy", "grief", "tearjerker", "nostalgic")),
    ("multi_clip_storytelling", ("story", "narrative", "arc", "journey", "betrayal", "revenge", "friendship", "sacrifice")),
    ("moment_highlight", ("highlight", "best moment", "single clip", "viral moment")),
    ("beat_sync", ("beat sync", "beat-sync", "on the beat", "sync to music", "sync to beat", "edm", "drop cut")),
    ("music_driven_montage", ("music montage", "song arc", "full song", "music video", "lyricless")),
    ("velocity_edit", ("velocity", "speed ramp", "speed-ramp", "slow mo", "slow-mo", "slow motion", "ramping")),
    ("cinematic_mood", ("cinematic", "moody", "film look", "atmospheric", "color grade")),
    ("transition_based", ("match cut", "match-cut", "smooth transition", "whip pan", "zoom transition")),
    ("sound_design", ("sound design", "sfx", "whoosh", "riser", "bass hit", "foley")),
    ("typography_based", ("typography", "kinetic text", "title card", "opening hook text")),
]

_STORY_THEMES = (
    "friendship",
    "betrayal",
    "revenge",
    "sacrifice",
    "victory",
    "failure",
    "character_journey",
    "dramatic_decision",
    "mystery",
    "transformation",
)

_CHARACTER_THEMES = (
    "powerful",
    "villain",
    "hero",
    "transformation",
    "emotional_journey",
    "best_action",
    "introduction",
    "vs_opponent",
    "personality",
)

_HIGHLIGHT_CATEGORIES = (
    "exciting",
    "funny",
    "emotional",
    "dramatic",
    "surprising",
    "informative",
    "dialogue",
    "visually_impressive",
    "best_overall",
)

_TRANSITION_KEYWORDS: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("zoom in", "zoomin", "punch zoom"), "zoomin"),
    (("dissolve", "crossfade", "fade"), "dissolve"),
    (("whip left", "slide left", "smooth left"), "smoothleft"),
    (("whip right", "slide right", "smooth right"), "smoothright"),
    (("flash", "white flash"), "fadewhite"),
    (("radial", "spin"), "radial"),
)


def _match_taxonomy(prompt_l: str, group: Dict[str, Any]) -> List[str]:
    hits: List[Tuple[str, int]] = []
    for key, spec in group.items():
        score = 0
        key_phrase = key.replace("_", " ")
        if key_phrase in prompt_l or key in prompt_l:
            score += 3
        for kw in spec.keywords:
            if re.search(rf"\b{re.escape(kw.lower())}\b", prompt_l):
                score += 1
        if score > 0:
            hits.append((key, score))
    hits.sort(key=lambda item: item[1], reverse=True)
    return [k for k, _ in hits]


def _extract_duration_sec(prompt_l: str) -> Optional[float]:
    m_min = re.search(r"(\d+(?:\.\d+)?)\s*(?:min|minute|minutes)\b", prompt_l)
    if m_min:
        val = float(m_min.group(1)) * 60.0
        return round(max(5.0, min(90.0, val)), 2)
    m_sec = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|second|seconds)\b", prompt_l)
    if m_sec:
        val = float(m_sec.group(1))
        return round(max(5.0, min(90.0, val)), 2)
    return None


def _extract_quoted_hook(prompt: str) -> Optional[str]:
    m = re.search(
        r"(?:hook|title|card|headline)\s*(?:card|:|=)?\s*[\"']([^\"']{2,60})[\"']",
        prompt,
        flags=re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()
    return None


def _wants_subtitles(prompt_l: str) -> bool:
    negated = (
        "no subtitles",
        "without subtitles",
        "no captions",
        "without captions",
        "subtitles off",
        "captions off",
    )
    if any(p in prompt_l for p in negated):
        return False
    explicit = (
        "with subtitles",
        "add subtitles",
        "enable subtitles",
        "burned subtitles",
        "burn subtitles",
        "with captions",
        "add captions",
        "enable captions",
        "show captions",
        "show subtitles",
    )
    return any(p in prompt_l for p in explicit)


class PromptPreviewRequest(BaseModel):
    prompt_text: str = Field(min_length=2, max_length=2000)
    project_id: Optional[str] = None
    media_asset_ids: List[str] = Field(default_factory=list)
    has_music: bool = False
    target_duration_sec: Optional[float] = Field(default=None, ge=3.0, le=90.0)


class ParsedPromptPlan(BaseModel):
    """Structured plan derived from a natural-language custom edit instruction."""

    raw_prompt: str
    resolved_delegate_style_id: str
    inferred_modifiers: List[str] = Field(default_factory=list)
    matched_emotions: List[str] = Field(default_factory=list)
    matched_actions: List[str] = Field(default_factory=list)
    matched_genres: List[str] = Field(default_factory=list)
    matched_character: Optional[str] = None
    theme: Optional[str] = None
    highlight_category: Optional[str] = None
    mood_preset: Optional[str] = None
    preferred_transition: Optional[str] = None
    cut_density: str = "medium"
    target_duration_sec: float = 30.0
    subtitles_enabled: bool = False
    preserve_original_audio: Optional[bool] = None
    hook_text: Optional[str] = None
    layout_mode: str = "split_vertical"
    resolved_config: Optional[ResolvedStyleConfig] = None
    explanation: str = ""


class PromptEditInterpreter:
    """Deterministic NLP interpreter mapping free-form creative prompts to Style 25 recipes."""

    def __init__(self, registry: Optional[StyleRegistry] = None) -> None:
        self.registry = registry or StyleRegistry()

    def parse(
        self,
        prompt_text: str,
        *,
        has_music: bool = False,
        available_characters: Optional[Iterable[Tuple[str, str]]] = None,
        explicit_target_duration_sec: Optional[float] = None,
    ) -> ParsedPromptPlan:
        clean_prompt = (prompt_text or "").strip()
        if not clean_prompt:
            raise ValidationError("Custom prompt text cannot be empty.")

        p_low = clean_prompt.lower()

        matched_emotions = _match_taxonomy(p_low, EMOTION_TAXONOMY)
        matched_actions = _match_taxonomy(p_low, ACTION_TAXONOMY)
        matched_genres = _match_taxonomy(p_low, GENRE_TAXONOMY)

        # Match character by display_name or character_key if supplied
        matched_character: Optional[str] = None
        for char_key, display_name in available_characters or ():
            c_name = (display_name or "").strip().lower()
            c_key = (char_key or "").strip().lower()
            if c_name and len(c_name) >= 2 and re.search(rf"\b{re.escape(c_name)}\b", p_low):
                matched_character = char_key
                break
            if c_key and len(c_key) >= 3 and re.search(rf"\b{re.escape(c_key)}\b", p_low):
                matched_character = char_key
                break

        # Detect primary delegate style
        delegate_style = ""
        for sid, phrases in _STYLE_PATTERNS:
            if any(ph in p_low for ph in phrases):
                delegate_style = sid
                break

        if not delegate_style:
            if matched_character:
                delegate_style = "character_edit"
            elif "physical_action_combat" in matched_actions or "action" in matched_genres:
                delegate_style = "action_music_sync" if has_music else "action_compilation"
            elif matched_emotions and any(e in EMOTIONAL_THEMES for e in matched_emotions):
                delegate_style = "emotional_montage"
            elif has_music:
                delegate_style = "beat_sync"
            else:
                delegate_style = "multi_clip_storytelling"

        # If music is provided with action_compilation, promote seamlessly to beat-aware action_music_sync
        if delegate_style == "action_compilation" and has_music:
            delegate_style = "action_music_sync"

        # Detect mood preset
        mood_preset: Optional[str] = None
        for phrases, preset_id in _MOOD_PHRASE_MAP:
            if any(ph in p_low for ph in phrases):
                mood_preset = preset_id
                break

        # Theme & subcategory detection
        theme: Optional[str] = None
        for cand in _STORY_THEMES + _CHARACTER_THEMES + tuple(EMOTIONAL_THEMES.keys()):
            if cand.replace("_", " ") in p_low or cand in p_low:
                theme = cand
                break
        if not theme and delegate_style == "emotional_montage" and matched_emotions:
            for e in matched_emotions:
                if e in EMOTIONAL_THEMES:
                    theme = e
                    break

        highlight_category: Optional[str] = None
        for hcat in _HIGHLIGHT_CATEGORIES:
            if hcat.replace("_", " ") in p_low:
                highlight_category = hcat
                break

        preferred_transition: Optional[str] = None
        for t_phrases, tr_id in _TRANSITION_KEYWORDS:
            if any(ph in p_low for ph in t_phrases):
                preferred_transition = tr_id
                break

        # Pacing
        cut_density = "medium"
        if any(k in p_low for k in ("fast cut", "fast-paced", "rapid", "quick cut", "energetic", "aggressive")):
            cut_density = "high"
        elif any(k in p_low for k in ("slow pace", "slowly", "calm", "breathe", "gentle", "long shots")):
            cut_density = "low"

        # Audio / subtitles / hook text
        subtitles_enabled = _wants_subtitles(p_low)
        preserve_original_audio: Optional[bool] = None
        if any(k in p_low for k in ("keep dialogue", "keep voice", "keep original audio", "preserve dialogue", "with dialogue")):
            preserve_original_audio = True
        elif any(k in p_low for k in ("mute original", "music only", "no dialogue", "remove dialogue")):
            preserve_original_audio = False

        hook_text = _extract_quoted_hook(clean_prompt)

        layout_mode = "side_by_side" if "side by side" in p_low or "side-by-side" in p_low else (
            "pip" if "pip" in p_low or "picture in picture" in p_low else "split_vertical"
        )

        # Infer stackable modifier styles filtered safely by StyleRegistry compatibility
        delegate_spec = self.registry.get_style(delegate_style)
        allowed_mods = set(delegate_spec.compatible_modifiers)
        candidate_mods: List[str] = []

        if delegate_style != "velocity_edit" and any(k in p_low for k in ("velocity", "speed ramp", "slow mo", "slow-mo", "slow motion")):
            candidate_mods.append("velocity_edit")
        if delegate_style != "cinematic_mood" and (mood_preset or any(k in p_low for k in ("cinematic", "dark moody", "film look", "noir", "vintage"))):
            candidate_mods.append("cinematic_mood")
        if delegate_style != "sound_design" and any(k in p_low for k in ("sfx", "whoosh", "riser", "sound design", "impact sound")):
            candidate_mods.append("sound_design")
        if delegate_style != "typography_based" and (hook_text or any(k in p_low for k in ("title card", "opening text", "hook text"))):
            candidate_mods.append("typography_based")
        if delegate_style != "transition_based" and (preferred_transition or any(k in p_low for k in ("smooth transition", "match cut", "zoom transition"))):
            candidate_mods.append("transition_based")
        if has_music and delegate_style not in {"beat_sync", "music_driven_montage", "action_music_sync"}:
            candidate_mods.append("beat_sync")

        inferred_modifiers = [m for m in candidate_mods if m in allowed_mods][:4]

        inferred_dur = explicit_target_duration_sec or _extract_duration_sec(p_low) or 30.0
        overrides: Dict[str, Any] = {"subtitles_enabled": subtitles_enabled}
        if preserve_original_audio is not None:
            overrides["preserve_original_audio"] = preserve_original_audio
        if mood_preset and mood_preset in CINEMATIC_MOOD_PRESETS:
            color_def, tr_name, tr_dur = CINEMATIC_MOOD_PRESETS[mood_preset]
            if any(k in p_low for k in ("noir", "black and white", "monochrome")):
                color_def = color_def.model_copy(update={"is_grayscale": True})
            overrides["color"] = color_def.model_dump()
            if not preferred_transition:
                overrides["transition_type"] = tr_name
                overrides["transition_duration_sec"] = tr_dur
        if preferred_transition:
            overrides["transition_type"] = preferred_transition

        resolved_cfg = self.registry.resolve(
            StyleResolutionRequest(
                primary_style_id=delegate_style,
                modifier_ids=inferred_modifiers,
                overrides=overrides,
            )
        )

        # Preserve Style 25 identity on top while carrying delegate defaults & modifiers
        mono_requested = any(k in p_low for k in ("noir", "black and white", "monochrome"))
        custom_color = (
            resolved_cfg.color.model_copy(update={"is_grayscale": True})
            if mono_requested
            else resolved_cfg.color
        )
        if mood_preset and mood_preset in CINEMATIC_MOOD_PRESETS:
            c_def, _, _ = CINEMATIC_MOOD_PRESETS[mood_preset]
            custom_color = c_def.model_copy(update={"is_grayscale": True}) if mono_requested else c_def
        custom_cfg = resolved_cfg.model_copy(
            update={
                "primary_style_id": "custom_prompt_edit",
                "primary_style_name": "Custom Prompt-Driven Edit",
                "subtitles_enabled": subtitles_enabled,
                "color": custom_color,
            }
        )

        explanation_parts = [
            f"routed to '{delegate_style}'",
            f"duration={inferred_dur:.0f}s",
            f"pacing={cut_density}",
            f"subtitles={'ON (explicit)' if subtitles_enabled else 'OFF (default)'}",
        ]
        if inferred_modifiers:
            explanation_parts.append("modifiers=" + "+".join(inferred_modifiers))
        if mood_preset:
            explanation_parts.append(f"mood={mood_preset}")
        if matched_emotions:
            explanation_parts.append("emotions=" + ",".join(matched_emotions[:3]))
        if matched_actions:
            explanation_parts.append("actions=" + ",".join(matched_actions[:3]))
        if matched_character:
            explanation_parts.append(f"character={matched_character}")

        return ParsedPromptPlan(
            raw_prompt=clean_prompt,
            resolved_delegate_style_id=delegate_style,
            inferred_modifiers=inferred_modifiers,
            matched_emotions=matched_emotions,
            matched_actions=matched_actions,
            matched_genres=matched_genres,
            matched_character=matched_character,
            theme=theme,
            highlight_category=highlight_category,
            mood_preset=mood_preset,
            preferred_transition=preferred_transition,
            cut_density=cut_density,
            target_duration_sec=inferred_dur,
            subtitles_enabled=subtitles_enabled,
            preserve_original_audio=preserve_original_audio,
            hook_text=hook_text,
            layout_mode=layout_mode,
            resolved_config=custom_cfg,
            explanation="; ".join(explanation_parts),
        )


# ---------------------------------------------------------------------------
# Saved Preset Persistence (SQLite CRUD + Apply Recipe Builder)
# ---------------------------------------------------------------------------


class CreativePresetRecord(BaseModel):
    id: str
    project_id: Optional[str] = None
    name: str
    description: str = ""
    primary_style_id: str
    modifier_ids: List[str] = Field(default_factory=list)
    prompt_text: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    is_favorite: bool = False
    use_count: int = 0
    created_at: str
    updated_at: str


class CreatePresetRequest(BaseModel):
    project_id: Optional[str] = None
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    primary_style_id: str = "custom_prompt_edit"
    modifier_ids: List[str] = Field(default_factory=list)
    prompt_text: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    is_favorite: bool = False


class UpdatePresetRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = None
    primary_style_id: Optional[str] = None
    modifier_ids: Optional[List[str]] = None
    prompt_text: Optional[str] = None
    config: Optional[Dict[str, Any]] = None
    is_favorite: Optional[bool] = None


class ApplyPresetRequest(BaseModel):
    project_id: str
    media_asset_ids: List[str] = Field(min_length=1)
    music_track_id: Optional[str] = None
    music_mode: Optional[str] = None
    music_hook_id: Optional[str] = None
    exclude_music_track_ids: List[str] = Field(default_factory=list)
    target_duration_sec: Optional[float] = Field(default=None, ge=3.0, le=90.0)
    prompt_text_override: Optional[str] = None
    overrides: Dict[str, Any] = Field(default_factory=dict)
    title: Optional[str] = None
    canvas_width: int = 1080
    canvas_height: int = 1920
    fps: int = 30
    compile_timeline: bool = True
    save_to_db: bool = True


class SavedPresetService:
    """SQLite persistence for reusable Creative Style & Custom Prompt recipes."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        db_path: Optional[Path] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.layout = StorageLayout.from_root(self.settings.storage_root)
        self.db_path = db_path or self.layout.db_file
        self.registry = StyleRegistry()

    def _row_to_record(self, row: sqlite3.Row) -> CreativePresetRecord:
        return CreativePresetRecord(
            id=str(row["id"]),
            project_id=row["project_id"],
            name=str(row["name"]),
            description=str(row["description"] or ""),
            primary_style_id=str(row["primary_style_id"]),
            modifier_ids=json.loads(row["modifier_ids_json"] or "[]"),
            prompt_text=row["prompt_text"],
            config=json.loads(row["config_json"] or "{}"),
            is_favorite=bool(row["is_favorite"]),
            use_count=int(row["use_count"] or 0),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def create_preset(self, req: CreatePresetRequest) -> CreativePresetRecord:
        # Validate referenced style and modifiers against registry
        self.registry.resolve(
            StyleResolutionRequest(
                primary_style_id=req.primary_style_id,
                modifier_ids=req.modifier_ids,
            )
        )
        if req.primary_style_id == "custom_prompt_edit" and not (req.prompt_text and req.prompt_text.strip()):
            raise ValidationError("Saving a custom_prompt_edit preset requires non-empty prompt_text.")

        preset_id = f"pre_{uuid.uuid4().hex[:12]}"
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO creative_style_presets (
                    id, project_id, name, description, primary_style_id,
                    modifier_ids_json, prompt_text, config_json,
                    is_favorite, use_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    preset_id,
                    req.project_id,
                    req.name.strip(),
                    req.description.strip(),
                    req.primary_style_id.strip().lower(),
                    json.dumps(req.modifier_ids),
                    req.prompt_text.strip() if req.prompt_text else None,
                    json.dumps(req.config),
                    1 if req.is_favorite else 0,
                    now,
                    now,
                ),
            )
            conn.commit()
        return self.get_preset(preset_id)

    def get_preset(self, preset_id: str) -> CreativePresetRecord:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM creative_style_presets WHERE id = ?",
                (preset_id,),
            ).fetchone()
            if not row:
                raise NotFoundError(f"Creative style preset '{preset_id}' not found.")
            return self._row_to_record(row)

    def list_presets(
        self,
        *,
        project_id: Optional[str] = None,
        include_global: bool = True,
    ) -> List[CreativePresetRecord]:
        with sqlite_session(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if project_id:
                if include_global:
                    rows = conn.execute(
                        """
                        SELECT * FROM creative_style_presets
                        WHERE project_id = ? OR project_id IS NULL
                        ORDER BY is_favorite DESC, use_count DESC, updated_at DESC
                        """,
                        (project_id,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT * FROM creative_style_presets
                        WHERE project_id = ?
                        ORDER BY is_favorite DESC, use_count DESC, updated_at DESC
                        """,
                        (project_id,),
                    ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM creative_style_presets
                    ORDER BY is_favorite DESC, use_count DESC, updated_at DESC
                    """
                ).fetchall()
            return [self._row_to_record(r) for r in rows]

    def update_preset(self, preset_id: str, req: UpdatePresetRequest) -> CreativePresetRecord:
        existing = self.get_preset(preset_id)
        new_style = (req.primary_style_id or existing.primary_style_id).strip().lower()
        new_mods = req.modifier_ids if req.modifier_ids is not None else existing.modifier_ids
        self.registry.resolve(
            StyleResolutionRequest(
                primary_style_id=new_style,
                modifier_ids=new_mods,
            )
        )
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                """
                UPDATE creative_style_presets
                SET name = ?, description = ?, primary_style_id = ?,
                    modifier_ids_json = ?, prompt_text = ?, config_json = ?,
                    is_favorite = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    req.name.strip() if req.name is not None else existing.name,
                    req.description.strip() if req.description is not None else existing.description,
                    new_style,
                    json.dumps(new_mods),
                    req.prompt_text.strip() if req.prompt_text is not None else existing.prompt_text,
                    json.dumps(req.config if req.config is not None else existing.config),
                    1 if (req.is_favorite if req.is_favorite is not None else existing.is_favorite) else 0,
                    now,
                    preset_id,
                ),
            )
            conn.commit()
        return self.get_preset(preset_id)

    def delete_preset(self, preset_id: str) -> None:
        self.get_preset(preset_id)
        with sqlite_session(self.db_path) as conn:
            conn.execute("DELETE FROM creative_style_presets WHERE id = ?", (preset_id,))
            conn.commit()

    def build_generate_payload(
        self,
        preset_id: str,
        req: ApplyPresetRequest,
    ) -> Dict[str, Any]:
        """Convert a saved preset + runtime inputs into CreativeGenerateRequest fields and bump use_count."""
        preset = self.get_preset(preset_id)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with sqlite_session(self.db_path) as conn:
            conn.execute(
                "UPDATE creative_style_presets SET use_count = use_count + 1, updated_at = ? WHERE id = ?",
                (now, preset_id),
            )
            conn.commit()

        cfg = dict(preset.config)
        merged_overrides = dict(cfg.pop("overrides", {}) or {})
        merged_overrides.update(req.overrides or {})

        payload: Dict[str, Any] = {
            **cfg,
            "project_id": req.project_id,
            "media_asset_ids": req.media_asset_ids,
            "primary_style_id": preset.primary_style_id,
            "modifier_ids": list(preset.modifier_ids),
            "overrides": merged_overrides,
            "prompt_text": req.prompt_text_override or preset.prompt_text,
            "title": req.title or preset.name,
            "canvas_width": req.canvas_width,
            "canvas_height": req.canvas_height,
            "fps": req.fps,
            "compile_timeline": req.compile_timeline,
            "save_to_db": req.save_to_db,
        }
        if req.music_track_id is not None:
            payload["music_track_id"] = req.music_track_id
        if req.music_mode is not None:
            payload["music_mode"] = req.music_mode
        if req.music_hook_id is not None:
            payload["music_hook_id"] = req.music_hook_id
        if req.exclude_music_track_ids:
            payload["exclude_music_track_ids"] = list(req.exclude_music_track_ids)
        if req.target_duration_sec is not None:
            payload["target_duration_sec"] = req.target_duration_sec
        return payload
