"""El mismo programa dentro del navegador (Pyodide): sin servidor, sin hilos y sin procesos.

La página entrega una lista de archivos, este módulo decide cuáles hace falta leer y el resto solo se nombra. Nada sale
del equipo: los archivos viven en la memoria de la pestaña y `snapshot` y `pack` los convierten en datos que el navegador
guarda para la próxima visita.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import sqlite3
import zipfile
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
from .storage.db import SCHEMA_VERSION

MAX_READ = 400_000_000  # bytes de texto que se cargan en la memoria de la pestaña


async def _inline(func: Callable[..., Any], *args: Any, **_: Any) -> Any:
    return func(*args)


def _usable(path: Path) -> bool:
    """El índice guardado se puede leer y es de esta versión del programa."""
    c = sqlite3.connect(path)
    try:
        return bool(
            c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION and c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        )
    except sqlite3.DatabaseError:
        return False
    finally:
        c.close()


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
    def __init__(self, base: str = "/ci", progress: Callable[[str], None] | None = None, saved: bytes | None = None):
        """`saved` es lo que devolvió `snapshot` en otra visita. Si no se puede usar, se empieza de cero."""
        anyio.to_thread.run_sync = _inline  # type: ignore[assignment]
        self.base = Path(base)
        self.commits: dict[str, git.GitInfo] = {}
        git.info = lambda root, ref="HEAD": self.commits.get(str(root))  # type: ignore[assignment]
        execution.status = lambda: {  # type: ignore[assignment]
            "available": False, "installed": False, "wsl": False, "web": True,
            "reason": "La página web no ejecuta programas. Para medir pruebas en un entorno aislado, usa la aplicación de Windows.",
        }  # fmt: skip
        settings = Settings(data_dir=self.base / "data")
        if saved:
            settings.ensure()
            settings.db_path.write_bytes(bytes(saved))
            if not _usable(settings.db_path):
                settings.db_path.unlink()
        s = self.services = Services(settings)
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
        taken = {p["root"] for p in self.services.store.projects()}  # los guardados pueden no estar aún en la memoria
        n = 2
        while root.exists() or str(root) in taken:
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

    # --- recordar entre visitas ---

    def snapshot(self) -> bytes:
        """El índice, sin los hechos que solo sirven para volver a analizar ni los proyectos a medias."""
        copy = self.base / "copia.db"
        copy.unlink(missing_ok=True)
        c = sqlite3.connect(copy, isolation_level=None)
        try:
            self.services.store.conn.backup(c)
            c.execute("PRAGMA journal_mode=DELETE")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("DELETE FROM projects WHERE id NOT IN (SELECT project_id FROM runs WHERE status='done')")
            c.execute("DELETE FROM facts")
            c.execute("VACUUM")
        finally:
            c.close()
        data = copy.read_bytes()
        copy.unlink()
        return data

    def kept(self) -> list[int]:
        return [p["id"] for p in self.services.store.projects() if p["last_run"]]

    def pack(self, pid: int) -> bytes:
        """Los archivos de un proyecto. De los sensibles, como `.env`, solo se guarda el nombre."""
        root = Path((self.services.store.project(pid) or {})["root"])
        names, out = [], io.BytesIO()
        sizes = dict(BrowserSource.sizes.get(str(root), {}))
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(root).as_posix()
                if p.is_dir():
                    names.append(f"{rel}/")
                    continue
                names.append(rel)
                size = p.stat().st_size
                sizes.setdefault(rel, size)
                if size and category_of(rel, language_of(rel)) != "sensitive":
                    z.write(p, f"a/{rel}")
            for i, (_, head) in enumerate(heads := list(BrowserSource.heads.get(str(root), {}).items())):
                z.writestr(f"h/{i}", head)
            info = {"names": names, "sizes": sizes, "heads": [p for p, _ in heads], "tracked": str(root) in BrowserSource.tracked}
            z.writestr("info.json", json.dumps(info))
        return out.getvalue()

    def unpack(self, pid: int, data: bytes) -> None:
        root = Path((self.services.store.project(pid) or {})["root"])
        with zipfile.ZipFile(io.BytesIO(bytes(data))) as z:
            info = json.loads(z.read("info.json"))
            root.mkdir(parents=True, exist_ok=True)
            for name in info["names"]:
                target = root / name
                if name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.touch()
            for name in z.namelist():
                if name.startswith("a/"):
                    (root / name[2:]).write_bytes(z.read(name))
            BrowserSource.heads[str(root)] = {p: z.read(f"h/{i}") for i, p in enumerate(info["heads"])}
        BrowserSource.sizes[str(root)] = info["sizes"]
        if info["tracked"]:
            BrowserSource.tracked.add(str(root))

    def forget(self, pid: int) -> None:
        """Quita del índice un proyecto cuyos archivos ya no están guardados."""
        self.services.store.delete_project(pid)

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
