"""REST API endpoints for Character Extraction Studio and Character Library."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.db.connection import sqlite_session
from app.models.character import (
    CharacterCandidate,
    CharacterExportPayload,
    CharacterProfile,
    ConfirmCandidateRequest,
    ExtractionJobConfig,
    ExtractionJobStatus,
    MergeCandidatesRequest,
    RenameCandidateRequest,
    SplitCandidateRequest,
    UpdateProfileRequest,
)
from app.services.character_service import CharacterService

logger = logging.getLogger("zezedit.api.characters")

router = APIRouter(prefix="/projects/{project_id}/characters", tags=["characters"])
global_characters_router = APIRouter(prefix="/media/{media_asset_id}/characters", tags=["characters-global"])


def get_character_service(request: Request) -> CharacterService:
    settings: Settings = getattr(request.app.state, "settings", None)
    return CharacterService(settings=settings)


def _resolve_project_id_for_media(db_path: Path, media_asset_id: str) -> str:
    with sqlite_session(db_path) as conn:
        cur = conn.cursor()
        cur.execute("SELECT project_id FROM media_assets WHERE id = ?", (media_asset_id,))
        row = cur.fetchone()
        if not row:
            raise NotFoundError(f"Media asset '{media_asset_id}' not found.")
        return row[0] or "default"


# -----------------------------------------------------------------------------
# Extraction Jobs
# -----------------------------------------------------------------------------

@router.post("/extract", response_model=ExtractionJobStatus)
def run_character_extraction(
    project_id: str,
    payload: ExtractionJobConfig,
    service: CharacterService = Depends(get_character_service),
) -> ExtractionJobStatus:
    """Run character and face extraction job on selected media asset."""
    return service.run_extraction_job(project_id, payload)


@router.get("/jobs/{job_id}", response_model=ExtractionJobStatus)
def get_extraction_job(
    project_id: str,
    job_id: str,
    service: CharacterService = Depends(get_character_service),
) -> ExtractionJobStatus:
    """Get status of an extraction job."""
    return service.get_job_status(job_id)


# -----------------------------------------------------------------------------
# Candidate Review
# -----------------------------------------------------------------------------

@router.get("/candidates", response_model=List[CharacterCandidate])
def list_candidates(
    project_id: str,
    job_id: Optional[str] = Query(None, description="Filter by extraction job"),
    include_detached: bool = Query(False, description="Include detached observations"),
    service: CharacterService = Depends(get_character_service),
) -> List[CharacterCandidate]:
    """List provisional and reviewed character candidates for project."""
    return service.get_candidates(project_id, job_id=job_id, include_detached=include_detached)


@router.patch("/candidates/{candidate_id}", response_model=CharacterCandidate)
def rename_candidate(
    project_id: str,
    candidate_id: str,
    payload: RenameCandidateRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Rename candidate label."""
    return service.rename_candidate(project_id, candidate_id, payload.label)


