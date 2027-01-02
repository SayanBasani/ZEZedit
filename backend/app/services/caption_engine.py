"""Advanced Substation Alpha (.ass), SRT, and WebVTT dynamic caption generation engine.

Features:
- True ASS karaoke tags (\\k / \\kf) with centisecond timing
- Multi-preset kinetic typography (karaoke_highlight, smooth_color, bounce, pop, none)
- Injection-safe text sanitization protecting against ASS override exploit vectors
- High-contrast styles (stroke outline, drop shadow, scaled coordinates)
- Dual export: hardburned ASS subtitle files + soft subtitle sidecars (.srt / .vtt)
- Backward-compatible segment-based and timeline-clip-based generation interfaces
"""

from __future__ import annotations

import html
import logging
import platform
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from app.models.export import CaptionConfig
from app.models.timeline import (
    CaptionAnimationPreset,
    TimelineClip,
    clamp_font_size,
    MIN_SUBTITLE_FONT_SIZE,
    MAX_SUBTITLE_FONT_SIZE,
)
from app.services.word_timing_service import (
    DEFAULT_MIN_WORD_DURATION,
    condition_word_timings,
)

logger = logging.getLogger("zezedit.captions")


def sanitize_ass_text(text: str) -> str:
    """Sanitize user-provided or transcript text to prevent ASS override tag injection.

    Neutralizes curly braces, backslashes, and normalizes linebreaks to \\N.
    """
    if not text:
        return ""
    # Normalize real line breaks or literal \N to placeholder
    safe = text.replace("\r\n", "__ASS_BR__").replace("\n", "__ASS_BR__").replace("\r", "__ASS_BR__")
    safe = safe.replace(r"\N", "__ASS_BR__")
    # Neutralize curly braces which delimit ASS override tags
    safe = safe.replace("{", "｛").replace("}", "｝")
    # Neutralize remaining backslashes which start override commands
    safe = safe.replace("\\", "")
    # Restore ASS line break tag
    safe = safe.replace("__ASS_BR__", r"\N")
    return safe.strip()


def hex_to_ass_color(hex_str: str, alpha: int = 0) -> str:
    """Convert #RRGGBB or #RGB to ASS &HAABBGGRR color format."""
    clean = (hex_str or "").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        # Fallback to white if invalid
        return f"&H{alpha:02X}FFFFFF"

    rr = clean[0:2].upper()
    gg = clean[2:4].upper()
    bb = clean[4:6].upper()
    return f"&H{alpha:02X}{bb}{gg}{rr}"


def format_ass_timestamp(seconds: float) -> str:
    """Convert seconds to ASS timestamp format: H:MM:SS.cs (centiseconds)."""
    if seconds < 0:
        seconds = 0.0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds % 1) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def format_srt_timestamp(seconds: float) -> str:
    """Convert seconds to SRT timestamp format: HH:MM:SS,mmm."""
    if seconds < 0:
        seconds = 0.0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds % 1) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_vtt_timestamp(seconds: float) -> str:
    """Convert seconds to WebVTT timestamp format: HH:MM:SS.mmm."""
    if seconds < 0:
        seconds = 0.0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds % 1) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_ONLY_FONTS = frozenset({"inter", "arial", "roboto", "helvetica", "montserrat", "poppins", "impact", "bebas neue"})


def _has_devanagari(text: str) -> bool:
    return bool(text and _DEVANAGARI_RE.search(text))


def _resolve_ass_font(font_family: str, sample_text: str) -> str:
    """ZE-28.6: Automatically substitute a Devanagari-capable font when Hindi text uses Latin-only fonts."""
    fam = (font_family or "Inter").strip() or "Inter"
    if _has_devanagari(sample_text) and fam.lower() in _LATIN_ONLY_FONTS:
        return "Nirmala UI" if platform.system() == "Windows" else "Noto Sans Devanagari"
    return fam


