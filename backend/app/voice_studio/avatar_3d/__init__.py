"""Isolated Modular 3D Avatar Engine (ZE-21.1).

This package is intentionally self-contained and cleanly removable: deleting
`backend/app/voice_studio/avatar_3d/` leaves the 2D host & custom photo pipelines untouched.
"""

from app.voice_studio.avatar_3d.renderer_cpu3d import AVATAR_3D_PRESETS, render_3d_avatar_frame
from app.voice_studio.avatar_3d.service import (
    Avatar3DCapability,
    Avatar3DRenderRequest,
    Avatar3DRenderResult,
    get_avatar_3d_capability,
    list_3d_presets,
    render_3d_avatar_video,
)
from app.voice_studio.avatar_3d.viseme_timeline import (
    Avatar3DFrameState,
    compute_viseme_and_gesture_timeline,
)

AVATAR_3D_ENABLED = True

__all__ = [
    "AVATAR_3D_ENABLED",
    "AVATAR_3D_PRESETS",
    "Avatar3DCapability",
    "Avatar3DFrameState",
    "Avatar3DRenderRequest",
    "Avatar3DRenderResult",
    "compute_viseme_and_gesture_timeline",
    "get_avatar_3d_capability",
    "list_3d_presets",
    "render_3d_avatar_frame",
    "render_3d_avatar_video",
]
