"""REST API routes for Creative Style Registry, Compatibility Resolution & Editing Plans (Phase 1)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query, Request

from app.core.config import Settings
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


@router.post("/generate", response_model=CreativeGenerateResponse)
def generate_creative_style_edit(
    request: CreativeGenerateRequest,
    planner: CoreStylePlannerService = Depends(_get_core_planner),
) -> CreativeGenerateResponse:
    """Discover, rank, sequence, and compile a creative style into an editable timeline."""
    return planner.generate(request)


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
