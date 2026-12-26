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