def resolve_safe_zone_margin_v(
    canvas_height: int,
    *,
    layout_template: Optional[str] = None,
    has_pip_bottom: bool = False,
    default_margin_v: int = 150,
    is_vertical_shorts: bool = True,
) -> int:
    """Compute bottom safe-zone MarginV avoiding Shorts UI chrome, layouts & bottom PiP boxes."""
    h = max(240, int(canvas_height))
    tpl = (layout_template or "").strip().lower()
    base = max(20, int(round(default_margin_v * (h / 1920.0))))
    if is_vertical_shorts:
        # Keep captions above YouTube Shorts / Reels title & button chrome (~18% from bottom)
        base = max(base, int(round(h * 0.18)))
    if tpl == "blur_stack_vs":
        base = max(base, int(round(h * 0.21)))
    elif tpl == "split_50_50":
        # Sit comfortably inside lower half away from center split line
        base = max(base, int(round(h * 0.24)))
    elif tpl == "meme_card":
        base = max(base, int(round(h * 0.20)))
    if has_pip_bottom:
        base = max(base, int(round(h * 0.28)))
    return min(int(round(h * 0.42)), base)


def _insert_wrap_break_if_needed(tokens: List[str], plain_words: List[str], max_chars_per_line: int) -> str:
    """Join formatted ASS karaoke tokens with \\N wrapping when exceeding approximate line width."""
    if len(tokens) <= 1 or max_chars_per_line <= 0:
        return " ".join(tokens)
    total_len = sum(len(w) for w in plain_words) + max(0, len(plain_words) - 1)
    if total_len <= max_chars_per_line:
        return " ".join(tokens)
    lines: List[str] = []
    curr_toks: List[str] = []
    curr_len = 0
    for tok, pw in zip(tokens, plain_words):
        add_len = len(pw) + (1 if curr_toks else 0)
        if curr_toks and (curr_len + add_len) > max_chars_per_line:
            lines.append(" ".join(curr_toks))
            curr_toks = [tok]
            curr_len = len(pw)
        else:
            curr_toks.append(tok)
            curr_len += add_len
    if curr_toks:
        lines.append(" ".join(curr_toks))
    return r"\N".join(lines)


