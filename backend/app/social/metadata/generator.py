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
from app.social.metadata.schemas import ClipEvidenceBundle, MetadataVariant
from app.social.metadata.validators import PLATFORM_LIMITS, normalize_hashtags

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

            return ClipEvidenceBundle(
                export_id=export_id,
                project_id=project_id,
                media_asset_id=media_asset_id,
                candidate_id=candidate_id,
                clip_start_time=clip_start,
                clip_end_time=clip_end,
                duration_seconds=duration,
                aspect_ratio=exp["target_aspect_ratio"] or "9:16",
                export_title=exp["title"] or "",
                candidate_title=candidate_title,
                candidate_description=candidate_desc,
                highlight_reason=highlight_reason,
                language=languages[0] if languages else None,
                transcript_segments=transcript_segments,
                scene_descriptions=scene_descriptions,
                detected_entities=detected_entities,
                thumbnail_ref=f"/api/v1/media/{media_asset_id}/thumbnail",
                missing_evidence=missing,
            )


class MetadataGenerator:
    """Generates platform-specific metadata via configured AI provider or deterministic fallback."""

    def __init__(self, settings: Settings, http_client: Optional[httpx.Client] = None) -> None:
        self.settings = settings
        self.http_client = http_client

    def generate_for_platform(
        self,
        *,
        platform: str,
        evidence: ClipEvidenceBundle,
        topic: Optional[str] = None,
        tone: Optional[str] = None,
        audience: Optional[str] = None,
        publishing_context: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], List[MetadataVariant], str, Optional[str], Optional[str]]:
        """Return (recommended_dict, alternatives_list, generation_mode, provider_name, model_name)."""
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
            return rec, alts, "ai_model", "ollama", model_name

        rec, alts = self._deterministic_fallback(
            platform=platform,
            evidence=evidence,
            topic=topic,
            tone=tone,
            audience=audience,
            publishing_context=publishing_context,
        )
        return rec, alts, "deterministic_fallback", "deterministic", "zezedit-grounded-v1"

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
    ) -> Tuple[Dict[str, Any], str]:
        """Regenerate one field while preserving all other user-edited fields."""
        rec, alts, mode, _, _ = self.generate_for_platform(
            platform=platform,
            evidence=evidence,
            topic=topic,
            tone=tone,
            audience=audience,
            publishing_context=publishing_context,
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
        timeout = float(getattr(self.settings, "ollama_timeout_seconds", 8.0) or 8.0)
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
        transcript_text = " ".join(s["text"] for s in evidence.transcript_segments)[:1200]
        scenes_text = "; ".join(s["description"] for s in evidence.scene_descriptions)[:600]
        return (
            f"Generate strictly grounded social video metadata for {platform}.\n"
            "Rules: Use ONLY facts present in the clip evidence below. Do NOT invent dialogue, names, stats, or virality promises.\n"
            f"Clip Range: {evidence.clip_start_time:.1f}s - {evidence.clip_end_time:.1f}s ({evidence.duration_seconds:.1f}s)\n"
            f"Clip Title: {evidence.candidate_title or evidence.export_title}\n"
            f"Transcript in Clip: {transcript_text or 'N/A'}\n"
            f"Visual Scenes in Clip: {scenes_text or 'N/A'}\n"
            f"User Topic/Tone/Audience: {topic or ''} | {tone or ''} | {audience or ''} | {publishing_context or ''}\n"
            'Return JSON with keys "recommended" and "alternatives" (list of 2 objects with "style_label" and "metadata").'
        )

    def _sanitize_platform_payload(
        self,
        platform: str,
        payload: Dict[str, Any],
        evidence: ClipEvidenceBundle,
    ) -> Dict[str, Any]:
        limits = PLATFORM_LIMITS[platform]
        hashtags = normalize_hashtags(payload.get("hashtags"))[: limits["hashtags_recommended_max"]]
        if platform == "youtube":
            title = str(payload.get("title") or evidence.candidate_title or evidence.export_title or "Short Clip").strip()
            return {
                "title": title[: limits["title_max"]],
                "description": str(payload.get("description") or "").strip()[: limits["description_max"]],
                "hashtags": hashtags or ["#Shorts"],
                "tags": [str(t).strip() for t in (payload.get("tags") or []) if str(t).strip()][:10],
                "pinned_comment_suggestion": str(payload.get("pinned_comment_suggestion") or "").strip()[:300],
                "thumbnail_ref": evidence.thumbnail_ref,
            }
        if platform == "instagram":
            caption = str(payload.get("caption") or evidence.candidate_title or evidence.export_title or "New Reel").strip()
            return {
                "caption": caption[: limits["caption_max"]],
                "hashtags": hashtags or ["#Reels"],
                "accessibility_description": str(payload.get("accessibility_description") or "").strip()[:400],
                "cover_frame_ref": evidence.thumbnail_ref,
            }
        desc = str(payload.get("description") or payload.get("caption") or evidence.candidate_title or evidence.export_title or "New Reel").strip()
        return {
            "description": desc[: limits["description_max"]],
            "hashtags": hashtags or ["#Reels"],
            "cover_frame_ref": evidence.thumbnail_ref,
        }

    def _deterministic_fallback(
        self,
        *,
        platform: str,
        evidence: ClipEvidenceBundle,
        topic: Optional[str],
        tone: Optional[str],
        audience: Optional[str],
        publishing_context: Optional[str],
    ) -> Tuple[Dict[str, Any], List[MetadataVariant]]:
        base_title = (evidence.candidate_title or evidence.export_title or "Clip Highlight").strip()
        transcript_snippet = " ".join(s["text"] for s in evidence.transcript_segments[:3]).strip()
        scene_snippet = "; ".join(s["description"] for s in evidence.scene_descriptions[:2]).strip()

        summary_parts: List[str] = []
        if evidence.candidate_description:
            summary_parts.append(evidence.candidate_description.strip())
        elif transcript_snippet:
            summary_parts.append(f'Clip excerpt: "{transcript_snippet[:220]}"')
        elif scene_snippet:
            summary_parts.append(f"Visual summary: {scene_snippet[:220]}")
        else:
            summary_parts.append(f"Featured clip from {base_title}.")

        if topic:
            summary_parts.append(f"Topic: {topic.strip()}.")
        if publishing_context:
            summary_parts.append(publishing_context.strip())

        summary_body = " ".join(summary_parts).strip()
        keywords = self._extract_grounded_keywords(base_title, transcript_snippet, topic)

        if platform == "youtube":
            yt_hashtags = normalize_hashtags(["Shorts", *keywords])[:5]
            rec = {
                "title": base_title[:100],
                "description": f"{summary_body}\n\n{' '.join(yt_hashtags)}".strip()[:5000],
                "hashtags": yt_hashtags,
                "tags": keywords[:8],
                "pinned_comment_suggestion": (
                    f"What did you notice first in this {int(round(evidence.duration_seconds))}s clip? Share below."
                ),
                "thumbnail_ref": evidence.thumbnail_ref,
            }
            alt1 = MetadataVariant(
                variant_id="alt_1",
                style_label="Engaging & Conversational",
                metadata={
                    **rec,
                    "title": f"{base_title[:84]} — Quick Breakdown"[:100],
                    "description": f"Let's look at {base_title}.\n\n{summary_body}\n\n{' '.join(yt_hashtags)}"[:5000],
                },
            )
            alt2 = MetadataVariant(
                variant_id="alt_2",
                style_label="Curiosity-Driven / Factual",
                metadata={
                    **rec,
                    "title": f"Inside this moment: {base_title[:75]}"[:100],
                    "description": f"Key moment ({evidence.clip_start_time:.0f}s–{evidence.clip_end_time:.0f}s): {summary_body}\n\n{' '.join(yt_hashtags)}"[:5000],
                },
            )
            alt3 = MetadataVariant(
                variant_id="alt_3",
                style_label="Direct & Keyword-First",
                metadata={
                    **rec,
                    "title": f"{keywords[0].title() if keywords else 'Guide'}: {base_title[:80]}"[:100],
                    "description": f"{summary_body}\n\n{' '.join(yt_hashtags)}"[:5000],
                },
            )
            return rec, [alt1, alt2, alt3]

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
                style_label="Engaging & Conversational",
                metadata={
                    **rec,
                    "caption": f"{base_title} — thoughts?\n\n{summary_body}\n\n{' '.join(ig_hashtags)}"[:2200],
                },
            )
            alt2 = MetadataVariant(
                variant_id="alt_2",
                style_label="Curiosity-Driven / Factual",
                metadata={
                    **rec,
                    "caption": f"Watch closely: {base_title}\n\n{summary_body}\n\n{' '.join(ig_hashtags)}"[:2200],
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
            style_label="Engaging & Conversational",
            metadata={
                **rec,
                "description": f"{base_title}\n\n{summary_body}\n\nWhat do you think? {' '.join(fb_hashtags)}"[:63206],
            },
        )
        alt2 = MetadataVariant(
            variant_id="alt_2",
            style_label="Curiosity-Driven / Factual",
            metadata={
                **rec,
                "description": f"Clip highlight: {base_title}\n\n{summary_body}\n\n{' '.join(fb_hashtags)}"[:63206],
            },
        )
        alt3 = MetadataVariant(
            variant_id="alt_3",
            style_label="Direct & Keyword-First",
            metadata={
                **rec,
                "description": f"{keywords[0].title() if keywords else 'Reel'}: {base_title}\n\n{summary_body}\n\n{' '.join(fb_hashtags)}"[:63206],
            },
        )
        return rec, [alt1, alt2, alt3]

    @staticmethod
    def _extract_grounded_keywords(title: str, transcript: str, topic: Optional[str]) -> List[str]:
        stop = {
            "the", "and", "for", "with", "that", "this", "from", "your", "into",
            "about", "have", "will", "what", "when", "where", "clip", "short", "video",
        }
        words = re.findall(r"[A-Za-z][A-Za-z0-9]{2,20}", f"{topic or ''} {title} {transcript}")
        seen = set()
        out: List[str] = []
        for w in words:
            low = w.lower()
            if low in stop or low in seen:
                continue
            seen.add(low)
            out.append(w)
            if len(out) >= 6:
                break
        return out
