"""Read-only Setup, Dependency, and Managed Environment Diagnostics API (Phase 1)."""

from typing import List, Optional

from fastapi import APIRouter, Query

from app.schemas.setup import (
    DependencyCheckItem,
    ManagedEnvironmentStatus,
    SetupDiagnosticsResponse,
    SetupProfileSummary,
)
from app.services.hardware_capabilities import (
    AdaptiveResourceLimits,
    HardwareCapabilitiesResponse,
    HardwareCapabilitiesService,
    ResourceProfileUpdateRequest,
)
from app.services.setup_service import SetupService
from app.services.tool_manager_service import (
    ManagedToolItem,
    ToolActionRequest,
    ToolJobStatusResponse,
    ToolManagerService,
)

router = APIRouter(prefix="/setup", tags=["setup-and-diagnostics"])


@router.get("/diagnostics", response_model=SetupDiagnosticsResponse)
def get_setup_diagnostics(
    force_refresh: bool = Query(default=False, description="Bypass 60s diagnostics cache"),
) -> SetupDiagnosticsResponse:
    """Return dynamic OS, CPU, RAM, disk, runtime, and GPU/CUDA capability diagnostics."""
    return SetupService().get_diagnostics(force_refresh=force_refresh)


@router.get("/dependencies", response_model=List[DependencyCheckItem])
def get_setup_dependencies(
    profile: Optional[str] = Query(default=None, description="Optional profile filter"),
    force_refresh: bool = Query(default=False, description="Bypass 60s dependency cache"),
) -> List[DependencyCheckItem]:
    """Return pinned dependency checks for core and optional installation profiles."""
    return SetupService().get_dependencies(profile=profile, force_refresh=force_refresh)


@router.get("/environments", response_model=List[ManagedEnvironmentStatus])
def get_managed_environments(
    force_refresh: bool = Query(default=False, description="Bypass 60s environments cache"),
) -> List[ManagedEnvironmentStatus]:
    """Return status of isolated optional AI virtual environments under envs/."""
    return SetupService().get_environments(force_refresh=force_refresh)


@router.get("/profiles", response_model=List[SetupProfileSummary])
def get_setup_profiles(
    force_refresh: bool = Query(default=False, description="Bypass 60s profiles cache"),
) -> List[SetupProfileSummary]:
    """Return all installation profiles and their dependency manifests."""
    return SetupService().get_profiles(force_refresh=force_refresh)


@router.get("/capabilities", response_model=HardwareCapabilitiesResponse)
def get_hardware_capabilities(
    verify_filters: bool = Query(default=True, description="Run synthetic FFmpeg filter verification"),
) -> HardwareCapabilitiesResponse:
    """Return unified hardware, FFmpeg filter, Ollama, inference provider, and adaptive resource profile status."""
    return HardwareCapabilitiesService().get_capabilities(verify_filters=verify_filters)


@router.put("/resource-profile", response_model=AdaptiveResourceLimits)
def update_resource_profile(req: ResourceProfileUpdateRequest) -> AdaptiveResourceLimits:
    """Select or customize the adaptive resource profile (auto, lite, balanced, performance, custom)."""
    return HardwareCapabilitiesService().update_resource_profile(req)


@router.get("/tools", response_model=List[ManagedToolItem])
def list_managed_tools() -> List[ManagedToolItem]:
    """List all allowlisted Python packages, external CLIs, and model weights with status and disk size."""
    return ToolManagerService().list_tools()


@router.post("/tools/{tool_id}/action", response_model=ToolJobStatusResponse, status_code=202)
def trigger_managed_tool_action(tool_id: str, req: ToolActionRequest) -> ToolJobStatusResponse:
    """Start an allowlisted install, upgrade, reinstall, or delete job for a managed tool."""
    return ToolManagerService().start_action_job(tool_id, req.action)


@router.get("/tools/jobs/{job_id}", response_model=ToolJobStatusResponse)
def get_managed_tool_job(job_id: str) -> ToolJobStatusResponse:
    """Fetch live progress, MB downloaded, speed/ETA, and logs for a tool manager job."""
    return ToolManagerService().get_tool_job(job_id)


@router.post("/tools/jobs/{job_id}/cancel", response_model=ToolJobStatusResponse)
def cancel_managed_tool_job(job_id: str) -> ToolJobStatusResponse:
    """Cancel an active tool manager job."""
    return ToolManagerService().cancel_tool_job(job_id)