class CaptionEngine:
    """Compiles transcript segments and word timestamps into styled .ass, .srt, and .vtt files."""

    def __init__(self, config: Optional[CaptionConfig] = None) -> None:
        self.config = config or CaptionConfig()

    def generate_ass_file(
        self,
        transcript_segments: List[Dict[str, Any]],
        clip_start_time: float,
        clip_end_time: float,
        output_file_path: Path,
        canvas_width: int = 1080,
        canvas_height: int = 1920,
    ) -> Optional[Path]:
        """Generate a valid ASS subtitle file for the specified segment interval (legacy/Shorts)."""
        if self.config.mode == "none":
            return None

        # Filter active segments
        active_segments = [
            s for s in transcript_segments
            if s.get("end_time", 0.0) > clip_start_time and s.get("start_time", 0.0) < clip_end_time
        ]

        if not active_segments:
            logger.info("No transcript segments found within [%.2f, %.2f]", clip_start_time, clip_end_time)
            return None

        output_file_path.parent.mkdir(parents=True, exist_ok=True)

        # Style colors
        primary_ass = hex_to_ass_color(self.config.text_color, alpha=0)
        highlight_ass = hex_to_ass_color(self.config.highlight_color, alpha=0)
        outline_ass = hex_to_ass_color(self.config.outline_color, alpha=0)
        back_ass = hex_to_ass_color("#000000", alpha=120)

        bold_val = -1 if self.config.bold else 0
        is_karaoke_mode = self.config.mode in ("word_highlight", "karaoke_highlight")
        # In ASS v4+ \k/\kf semantics, SecondaryColour = unspoken (pre-highlight) and PrimaryColour = spoken (highlighted)
        style_primary_ass = highlight_ass if is_karaoke_mode else primary_ass
        style_secondary_ass = primary_ass if is_karaoke_mode else highlight_ass
        scale_factor = canvas_height / 1920.0
        base_font_size = clamp_font_size(getattr(self.config, "font_size", 24), min_size=MIN_SUBTITLE_FONT_SIZE, max_size=MAX_SUBTITLE_FONT_SIZE, default=24)
        effective_font_size = max(MIN_SUBTITLE_FONT_SIZE, min(MAX_SUBTITLE_FONT_SIZE, int(round(base_font_size * scale_factor))))
        effective_outline = round(self.config.outline_width * scale_factor, 1)
        effective_shadow = round(self.config.shadow_depth * scale_factor, 1)
        effective_margin_v = max(20, int(round(self.config.margin_v * scale_factor)))
        sample_all_text = " ".join(str(s.get("text", "")) for s in active_segments)
        eff_font_family = _resolve_ass_font(self.config.font_family, sample_all_text)

        header = f"""[Script Info]
Title: ZezEdit Generated Subtitles
ScriptType: v4.00+
PlayResX: {canvas_width}
PlayResY: {canvas_height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{eff_font_family},{effective_font_size},{style_primary_ass},{style_secondary_ass},{outline_ass},{back_ass},{bold_val},0,0,0,100,100,0,0,1,{effective_outline},{effective_shadow},{self.config.alignment},40,40,{effective_margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

        events: List[str] = []
        if self.config.mode in ("word_highlight", "karaoke_highlight"):
            events = self._build_true_karaoke_events(
                active_segments, clip_start_time, clip_end_time, primary_ass, highlight_ass
            )
        elif self.config.mode in ("phrase", "sentence"):
            events = self._build_phrase_events(active_segments, clip_start_time, clip_end_time)
        else:
            events = self._build_standard_events(active_segments, clip_start_time, clip_end_time)

        if not events:
            return None

        content = header + "\n".join(events) + "\n"
        output_file_path.write_text(content, encoding="utf-8")
        logger.info("Generated ASS captions (%d events) at %s", len(events), output_file_path.name)
        return output_file_path

    def generate_ass_file_from_timeline_clips(
        self,
        clips: List[TimelineClip],
        output_file_path: Path,
        canvas_width: int = 1080,
        canvas_height: int = 1920,
        *,
        layout_template: Optional[str] = None,
        has_pip_bottom: bool = False,
        max_lines: int = 2,
    ) -> Optional[Path]:
        """Generate a valid ASS subtitle file directly from timeline caption/text clips."""
        if not clips:
            return None

        output_file_path.parent.mkdir(parents=True, exist_ok=True)

        scale_factor = canvas_height / 1920.0
        is_vertical = canvas_height > canvas_width
        events: List[str] = []
        styles_map: Dict[str, str] = {}

        for idx, cl in enumerate(clips):
            props = cl.content_props
            style_name = f"Style_{idx}"

            raw_clip_text = str(getattr(props, "text", "") or cl.name or "")
            font_family = _resolve_ass_font(getattr(props, "font_family", "Inter") or "Inter", raw_clip_text)
            raw_size = getattr(props, "font_size", 48)
            is_banner_text = getattr(cl, "clip_type", None) in ("text",) or getattr(getattr(cl, "clip_type", None), "value", None) == "text"
            if is_banner_text:
                # Hook banners / VS titles / chapter labels support larger display typography
                try:
                    banner_px = max(24, min(96, int(round(float(raw_size or 56)))))
                except (ValueError, TypeError):
                    banner_px = 56
                effective_font_size = max(24, min(110, int(round(banner_px * max(0.75, scale_factor)))))
                outline_w = max(3.5, float(getattr(props, "outline_width", 3.5) or 3.5))
                shadow_d = max(2.0, float(getattr(props, "shadow_depth", 2.0) or 2.0))
            else:
                base_size = clamp_font_size(raw_size, min_size=MIN_SUBTITLE_FONT_SIZE, max_size=MAX_SUBTITLE_FONT_SIZE, default=48)
                effective_font_size = max(MIN_SUBTITLE_FONT_SIZE, min(MAX_SUBTITLE_FONT_SIZE, int(round(base_size * scale_factor))))
                outline_w = float(getattr(props, "outline_width", 2.0) or 2.0)
                shadow_d = float(getattr(props, "shadow_depth", 1.5) or 1.5)
            effective_outline = round(outline_w * scale_factor, 1)
            effective_shadow = round(shadow_d * scale_factor, 1)
            margin_v = int(getattr(props, "margin_v", 150) or 150)
            if is_banner_text:
                effective_margin_v = max(20, int(round(margin_v * scale_factor)))
            else:
                effective_margin_v = resolve_safe_zone_margin_v(
                    canvas_height,
                    layout_template=layout_template,
                    has_pip_bottom=has_pip_bottom,
                    default_margin_v=margin_v,
                    is_vertical_shorts=is_vertical,
                )

            color = getattr(props, "color", "#FFFFFF") or "#FFFFFF"
            highlight_color = getattr(props, "highlight_color", "#FFD700") or "#FFD700"
            outline_color = getattr(props, "outline_color", "#000000") or "#000000"
            shadow_color = getattr(props, "shadow_color", "#000000") or "#000000"

            primary_ass = hex_to_ass_color(color, alpha=0)
            secondary_ass = hex_to_ass_color(highlight_color, alpha=0)
            outline_ass = hex_to_ass_color(outline_color, alpha=0)
            back_ass = hex_to_ass_color(shadow_color, alpha=120)

            anim_preset = getattr(props, "animation_preset", CaptionAnimationPreset.KARAOKE_HIGHLIGHT)
            if hasattr(anim_preset, "value"):
                anim_preset = anim_preset.value

            align = getattr(props, "alignment", "center")
            base_col_align = 2 if align == "center" else (1 if align == "left" else 3)
            align_val = base_col_align
            if is_banner_text:
                tp = getattr(cl, "transform_props", None)
                tp_y = float(getattr(tp, "y", 0.0) or 0.0) if tp else 0.0
                if tp_y <= -0.25:
                    # Top zone (e.g. y=-0.76 -> ~12% down from top edge)
                    align_val = base_col_align + 6  # ASS numpad 7/8/9
                    effective_margin_v = max(28, int(round(canvas_height * max(0.04, min(0.32, (1.0 + tp_y) * 0.48)))))
                elif abs(tp_y) < 0.05 and str(getattr(props, "text", "") or "").strip().upper() in {"WIN", "K.O.", "VICTORY"}:
                    align_val = base_col_align + 3  # ASS center 4/5/6
                    effective_margin_v = 0
                elif tp_y >= 0.25:
                    effective_margin_v = max(28, int(round(canvas_height * max(0.04, min(0.35, (1.0 - tp_y) * 0.42)))))

            words = getattr(props, "words", []) or []
            mp = getattr(cl, "motion_props", None)
            has_karaoke = bool(words and anim_preset != "none" and not (mp and (mp.motion_graphics_preset_id or mp.title_text)))
            # ASS v4+ \k/\kf: PrimaryColour is spoken/highlighted, SecondaryColour is unspoken/base
            tl_primary_ass = secondary_ass if has_karaoke else primary_ass
            tl_secondary_ass = primary_ass if has_karaoke else secondary_ass
            raw_weight = str(getattr(props, "font_weight", "bold") or "bold").lower()
            tl_bold_val = 0 if raw_weight in ("normal", "regular", "400", "300", "light") else -1

            styles_map[style_name] = (
                f"Style: {style_name},{font_family},{effective_font_size},{tl_primary_ass},{tl_secondary_ass},"
                f"{outline_ass},{back_ass},{tl_bold_val},0,0,0,100,100,0,0,1,{effective_outline},{effective_shadow},"
                f"{align_val},40,40,{effective_margin_v},1"
            )

            # Build event dialogue
            c_start = cl.timeline_start
            c_end = cl.timeline_end
            start_str = format_ass_timestamp(c_start)
            end_str = format_ass_timestamp(c_end)

            if mp and (mp.motion_graphics_preset_id or mp.title_text):
                title = sanitize_ass_text(mp.title_text or props.text or cl.name)
                subtitle = sanitize_ass_text(mp.subtitle_text or "")
                pri_col = hex_to_ass_color(mp.primary_color or "#FFFFFF", alpha=0)
                acc_col = hex_to_ass_color(mp.accent_color or "#3B82F6", alpha=0)
                anim = (mp.animation_type or "slide").lower()
                y_pos = int(canvas_height - 180 * scale_factor)

                if anim == "slide":
                    dialogue_body = f"{{\\move(40,{y_pos},80,{y_pos},0,400)\\fad(300,300)}}{{\\b1\\fs{int(38*scale_factor)}\\c{pri_col}}}{title}"
                    if subtitle:
                        dialogue_body += f"\\N{{\\b0\\fs{int(24*scale_factor)}\\c{acc_col}}}{subtitle}"
                elif anim == "fade":
                    dialogue_body = f"{{\\an2\\pos({canvas_width//2},{y_pos})\\fad(400,400)}}{{\\b1\\fs{int(46*scale_factor)}\\c{pri_col}}}{title}"
                    if subtitle:
                        dialogue_body += f"\\N{{\\b0\\fs{int(26*scale_factor)}\\c{acc_col}}}{subtitle}"
                else:
                    dialogue_body = f"{{\\an1\\pos(80,{y_pos})\\fad(200,200)}}{{\\b1\\fs{int(36*scale_factor)}\\c{pri_col}}}{title}"
                    if subtitle:
                        dialogue_body += f"\\N{{\\b0\\fs{int(22*scale_factor)}\\c{acc_col}}}{subtitle}"
            elif words and anim_preset != "none":
                approx_max_chars = max(12, int((canvas_width - 80) / max(10.0, effective_font_size * 0.56))) if max_lines >= 2 else 0
                dialogue_body = self._format_words_with_preset(
                    words,
                    c_start,
                    c_end,
                    anim_preset,
                    primary_ass,
                    secondary_ass,
                    max_chars_per_line=approx_max_chars,
                )
            else:
                dialogue_body = sanitize_ass_text(props.text or cl.name)

            events.append(f"Dialogue: 0,{start_str},{end_str},{style_name},,0,0,0,,{dialogue_body}")

        if not events:
            return None

        header = f"""[Script Info]
