"""Extracción segura de archivos .zip y .tar.*: sin rutas absolutas, `..`, enlaces ni bombas de descompresión."""

from __future__ import annotations

import shutil
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import IO

from ..security.paths import PathViolation, safe_join


class ArchiveError(ValueError):
    pass


SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")
MAX_MEMBERS = 200_000


def is_archive(path: Path) -> bool:
    return path.is_file() and path.name.lower().endswith(SUFFIXES)


def extract(archive: Path, dest: Path, max_bytes: int) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    total = count = 0
    try:
        for name, stream in _members(archive):
            count += 1
            if count > MAX_MEMBERS:
                raise ArchiveError("el archivo contiene demasiados elementos")
            target = safe_join(dest, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with stream, open(target, "wb") as out:
                while chunk := stream.read(1 << 16):
                    total += len(chunk)  # se cuentan bytes reales; la cabecera puede mentir
                    if total > max_bytes:
                        raise ArchiveError("el contenido descomprimido supera el límite configurado")
                    out.write(chunk)
    except (PathViolation, zipfile.BadZipFile, tarfile.TarError, OSError, EOFError) as e:
        shutil.rmtree(dest, ignore_errors=True)
        raise ArchiveError(f"archivo rechazado: {e}") from e
    except ArchiveError:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    return count


def _members(archive: Path) -> Iterator[tuple[str, IO[bytes]]]:
    if archive.name.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for i in z.infolist():
                is_link = (i.external_attr >> 16) & 0o170000 == 0o120000
                if not i.is_dir() and not is_link:
                    yield i.filename, z.open(i)
    else:
        with tarfile.open(archive) as t:
            for m in t:
                stream = t.extractfile(m) if m.isfile() else None
                if stream:
                    yield m.name.removeprefix("./"), stream
