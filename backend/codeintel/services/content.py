"""Lectura de contenido del repositorio con límites de raíz y redacción de secretos."""

from __future__ import annotations

import time
from pathlib import Path

from ..ingestion import git
from ..ingestion.sources import Entry, GitSource
from ..models import FileRecord
from ..security.paths import safe_join
from ..security.secrets import redact
from ..storage.db import Store
from .indexer import decode, stable_hash


class ContentError(ValueError):
    pass


class ContentService:
    def __init__(self, store: Store, max_bytes: int):
        self.store, self.max_bytes = store, max_bytes

    def _raw(self, root: Path, run: dict, path: str) -> bytes:
        try:
            if run["ref"]:
                safe_join(root, path)
                return git.run_git(root, "show", "--no-textconv", f"{run['commit_sha']}:./{path}")
            target = safe_join(root, path)
            if target.stat().st_size > self.max_bytes:
                raise ContentError("el archivo supera el tamaño máximo que se muestra")
            return target.read_bytes()
        except git.GitError as e:
            raise ContentError(str(e)) from e
        except OSError as e:
            raise ContentError(f"no se puede leer el archivo: {e.strerror}") from e

    def read(self, project: dict, run: dict, path: str) -> dict:
        record = self.store.file(run["id"], path)
        if record is None:
            raise ContentError("el archivo no pertenece al análisis seleccionado")
        base = {
            "path": path,
            "language": record["language"],
            "category": record["category"],
            "status": record["status"],
            "reason": record["reason"],
            "text": None,
            "redactions": 0,
            "stale": False,
        }
        if record["category"] == "sensitive":
            return {**base, "notice": "Archivo sensible: su contenido no se muestra."}
        if record["category"] == "binary" or record["status"] == "skipped":
            return {**base, "notice": f"Contenido no disponible: {record['reason'] or 'archivo binario'}."}
        raw = self._raw(Path(project["root"]), run, path)
        text = decode(raw)
        if text is None:
            return {**base, "notice": "Contenido no disponible: archivo binario."}
        clean, count = redact(text)
        return {**base, "text": clean, "redactions": count, "stale": stable_hash(text) != record["sha"]}

    def snippet(self, project: dict, run: dict, path: str, start: int, end: int, limit: int = 60) -> str:
        try:
            text = self.read(project, run, path)["text"]
        except ContentError:
            return ""
        return "\n".join((text or "").split("\n")[max(start - 1, 0) : min(end, start + limit - 1)])

    def grep(self, project: dict, run: dict, needle: str, limit: int = 200, budget: float = 8.0) -> dict:
        """Búsqueda léxica literal, sin distinguir mayúsculas, sobre los archivos indexados."""
        started, scanned = time.monotonic(), 0
        hits: list[dict] = []
        low = needle.lower()
        files = [f for f in self.store.files(run["id"]) if f.sha and f.category not in {"sensitive", "binary", "generated"}]
        truncated = ""
        for f, raw in self._read_all(Path(project["root"]), run, files):
            if len(hits) >= limit:
                truncated = f"se muestran los primeros {limit} resultados"
            elif time.monotonic() - started > budget:
                truncated = f"búsqueda detenida a los {budget:.0f} s tras {scanned} de {len(files)} archivos"
            if truncated:
                break
            scanned += 1
            text = decode(raw)
            if text is None or low not in text.lower():
                continue
            for i, ln in enumerate(redact(text)[0].split("\n"), 1):
                if low in ln.lower():
                    hits.append({"path": f.path, "line": i, "text": ln.strip()[:240]})
                    if len(hits) >= limit:
                        break
        return {"hits": hits, "scanned": scanned, "truncated": truncated}

    def _read_all(self, root: Path, run: dict, files: list[FileRecord]):
        if run["ref"]:
            source = GitSource(root, run["commit_sha"])
            by_path = {f.path: f for f in files}
            entries: list[Entry] = [e for e in source.entries() if not e.skip and e.path in by_path]
            for e, data in source.read_many(entries):
                if isinstance(data, bytes):
                    yield by_path[e.path], data
            return
        for f in files:
            try:
                yield f, safe_join(root, f.path).read_bytes()
            except (OSError, ValueError):
                continue
