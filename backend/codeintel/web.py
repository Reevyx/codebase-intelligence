"""El mismo programa dentro del navegador (Pyodide): sin servidor, sin hilos y sin procesos.

La página entrega una lista de archivos, este módulo decide cuáles hace falta leer y el resto solo se nombra. Nada sale
del equipo: los archivos viven en la memoria de la pestaña y desaparecen al cerrarla.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import anyio.to_thread
from pathspec import GitIgnoreSpec

from .api.app import Services, create_app
from .config import Settings
from .ingestion import git
from .ingestion.classify import category_of, language_of
from .ingestion.engines import IMAGES, INSTALLED
from .ingestion.sources import Entry, LocalSource
from .services import execution
from .services.indexer import Indexer, too_big

MAX_READ = 400_000_000  # bytes de texto que se cargan en la memoria de la pestaña


async def _inline(func: Callable[..., Any], *args: Any, **_: Any) -> Any:
    return func(*args)


class BrowserSource(LocalSource):
    """El árbol tiene los archivos leídos y, de los demás, solo el nombre: su tamaño real viene de la lista."""

    sizes: dict[str, dict[str, int]] = {}
    heads: dict[str, dict[str, bytes]] = {}
    tracked: set[str] = set()  # de un repositorio: lo que está en Git cuenta aunque .gitignore lo nombre

    def __init__(self, root: Path, exclude: Iterable[str] = ()):
        super().__init__(root, exclude)
        self.known = self.sizes.get(str(root), {})

    def entries(self) -> Iterator[Entry]:
        for e in super().entries():
            e.size = self.known.get(e.path, e.size)
            yield e

    def _ignored(self, rel: str, specs: list[tuple[str, GitIgnoreSpec]]) -> bool:
        return super()._ignored(rel, [] if str(self.root) in self.tracked else specs)

    def header(self, entry: Entry) -> bytes:
        return self.heads.get(str(self.root), {}).get(entry.path) or super().header(entry)


class BrowserIndexer(Indexer):
    beat = 0.1  # aquí no hay disco: se puede contar más a menudo

    def _launch(self, args: tuple[dict, int, str, tuple[int, str]], wait: bool) -> None:
        self._guarded(*args)


class Engine:
    def __init__(self, base: str = "/ci", progress: Callable[[str], None] | None = None):
        anyio.to_thread.run_sync = _inline  # type: ignore[assignment]
        self.base = Path(base)
        self.commits: dict[str, git.GitInfo] = {}
        git.info = lambda root, ref="HEAD": self.commits.get(str(root))  # type: ignore[assignment]
        execution.status = lambda: {  # type: ignore[assignment]
            "available": False, "installed": False, "wsl": False, "web": True,
            "reason": "La página web no ejecuta programas. Para medir pruebas en un entorno aislado, usa la aplicación de Windows.",
        }  # fmt: skip
        s = self.services = Services(Settings(data_dir=self.base / "data"))
        s.indexer = BrowserIndexer(s.store, s.registry, s.settings)
        s.indexer.local_source = BrowserSource
        if progress:
            update = s.store.update_run

            def tell(rid: int, **kw: Any) -> None:
                update(rid, **kw)
                progress(
                    json.dumps({k: v for k, v in kw.items() if k in {"phase", "done", "total"}} | {"activity": s.indexer.activity(rid)})
                )

            s.store.update_run = tell  # type: ignore[method-assign]
        self.app = create_app()
        self.app.state.services = s

    # --- entrada de archivos ---

    def plan(self, name: str, listing: str, ignores: str = "{}", tracked: bool = False) -> str:
        """Crea el árbol con nombres vacíos y devuelve qué archivos hay que leer. `listing`: [[ruta, bytes], …]; una carpeta acaba en /."""
        rows: list[list[Any]] = json.loads(listing)
        root = self.base / "proyectos" / (re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(". ")[:80] or "proyecto")
        n = 2
        while root.exists():
            root = root.with_name(f"{re.sub(r' [(]\d+[)]$', '', root.name)} ({n})")
            n += 1
        root.mkdir(parents=True)
        made = {root}
        for path, _ in rows:
            parts = [p for p in path.split("/") if p]
            if not parts or ".." in parts:
                continue
            target = root.joinpath(*parts)
            folder = target if path.endswith("/") else target.parent
            if folder not in made:
                folder.mkdir(parents=True, exist_ok=True)
                made.add(folder)
            if not path.endswith("/"):
                target.touch()
        if tracked:
            BrowserSource.tracked.add(str(root))
        for path, text in json.loads(ignores).items():
            (root / path).write_text(text, "utf-8")
        sizes = BrowserSource.sizes[str(root)] = {p: int(size) for p, size in rows}
        read, total, dropped = [], 0, 0
        for e in sorted(BrowserSource(root).entries(), key=lambda e: e.size):
            if (
                e.skip
                or category_of(e.path, language_of(e.path)) in {"sensitive", "binary"}
                or too_big(e, self.services.settings.max_file_bytes)
            ):
                continue
            if total + e.size > MAX_READ:
                dropped += 1
                continue
            total += e.size
            read.append(e.path)
        unity = [re.compile(p, re.I) for engine, p, _ in INSTALLED if engine == "Unity"]
        heads = [p for p in sizes if any(rx.search(p.lower()) for rx in unity)][:20]
        heads += [e.path for e in BrowserSource(root).entries() if not e.skip and e.path.lower().endswith(IMAGES)][:60]  # sus medidas
        return json.dumps({"root": str(root), "read": read, "heads": heads, "bytes": total, "dropped": dropped})

    def head(self, root: str, path: str, data: bytes) -> None:
        BrowserSource.heads.setdefault(root, {})[path] = bytes(data)

    def add(
        self, root: str, name: str, origin: str = "local", commit: str = "", subject: str = "", date: str = "", branch: str = ""
    ) -> int:
        if commit:
            self.commits[root] = git.GitInfo(commit, branch, subject, date)
        return self.services.store.add_project(name, root, origin)

    def discard(self, root: str) -> None:
        target = Path(root)
        if (self.base / "proyectos") in target.parents:
            shutil.rmtree(target, ignore_errors=True)
        BrowserSource.sizes.pop(root, None)
        BrowserSource.heads.pop(root, None)

    # --- la misma API, sin red ---

    async def request(self, method: str, path: str, query: str = "", body: str = "") -> tuple[int, str, str]:
        sent = False
        status, kind, chunks = 500, "", []

        async def receive() -> dict[str, Any]:
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body.encode(), "more_body": False}

        async def send(m: dict[str, Any]) -> None:
            nonlocal status, kind
            if m["type"] == "http.response.start":
                status = m["status"]
                kind = next((v.decode() for k, v in m["headers"] if k.lower() == b"content-type"), "")
            elif m["type"] == "http.response.body":
                chunks.append(m.get("body", b""))

        gone = self.services.store.project(int(m[1])) if method == "DELETE" and (m := re.fullmatch(r"/api/projects/(\d+)", path)) else None
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
            "query_string": query.encode(), "root_path": "", "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")],
            "client": ("127.0.0.1", 0), "server": ("localhost", 80), "state": {},
        }  # fmt: skip
        await self.app(scope, receive, send)  # type: ignore[arg-type]
        if gone and status == 204:
            self.discard(gone["root"])
        return status, kind, b"".join(chunks).decode("utf-8", "replace")
