"""Orquestación del análisis: descubrir -> leer y clasificar -> analizar (con caché) -> enlazar -> diagnosticar -> guardar."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

from ..analyzers import Registry
from ..analyzers.light import LIGHT
from ..config import Settings
from ..graph.linker import JS, Linker
from ..ingestion import git
from ..ingestion.classify import category_of, language_of, looks_minified
from ..ingestion.engines import MAX_SCENE_BYTES, EngineReader, wants_scene
from ..ingestion.manifests import ManifestReader, is_manifest
from ..ingestion.sources import Entry, GitSource, LocalSource, Source
from ..models import FileFacts, FileRecord
from ..security.secrets import find_secrets
from ..storage.db import Store
from .activity import Activity, count
from .findings import build_findings

log = logging.getLogger("codeintel.indexer")
BATCH = 200


class Cancelled(Exception):
    pass


def decode(raw: bytes) -> str | None:
    """Texto con saltos normalizados, o None si es binario."""
    if b"\x00" in raw[:8000] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return None
    try:
        text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def too_big(e: Entry, limit: int) -> str:
    if e.size > (MAX_SCENE_BYTES if wants_scene(e.path) else limit) and not is_manifest(e.path):
        return f"supera el límite de {limit // 1000} kB"
    return "manifiesto demasiado grande" if e.size > 40_000_000 else ""


def stable_hash(text: str) -> str:
    """Hash del texto normalizado: el mismo archivo en el disco (CRLF) y en Git (LF) coincide."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class Indexer:
    beat = 0.3  # segundos entre avisos de progreso: cada uno es una escritura en el disco

    def __init__(self, store: Store, registry: Registry, settings: Settings):
        self.store, self.registry, self.settings = store, registry, settings
        self.local_source: type[LocalSource] = LocalSource  # el navegador pone aquí el suyo
        self._cancel: dict[int, threading.Event] = {}
        self._active: dict[tuple[int, str], int] = {}
        self._lock = threading.Lock()
        self._activity: dict[int, Activity] = {}

    def start(self, project: dict, ref: str = "", wait: bool = False) -> int:
        """Lanza un análisis. Si ya hay uno igual en curso, devuelve ese."""
        root = Path(project["root"])
        commit = git.resolve(root, ref) if ref else project["settings"].get("head", "")
        key = (project["id"], commit)
        with self._lock:
            if key in self._active:
                return self._active[key]
            rid = self.store.create_run(project["id"], commit)
            self._active[key] = rid
            self._cancel[rid] = threading.Event()
            self._activity[rid] = Activity()
        self._launch((project, rid, commit, key), wait)
        return rid

    def _launch(self, args: tuple[dict, int, str, tuple[int, str]], wait: bool) -> None:
        thread = threading.Thread(target=self._guarded, args=args, daemon=True, name=f"run-{args[1]}")
        thread.start()
        if wait:
            thread.join()

    def activity(self, rid: int) -> dict[str, Any] | None:
        """Qué está haciendo un análisis en marcha."""
        a = self._activity.get(rid)
        return a.snapshot() if a else None

    def cancel(self, rid: int) -> bool:
        event = self._cancel.get(rid)
        if event:
            event.set()
        return event is not None

    def _guarded(self, project: dict, rid: int, commit: str, key: tuple[int, str]) -> None:
        try:
            self._run(project, rid, commit)
            self.store.finish_run(rid, "done")
            self.store.prune(project["id"], self.settings.keep_runs)
        except Cancelled:
            self.store.finish_run(rid, "cancelled", "Cancelado por el usuario")
        except Exception as e:
            log.exception("análisis %s falló", rid)
            self.store.finish_run(rid, "failed", f"{type(e).__name__}: {str(e)[:300]}")
        finally:
            with self._lock:
                self._active.pop(key, None)
                self._cancel.pop(rid, None)
                self._activity.pop(rid, None)

    def _check(self, rid: int) -> None:
        if self._cancel[rid].is_set():
            raise Cancelled

    def _run(self, project: dict, rid: int, commit: str) -> None:
        t0 = time.perf_counter()
        root = Path(project["root"])
        exclude = project["settings"].get("exclude", [])
        source: Source = GitSource(root, commit, exclude) if commit else self.local_source(root, exclude)
        act = self._activity.setdefault(rid, Activity())
        self.store.update_run(rid, phase=act.step("Buscando los archivos"))
        entries: list[Entry] = []
        for e in source.entries():
            entries.append(e)
            if len(entries) % 500 == 0:
                self._check(rid)
                act.line(e.path)
                act.note(count(len(entries), "encontrado", "encontrados"))
                self.store.update_run(rid, done=len(entries))
            if len(entries) > self.settings.max_files:
                raise ValueError(f"el repositorio supera {self.settings.max_files} archivos; añade exclusiones en los ajustes")
        t_scan = time.perf_counter()
        skipped = sum(bool(e.skip) for e in entries)
        act.note(count(len(entries), "encontrado", "encontrados") + (f", {count(skipped, 'apartado', 'apartados')}" if skipped else ""))

        engine = EngineReader()
        files, facts, manifests, secrets, cached = self._parse(rid, source, entries, engine)
        by_entry = {e.path: e for e in entries}

        def header(path: str) -> bytes:
            return source.header(by_entry[path])

        self.store.update_run(rid, phase=act.step("Reconociendo de qué está hecho"), done=0, total=0)
        profile = engine.finish(files, facts, manifests, header)
        manifests.globals = {a["name"]: a["path"] for a in engine.autoloads}
        t_parse = time.perf_counter()

        self._check(rid)
        act.note(profile["label"] + (f", {count(len(profile['scenes']), 'escena', 'escenas')}" if profile["scenes"] else ""))
        self.store.update_run(rid, phase=act.step("Uniendo las piezas"))
        link = Linker(files, facts, manifests).run()
        act.note(count(len(link.edges), "conexión", "conexiones"))
        t_link = time.perf_counter()
        self._check(rid)
        self.store.update_run(rid, phase=act.step("Buscando problemas"))
        findings = build_findings(files, facts, link, manifests, secrets)
        act.note(count(len(findings), "aviso", "avisos"))

        info = git.info(root, "HEAD" if commit == project["settings"].get("head", "") else commit)
        code = [f for f in files if f.status in {"parsed", "partial", "failed"}]
        meta = {
            "git": info.__dict__ if info else None,
            "files": len(files),
            "indexed": len(code),
            "cached": cached,
            "loc": sum(f.loc for f in files if f.category in {"source", "test"}),
            "languages": _languages(files),
            "status": dict(Counter(f.status for f in files)),
            "categories": dict(Counter(f.category for f in files if f.status != "skipped")),
            "skipped": dict(Counter(f.reason for f in files if f.status == "skipped")),
            "symbols": dict(Counter(s.kind.value for f in facts.values() for s in f.symbols)),
            "kind": profile["kind"],
            "label": profile["label"],
            "edges": dict(Counter(e.kind.value for e in link.edges)),
            "calls": link.stats,
            "unresolved": dict(Counter(u.kind for u in link.unresolved)),
            "seconds": {
                "descubrimiento": round(t_scan - t0, 2),
                "análisis": round(t_parse - t_scan, 2),
                "enlace": round(t_link - t_parse, 2),
            },
        }
        self._check(rid)
        self.store.update_run(rid, phase=act.step("Guardando el resultado"))
        records = {
            "dependency": [d.model_dump() for d in manifests.dependencies],
            "config": [c.model_dump() for c in manifests.config],
            "description": [c.model_dump() for c in manifests.descriptions],
            "route": link.routes,
            "finding": [f.model_dump() for f in findings],
            "entrypoint": [{"path": p, **e.model_dump()} for p, f in facts.items() for e in f.entrypoints]
            + [{"path": p, **e.model_dump(), "declared": True} for p, e in manifests.entrypoints],
            "model": [{"path": p, **m.model_dump()} for p, f in facts.items() for m in f.models],
            "env": [{"path": p, **e.model_dump()} for p, f in facts.items() for e in f.env],
            "profile": [profile],
            "module_doc": [{"path": p, "doc": f.doc} for p, f in facts.items() if f.doc],
        }
        self.store.save_results(rid, files, facts, link.edges, link.unresolved, records)
        meta["seconds"]["total"] = round(time.perf_counter() - t0, 2)
        self.store.update_run(rid, commit_sha=info.commit if info else "", meta=meta, phase="Terminado")

    def _parse(self, rid: int, source: Source, entries: list[Entry], engine: EngineReader):
        files: list[FileRecord] = []
        facts: dict[str, FileFacts] = {}
        reader = ManifestReader()
        secrets: list[tuple[str, str, int]] = []
        pending: list[tuple[str, str, str, FileFacts]] = []
        cached = 0
        readable = []
        for e in entries:
            lang = language_of(e.path)
            category = category_of(e.path, lang)
            rec = FileRecord(path=e.path, language=lang, category=category, size=e.size)
            if e.skip:
                rec.status, rec.reason = "skipped", e.skip
            elif category in {"sensitive", "binary"}:
                rec.reason = "archivo sensible: no se lee su contenido" if category == "sensitive" else "archivo binario"
            elif reason := too_big(e, self.settings.max_file_bytes):
                rec.status, rec.reason = "skipped", reason
            else:
                readable.append((e, rec))
            files.append(rec)

        act = self._activity[rid]
        self.store.update_run(rid, phase=act.step("Leyendo los archivos"), done=0, total=len(readable))
        by_path = {e.path: rec for e, rec in readable}
        last = time.monotonic()
        for i, (e, data) in enumerate(source.read_many([e for e, _ in readable]), 1):
            self._check(rid)
            rec = by_path[e.path]
            if isinstance(data, OSError):
                rec.status, rec.reason = "failed", f"no se pudo leer: {data.strerror or data}"
            else:
                scenes = len(engine.scenes)
                cached += self._one(rec, data, reader, secrets, facts, pending, engine)
                act.read(rec, facts.get(e.path), engine.scenes[-1] if len(engine.scenes) > scenes else None)
            if len(pending) >= BATCH:
                self.store.put_facts(pending)
                pending.clear()
            if time.monotonic() - last > self.beat:
                act.note(f"{i} de {len(readable)}")
                self.store.update_run(rid, done=i)
                last = time.monotonic()
        self.store.put_facts(pending)
        act.note(count(len(readable), "leído", "leídos") + (f", {count(cached, 'sin cambios', 'sin cambios')}" if cached else ""))
        self.store.update_run(rid, done=len(readable))
        manifests = reader.finish()
        for path, message in manifests.errors:
            by_path[path].status, by_path[path].reason = "failed", message
        return files, facts, manifests, secrets, cached

    def _one(
        self,
        rec: FileRecord,
        data: bytes,
        reader: ManifestReader,
        secrets: list,
        facts: dict[str, FileFacts],
        pending: list,
        engine: EngineReader,
    ) -> int:
        text = decode(data)
        if text is None:
            rec.category, rec.reason = "binary", "archivo binario"
            return 0
        rec.sha, rec.loc = stable_hash(text), text.count("\n") + bool(text and not text.endswith("\n"))
        rec.language = rec.language or language_of(rec.path, text[:200])
        rec.category = category_of(rec.path, rec.language, text[:1500])
        if is_manifest(rec.path):
            reader.read(rec.path, text)
        engine.read(rec.path, text)
        if rec.category in {"source", "test", "config"} and not rec.path.endswith((".lock", "package-lock.json")):
            secrets += [(rec.path, kind, ln) for kind, ln in find_secrets(text)]
        if rec.category == "generated" or looks_minified(text):
            rec.category, rec.reason = "generated", "archivo generado: no se analiza"
            return 0
        analyzer = self.registry.get(rec.language)
        if analyzer is None:
            if rec.category in {"source", "test"} and rec.language not in {"html", "css", "scss", "sql"}:
                rec.reason = f"sin analizador para {rec.language}"
            return 0
        key = f"{analyzer.info.name}@{analyzer.info.version}"
        hit = self.store.get_facts(rec.sha, rec.language, key)
        if hit is None:
            hit = analyzer.analyze(text, rec.language)
            pending.append((rec.sha, rec.language, key, hit))
            fresh = 0
        else:
            fresh = 1
        facts[rec.path] = hit
        rec.status = "failed" if not hit.parse_ok else "partial" if hit.errors else "parsed"
        if hit.errors:
            first = hit.errors[0]
            rec.reason = f"{first.name} en la línea {first.line}" + (f": {first.detail}" if first.detail else "")
        return fresh


def _languages(files: list[FileRecord]) -> list[dict]:
    out: dict[str, dict] = {}
    for f in files:
        if f.language and f.category in {"source", "test"} and f.loc:
            name = "typescript" if f.language == "tsx" else f.language
            row = out.setdefault(
                name,
                {
                    "language": name,
                    "files": 0,
                    "loc": 0,
                    "support": "full"
                    if f.language in JS | {"python", "go", "java"}
                    else "light"
                    if f.language in LIGHT
                    else "syntax"
                    if f.language == "rust"
                    else "none",
                },
            )
            row["files"] += 1
            row["loc"] += f.loc
    return sorted(out.values(), key=lambda r: -r["loc"])
