"""Non-blocking Ollama health, dynamic model inventory, and tag synchronization client."""

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.db.connection import sqlite_session
from app.integrations.base import ProviderHealth
from app.schemas.core import OllamaInventoryResponse, OllamaModelDetail

logger = logging.getLogger("zezedit.ollama")


class OllamaProvider:
    """Authoritative Ollama HTTP client managing `/api/tags` inventory and persistent caching."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        timeout_seconds: float = 2.0,
        db_path: Optional[Path] = None,
    ) -> None:
        self.base_url = (base_url or "http://127.0.0.1:11434").rstrip("/")
        self.timeout_seconds = max(0.5, float(timeout_seconds))
        self.db_path = db_path

    async def probe_health(self) -> ProviderHealth:
        """Backwards-compatible health probe querying live inventory."""
        inv = await self.sync_inventory()
        return ProviderHealth(
            provider_name="ollama",
            reachable=inv.reachable,
            base_url=self.base_url,
            models=inv.model_names,
            details=inv.details or f"Detected {len(inv.model_names)} installed model(s).",
        )

    async def sync_inventory(self, force_refresh: bool = False) -> OllamaInventoryResponse:
        """Live model synchronization from Ollama GET /api/tags with strict 2.0s timeout."""
        tags_url = f"{self.base_url}/api/tags"
        t0 = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(tags_url)

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

            if response.status_code != 200:
                logger.warning(
                    "Ollama GET /api/tags returned HTTP %d: %s",
                    response.status_code,
                    response.text[:200],
                )
                cached = self.get_cached_inventory()
                return OllamaInventoryResponse(
                    status="invalid_response",
                    reachable=False,
                    source="cached" if cached.models else "none",
                    is_stale=True,
                    latency_ms=latency_ms,
                    models=cached.models,
                    model_names=cached.model_names,
                    last_synced_at=cached.last_synced_at,
                    cache_age_seconds=cached.cache_age_seconds,
                    details=f"Ollama returned non-200 status ({response.status_code}); served from cache.",
                )

            try:
                payload = response.json()
            except Exception as json_err:
                logger.warning("Ollama GET /api/tags returned malformed JSON: %s", json_err)
                cached = self.get_cached_inventory()
                return OllamaInventoryResponse(
                    status="invalid_response",
                    reachable=False,
                    source="cached" if cached.models else "none",
                    is_stale=True,
                    latency_ms=latency_ms,
                    models=cached.models,
                    model_names=cached.model_names,
                    last_synced_at=cached.last_synced_at,
                    cache_age_seconds=cached.cache_age_seconds,
                    details=f"Ollama returned invalid JSON; served from cache ({json_err}).",
                )

            raw_models = payload.get("models", [])
            now_iso = datetime.now(timezone.utc).isoformat()
            model_details: List[OllamaModelDetail] = []
            model_names: List[str] = []

            for item in raw_models:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                if not name:
                    continue

                details_obj = item.get("details") or {}
                tag = "latest"
                if ":" in name:
                    tag = name.split(":", 1)[1]

                detail = OllamaModelDetail(
                    name=name,
                    tag=tag,
                    size_bytes=int(item.get("size") or 0),
                    digest=item.get("digest"),
                    modified_at=item.get("modified_at"),
                    family=details_obj.get("family"),
                    parameter_size=details_obj.get("parameter_size"),
                    quantization_level=details_obj.get("quantization_level"),
                )
                model_details.append(detail)
                model_names.append(name)

            # Persist live snapshot to database if db_path is provided
            if self.db_path and self.db_path.exists():
                self._persist_cached_inventory(model_details, now_iso)

            return OllamaInventoryResponse(
                status="connected",
                reachable=True,
                source="live",
                is_stale=False,
                latency_ms=latency_ms,
                models=model_details,
                model_names=model_names,
                last_synced_at=now_iso,
                cache_age_seconds=0.0,
                details=f"Live synchronization successful ({len(model_details)} models available).",
            )

        except httpx.TimeoutException:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            logger.info("Ollama GET /api/tags timed out after %.2fs", self.timeout_seconds)
            cached = self.get_cached_inventory()
            return OllamaInventoryResponse(
                status="timeout",
                reachable=False,
                source="cached" if cached.models else "none",
                is_stale=True,
                latency_ms=latency_ms,
                models=cached.models,
                model_names=cached.model_names,
                last_synced_at=cached.last_synced_at,
                cache_age_seconds=cached.cache_age_seconds,
                details=f"Ollama request timed out after {self.timeout_seconds:.1f}s; serving cached inventory.",
            )

        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            logger.info("Ollama unreachable at %s: %s", self.base_url, exc)
            cached = self.get_cached_inventory()
            return OllamaInventoryResponse(
                status="daemon_unavailable",
                reachable=False,
                source="cached" if cached.models else "none",
                is_stale=True,
                latency_ms=latency_ms,
                models=cached.models,
                model_names=cached.model_names,
                last_synced_at=cached.last_synced_at,
                cache_age_seconds=cached.cache_age_seconds,
                details=f"Ollama daemon unreachable at {self.base_url}; serving cached inventory.",
            )

    def get_cached_inventory(self) -> OllamaInventoryResponse:
        """Fetch previously persisted inventory from SQLite without network calls."""
        if not self.db_path or not self.db_path.exists():
            return OllamaInventoryResponse(
                status="daemon_unavailable",
                reachable=False,
                source="none",
                is_stale=True,
                models=[],
                model_names=[],
                details="No database connection available for cached model inventory.",
            )

        try:
            with sqlite_session(self.db_path) as conn:
                rows = conn.execute(
                    """
                    SELECT model_name, tag, size_bytes, digest, family, parameter_size,
                           quantization_level, modified_at, synced_at, details_json
                    FROM ollama_model_inventory
                    ORDER BY model_name ASC
                    """
                ).fetchall()

                if not rows:
                    return OllamaInventoryResponse(
                        status="daemon_unavailable",
                        reachable=False,
                        source="none",
                        is_stale=True,
                        models=[],
                        model_names=[],
                        details="No cached Ollama models in database.",
                    )

                models: List[OllamaModelDetail] = []
                model_names: List[str] = []
                newest_sync = ""

                for r in rows:
                    name = str(r["model_name"])
                    models.append(
                        OllamaModelDetail(
                            name=name,
                            tag=str(r["tag"] or "latest"),
                            size_bytes=int(r["size_bytes"] or 0),
                            digest=r["digest"],
                            modified_at=r["modified_at"],
                            family=r["family"],
                            parameter_size=r["parameter_size"],
                            quantization_level=r["quantization_level"],
                        )
                    )
                    model_names.append(name)
                    if not newest_sync or str(r["synced_at"]) > newest_sync:
                        newest_sync = str(r["synced_at"])

                age_seconds = None
                if newest_sync:
                    try:
                        sync_dt = datetime.fromisoformat(newest_sync)
                        age_seconds = max(0.0, (datetime.now(timezone.utc) - sync_dt).total_seconds())
                    except Exception:
                        pass

                return OllamaInventoryResponse(
                    status="daemon_unavailable",
                    reachable=False,
                    source="cached",
                    is_stale=True,
                    models=models,
                    model_names=model_names,
                    last_synced_at=newest_sync or None,
                    cache_age_seconds=round(age_seconds, 1) if age_seconds is not None else None,
                    details=f"Loaded {len(models)} model(s) from persistent cache.",
                )
        except Exception as exc:
            logger.warning("Failed to read cached model inventory: %s", exc)
            return OllamaInventoryResponse(
                status="daemon_unavailable",
                reachable=False,
                source="none",
                is_stale=True,
                models=[],
                model_names=[],
                details=f"Failed to read cached inventory: {exc}",
            )

    def _persist_cached_inventory(self, models: List[OllamaModelDetail], synced_at: str) -> None:
        """Atomically persist live inventory into ollama_model_inventory."""
        if not self.db_path or not self.db_path.exists():
            return

        try:
            with sqlite_session(self.db_path) as conn:
                conn.execute("DELETE FROM ollama_model_inventory")
                for m in models:
                    item_id = f"mdl_{m.name}"
                    conn.execute(
                        """
                        INSERT INTO ollama_model_inventory (
                            id, model_name, tag, size_bytes, digest, family,
                            parameter_size, quantization_level, modified_at, synced_at, details_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            item_id,
                            m.name,
                            m.tag,
                            m.size_bytes,
                            m.digest,
                            m.family,
                            m.parameter_size,
                            m.quantization_level,
                            m.modified_at,
                            synced_at,
                            json.dumps(m.model_dump()),
                        ),
                    )
        except Exception as exc:
            logger.warning("Failed to persist live model inventory to database: %s", exc)

    async def check_model_availability(self, model_name: str) -> Dict[str, Any]:
        """Check if model_name exists in live or cached inventory."""
        target = model_name.strip()
        inv = await self.sync_inventory()

        # Check exact or with :latest
        direct_match = target in inv.model_names
        colon_match = f"{target}:latest" in inv.model_names or target.split(":")[0] in [m.split(":")[0] for m in inv.model_names]

        available = direct_match or colon_match
        matched_item = next(
            (m for m in inv.models if m.name == target or m.name == f"{target}:latest"),
            None,
        )

        return {
            "model_name": target,
            "available": available,
            "source": inv.source,
            "is_stale": inv.is_stale,
            "ollama_status": inv.status,
            "model_detail": matched_item.model_dump() if matched_item else None,
            "available_models": inv.model_names,
        }
