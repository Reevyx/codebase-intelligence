"""Orígenes de archivos: directorio local o un commit de Git leído sin tocar el árbol de trabajo."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pathspec import GitIgnoreSpec

from ..security.paths import safe_join
from . import git
from .classify import excluded_dir

UNITY_CACHE = {"Library", "Temp", "Logs", "UserSettings", "obj", "Obj"}


@dataclass
class Entry:
    path: str
    size: int = 0
    skip: str = ""  # motivo por el que no se leerá
    key: str = ""


class Source(Protocol):
    def entries(self) -> Iterator[Entry]: ...

    def read_many(self, entries: list[Entry]) -> Iterator[tuple[Entry, bytes | OSError]]: ...

    def header(self, entry: Entry) -> bytes: ...


class LocalSource:
    def __init__(self, root: Path, exclude: Iterable[str] = ()):
        self.root = Path(os.path.realpath(root))
        self.extra = GitIgnoreSpec.from_lines(exclude)

    def entries(self) -> Iterator[Entry]:
        yield from self._walk(self.root, "", [])

    def _walk(self, directory: Path, prefix: str, specs: list[tuple[str, GitIgnoreSpec]]) -> Iterator[Entry]:
        try:
            items = sorted(os.scandir(directory), key=lambda e: e.name)
        except OSError as e:
            yield Entry(prefix, skip=f"directorio ilegible: {e.strerror}")
            return
        if any(i.name == ".gitignore" and i.is_file(follow_symlinks=False) for i in items):
            try:
                lines = (directory / ".gitignore").read_text("utf-8", "replace").splitlines()
                specs = [*specs, (prefix, GitIgnoreSpec.from_lines(lines))]
            except (OSError, ValueError):
                yield Entry(f"{prefix}.gitignore", skip="reglas de exclusión ilegibles")
        unity = {"ProjectSettings", "Assets"} <= {i.name for i in items}
        for item in items:
            rel = prefix + item.name
            try:
                if item.is_symlink() or item.is_junction():
                    yield Entry(rel, skip="enlace simbólico no seguido")
                elif item.is_dir(follow_symlinks=False):
                    if item.name == ".git":
                        continue
                    if reason := excluded_dir(item.name) or ("caché de Unity" if unity and item.name in UNITY_CACHE else None):
                        yield Entry(rel + "/", skip=reason)
                    elif self._ignored(rel + "/", specs):
                        yield Entry(rel + "/", skip="excluido por reglas de exclusión")
                    else:
                        yield from self._walk(Path(item.path), rel + "/", specs)
                elif item.is_file(follow_symlinks=False):
                    skip = "excluido por reglas de exclusión" if self._ignored(rel, specs) else ""
                    yield Entry(rel, item.stat(follow_symlinks=False).st_size, skip)
            except OSError as e:
                yield Entry(rel, skip=f"ilegible: {e.strerror}")

    def _ignored(self, rel: str, specs: list[tuple[str, GitIgnoreSpec]]) -> bool:
        if self.extra.match_file(rel):
            return True
        for prefix, spec in reversed(specs):  # el .gitignore más profundo manda
            verdict = spec.check_file(rel[len(prefix) :]).include
            if verdict is not None:
                return verdict
        return False

    def read_many(self, entries: list[Entry]) -> Iterator[tuple[Entry, bytes | OSError]]:
        for e in entries:
            try:
                yield e, safe_join(self.root, e.path).read_bytes()
            except (OSError, ValueError) as err:
                yield e, err if isinstance(err, OSError) else OSError(str(err))

    def header(self, entry: Entry) -> bytes:
        """Primeros bytes de un archivo que no se lee entero."""
        try:
            with open(safe_join(self.root, entry.path), "rb") as f:
                return f.read(4096)
        except (OSError, ValueError):
            return b""


class GitSource:
    BATCH = 200

    def __init__(self, root: Path, commit: str, exclude: Iterable[str] = ()):
        self.root, self.commit = root, commit
        self.extra = GitIgnoreSpec.from_lines(exclude)

    def entries(self) -> Iterator[Entry]:
        seen: set[str] = set()
        for t in git.ls_tree(self.root, self.commit):
            parts = t.path.split("/")
            skipped = False
            for i, part in enumerate(parts[:-1]):
                if reason := excluded_dir(part):
                    folder = "/".join(parts[: i + 1]) + "/"
                    if folder not in seen:
                        seen.add(folder)
                        yield Entry(folder, skip=reason)
                    skipped = True
                    break
            if skipped:
                continue
            skip = {"120000": "enlace simbólico no seguido", "160000": "submódulo de Git"}.get(t.mode, "")
            if self.extra.match_file(t.path):
                skip = "excluido por reglas de exclusión"
            yield Entry(t.path, t.size, skip, t.sha)

    def read_many(self, entries: list[Entry]) -> Iterator[tuple[Entry, bytes | OSError]]:
        for i in range(0, len(entries), self.BATCH):
            chunk = entries[i : i + self.BATCH]
            blobs = git.read_blobs(self.root, [e.key for e in chunk])
            for e in chunk:
                yield e, blobs.get(e.key, OSError("objeto de Git ausente"))

    def header(self, entry: Entry) -> bytes:
        return b""
