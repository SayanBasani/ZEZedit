"""Clip-scoped evidence extraction and provider-independent AI metadata generation."""

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.db.connection import sqlite_session
from app.social.metadata.schemas import (
    ClipEvidenceBundle,
    MetadataVariant,
    TagCandidateDetail,
)
from app.social.metadata.seo_engine import (
    build_youtube_description,
    build_youtube_hashtags,
    build_youtube_title_variants,
    detect_spoken_language_and_confidence,
    rank_youtube_tags,
)
from app.social.metadata.validators import (
    PLATFORM_LIMITS,
    compute_youtube_tags_serialized_length,
    normalize_hashtags,
    normalize_youtube_tags,
)

logger = logging.getLogger("zezedit.social.metadata.generator")


class EvidenceExtractor:
    """Extracts factual, clip-timestamp-scoped evidence from cached ZEZEdit analysis tables."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def extract(self, project_id: str, export_id: str) -> ClipEvidenceBundle:
        with sqlite_session(self.db_path) as conn:
            exp = conn.execute(
                "SELECT * FROM exports WHERE id = ? AND project_id = ?",
                (export_id, project_id),
            ).fetchone()
            if not exp:
                raise NotFoundError(f"Export '{export_id}' does not exist in project '{project_id}'.")

            media_asset_id = exp["media_asset_id"]
            candidate_id = exp["candidate_id"]
            duration = float(exp["duration_seconds"] or 0.0)
            row_ma = conn.execute(
                "SELECT original_filename, duration_seconds FROM media_assets WHERE id = ?",
                (media_asset_id,),
            ).fetchone()
            source_duration = float(row_ma["duration_seconds"] or 0.0) if row_ma and row_ma["duration_seconds"] else 0.0
            source_filename = str(row_ma["original_filename"] or "") if row_ma else ""
            if duration <= 0.0 and source_duration > 0.0:
                duration = source_duration

            row_proj = conn.execute("SELECT name FROM projects WHERE id = ?", (project_id,)).fetchone()
            project_name = str(row_proj["name"] or "").strip() if row_proj and row_proj["name"] else None

            clip_start = 0.0
            clip_end = duration
            candidate_title: Optional[str] = None
            candidate_desc: Optional[str] = None
            highlight_reason: Optional[str] = None
            candidate_excerpt: Optional[str] = None

            if candidate_id:
                cand = conn.execute(
                    "SELECT * FROM shorts_candidates WHERE id = ? AND project_id = ?",
                    (candidate_id, project_id),
                ).fetchone()
                if cand:
                    clip_start = float(cand["start_time"] or 0.0)
                    clip_end = float(cand["end_time"] or duration)
                    candidate_title = cand["suggested_title"] or cand["title"]
                    candidate_desc = cand["description"]
                    highlight_reason = cand["generation_reason"] if "generation_reason" in cand.keys() else None
                    candidate_excerpt = cand["transcript_excerpt"] if "transcript_excerpt" in cand.keys() else None

            # Strictly filter transcript_segments to [clip_start, clip_end]
            t_rows = conn.execute(
                """
                SELECT start_time, end_time, text, language
                FROM transcript_segments
                WHERE media_asset_id = ?
                  AND end_time >= ?
                  AND start_time <= ?
                ORDER BY start_time ASC
                LIMIT 40
                """,
                (media_asset_id, max(0.0, clip_start - 0.25), clip_end + 0.25),
            ).fetchall()

            transcript_segments: List[Dict[str, Any]] = []
            languages: List[str] = []
            for r in t_rows:
                txt = (r["text"] or "").strip()
                if txt:
                    transcript_segments.append(
                        {
                            "start_time": float(r["start_time"]),
                            "end_time": float(r["end_time"]),
                            "text": txt,
                        }
                    )
                if r["language"]:
                    languages.append(str(r["language"]))

            if not transcript_segments and candidate_excerpt:
                transcript_segments.append(
                    {
                        "start_time": clip_start,
                        "end_time": clip_end,
                        "text": candidate_excerpt.strip(),
                    }
                )

            # Strictly filter visual_observations to [clip_start, clip_end]
            v_rows = conn.execute(
                """
                SELECT timestamp, category, description
                FROM visual_observations
                WHERE media_asset_id = ?
                  AND timestamp >= ?
                  AND timestamp <= ?
                ORDER BY timestamp ASC
                LIMIT 20
                """,
                (media_asset_id, max(0.0, clip_start - 0.5), clip_end + 0.5),
            ).fetchall()

            scene_descriptions: List[Dict[str, Any]] = [
                {
                    "timestamp": float(r["timestamp"]),
                    "category": r["category"],
                    "description": (r["description"] or "").strip(),
                }
                for r in v_rows
                if (r["description"] or "").strip()
            ]

            # Strictly filter character_observations to [clip_start, clip_end]
            c_rows = conn.execute(
                """
                SELECT DISTINCT cc.label, co.detection_type
                FROM character_observations co
                LEFT JOIN character_candidates cc ON cc.id = co.candidate_id
                WHERE co.media_asset_id = ?
                  AND co.timestamp >= ?
                  AND co.timestamp <= ?
                LIMIT 15
                """,
                (media_asset_id, max(0.0, clip_start - 0.5), clip_end + 0.5),
            ).fetchall()
            detected_entities: List[str] = []
            for r in c_rows:
                label = (r["label"] or "").strip()
                if label and label not in detected_entities:
                    detected_entities.append(label)

            missing: List[str] = []
            if not transcript_segments:
                missing.append("No transcript segments found within the clip time range")
            if not scene_descriptions:
                missing.append("No cached scene/visual descriptions found within the clip time range")

            if transcript_segments and scene_descriptions:
                evidence_summary = (
                    f"Transcript: {len(transcript_segments)} segment(s), "
                    f"Scenes: {len(scene_descriptions)} observation(s) ({duration:.1f}s)"
                )
            elif transcript_segments:
                evidence_summary = f"Transcript: {len(transcript_segments)} segment(s) ({duration:.1f}s); no visual observations"
            elif scene_descriptions:
                evidence_summary = f"Scenes: {len(scene_descriptions)} observation(s) ({duration:.1f}s); no transcript segments"
            else:
                evidence_summary = f"Title & duration only ({duration:.1f}s); no transcript or scene observations"

            aspect_ratio = exp["target_aspect_ratio"] or "9:16"
            is_short = duration <= 60.0 and aspect_ratio in ("9:16", "1:1")

            parent_status = "unavailable"
            parent_title: Optional[str] = None
            parent_url: Optional[str] = None
            parent_terms: List[str] = []
            parent_entities: List[str] = []
            parent_reason: Optional[str] = None

            if candidate_id and source_duration > duration + 5.0:
                parent_status = "verified"
                parent_reason = (
                    f"Derived from source asset '{media_asset_id}' ({source_duration:.1f}s) "
                    f"at {clip_start:.1f}s-{clip_end:.1f}s."
                )
                # Check if the parent full-length video has a verified YouTube publication URL in DB
                pub_row = conn.execute(
                    """
                    SELECT sp.title, sp.post_url
                    FROM social_publications sp
                    JOIN exports e ON e.id = sp.export_id
                    WHERE e.media_asset_id = ? AND e.id != ? AND sp.platform = 'youtube'
                      AND sp.status = 'published' AND sp.post_url IS NOT NULL
                    ORDER BY sp.published_at DESC LIMIT 1
                    """,
                    (media_asset_id, export_id),
                ).fetchone()
                if pub_row:
                    parent_title = str(pub_row["title"] or "").strip() or project_name
                    parent_url = str(pub_row["post_url"] or "").strip() or None
                else:
                    parent_title = project_name

                if project_name and project_name.lower() not in ("default", "default project", "untitled"):
                    parent_terms.append(project_name)
                # Extract clean topic/creator/game terms from source video filename (e.g. "CARRYMINATI PLAYS GTA VI [id].mp4")
                if source_filename:
                    clean_fname = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", source_filename)
                    clean_fname = re.sub(r"\[[A-Za-z0-9_-]{6,}\]", "", clean_fname)
                    clean_fname = re.sub(r"[_|]+", " ", clean_fname)
                    clean_fname = re.sub(r"\s+", " ", clean_fname).strip(" -")
                    if clean_fname and len(clean_fname) >= 3:
                        if not parent_title or parent_title.lower() in ("default", "default project", "untitled"):
                            parent_title = clean_fname[:100]
                        if clean_fname not in parent_terms:
                            parent_terms.append(clean_fname)
                        for tok in re.findall(r"[A-Za-z0-9\u0980-\u09FF\u0900-\u097F]{3,}", clean_fname):
                            if tok.lower() not in ("plays", "video", "full", "episode", "part", "mp4", "mkv") and tok not in parent_terms:
                                parent_terms.append(tok)
                # Also pull top source-wide character/entity labels so whole-video context enriches Short tags
                all_ent_rows = conn.execute(
                    """
                    SELECT DISTINCT cc.label
                    FROM character_observations co
                    JOIN character_candidates cc ON cc.id = co.candidate_id
                    WHERE co.media_asset_id = ?
                    LIMIT 6
                    """,
                    (media_asset_id,),
                ).fetchall()
                for er in all_ent_rows:
                    lbl = (er["label"] or "").strip()
                    if lbl and lbl not in parent_entities:
                        parent_entities.append(lbl)
            elif source_duration > duration + 5.0:
                parent_status = "unknown"
                parent_reason = "Clip is shorter than source media, but no verified candidate lineage was recorded."

            bundle = ClipEvidenceBundle(
                export_id=export_id,
                project_id=project_id,
                media_asset_id=media_asset_id,
                candidate_id=candidate_id,
                clip_start_time=clip_start,
                clip_end_time=clip_end,
                duration_seconds=duration,
                aspect_ratio=aspect_ratio,
                export_title=exp["title"] or "",
                candidate_title=candidate_title,
                candidate_description=candidate_desc,
                highlight_reason=highlight_reason,
                language=languages[0] if languages else None,
                is_short=is_short,
                project_name=project_name,
                source_media_filename=source_filename or None,
                source_media_duration=source_duration or None,
                parent_relationship_status=parent_status,  # type: ignore[arg-type]
                parent_video_title=parent_title,
                parent_video_url=parent_url,
                parent_topic_terms=parent_terms,
                parent_entities=parent_entities,
                parent_relationship_reason=parent_reason,
                transcript_segments=transcript_segments,
                scene_descriptions=scene_descriptions,
                detected_entities=detected_entities,
                thumbnail_ref=f"/api/v1/media/{media_asset_id}/thumbnail",
                missing_evidence=missing,
                evidence_summary=evidence_summary,
            )
            sp_lang, sp_conf = detect_spoken_language_and_confidence(bundle)
            bundle.spoken_language = sp_lang
            bundle.spoken_language_confidence = sp_conf
            return bundle


class MetadataGenerator:
    """Generates platform-specific metadata via configured AI provider or deterministic fallback."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.Client] = None) -> None:
        self.settings = settings
        self.http_client = http_client
        self._last_tag_details: List[TagCandidateDetail] = []

    def generate_for_platform(
        self,
        *,
        platform: str,
        evidence: ClipEvidenceBundle,
        topic: Optional[str] = None,
        tone: Optional[str] = None,
        audience: Optional[str] = None,
        publishing_context: Optional[str] = None,
        metadata_language: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], List[MetadataVariant], str, Optional[str], Optional[str]]:
        """Return (recommended_dict, alternatives_list, generation_mode, provider_name, model_name)."""
        self._last_tag_details = []
        ai_result = self._try_ollama_generation(
            platform=platform,
            evidence=evidence,
            topic=topic,
            tone=tone,
            audience=audience,
            publishing_context=publishing_context,
        )
        if ai_result is not None:
            rec, alts, model_name = ai_result
            if platform == "youtube":
                # Also compute provenance details for UI explanation without an extra LLM call
                _, self._last_tag_details = rank_youtube_tags(
                    evidence=evidence,
                    title=str(rec.get("title") or ""),
                    transcript=" ".join(s.get("text", "") for s in evidence.transcript_segments[:5]),
                    scenes_text="; ".join(s.get("description", "") for s in evidence.scene_descriptions[:3]),
                    topic=topic,
                    metadata_language=metadata_language or rec.get("default_language") or "en",
                )
            return rec, alts, "ai_model", "ollama", model_name

        rec, alts = self._deterministic_fallback(
            platform=platform,
            evidence=evidence,
            topic=topic,
            tone=tone,
            audience=audience,
            publishing_context=publishing_context,
            metadata_language=metadata_language,
        )
        return rec, alts, "deterministic_fallback", "deterministic", "zezedit-seo-v2"

    def regenerate_single_field(
        self,
        *,
        platform: str,
        field_name: str,
        current_metadata: Dict[str, Any],
        evidence: ClipEvidenceBundle,
        topic: Optional[str] = None,
        tone: Optional[str] = None,
        audience: Optional[str] = None,
        publishing_context: Optional[str] = None,
        metadata_language: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], str]:
        """Regenerate one field while preserving all other user-edited fields."""
        rec, alts, mode, _, _ = self.generate_for_platform(
            platform=platform,
            evidence=evidence,
            topic=topic,
            tone=tone,
            audience=audience,
            publishing_context=publishing_context,
            metadata_language=metadata_language,
        )
        updated = dict(current_metadata)
        # Prefer alternative value if it differs from current so user gets fresh copy
        candidate_val = rec.get(field_name)
        for alt in alts:
            alt_val = alt.metadata.get(field_name)
            if alt_val and alt_val != updated.get(field_name):
                candidate_val = alt_val
                break
        if candidate_val is not None:
            updated[field_name] = candidate_val
        return updated, mode

    def _try_ollama_generation(
        self,
        *,
        platform: str,
        evidence: ClipEvidenceBundle,
        topic: Optional[str],
        tone: Optional[str],
        audience: Optional[str],
        publishing_context: Optional[str],
    ) -> Optional[Tuple[Dict[str, Any], List[MetadataVariant], str]]:
        base_url = (getattr(self.settings, "ollama_base_url", "") or "").rstrip("/")
        model_name = getattr(self.settings, "default_model", "qwen3-vl:4b-instruct")
        timeout = min(8.0, float(getattr(self.settings, "ollama_timeout_seconds", 8.0) or 8.0))
        if not base_url:
            return None

        prompt = self._build_prompt(
            platform=platform,
            evidence=evidence,
            topic=topic,
            tone=tone,
            audience=audience,
            publishing_context=publishing_context,
        )

        client = self.http_client or httpx.Client(timeout=timeout)
        close_client = self.http_client is None
        try:
            res = client.post(
                f"{base_url}/api/generate",
                json={
                    "model": model_name,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            if res.status_code != 200:
                return None
            outer = res.json()
            raw_text = outer.get("response") if isinstance(outer, dict) else None
            if not raw_text:
                return None
            parsed = self._parse_json_safely(raw_text)
            if not isinstance(parsed, dict) or "recommended" not in parsed:
                return None

            rec = self._sanitize_platform_payload(platform, parsed["recommended"], evidence)
            raw_alts = parsed.get("alternatives") or []
            alts: List[MetadataVariant] = []
            style_names = ["Engaging & Conversational", "Curiosity-Driven / Factual", "Direct & Keyword-First"]
            for idx, item in enumerate(raw_alts[:3]):
                if isinstance(item, dict):
                    alt_meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else item
                    alts.append(
                        MetadataVariant(
                            variant_id=f"alt_{idx + 1}",
                            style_label=str(item.get("style_label") or style_names[idx]),
                            metadata=self._sanitize_platform_payload(platform, alt_meta, evidence),
                        )
                    )
            return rec, alts, model_name
        except Exception as exc:
            logger.debug("Ollama metadata generation unavailable (%s); using deterministic fallback.", type(exc).__name__)
            return None
        finally:
            if close_client:
                client.close()

    @staticmethod
    def _parse_json_safely(raw_text: str) -> Optional[Dict[str, Any]]:
        try:
            return json.loads(raw_text)
        except Exception:
            match = re.search(r"\{.*\}", raw_text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except Exception:
                    return None
            return None

    @staticmethod
    def _detect_language(evidence: ClipEvidenceBundle, topic: Optional[str] = None) -> str:
        lang = (evidence.language or "").strip().lower()
        if lang in ("bn", "bengali", "bangla"):
            return "bn"
        if lang in ("hi", "hindi"):
            return "hi"
        if lang in ("en", "english"):
            return "en"
        sample = " ".join(
            [
                evidence.candidate_title or "",
                evidence.export_title or "",
                " ".join(s.get("text", "") for s in evidence.transcript_segments[:3]),
                topic or "",
            ]
        )
        if re.search(r"[\u0980-\u09FF]", sample):
            return "bn"
        if re.search(r"[\u0900-\u097F]", sample):
            return "hi"
        return "en"

    @staticmethod
    def _recommend_youtube_category(evidence: ClipEvidenceBundle, text_corpus: str) -> str:
        low = text_corpus.lower()
        if any(k in low for k in ("gta", "game", "gaming", "gameplay", "stream", "गेम")):
            return "20"  # Gaming
        if any(k in low for k in ("algorithm", "binary search", "tutorial", "explained", "learn", "o(log", "course", "study")):
            return "27"  # Education
        if any(k in low for k in ("software", "ai ", "code", "opencv", "cpu", "demo", "reframing", "solar", "microgrid", "tech")):
            return "28"  # Science & Technology
        if any(k in low for k in ("comedy", "funny", "joke", "बेइज्जती", "मजाक", "laugh", "prank")):
            return "23"  # Comedy
        if any(k in low for k in ("ফুচকা", "food", "challenge", "vlog", "travel", "চ্যালেঞ্জ")):
            return "24"  # Entertainment
        return "22"  # People & Blogs

    def _build_prompt(
        self,
        *,
        platform: str,
        evidence: ClipEvidenceBundle,
        topic: Optional[str],
        tone: Optional[str],
        audience: Optional[str],
        publishing_context: Optional[str],
    ) -> str:
        transcript_text = " ".join(s["text"] for s in evidence.transcript_segments)[:3500]
        scenes_text = "; ".join(s["description"] for s in evidence.scene_descriptions)[:1200]
        lang_code = self._detect_language(evidence, topic)
        is_short = evidence.aspect_ratio == "9:16" or evidence.duration_seconds <= 60.0
        format_label = "YouTube Short (<=60s vertical)" if is_short else f"Long-form YouTube Video ({evidence.duration_seconds:.0f}s)"
        entities_text = ", ".join(evidence.detected_entities) if evidence.detected_entities else "N/A"
        return (
            f"Generate strictly grounded {platform} metadata ({format_label}, language={lang_code}).\n"
            "Rules:\n"
            "- Use ONLY facts present in the clip evidence below. Do NOT invent dialogue, names, stats, links, chapters, or virality promises.\n"
            "- Match the video's spoken language naturally (do NOT prepend English prefixes to Bengali/Hindi titles).\n"
            "- YouTube limits: title <= 100 chars; description <= 5000 UTF-8 bytes; tags comma-separated <= 500 chars (multi-word phrases allowed, no duplicates).\n"
            "- Tags SEO: include 10-18 grounded tags mixing exact clip subjects/scenes AND realistic phrases viewers search for (never use generic spam like 'viral', 'fyp', 'trending').\n"
            "- Hashtags: include 4-5 relevant, discoverable hashtags (e.g., topic + #Shorts / #Reels).\n"
            "- Engagement: write a punchy, curiosity-driven title and an interactive description ending with a viewer discussion question.\n"
            f"Clip Range: {evidence.clip_start_time:.1f}s - {evidence.clip_end_time:.1f}s ({evidence.duration_seconds:.1f}s)\n"
            f"Clip Title: {evidence.candidate_title or evidence.export_title}\n"
            f"Highlight Reason: {evidence.highlight_reason or 'N/A'}\n"
            f"Detected Subjects: {entities_text}\n"
            f"Transcript in Clip: {transcript_text or 'N/A'}\n"
            f"Visual Scenes in Clip: {scenes_text or 'N/A'}\n"
            f"User Topic/Tone/Audience/Context: {topic or ''} | {tone or ''} | {audience or ''} | {publishing_context or ''}\n"
            'Return JSON with keys "recommended" (including title, description, tags, hashtags, category_id, default_language) '
            'and "alternatives" (list of 3 distinct objects with "style_label" and "metadata").'
        )

    def _sanitize_text(self, text: str, evidence: ClipEvidenceBundle) -> str:
        """Strip deceptive virality claims and unverified quote marks."""
        if not text:
            return ""
        # 1. Strip deceptive virality phrases
        cleaned = re.sub(
            r"(?i)\b(guaranteed\s+viral|will\s+go\s+viral|100%\s+proven|unbelievable\s+secret|must\s+watch)\b",
            "",
            text,
        )
        # 2. Sanitize unverified quotes if no transcript or quote not present in transcript
        transcript_corpus = " ".join(s["text"] for s in evidence.transcript_segments).lower()
        def quote_repl(match: re.Match) -> str:
            inner = match.group(1).strip()
            if not transcript_corpus or inner.lower() not in transcript_corpus:
                return inner  # Strip quotation marks
            return match.group(0)

        cleaned = re.sub(r'"([^"]{3,140})"', quote_repl, cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    def _sanitize_platform_payload(
        self,
        platform: str,
        payload: Dict[str, Any],
        evidence: ClipEvidenceBundle,
    ) -> Dict[str, Any]:
        limits = PLATFORM_LIMITS[platform]
        hashtags = normalize_hashtags(payload.get("hashtags"))[: limits["hashtags_recommended_max"]]
        if platform == "youtube":
            raw_title = str(payload.get("title") or evidence.candidate_title or evidence.export_title or "Short Clip").strip()
            title = self._sanitize_text(raw_title, evidence)
            raw_desc = str(payload.get("description") or "").strip()
            desc = self._sanitize_text(raw_desc, evidence)
            if not desc:
                desc = build_youtube_description(
                    evidence=evidence,
                    title=title,
                    transcript=" ".join(s.get("text", "") for s in evidence.transcript_segments)[:420],
                    scenes_text="; ".join(s.get("description", "") for s in evidence.scene_descriptions)[:240],
                    topic=None,
                    publishing_context=None,
                    hashtags=hashtags,
                    metadata_language=self._detect_language(evidence),
                )
            raw_pinned = str(payload.get("pinned_comment_suggestion") or "").strip()
            pinned = self._sanitize_text(raw_pinned, evidence)

            raw_tags = payload.get("tags") or []
            tags_list = normalize_youtube_tags(raw_tags)
            # Enforce combined serialized tags length <= 500 characters (accounting for commas & quotes)
            sanitized_tags: List[str] = []
            for cleaned_tag in tags_list:
                candidate = [*sanitized_tags, cleaned_tag]
                if compute_youtube_tags_serialized_length(candidate) <= 500:
                    sanitized_tags.append(cleaned_tag)
                else:
                    break

            # Enforce UTF-8 byte limit <= 5000 for description
            desc_encoded = desc.encode("utf-8")
            if len(desc_encoded) > limits["description_max"]:
                desc = desc_encoded[: limits["description_max"]].decode("utf-8", errors="ignore").rstrip()

            out: Dict[str, Any] = {
                "title": title[: limits["title_max"]],
                "description": desc,
                "hashtags": hashtags or ["#Shorts"],
                "tags": sanitized_tags or ["Shorts"],
                "pinned_comment_suggestion": pinned[: limits["pinned_comment_max"]],
                "thumbnail_ref": evidence.thumbnail_ref,
            }
            if payload.get("category_id"):
                out["category_id"] = str(payload["category_id"])
            if payload.get("default_language"):
                out["default_language"] = str(payload["default_language"])
            return out
        if platform == "instagram":
            raw_caption = str(payload.get("caption") or evidence.candidate_title or evidence.export_title or "New Reel").strip()
            caption = self._sanitize_text(raw_caption, evidence)
            raw_acc = str(payload.get("accessibility_description") or "").strip()
            acc = self._sanitize_text(raw_acc, evidence)
            return {
                "caption": caption[: limits["caption_max"]],
                "hashtags": hashtags or ["#Reels"],
                "accessibility_description": acc[: limits["accessibility_max"]],
                "cover_frame_ref": evidence.thumbnail_ref,
            }
        raw_desc = str(payload.get("description") or payload.get("caption") or evidence.candidate_title or evidence.export_title or "New Reel").strip()
        desc = self._sanitize_text(raw_desc, evidence)
        return {
            "description": desc[: limits["description_max"]],
            "hashtags": hashtags or ["#Reels"],
            "cover_frame_ref": evidence.thumbnail_ref,
        }

    @staticmethod
    def _truncate_utf8(text: str, max_bytes: int) -> str:
        raw = text.encode("utf-8")
        if len(raw) <= max_bytes:
            return text
        return raw[:max_bytes].decode("utf-8", errors="ignore").rstrip()

    @staticmethod
    def _clean_title_candidate(text: str, max_len: int = 100) -> str:
        cleaned = re.sub(r"\s+", " ", text or "").strip(" -:|,")
        if len(cleaned) <= max_len:
            return cleaned
        cut = cleaned[: max_len - 1].rsplit(" ", 1)[0].strip()
        return (cut or cleaned[: max_len - 1]).rstrip(".,;:") + "…"

    def _deterministic_fallback(
        self,
        *,
        platform: str,
        evidence: ClipEvidenceBundle,
        topic: Optional[str],
        tone: Optional[str],
        audience: Optional[str],
        publishing_context: Optional[str],
        metadata_language: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], List[MetadataVariant]]:
        base_title = (evidence.candidate_title or evidence.export_title or "Clip Highlight").strip()
        export_title = (evidence.export_title or "").strip()
        transcript_snippet = " ".join(s["text"] for s in evidence.transcript_segments[:5]).strip()
        first_transcript_line = (evidence.transcript_segments[0]["text"].strip() if evidence.transcript_segments else "")
        scene_snippet = "; ".join(s["description"] for s in evidence.scene_descriptions[:3]).strip()
        lang_code = (metadata_language or "").strip().lower() or self._detect_language(evidence, topic)
        if lang_code not in ("en", "bn", "hi"):
            lang_code = "en"
        is_short = evidence.aspect_ratio == "9:16" or evidence.duration_seconds <= 60.0

        summary_parts: List[str] = []
        if evidence.candidate_description:
            summary_parts.append(evidence.candidate_description.strip())
        if transcript_snippet:
            summary_parts.append(transcript_snippet[:420])
        if scene_snippet and not (evidence.candidate_description and scene_snippet[:40].lower() in evidence.candidate_description.lower()):
            summary_parts.append(scene_snippet[:240])
        if not summary_parts:
            summary_parts.append(f"{base_title} ({evidence.duration_seconds:.0f}s)")

        if topic:
            summary_parts.append(f"Topic: {topic.strip()}")
        if publishing_context:
            summary_parts.append(publishing_context.strip())

        summary_body = "\n\n".join(dict.fromkeys(p for p in summary_parts if p)).strip()
        keywords = self._extract_grounded_keywords(
            title=f"{base_title} {export_title}",
            transcript=transcript_snippet,
            scenes=scene_snippet,
            topic=topic,
            lang_code=lang_code,
        )

        if platform == "youtube":
            combined_title = base_title if not export_title or export_title.lower() == base_title.lower() else f"{base_title} {export_title}".strip()
            yt_hashtags = build_youtube_hashtags(
                evidence=evidence,
                title=combined_title,
                transcript=transcript_snippet,
                topic=topic,
                metadata_language=lang_code,
            )
            yt_tags, tag_details = rank_youtube_tags(
                evidence=evidence,
                title=combined_title,
                transcript=transcript_snippet,
                scenes_text=scene_snippet,
                topic=topic,
                metadata_language=lang_code,
            )
            self._last_tag_details = tag_details

            cat_id = self._recommend_youtube_category(
                evidence, f"{base_title} {export_title} {transcript_snippet} {scene_snippet}"
            )
            desc_text = build_youtube_description(
                evidence=evidence,
                title=base_title,
                transcript=transcript_snippet,
                scenes_text=scene_snippet,
                topic=topic,
                publishing_context=publishing_context,
                hashtags=yt_hashtags,
                metadata_language=lang_code,
            )
            title_variants = build_youtube_title_variants(
                evidence=evidence,
                base_title=base_title,
                transcript=transcript_snippet,
                scenes_text=scene_snippet,
                topic=topic,
            )
            rec_title = self._clean_title_candidate(title_variants[0]["title"], 100)

            pinned_comment = {
                "bn": f"এই {int(round(evidence.duration_seconds))} সেকেন্ডের ক্লিপের কোন মুহূর্তটি আপনার সবচেয়ে ভালো লেগেছে? কমেন্টে জানান।",
                "hi": f"इस {int(round(evidence.duration_seconds))} सेकंड की क्लिप का कौन-सा हिस्सा आपको सबसे अच्छा लगा? कमेंट में बताएं।",
                "en": f"What stood out most in this {int(round(evidence.duration_seconds))}s clip? Share your thoughts below.",
            }[lang_code]
            rec = {
                "title": rec_title,
                "description": desc_text,
                "hashtags": yt_hashtags,
                "tags": yt_tags,
                "recommended_category_id": cat_id,
                "default_language": lang_code,
                "pinned_comment_suggestion": pinned_comment,
                "thumbnail_ref": evidence.thumbnail_ref,
            }
            alts: List[MetadataVariant] = []
            for idx, tv in enumerate(title_variants[1:], start=1):
                alts.append(
                    MetadataVariant(
                        variant_id=f"alt_{idx}",
                        style_label=tv["style_label"],
                        distinction_note=tv["distinction_note"],
                        metadata={**rec, "title": self._clean_title_candidate(tv["title"], 100)},
                    )
                )
            if len(alts) < 3:
                alts.append(
                    MetadataVariant(
                        variant_id="alt_3",
                        style_label="Direct & Keyword-First",
                        distinction_note="Includes exact clip duration for quick viewer context.",
                        metadata={
                            **rec,
                            "title": self._clean_title_candidate(
                                f"{base_title} ({int(round(evidence.duration_seconds))}s)", 100
                            ),
                        },
                    )
                )
            return rec, alts

        if platform == "instagram":
            ig_hashtags = normalize_hashtags(["Reels", *keywords])[:5]
            rec = {
                "caption": f"{base_title}\n\n{summary_body}\n\n{' '.join(ig_hashtags)}"[:2200],
                "hashtags": ig_hashtags,
                "accessibility_description": scene_snippet[:300] if scene_snippet else f"Vertical video clip: {base_title[:120]}",
                "cover_frame_ref": evidence.thumbnail_ref,
            }
            alt1 = MetadataVariant(
                variant_id="alt_1",
                style_label="Direct & Visual",
                metadata={
                    **rec,
                    "caption": f"Watch closely: {base_title}\n\n{scene_snippet or summary_body}\n\n{' '.join(ig_hashtags)}"[:2200],
                },
            )
            alt2 = MetadataVariant(
                variant_id="alt_2",
                style_label="Story Hook",
                metadata={
                    **rec,
                    "caption": f"Here is the story: {base_title}\n\n{summary_body}\n\n{' '.join(ig_hashtags)}"[:2200],
                },
            )
            alt3 = MetadataVariant(
                variant_id="alt_3",
                style_label="Direct & Keyword-First",
                metadata={
                    **rec,
                    "caption": f"{keywords[0].title() if keywords else 'Reel'}: {base_title}\n\n{summary_body}\n\n{' '.join(ig_hashtags)}"[:2200],
                },
            )
            return rec, [alt1, alt2, alt3]

        # Facebook Reels
        fb_hashtags = normalize_hashtags(["Reels", *keywords])[:3]
        rec = {
            "description": f"{base_title} — {summary_body}\n\n{' '.join(fb_hashtags)}"[:63206],
            "hashtags": fb_hashtags,
            "cover_frame_ref": evidence.thumbnail_ref,
        }
        alt1 = MetadataVariant(
            variant_id="alt_1",
            style_label="Factual Highlight",
            metadata={
                **rec,
                "description": f"Clip highlight: {base_title}\n\n{summary_body}\n\n{' '.join(fb_hashtags)}"[:63206],
            },
        )
        alt2 = MetadataVariant(
            variant_id="alt_2",
            style_label="Direct Headline",
            metadata={
                **rec,
                "description": f"{keywords[0].title() if keywords else 'Reel'}: {base_title}\n\n{summary_body}\n\n{' '.join(fb_hashtags)}"[:63206],
            },
        )
        alt3 = MetadataVariant(
            variant_id="alt_3",
            style_label="Key Moments Breakdown",
            metadata={
                **rec,
                "description": f"{base_title}\n\nKey moment breakdown ({evidence.duration_seconds:.0f}s):\n{summary_body}\n\n{' '.join(fb_hashtags)}"[:63206],
            },
        )
        return rec, [alt1, alt2, alt3]

    @staticmethod
    def _extract_grounded_keywords(
        title: str,
        transcript: str,
        topic: Optional[str] = None,
        *,
        scenes: str = "",
        lang_code: str = "en",
    ) -> List[str]:
        stop = {
            "the", "and", "for", "with", "that", "this", "from", "your", "into", "here",
            "about", "have", "will", "what", "when", "where", "clip", "short", "video",
            "are", "was", "were", "been", "they", "them", "then", "than", "each", "more",
            "how", "why", "who", "you", "our", "can", "just", "only", "also", "very",
            # Bengali stopwords
            "এবং", "একটি", "এই", "যে", "করে", "করা", "হয়", "থেকে", "জন্য", "আমি", "আমরা", "আজ", "কে",
            # Hindi stopwords
            "और", "एक", "इस", "यह", "वह", "के", "की", "को", "में", "से", "पर", "है", "हैं", "था", "हम", "मैं", "अब",
        }
        corpus = f"{topic or ''} {title} {transcript} {scenes}"
        # Extract Unicode words (supports Latin, Bengali \u0980-\u09FF, Devanagari \u0900-\u097F + combining marks)
        raw_tokens = re.findall(r"[A-Za-z0-9\u0980-\u09FF\u0900-\u097F]+", corpus)
        filtered_tokens: List[str] = []
        for w in raw_tokens:
            if w.isdigit() or len(w) < 2:
                continue
            if w.isascii() and len(w) < 3:
                continue
            if w.lower() in stop:
                continue
            filtered_tokens.append(w)

        seen: set[str] = set()
        out: List[str] = []

        # Prioritize meaningful 2-word phrases from title/topic first
        title_tokens = [
            w for w in re.findall(r"[A-Za-z0-9\u0980-\u09FF\u0900-\u097F]+", f"{topic or ''} {title}")
            if not w.isdigit() and len(w) >= 2 and w.lower() not in stop
        ]
        for i in range(len(title_tokens) - 1):
            bigram = f"{title_tokens[i]} {title_tokens[i + 1]}"
            low = bigram.lower()
            if low not in seen:
                seen.add(low)
                out.append(bigram)
                if len(out) >= 4:
                    break

        # Add high-signal single keywords
        for w in filtered_tokens:
            low = w.lower()
            if low in seen:
                continue
            seen.add(low)
            out.append(w)
            if len(out) >= 12:
                break
        return out