Title: ZezEdit Dynamic Karaoke Subtitles
ScriptType: v4.00+
PlayResX: {canvas_width}
PlayResY: {canvas_height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
"""
        header += "\n".join(styles_map.values()) + "\n\n"
        header += "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"

        content = header + "\n".join(events) + "\n"
        output_file_path.write_text(content, encoding="utf-8")
        logger.info("Generated ASS timeline captions (%d events) at %s", len(events), output_file_path.name)
        return output_file_path

    def _format_words_with_preset(
        self,
        words: List[Any],
        clip_start: float,
        clip_end: float,
        preset: str,
        base_color_ass: str,
        highlight_color_ass: str,
        *,
        max_chars_per_line: int = 0,
    ) -> str:
        """Format a list of words using true ASS karaoke tags + silent inter-word pause spacers."""
        tokens: List[str] = []
        plain_words: List[str] = []

        # Condition words to ensure strictly positive centisecond durations
        word_dicts: List[Dict[str, Any]] = []
        for w in words:
            if hasattr(w, "model_dump"):
                word_dicts.append(w.model_dump())
            elif isinstance(w, dict):
                word_dicts.append(w)
            else:
                word_dicts.append({"word": getattr(w, "word", str(w)), "start": getattr(w, "start", 0.0), "end": getattr(w, "end", 0.0)})

        cond_res = condition_word_timings(word_dicts, segment_start=clip_start, segment_end=clip_end)
        cond_words = cond_res.words
        prev_end: Optional[float] = None

        for idx, cw in enumerate(cond_words):
            # ZE-28.6: Insert silent {\k<gap>} spacer when speaker pauses >= 60ms between words
            spacer = ""
            if prev_end is not None and (cw.start - prev_end) >= 0.06:
                gap_cs = max(1, int(round((cw.start - prev_end) * 100)))
                spacer = f"{{\\k{gap_cs}}}"
            elif prev_end is None and (cw.start - clip_start) >= 0.06:
                lead_cs = max(1, int(round((cw.start - clip_start) * 100)))
                spacer = f"{{\\k{lead_cs}}}"

            raw_w = sanitize_ass_text(cw.word)
            dur_seconds = max(DEFAULT_MIN_WORD_DURATION, cw.end - cw.start)
            cs_dur = max(8, int(round(dur_seconds * 100)))  # At least 8 centiseconds (80ms)

            if preset == "smooth_color":
                tokens.append(f"{spacer}{{\\kf{cs_dur}}}{raw_w}")
            elif preset == "bounce":
                mid_cs = max(4, cs_dur // 2)
                tokens.append(f"{spacer}{{\\t(0,{mid_cs * 10},\\fscx120\\fscy120)\\t({mid_cs * 10},{cs_dur * 10},\\fscx100\\fscy100)\\k{cs_dur}}}{raw_w}")
            elif preset == "pop":
                flare_ms = min(100, cs_dur * 10)
                tokens.append(f"{spacer}{{\\t(0,{flare_ms},\\fscx135\\fscy135)\\t({flare_ms},{cs_dur * 10},\\fscx100\\fscy100)\\k{cs_dur}}}{raw_w}")
            else:
                tokens.append(f"{spacer}{{\\k{cs_dur}}}{raw_w}")
            plain_words.append(raw_w)
            prev_end = cw.end

        return _insert_wrap_break_if_needed(tokens, plain_words, max_chars_per_line)

    def _build_true_karaoke_events(
        self,
        segments: List[Dict[str, Any]],
        clip_start: float,
        clip_end: float,
        text_color_ass: str,
        highlight_color_ass: str,
    ) -> List[str]:
        """Group transcript words into small phrase lines with true ASS \\k tags."""
        events: List[str] = []
        all_words: List[Dict[str, Any]] = []

        for s in segments:
            words = s.get("words", [])
            if not words and s.get("words_json"):
                import json
                try:
                    words = json.loads(s["words_json"])
                except Exception:
                    words = []

            if words:
                for w in words:
                    w_start = float(w.get("start", 0.0))
                    w_end = float(w.get("end", 0.0))
                    if w_end > clip_start and w_start < clip_end:
                        all_words.append({
                            "word": w.get("word", "").strip(),
                            "start": w_start,
                            "end": w_end,
                            "probability": float(w.get("probability", 1.0)),
                        })
            else:
                seg_text = s.get("text", "").strip()
                if seg_text:
                    s_words = seg_text.split()
                    seg_st = float(s.get("start_time", 0.0))
                    seg_et = float(s.get("end_time", seg_st + 1.0))
                    dt = max(0.1, (seg_et - seg_st) / max(1, len(s_words)))
                    for idx, sw in enumerate(s_words):
                        w_st = seg_st + (idx * dt)
                        w_et = min(seg_et, w_st + dt)
                        if w_et > clip_start and w_st < clip_end:
                            all_words.append({"word": sw, "start": w_st, "end": w_et, "probability": 1.0})

        if not all_words:
            return self._build_standard_events(segments, clip_start, clip_end)

        # Condition word timings
        cond_res = condition_word_timings(all_words, segment_start=clip_start, segment_end=clip_end)
        cond_words = cond_res.words

        chunk_size = self.config.max_words_per_line
        chunks = [cond_words[i:i + chunk_size] for i in range(0, len(cond_words), chunk_size)]

        for chunk in chunks:
            if not chunk:
                continue

            rel_start = max(0.0, chunk[0].start - clip_start)
            rel_end = max(rel_start + 0.3, chunk[-1].end - clip_start)

            start_str = format_ass_timestamp(rel_start)
            end_str = format_ass_timestamp(rel_end)

            karaoke_body = []
            prev_w_end: Optional[float] = None
            for w in chunk:
                spacer = ""
                if prev_w_end is not None and (w.start - prev_w_end) >= 0.06:
                    gap_cs = max(1, int(round((w.start - prev_w_end) * 100)))
                    spacer = f"{{\\k{gap_cs}}}"
                clean_text = sanitize_ass_text(w.word)
                cs = max(8, int(round((w.end - w.start) * 100)))
                karaoke_body.append(f"{spacer}{{\\k{cs}}}{clean_text}")
                prev_w_end = w.end

            text = " ".join(karaoke_body)
            events.append(f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{text}")

        return events

    def _build_phrase_events(
        self,
        segments: List[Dict[str, Any]],
        clip_start: float,
        clip_end: float,
    ) -> List[str]:
        events: List[str] = []
        for s in segments:
            raw_text = s.get("text", "").strip()
            if not raw_text:
                continue
            st = max(0.0, float(s.get("start_time", 0.0)) - clip_start)
            et = max(st + 0.3, float(s.get("end_time", 0.0)) - clip_start)
            clean_text = sanitize_ass_text(raw_text)
            events.append(
                f"Dialogue: 0,{format_ass_timestamp(st)},{format_ass_timestamp(et)},Default,,0,0,0,,{clean_text}"
            )
        return events

    def _build_standard_events(
        self,
        segments: List[Dict[str, Any]],
        clip_start: float,
        clip_end: float,
    ) -> List[str]:
        return self._build_phrase_events(segments, clip_start, clip_end)

    # -------------------------------------------------------------------------
    # Soft Subtitle Sidecar Generators (SRT & WebVTT)
    # -------------------------------------------------------------------------

    def generate_srt_from_timeline_clips(self, clips: List[TimelineClip]) -> str:
        """Generate a compliant SubRip (.srt) subtitle string from timeline clips."""
        sorted_clips = sorted(clips, key=lambda c: c.timeline_start)
        lines: List[str] = []
        counter = 1

        for cl in sorted_clips:
            props = cl.content_props
            raw_text = getattr(props, "text", "") or cl.name
            clean_text = raw_text.replace("\r\n", " ").replace("\n", " ").strip()
            if not clean_text:
                continue

            st_str = format_srt_timestamp(cl.timeline_start)
            et_str = format_srt_timestamp(cl.timeline_end)

            lines.append(str(counter))
            lines.append(f"{st_str} --> {et_str}")
            lines.append(clean_text)
            lines.append("")
            counter += 1

        return "\n".join(lines).strip() + "\n"

    def generate_webvtt_from_timeline_clips(
        self,
        clips: List[TimelineClip],
        word_level: bool = True,
    ) -> str:
        """Generate a compliant WebVTT (.vtt) subtitle string from timeline clips with optional inline word timestamps."""
        sorted_clips = sorted(clips, key=lambda c: c.timeline_start)
        lines: List[str] = ["WEBVTT", ""]

        for cl in sorted_clips:
            props = cl.content_props
            raw_text = getattr(props, "text", "") or cl.name
            words = getattr(props, "words", []) or []

            st_str = format_vtt_timestamp(cl.timeline_start)
            et_str = format_vtt_timestamp(cl.timeline_end)

            lines.append(f"{st_str} --> {et_str}")

            if word_level and words:
                word_tokens = []
                for w in words:
                    w_text = getattr(w, "word", "") if not isinstance(w, dict) else w.get("word", "")
                    w_start = getattr(w, "start", 0.0) if not isinstance(w, dict) else w.get("start", 0.0)
                    w_start_vtt = format_vtt_timestamp(w_start)
                    word_tokens.append(f"<{w_start_vtt}>{html.escape(w_text)}")
                lines.append(" ".join(word_tokens))
            else:
                clean_text = html.escape(raw_text.replace("\r\n", " ").replace("\n", " ").strip())
                lines.append(clean_text)

            lines.append("")

        return "\n".join(lines).strip() + "\n"
