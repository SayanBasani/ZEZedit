"""Managed storage directory layout separated cleanly by lifecycle and immutability."""

from dataclasses import dataclass
from pathlib import Path

from app.core.errors import NotFoundError, ValidationError
from app.core.security import validate_storage_root_path


@dataclass(frozen=True)
class StorageLayout:
    """Resolved storage subdirectories under the validated ZEZEDIT_STORAGE_ROOT."""

    root: Path
    db: Path
    media: Path
    proxies: Path
    thumbnails: Path
    analysis: Path
    timelines: Path
    shorts: Path
    exports: Path
    temp: Path
    backups: Path
    logs: Path
    characters: Path = Path()

    @classmethod
    def from_root(cls, storage_root: Path) -> "StorageLayout":
        validated_root = validate_storage_root_path(storage_root)
        return cls(
            root=validated_root,
            db=validated_root / "db",
            media=validated_root / "media",
            proxies=validated_root / "proxies",
            thumbnails=validated_root / "thumbnails",
            analysis=validated_root / "analysis",
            timelines=validated_root / "timelines",
            shorts=validated_root / "shorts",
            exports=validated_root / "exports",
            temp=validated_root / "temp",
            backups=validated_root / "backups",
            logs=validated_root / "logs",
            characters=validated_root / "characters",
        )

    def ensure_directories(self) -> None:
        """Create all managed directories if missing."""
        char_dir = self.characters if str(self.characters) not in ("", ".") else self.root / "characters"
        for folder in (
            self.root,
            self.db,
            self.media,
            self.proxies,
            self.thumbnails,
            self.analysis,
            char_dir,
            self.timelines,
            self.shorts,
            self.exports,
            self.temp,
            self.backups,
            self.logs,
        ):
            folder.mkdir(parents=True, exist_ok=True)

    @property
    def db_file(self) -> Path:
        return self.db / "zezedit.db"


def resolve_managed_path(storage_root: Path, relative_or_subpath: str) -> Path:
    """Resolve a managed media/export path strictly inside storage_root."""
    if not relative_or_subpath or not str(relative_or_subpath).strip():
        raise ValidationError("Asset storage path is empty.")
    root = storage_root.resolve()
    raw = Path(relative_or_subpath)
    candidate = raw if raw.is_absolute() else (root / "media" / raw)
    if not candidate.exists():
        candidate_root = root / raw
        if candidate_root.exists():
            candidate = candidate_root
    if candidate.is_symlink():
        raise ValidationError("Symlink asset paths are not permitted.")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise ValidationError("Asset path escapes the managed storage root.")
    if not resolved.exists() or not resolved.is_file():
        raise NotFoundError("Source media file was not found on disk.")
    return resolved
