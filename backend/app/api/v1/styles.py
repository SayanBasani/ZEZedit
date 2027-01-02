"""REST API routes for Creative Style Registry, Compatibility Resolution & Editing Plans (Phase 1)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.config import Settings, get_settings
from app.core.storage import StorageLayout
from app.services.viral_assets_service import (
    StickerAssetRecord,
    list_stickers,
    resolve_sticker_file_path,
    upload_custom_sticker,
)
from app.services.reference_style_analyzer import (
    MAX_REFERENCE_BYTES,
    CloneFromAssetRequest,
    ReferenceStyleCloneResult,
    clone_reference_video,
)
from app.services.creative_batch_service import (
    CreativeBatchRequest,
    CreativeBatchService,
    CreativeBatchStatusResponse,
)
from app.services.creative_style_planner import (
    CoreStylePlannerService,
    CreativeGenerateRequest,
    CreativeGenerateResponse,
)
from app.services.custom_prompt_planner import (
    ApplyPresetRequest,
    CreatePresetRequest,
    CreativePresetRecord,
    ParsedPromptPlan,
    PromptEditInterpreter,
    PromptPreviewRequest,
    SavedPresetService,
    UpdatePresetRequest,
)
from app.services.editing_plan_compiler import (
    CompilePlanRequest,
    CreativeEditingPlan,
    EditingPlanCompiler,
)
from app.services.style_registry import (
    ResolvedStyleConfig,
    StyleRegistry,
    StyleResolutionRequest,
    StyleSpec,
)
from app.services.universal_moment_index import (
    EntityOverrideRequest,
    EntityTimelineItem,
    MomentIndexEntry,
    MomentSearchRequest,
    UniversalMomentIndexService,
)

router = APIRouter(prefix="/styles", tags=["styles"])
project_plans_router = APIRouter(prefix="/projects", tags=["styles"])


def _get_registry() -> StyleRegistry:
    return StyleRegistry()


def _get_compiler(request: Request) -> EditingPlanCompiler:
    settings: Optional[Settings] = getattr(request.app.state, "settings", None)
    return EditingPlanCompiler(settings=settings)


def _get_moment_index(request: Request) -> UniversalMomentIndexService:
    settings: Optional[Settings] = getattr(request.app.state, "settings", None)
    return UniversalMomentIndexService(settings=settings)


def _get_core_planner(request: Request) -> CoreStylePlannerService:
    settings: Optional[Settings] = getattr(request.app.state, "settings", None)
    return CoreStylePlannerService(settings=settings)


def _get_preset_service(request: Request) -> SavedPresetService:
    settings: Optional[Settings] = getattr(request.app.state, "settings", None)
    return SavedPresetService(settings=settings)


@router.get("", response_model=List[StyleSpec])
def list_styles(
    category: Optional[str] = Query(default=None, description="Optional StyleCategory filter"),
    modifiers_only: bool = Query(default=False, description="Return only stackable modifier styles"),
    registry: StyleRegistry = Depends(_get_registry),
) -> List[StyleSpec]:
    """List all declarative creative editing styles."""
    return registry.list_styles(category=category, modifiers_only=modifiers_only)


@router.get("/stickers", response_model=List[StickerAssetRecord])
def list_style_stickers(
    request: Request,
    project_id: Optional[str] = Query(default=None),
) -> List[StickerAssetRecord]:
    """List built-in royalty-free badges plus uploaded custom PNG stickers (ZE-15.5)."""
    from app.core.config import get_settings
    settings = getattr(request.app.state, "settings", None) or get_settings()
    from app.core.storage import StorageLayout
    db_path = StorageLayout.from_root(settings.storage_root).db_file
    return list_stickers(settings, db_path, project_id=project_id)


@router.post("/stickers/upload", response_model=StickerAssetRecord, status_code=201)
async def upload_style_sticker(
    request: Request,
    project_id: str = Form(...),
    label: Optional[str] = Form(default=None),
    file: UploadFile = File(...),
) -> StickerAssetRecord:
    """Upload a custom PNG/WebP/JPG sticker badge for overlays (ZE-15.5)."""
    from app.core.config import get_settings
    settings = getattr(request.app.state, "settings", None) or get_settings()
    from app.core.storage import StorageLayout
    db_path = StorageLayout.from_root(settings.storage_root).db_file
    raw = await file.read()
    return upload_custom_sticker(
        settings,
        db_path,
        project_id=project_id,
        filename=file.filename or "sticker.png",
        raw_bytes=raw,
        label=label,
    )


@router.get("/stickers/{sticker_id}/file")
def get_style_sticker_file(
    sticker_id: str,
    request: Request,
) -> FileResponse:
    """Serve a built-in or custom sticker PNG safely (ZE-15.5)."""
    from app.core.config import get_settings
    settings = getattr(request.app.state, "settings", None) or get_settings()
    from app.core.storage import StorageLayout
    db_path = StorageLayout.from_root(settings.storage_root).db_file
    path = resolve_sticker_file_path(settings, db_path, sticker_id)
    return FileResponse(path, media_type="image/png")


@router.post("/clone-reference", response_model=ReferenceStyleCloneResult)
async def clone_style_from_reference_upload(
    request: Request,
    file: UploadFile = File(...),
    project_id: Optional[str] = Form(default=None),
    preset_name: Optional[str] = Form(default=None),
    save_preset: bool = Form(default=False),
) -> ReferenceStyleCloneResult:
    """Analyze a local reference Short (.mp4/.mkv/.mov/.webm) and optionally save as preset (ZE-15.6)."""
    import tempfile
    from app.core.config import get_settings
    from app.core.errors import ValidationError
    from app.core.storage import StorageLayout

    settings = getattr(request.app.state, "settings", None) or get_settings()
    db_path = StorageLayout.from_root(settings.storage_root).db_file
    raw = await file.read()
    if not raw:
        raise ValidationError("Empty reference video upload.")
    if len(raw) > MAX_REFERENCE_BYTES:
        raise ValidationError("Reference video must be 120 MB or smaller.")

    orig_name = Path_safe_name(file.filename or "reference.mp4")
    suffix = orig_name[orig_name.rfind("."):] if "." in orig_name else ".mp4"
    with tempfile.TemporaryDirectory(prefix="zezedit_ref_") as td:
        from pathlib import Path
        tmp_path = Path(td) / f"ref{suffix}"
        tmp_path.write_bytes(raw)
        return clone_reference_video(
            settings,
            db_path,
            video_path=tmp_path,
            source_name=orig_name,
            project_id=project_id,
            preset_name=preset_name,
            save_preset=save_preset,
        )


def Path_safe_name(name: str) -> str:
    clean = name.replace("\\", "/").split("/")[-1].strip()
    return clean or "reference.mp4"


@router.post("/clone-reference/from-asset", response_model=ReferenceStyleCloneResult)
def clone_style_from_library_asset(
    body: CloneFromAssetRequest,
    request: Request,
) -> ReferenceStyleCloneResult:
    """Analyze an existing project media asset and optionally save as a reusable style preset (ZE-15.6)."""
    import sqlite3
    from pathlib import Path
    from app.core.config import get_settings
    from app.core.errors import NotFoundError
    from app.core.storage import StorageLayout
    from app.db.connection import sqlite_session

    settings = getattr(request.app.state, "settings", None) or get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    with sqlite_session(layout.db_file) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT original_filename, storage_path FROM media_assets WHERE id = ?",
            (body.media_asset_id,),
        ).fetchone()
    if not row:
        raise NotFoundError(f"Media asset '{body.media_asset_id}' not found.")
    raw_p = str(row["storage_path"])
    vid_path = Path(raw_p) if Path(raw_p).is_absolute() else (layout.media / raw_p)
    return clone_reference_video(
        settings,
        layout.db_file,
        video_path=vid_path,
        source_name=str(row["original_filename"]),
        project_id=body.project_id,
        preset_name=body.preset_name,
        save_preset=body.save_preset,
    )


@router.post("/generate", response_model=CreativeGenerateResponse)
def generate_creative_style_edit(
    request: CreativeGenerateRequest,
    planner: CoreStylePlannerService = Depends(_get_core_planner),
) -> CreativeGenerateResponse:
    """Discover, rank, sequence, and compile a creative style into an editable timeline."""
    return planner.generate(request)


def _get_batch_service(request: Request) -> CreativeBatchService:
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    return CreativeBatchService(settings=settings, db_path=layout.db_file)


@router.post("/generate-batch", response_model=CreativeBatchStatusResponse, status_code=202)
def generate_creative_style_batch(
    batch_request: CreativeBatchRequest,
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> CreativeBatchStatusResponse:
    """Queue a persistent server-side batch of 1–100 diverse videos surviving browser refreshes."""
    return batches.submit_batch(batch_request)


@router.get("/batches", response_model=List[CreativeBatchStatusResponse])
def list_creative_batches(
    project_id: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> List[CreativeBatchStatusResponse]:
    """List recent or active server-side Creative Style batch jobs."""
    return batches.list_batches(project_id=project_id, limit=limit)


@router.get("/batches/{batch_job_id}", response_model=CreativeBatchStatusResponse)
def get_creative_batch_status(
    batch_job_id: str,
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> CreativeBatchStatusResponse:
    """Fetch live persisted progress for a server-side Creative Style batch job."""
    return batches.get_batch_status(batch_job_id)


@router.post("/batches/{batch_job_id}/pause", response_model=CreativeBatchStatusResponse)
def pause_creative_batch(
    batch_job_id: str,
    request: Request,
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> CreativeBatchStatusResponse:
    """Pause an active Creative Style batch and suspend its active FFmpeg render."""
    from app.services.jobs import JobOrchestrator

    orch = JobOrchestrator(settings=request.app.state.settings, db_path=batches.db_path)
    orch.pause_job(batch_job_id)
    return batches.get_batch_status(batch_job_id)


@router.post("/batches/{batch_job_id}/resume", response_model=CreativeBatchStatusResponse)
def resume_creative_batch(
    batch_job_id: str,
    request: Request,
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> CreativeBatchStatusResponse:
    """Resume a paused Creative Style batch and any suspended child FFmpeg render."""
    from app.services.jobs import JobOrchestrator

    orch = JobOrchestrator(settings=request.app.state.settings, db_path=batches.db_path)
    orch.resume_job(batch_job_id)
    return batches.get_batch_status(batch_job_id)


@router.post("/batches/{batch_job_id}/cancel", response_model=CreativeBatchStatusResponse)
def cancel_creative_batch(
    batch_job_id: str,
    request: Request,
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> CreativeBatchStatusResponse:
    """Cancel an active or paused Creative Style batch and kill child renders cleanly."""
    from app.services.jobs import JobOrchestrator

    orch = JobOrchestrator(settings=request.app.state.settings, db_path=batches.db_path)
    orch.request_cancellation(batch_job_id)
    return batches.get_batch_status(batch_job_id)


@router.post("/batches/{batch_job_id}/restart", response_model=CreativeBatchStatusResponse)
def restart_creative_batch(
    batch_job_id: str,
    request: Request,
    batches: CreativeBatchService = Depends(_get_batch_service),
) -> CreativeBatchStatusResponse:
    """Cancel any existing batch attempt and launch a fresh batch from 0%."""
    from app.services.jobs import JobOrchestrator

    orch = JobOrchestrator(settings=request.app.state.settings, db_path=batches.db_path)
    restarted = orch.restart_job(batch_job_id)
    return batches.get_batch_status(restarted.id)


@router.post("/resolve", response_model=ResolvedStyleConfig)
def resolve_style_config(
    request: StyleResolutionRequest,
    registry: StyleRegistry = Depends(_get_registry),
) -> ResolvedStyleConfig:
    """Resolve a primary style + compatible modifiers + explicit overrides."""
    return registry.resolve(request)


@router.post("/plans/compile")
def compile_creative_plan(
    request: CompilePlanRequest,
    compiler: EditingPlanCompiler = Depends(_get_compiler),
) -> Dict[str, Any]:
    """Compile a creative editing plan into a persisted, editable TimelineRecord."""
    plan, timeline = compiler.compile_request(request)
    return {
        "plan": plan.model_dump(),
        "timeline": timeline.model_dump(),
    }


@router.get("/plans/{plan_id}", response_model=CreativeEditingPlan)
def get_creative_plan(
    plan_id: str,
    compiler: EditingPlanCompiler = Depends(_get_compiler),
) -> CreativeEditingPlan:
    """Fetch a previously compiled creative editing plan."""
    return compiler.get_plan(plan_id)


@router.get("/taxonomy")
def get_universal_taxonomy(
    index: UniversalMomentIndexService = Depends(_get_moment_index),
) -> Dict[str, List[Dict[str, Any]]]:
    """List universal emotions, actions, and genres available for moment indexing."""
    return index.get_taxonomy_catalog()


@router.post("/moments/search", response_model=List[MomentIndexEntry])
def search_universal_moments(
    request: MomentSearchRequest,
    index: UniversalMomentIndexService = Depends(_get_moment_index),
) -> List[MomentIndexEntry]:
    """Search cached scene moments across one or multiple media assets."""
    return index.search_moments(request)


@router.get("/media/{media_asset_id}/moments", response_model=List[MomentIndexEntry])
def list_media_moments(
    media_asset_id: str,
    query: Optional[str] = Query(default=None),
    emotion: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    genre: Optional[str] = Query(default=None),
    character_key: Optional[str] = Query(default=None),
    min_motion: float = Query(default=0.0, ge=0.0),
    min_duration: float = Query(default=0.0, ge=0.0),
    limit: int = Query(default=50, ge=1, le=200),
    index: UniversalMomentIndexService = Depends(_get_moment_index),
) -> List[MomentIndexEntry]:
    """Query indexed moments for a single media asset."""
    return index.search_moments(
        MomentSearchRequest(
            media_asset_ids=[media_asset_id],
            query=query,
            emotion=emotion,
            action=action,
            genre=genre,
            character_key=character_key,
            min_motion=min_motion,
            min_duration=min_duration,
            limit=limit,
        )
    )


@router.get("/media/{media_asset_id}/entities", response_model=List[EntityTimelineItem])
def get_media_entity_timeline(
    media_asset_id: str,
    index: UniversalMomentIndexService = Depends(_get_moment_index),
) -> List[EntityTimelineItem]:
    """Return recurring character/entity timeline for a media asset."""
    return index.get_entity_timeline(media_asset_id)


@router.post("/media/{media_asset_id}/entities/override", response_model=List[EntityTimelineItem])
def override_media_entity(
    media_asset_id: str,
    request: EntityOverrideRequest,
    index: UniversalMomentIndexService = Depends(_get_moment_index),
) -> List[EntityTimelineItem]:
    """Manually rename, merge, exclude, or restore a character/entity cluster."""
    return index.apply_entity_override(media_asset_id, request)


@router.post("/media/{media_asset_id}/match-face")
async def match_target_face_in_media(
    media_asset_id: str,
    request: Request,
    file: UploadFile = File(...),
) -> Dict[str, Any]:
    """ZE-26.4: Upload a reference face photo and match it against this video's characters."""
    import json
    import sqlite3
    import cv2  # type: ignore
    import numpy as np  # type: ignore
    from app.core.errors import ValidationError
    from app.db.connection import sqlite_session
    from app.services.character_reid import _cosine_similarity
    from app.services.neural_person_detector import (
        detect_faces_neural,
        extract_neural_person_descriptor,
    )

    raw = await file.read()
    if not raw or len(raw) > 8 * 1024 * 1024:
        raise ValidationError("Reference face image must be non-empty and under 8 MB.")

    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.size == 0:
        raise ValidationError("Uploaded file could not be decoded as a valid image.")

    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    layout = StorageLayout.from_root(settings.storage_root)
    faces = detect_faces_neural(img, allow_structural_fallback=True, storage_root=layout.root)
    if not faces:
        return {
            "face_detected": False,
            "detector_kind": None,
            "matched_character_key": None,
            "matched_display_name": None,
            "similarity": 0.0,
            "candidates": [],
            "message": "No face detected in uploaded photo. Try a clearer front or 3/4 portrait.",
        }

    primary_face = max(faces, key=lambda f: f.confidence * f.bbox[2] * f.bbox[3])
    ref_vec = extract_neural_person_descriptor(
        img, primary_face.bbox, face_det=primary_face, storage_root=layout.root
    )

    scored: List[Dict[str, Any]] = []
    with sqlite_session(layout.db_file) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT character_key, dominant_speaker, appearance_count, descriptor_json
            FROM narrative_characters
            WHERE media_asset_id = ?
            """,
            (media_asset_id,),
        ).fetchall()
        for r in rows:
            try:
                desc_obj = json.loads(r["descriptor_json"] or "{}")
            except Exception:
                desc_obj = {}
            if isinstance(desc_obj, dict) and desc_obj.get("excluded"):
                continue
            display = (
                str(desc_obj.get("display_name")).strip()
                if isinstance(desc_obj, dict) and desc_obj.get("display_name")
                else (str(r["dominant_speaker"]).strip() if r["dominant_speaker"] else str(r["character_key"]))
            )
            c_vec = desc_obj.get("centroid") if isinstance(desc_obj, dict) else (desc_obj if isinstance(desc_obj, list) else [])
            if isinstance(c_vec, list) and len(c_vec) == len(ref_vec):
                sim = round(float(_cosine_similarity(ref_vec, [float(x) for x in c_vec])), 4)
            else:
                sim = 0.0
            scored.append(
                {
                    "character_key": str(r["character_key"]),
                    "display_name": display,
                    "appearance_count": int(r["appearance_count"] or 0),
                    "similarity": sim,
                }
            )

    scored.sort(key=lambda c: c["similarity"], reverse=True)
    top = scored[0] if scored and scored[0]["similarity"] >= 0.45 else None
    return {
        "face_detected": True,
        "detector_kind": primary_face.detector_kind,
        "matched_character_key": top["character_key"] if top else None,
        "matched_display_name": top["display_name"] if top else None,
        "similarity": top["similarity"] if top else (scored[0]["similarity"] if scored else 0.0),
        "candidates": scored[:6],
    }


@router.post("/prompt/preview", response_model=ParsedPromptPlan)
def preview_custom_prompt(
    request: PromptPreviewRequest,
    index: UniversalMomentIndexService = Depends(_get_moment_index),
    registry: StyleRegistry = Depends(_get_registry),
) -> ParsedPromptPlan:
    """Preview how a natural-language custom edit instruction maps to styles and filters."""
    avail_chars = []
    if request.media_asset_ids:
        avail_chars = [
            (e.character_key, e.display_name)
            for e in index.get_entity_timeline(request.media_asset_ids[0])
            if not e.excluded
        ]
    interpreter = PromptEditInterpreter(registry)
    return interpreter.parse(
        request.prompt_text,
        has_music=request.has_music,
        available_characters=avail_chars,
        explicit_target_duration_sec=request.target_duration_sec,
    )


@router.get("/presets", response_model=List[CreativePresetRecord])
def list_creative_presets(
    project_id: Optional[str] = Query(default=None),
    include_global: bool = Query(default=True),
    service: SavedPresetService = Depends(_get_preset_service),
) -> List[CreativePresetRecord]:
    """List saved creative style presets and prompt recipes."""
    return service.list_presets(project_id=project_id, include_global=include_global)


@router.post("/presets", response_model=CreativePresetRecord, status_code=201)
def create_creative_preset(
    request: CreatePresetRequest,
    service: SavedPresetService = Depends(_get_preset_service),
) -> CreativePresetRecord:
    """Persist a reusable creative style or custom prompt preset."""
    return service.create_preset(request)


@router.get("/presets/{preset_id}", response_model=CreativePresetRecord)
def get_creative_preset(
    preset_id: str,
    service: SavedPresetService = Depends(_get_preset_service),
) -> CreativePresetRecord:
    """Get a single saved creative preset."""
    return service.get_preset(preset_id)


@router.patch("/presets/{preset_id}", response_model=CreativePresetRecord)
def update_creative_preset(
    preset_id: str,
    request: UpdatePresetRequest,
    service: SavedPresetService = Depends(_get_preset_service),
) -> CreativePresetRecord:
    """Update, rename, or toggle favorite on a saved creative preset."""
    return service.update_preset(preset_id, request)


@router.delete("/presets/{preset_id}")
def delete_creative_preset(
    preset_id: str,
    service: SavedPresetService = Depends(_get_preset_service),
) -> Dict[str, Any]:
    """Delete a saved creative preset."""
    service.delete_preset(preset_id)
    return {"deleted": True, "id": preset_id}


@router.post("/presets/{preset_id}/apply", response_model=CreativeGenerateResponse)
def apply_creative_preset(
    preset_id: str,
    request: ApplyPresetRequest,
    preset_service: SavedPresetService = Depends(_get_preset_service),
    planner: CoreStylePlannerService = Depends(_get_core_planner),
) -> CreativeGenerateResponse:
    """Apply a saved creative preset to target media and compile an editable timeline."""
    gen_payload = preset_service.build_generate_payload(preset_id, request)
    gen_req = CreativeGenerateRequest.model_validate(gen_payload)
    return planner.generate(gen_req)


@router.get("/{style_id}", response_model=StyleSpec)
def get_style(
    style_id: str,
    registry: StyleRegistry = Depends(_get_registry),
) -> StyleSpec:
    """Get full declarative specification for one editing style."""
    return registry.get_style(style_id)


@project_plans_router.get("/{project_id}/creative-plans", response_model=List[CreativeEditingPlan])
def list_project_creative_plans(
    project_id: str,
    compiler: EditingPlanCompiler = Depends(_get_compiler),
) -> List[CreativeEditingPlan]:
    """List all saved creative editing plans associated with a project."""
    return compiler.list_plans_for_project(project_id)
