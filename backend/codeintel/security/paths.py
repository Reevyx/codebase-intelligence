"""Límites de la raíz del repositorio. Todo acceso a archivos analizados pasa por aquí."""

from __future__ import annotations

import os
from pathlib import Path


class PathViolation(ValueError):
    pass


def safe_join(root: Path, rel: str) -> Path:
    """Une `rel` a `root` y garantiza que el destino real (enlaces resueltos) siga dentro."""
    if not rel or "\x00" in rel:
        raise PathViolation("ruta vacía o con bytes nulos")
    norm = rel.replace("\\", "/")
    if norm.startswith("/") or ":" in norm:  # ':' cubre unidades y flujos alternativos NTFS
        raise PathViolation("la ruta debe ser relativa a la raíz del repositorio")
    if ".." in norm.split("/"):
        raise PathViolation("la ruta sale de la raíz del repositorio")
    real_root = Path(os.path.realpath(root))
    target = Path(os.path.realpath(real_root / norm))
    if target != real_root and real_root not in target.parents:
        raise PathViolation("la ruta sale de la raíz del repositorio")
    return target


def is_inside(root: Path, target: Path) -> bool:
    real_root = Path(os.path.realpath(root))
    real = Path(os.path.realpath(target))
    return real == real_root or real_root in real.parents
