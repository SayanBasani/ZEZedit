"""AI Provider Management, Model Inventory & Asynchronous Pull endpoints (Module J / P2.8)."""

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings
from app.core.storage import StorageLayout
from app.integrations.ollama import OllamaProvider
from app.schemas.core import (
    AIProviderCapability,
    AIProviderDTO,
    AIProviderTestRequest,
    AIProviderTestResponse,
    AIProviderUpdateRequest,
    ModelPullProgress,
    ModelPullRequest,
    OllamaInventoryResponse,
)
from app.services.model_pull_service import ModelPullService
from app.services.settings_service import SettingsService

logger = logging.getLogger("zezedit.ai_providers")

router = APIRouter(prefix="/ai-providers", tags=["ai-providers"])


def get_settings_service(request: Request) -> SettingsService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return SettingsService(settings=settings, db_path=layout.db_file)


def get_ollama_provider(request: Request) -> OllamaProvider:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return OllamaProvider(
        base_url=settings.ollama_base_url,
        timeout_seconds=2.0,
        db_path=layout.db_file,
    )


def get_model_pull_service(request: Request) -> ModelPullService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout: StorageLayout = getattr(request.app.state, "storage", None) or StorageLayout.from_root(
        settings.storage_root
    )
    return ModelPullService.get_instance(settings=settings, db_path=layout.db_file)


@router.get("", response_model=List[AIProviderDTO])
async def list_ai_providers(
    request: Request,
    settings_svc: SettingsService = Depends(get_settings_service),
    ollama_provider: OllamaProvider = Depends(get_ollama_provider),
) -> List[AIProviderDTO]:
    """List all configured local and heuristic AI providers and their model status."""
    settings = settings_svc.get_settings()
    app_settings: Settings = getattr(request.app.state, "settings", None) or get_settings()

    ollama_url = settings.ai_provider_config.get("ollama_base_url", app_settings.ollama_base_url)
    active_vision_model = settings.model_preferences.get("default_vision_model", app_settings.default_model)

    # 1. Ollama Provider with strict 2.0s inventory synchronization
    ollama_inv = await ollama_provider.sync_inventory()
    
    # Determine exact Ollama connection state, fallback behavior, and processing path
    if not ollama_inv.reachable:
        if ollama_inv.status == "timeout":
            conn_state = "request_failed"
            fallback_reason = f"Ollama request timed out after {ollama_provider.timeout_seconds:.1f}s; heuristic fallback active."
        else:
            conn_state = "daemon_unavailable"
            fallback_reason = f"Ollama daemon unreachable at {ollama_url}; heuristic fallback active."
        ollama_status = "offline"
        fallback_active = True
        actual_path = "deterministic_v2 (CPU)"
    else:
        # Reachable: check if active model is installed
        model_installed = any(
            active_vision_model.lower() == m.lower() or active_vision_model.lower().split(":")[0] == m.lower().split(":")[0]
            for m in ollama_inv.model_names
        )
        if model_installed:
            conn_state = "connected"
            ollama_status = "ready"
            fallback_active = False
            fallback_reason = None
            actual_path = f"ollama/{active_vision_model}"
        else:
            conn_state = "model_unavailable"
            ollama_status = "degraded"
            fallback_active = True
            fallback_reason = f"Configured model '{active_vision_model}' is not installed in Ollama; heuristic fallback active."
            actual_path = "deterministic_v2 (CPU)"

    ollama_caps = [
        AIProviderCapability(task="visual_understanding", supported=True, description="Multimodal vision frame analysis"),
        AIProviderCapability(task="text_reasoning", supported=True, description="Candidate hook and rationale scoring"),
        AIProviderCapability(task="structured_json", supported=True, description="Strict JSON schema extraction"),
    ]

    ollama_dto = AIProviderDTO(
        id="ollama",
        name="Ollama Local Inference",
        provider_type="local_llm",
        status=ollama_status,
        is_local=True,
        base_url=ollama_url,
        active_model=active_vision_model,
        available_models=ollama_inv.model_names,
        capabilities=ollama_caps,
        latency_ms=ollama_inv.latency_ms,
        last_health_check=ollama_inv.last_synced_at or datetime.now(timezone.utc).isoformat(),
        details=ollama_inv.details,
        connection_state=conn_state,
        fallback_active=fallback_active,
        fallback_reason=fallback_reason,
        actual_processing_path=actual_path,
    )

    # 2. Faster-Whisper Provider
    try:
        import faster_whisper
        whisper_status = "ready"
        whisper_details = f"faster-whisper v{getattr(faster_whisper, '__version__', 'ready')} on CPU (int8)"
    except ImportError:
        whisper_status = "degraded"
        whisper_details = "faster-whisper library not found; heuristic audio fallback active"

    whisper_caps = [
        AIProviderCapability(task="speech_transcription", supported=True, description="Offline CPU speech-to-text"),
        AIProviderCapability(task="word_timestamps", supported=True, description="Word-level alignment for dynamic captions"),
        AIProviderCapability(task="voice_activity_detection", supported=True, description="Silero VAD speech segmentation"),
    ]

    now = datetime.now(timezone.utc).isoformat()

    whisper_dto = AIProviderDTO(
        id="faster-whisper",
        name="Faster-Whisper Speech Engine",
        provider_type="local_asr",
        status=whisper_status,
        is_local=True,
        base_url=None,
        active_model="tiny",
        available_models=["tiny", "base", "small"],
        capabilities=whisper_caps,
        latency_ms=12.0,
        last_health_check=now,
        details=whisper_details,
    )

    # 3. Deterministic Heuristic Vision & Audio Analyzer (Offline Guarantee)
    heuristic_caps = [
        AIProviderCapability(task="motion_detection", supported=True, description="Frame-to-frame pixel delta and saliency"),
        AIProviderCapability(task="contrast_evaluation", supported=True, description="Luminance and standard deviation grading"),
        AIProviderCapability(task="audio_silence_detection", supported=True, description="RMS energy silence gating"),
    ]

    heuristic_dto = AIProviderDTO(
        id="heuristic-engine",
        name="ZezEdit Deterministic Heuristics",
        provider_type="heuristic",
        status="ready",
        is_local=True,
        base_url=None,
        active_model="deterministic_v2",
        available_models=["deterministic_v2"],
        capabilities=heuristic_caps,
        latency_ms=1.5,
        last_health_check=now,
        details="Local CPU rule-based pipeline for guaranteed zero-dependency offline fallback",
        connection_state="connected",
        fallback_active=False,
        actual_processing_path="deterministic_v2 (CPU)",
    )

    return [ollama_dto, whisper_dto, heuristic_dto]