@router.post("/candidates/{candidate_id}/confirm", response_model=CharacterProfile)
def confirm_candidate(
    project_id: str,
    candidate_id: str,
    payload: ConfirmCandidateRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterProfile:
    """Confirm provisional candidate into persistent Character Library."""
    return service.confirm_candidate(project_id, candidate_id, payload)


@router.post("/candidates/merge", response_model=CharacterCandidate)
def merge_candidates(
    project_id: str,
    payload: MergeCandidatesRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Merge multiple candidate groups into a single target candidate."""
    return service.merge_candidates(project_id, payload)


@router.post("/candidates/split", response_model=List[CharacterCandidate])
def split_candidate(
    project_id: str,
    payload: SplitCandidateRequest,
    service: CharacterService = Depends(get_character_service),
) -> List[CharacterCandidate]:
    """Split observation subset into a new candidate group."""
    c1, c2 = service.split_candidate(project_id, payload)
    return [c1, c2]


@router.delete("/candidates/{candidate_id}/observations/{observation_id}", response_model=CharacterCandidate)
def detach_observation(
    project_id: str,
    candidate_id: str,
    observation_id: str,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Detach an observation from candidate without deleting raw disk evidence."""
    return service.detach_observation(project_id, candidate_id, observation_id)


@router.post("/candidates/{candidate_id}/reject", response_model=CharacterCandidate)
def reject_candidate(
    project_id: str,
    candidate_id: str,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Reject candidate as false positive or unwanted."""
    return service.reject_candidate(project_id, candidate_id)


# -----------------------------------------------------------------------------
# Character Library & JSON Export
# -----------------------------------------------------------------------------

@router.get("/library", response_model=List[CharacterProfile])
def list_library_characters(
    project_id: str,
    query: Optional[str] = Query(None, description="Search by name or biography"),
    service: CharacterService = Depends(get_character_service),
) -> List[CharacterProfile]:
    """List persistent confirmed characters in the Character Library."""
    return service.get_library_profiles(project_id, query)


@router.get("/library/{character_id}", response_model=CharacterProfile)
def get_library_character(
    project_id: str,
    character_id: str,
    service: CharacterService = Depends(get_character_service),
) -> CharacterProfile:
    """Get profile of a confirmed character."""
    return service.get_character_profile(project_id, character_id)


@router.patch("/library/{character_id}", response_model=CharacterProfile)
def update_library_character(
    project_id: str,
    character_id: str,
    payload: UpdateProfileRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterProfile:
    """Update confirmed character profile."""
    return service.update_character_profile(project_id, character_id, payload)


@router.get("/library/{character_id}/export", response_model=CharacterExportPayload)
def export_character(
    project_id: str,
    character_id: str,
    service: CharacterService = Depends(get_character_service),
) -> CharacterExportPayload:
    """Export character profile and structured appearance evidence as documented JSON."""
    return service.export_character_json(project_id, character_id)


# -----------------------------------------------------------------------------
# Global Media Asset Scoped Routes (/media/{media_asset_id}/characters/...)
# -----------------------------------------------------------------------------

@global_characters_router.post("/extract", response_model=ExtractionJobStatus)
def run_character_extraction_global(
    media_asset_id: str,
    payload: Optional[ExtractionJobConfig] = None,
    service: CharacterService = Depends(get_character_service),
) -> ExtractionJobStatus:
    """Run character and face extraction job on media asset directly."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    cfg = payload or ExtractionJobConfig(media_asset_id=media_asset_id)
    cfg.media_asset_id = media_asset_id
    return service.run_extraction_job(project_id, cfg)


@global_characters_router.get("/status", response_model=Optional[ExtractionJobStatus])
def get_media_character_job_status(
    media_asset_id: str,
    service: CharacterService = Depends(get_character_service),
) -> Optional[ExtractionJobStatus]:
    """Get latest character extraction job status for media asset."""
    return service.get_latest_job_for_media(media_asset_id)


@global_characters_router.get("/candidates", response_model=List[CharacterCandidate])
def list_candidates_for_media(
    media_asset_id: str,
    include_detached: bool = Query(False, description="Include detached observations"),
    service: CharacterService = Depends(get_character_service),
) -> List[CharacterCandidate]:
    """List provisional and reviewed character candidates for media asset."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.get_candidates(project_id, media_asset_id=media_asset_id, include_detached=include_detached)


@global_characters_router.patch("/candidates/{candidate_id}", response_model=CharacterCandidate)
def rename_candidate_global(
    media_asset_id: str,
    candidate_id: str,
    payload: RenameCandidateRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Rename candidate label via media route."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.rename_candidate(project_id, candidate_id, payload.label)


@global_characters_router.post("/candidates/{candidate_id}/confirm", response_model=CharacterProfile)
def confirm_candidate_global(
    media_asset_id: str,
    candidate_id: str,
    payload: ConfirmCandidateRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterProfile:
    """Confirm provisional candidate into persistent Character Library via media route."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.confirm_candidate(project_id, candidate_id, payload)


@global_characters_router.post("/candidates/merge", response_model=CharacterCandidate)
def merge_candidates_global(
    media_asset_id: str,
    payload: MergeCandidatesRequest,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Merge multiple candidate groups into a target candidate via media route."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.merge_candidates(project_id, payload)


@global_characters_router.post("/candidates/split", response_model=List[CharacterCandidate])
def split_candidate_global(
    media_asset_id: str,
    payload: SplitCandidateRequest,
    service: CharacterService = Depends(get_character_service),
) -> List[CharacterCandidate]:
    """Split observation subset into a new candidate group via media route."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    c1, c2 = service.split_candidate(project_id, payload)
    return [c1, c2]


@global_characters_router.post("/candidates/{candidate_id}/reject", response_model=CharacterCandidate)
def reject_candidate_global(
    media_asset_id: str,
    candidate_id: str,
    service: CharacterService = Depends(get_character_service),
) -> CharacterCandidate:
    """Reject candidate as false positive or unwanted via media route."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.reject_candidate(project_id, candidate_id)


@global_characters_router.get("/library", response_model=List[CharacterProfile])
def list_library_characters_global(
    media_asset_id: str,
    query: Optional[str] = Query(None, description="Search by name or biography"),
    service: CharacterService = Depends(get_character_service),
) -> List[CharacterProfile]:
    """List persistent confirmed characters for media asset's project."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.get_library_profiles(project_id, query)


@global_characters_router.get("/library/{character_id}/export", response_model=CharacterExportPayload)
def export_character_global(
    media_asset_id: str,
    character_id: str,
    service: CharacterService = Depends(get_character_service),
) -> CharacterExportPayload:
    """Export character profile and structured appearance evidence as documented JSON via media route."""
    project_id = _resolve_project_id_for_media(service.db_path, media_asset_id)
    return service.export_character_json(project_id, character_id)
