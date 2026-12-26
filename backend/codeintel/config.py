"""Configuración por variables de entorno. Las claves nunca se guardan en disco ni se devuelven por la API."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FROZEN = getattr(sys, "frozen", False)  # aplicación empaquetada para Windows
RESOURCES = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)) if FROZEN else PROJECT_ROOT


def data_root() -> Path:
    """Junto al ejecutable, para no llenar otro disco; si ahí no se puede escribir, en la carpeta de la persona."""
    if not FROZEN:
        return PROJECT_ROOT / "data"
    beside = Path(sys.executable).resolve().parent / "datos"
    try:
        beside.mkdir(exist_ok=True)
        (beside / ".prueba").write_text("", "utf-8")
        (beside / ".prueba").unlink()
        return beside
    except OSError:
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CodebaseIntelligence"


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("CODEINTEL_DATA_DIR") or data_root()))
    max_file_bytes: int = field(default_factory=lambda: _int("CODEINTEL_MAX_FILE_BYTES", 1_500_000))
    max_files: int = field(default_factory=lambda: _int("CODEINTEL_MAX_FILES", 100_000))
    max_archive_bytes: int = field(default_factory=lambda: _int("CODEINTEL_MAX_ARCHIVE_BYTES", 2_000_000_000))
    keep_runs: int = field(default_factory=lambda: _int("CODEINTEL_KEEP_RUNS", 8))
    http_timeout: float = 20.0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "codeintel.db"

    @property
    def workspaces_dir(self) -> Path:
        """Clones y archivos extraídos."""
        return self.data_dir / "workspaces"

    def ensure(self) -> None:
        self.workspaces_dir.mkdir(parents=True, exist_ok=True)