# ==================== OLLAMA INVENTORY ENDPOINTS ====================

@router.get("/ollama/inventory", response_model=OllamaInventoryResponse)
async def get_ollama_inventory(
    provider: OllamaProvider = Depends(get_ollama_provider),
) -> OllamaInventoryResponse:
    """Fetch live or cached authoritative Ollama model inventory with sync timestamps and metadata."""
    return await provider.sync_inventory()


@router.post("/ollama/sync", response_model=OllamaInventoryResponse)
async def sync_ollama_inventory_endpoint(
    provider: OllamaProvider = Depends(get_ollama_provider),
) -> OllamaInventoryResponse:
    """Explicitly trigger live synchronization with Ollama /api/tags daemon."""
    return await provider.sync_inventory(force_refresh=True)


@router.get("/ollama/models/{model_name}/availability")
async def check_ollama_model_availability(
    model_name: str,
    provider: OllamaProvider = Depends(get_ollama_provider),
) -> Dict[str, Any]:
    """Inspect availability of a specific model against live or verified cached inventory."""
    return await provider.check_model_availability(model_name)


# ==================== ASYNCHRONOUS MODEL PULL ENDPOINTS ====================

@router.post("/ollama/pull", response_model=ModelPullProgress, status_code=status.HTTP_202_ACCEPTED)
async def start_model_pull(
    req: ModelPullRequest,
    pull_svc: ModelPullService = Depends(get_model_pull_service),
) -> ModelPullProgress:
    """Initiate an asynchronous non-blocking model download from Ollama daemon (BUG-08A-8)."""
    return pull_svc.submit_pull(req.model_name)


@router.get("/ollama/pull/{job_id}", response_model=ModelPullProgress)
def get_model_pull_status(
    job_id: str,
    pull_svc: ModelPullService = Depends(get_model_pull_service),
) -> ModelPullProgress:
    """Fetch real-time download progress, downloaded/total bytes, layer digest, and percentage."""
    progress = pull_svc.get_pull_progress(job_id)
    if not progress:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Model pull job '{job_id}' not found.",
        )
    return progress


@router.post("/ollama/pull/{job_id}/cancel")
def cancel_model_pull(
    job_id: str,
    pull_svc: ModelPullService = Depends(get_model_pull_service),
) -> Dict[str, Any]:
    """Safely abort an in-flight model download stream without unlinking shared Ollama blobs."""
    return pull_svc.cancel_pull(job_id)


@router.get("/ollama/pulls", response_model=List[ModelPullProgress])
def list_model_pulls(
    pull_svc: ModelPullService = Depends(get_model_pull_service),
) -> List[ModelPullProgress]:
    """List recent and active model pull background jobs."""
    return pull_svc.list_recent_pulls()


# ==================== PROVIDER TESTING & CONFIGURATION ====================

@router.post("/test", response_model=AIProviderTestResponse)
async def test_ai_provider(req: AIProviderTestRequest) -> AIProviderTestResponse:
    """Perform a live health probe and model discovery for a given AI provider."""
    if req.provider_id == "ollama":
        base_url = req.base_url or "http://127.0.0.1:11434"
        start_t = time.perf_counter()
        probe = await OllamaProvider(base_url=base_url, timeout_seconds=2.0).probe_health()
        elapsed_ms = round((time.perf_counter() - start_t) * 1000.0, 1)

        conn_state = "connected" if probe.reachable else "daemon_unavailable"
        fallback_active = not probe.reachable
        fallback_reason = probe.details if not probe.reachable else None

        return AIProviderTestResponse(
            provider_id="ollama",
            reachable=probe.reachable,
            latency_ms=elapsed_ms if probe.reachable else None,
            available_models=probe.models,
            error=probe.details if not probe.reachable else None,
            connection_state=conn_state,
            fallback_active=fallback_active,
            fallback_reason=fallback_reason,
        )

    if req.provider_id == "faster-whisper":
        try:
            import faster_whisper
            return AIProviderTestResponse(
                provider_id="faster-whisper",
                reachable=True,
                latency_ms=5.0,
                available_models=["tiny", "base", "small"],
                error=None,
            )
        except Exception as exc:
            return AIProviderTestResponse(
                provider_id="faster-whisper",
                reachable=False,
                available_models=[],
                error=str(exc),
            )

    if req.provider_id == "heuristic-engine":
        return AIProviderTestResponse(
            provider_id="heuristic-engine",
            reachable=True,
            latency_ms=0.5,
            available_models=["deterministic_v2"],
            error=None,
        )

    raise HTTPException(status_code=400, detail=f"Unknown provider ID '{req.provider_id}'")


@router.patch("/{provider_id}", response_model=AIProviderDTO)
async def update_ai_provider(
    provider_id: str,
    req: AIProviderUpdateRequest,
    request: Request,
    settings_svc: SettingsService = Depends(get_settings_service),
    ollama_provider: OllamaProvider = Depends(get_ollama_provider),
) -> AIProviderDTO:
    """Update active model or base URL for an AI provider with model availability validation."""
    updates: Dict[str, Any] = {}

    if provider_id == "ollama":
        if req.base_url:
            clean_url = req.base_url.strip()
            if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
                raise HTTPException(status_code=400, detail="Ollama base URL must start with http:// or https://")
            updates["ai_provider_config"] = {"ollama_base_url": clean_url}

        if req.active_model:
            model_target = req.active_model.strip()
            # Model selection safety check (Phase 1.3)
            avail = await ollama_provider.check_model_availability(model_target)
            if not avail["available"]:
                # If Ollama is offline or model is missing, verify whether it's in cached models
                cached = ollama_provider.get_cached_inventory()
                is_in_cache = model_target in cached.model_names or f"{model_target}:latest" in cached.model_names
                if not is_in_cache and avail["ollama_status"] == "connected":
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=(
                            f"Model '{model_target}' is not installed in local Ollama daemon. "
                            f"Available models: {', '.join(avail['available_models']) or 'none'}. "
                            f"Please pull '{model_target}' first or select an installed model."
                        ),
                    )

            updates["model_preferences"] = {"default_vision_model": model_target}

        settings_svc.update_settings(updates)

    providers = await list_ai_providers(request=request, settings_svc=settings_svc, ollama_provider=ollama_provider)
    matched = next((p for p in providers if p.id == provider_id), None)
    if not matched:
        raise HTTPException(status_code=404, detail=f"Provider '{provider_id}' not found")
    return matched
