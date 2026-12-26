"""API HTTP. Solo traduce entre HTTP y servicios; la lógica de análisis vive fuera de este módulo."""

# Sin `from __future__ import annotations`: FastAPI debe poder evaluar los alias locales Svc, Project, Run y Node.

import logging
import os
import re
import shutil
import string
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from .. import __version__
from ..ai import providers
from ..ai.synthesis import bundle, synthesize
from ..analyzers import default_registry
from ..config import RESOURCES, Settings, data_root
from ..ingestion import archive, git
from ..ingestion.installed import installed_games
from ..models import Dependency
from ..research.service import ResearchService, minimize
from ..research.web import WebClient, WebError
from ..security.tls import system_context
from ..services import execution
from ..services.compare import CompareService
from ..services.content import ContentError, ContentService
from ..services.execution import ExecutionError, ExecutionService
from ..services.explain import ExplainService
from ..services.graphs import GraphService
from ..services.indexer import Indexer
from ..services.insight import InsightService, to_markdown
from ..services.pieces import PieceService
from ..services.qa import QAService
from ..services.replicate import ReplicateBody, ReplicateService
from ..storage.db import Store

log = logging.getLogger("codeintel.api")
GITHUB_URL = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", re.I)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


class Services:
    def __init__(self, settings: Settings):
        settings.ensure()
        self.settings = settings
        self.store = Store(settings.db_path)
        self.registry = default_registry()
        self.indexer = Indexer(self.store, self.registry, settings)
        self.graphs = GraphService(self.store)
        self.insight = InsightService(self.store, self.graphs)
        self.qa = QAService(self.store, self.graphs, self.insight)
        self.compare = CompareService(self.store, self.graphs)
        self.content = ContentService(self.store, settings.max_file_bytes)
        self.execution = ExecutionService(self.store, self.graphs)
        self.pieces = PieceService(self.graphs, self.insight)
        self.explain = ExplainService(self.graphs, self.pieces, self.content)
        self.replicate = ReplicateService(self.graphs, self.insight, self.pieces, self.content)
        self.research = ResearchService(WebClient(self.store, settings.http_timeout))


class NewProject(BaseModel):
    source: str = Field(min_length=1, max_length=2000)


class ProjectSettings(BaseModel):
    exclude: list[str] = Field(default_factory=list, max_length=200)


class AnalyzeBody(BaseModel):
    ref: str = Field("", max_length=300)


class AskBody(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    use_ai: bool = False
    allow_external: bool = False


class CompareBody(BaseModel):
    base: int
    head: int


class ResearchBody(BaseModel):
    ecosystem: str
    package: str
    question: str = Field("", max_length=1000)


class ExecuteBody(BaseModel):
    consent: bool = False
    download: bool = False
    packages: list[str] = Field(default_factory=list, max_length=200)
    target: str = Field("", max_length=1000)
    seconds: int = Field(300, ge=10, le=execution.MAX_SECONDS)


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        s = app.state.services = app.state.services or Services(settings or Settings())
        if n := s.store.recover():
            log.warning("%s análisis interrumpidos por un cierre anterior", n)
        yield

    app = FastAPI(
        title="Codebase Intelligence",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.services = None

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """La API lee archivos locales: se rechazan nombres de host ajenos (DNS rebinding) y peticiones de otros sitios (CSRF)."""
        host = re.sub(r":\d+$", "", request.headers.get("host", ""))
        if host not in LOCAL_HOSTS and host != "testserver":
            return JSONResponse({"detail": "host no permitido"}, 403)
        origin = request.headers.get("origin")
        if origin and (urlparse(origin).hostname or "") not in {"localhost", "127.0.0.1", "::1"}:
            return JSONResponse({"detail": "origen no permitido"}, 403)
        if request.headers.get("sec-fetch-site") == "cross-site" and request.url.path.startswith("/api"):
            return JSONResponse({"detail": "origen no permitido"}, 403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not request.url.path.startswith("/api/docs"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                "font-src 'self' data:; frame-ancestors 'none'; base-uri 'none'"
            )
        return response

    @app.exception_handler(git.GitError)
    @app.exception_handler(ContentError)
    @app.exception_handler(archive.ArchiveError)
    @app.exception_handler(ExecutionError)
    @app.exception_handler(WebError)
    @app.exception_handler(providers.AIError)
    async def expected(_: Request, e: Exception):
        return JSONResponse({"detail": str(e)}, 502 if isinstance(e, WebError | providers.AIError) else 400)

    def services(request: Request) -> Services:
        return request.app.state.services

    Svc = Annotated[Services, Depends(services)]

    def project_of(pid: int, s: Svc) -> dict:
        p = s.store.project(pid)
        if not p:
            raise HTTPException(404, "el proyecto no existe")
        return p

    Project = Annotated[dict, Depends(project_of)]

    def run_of(project: Project, s: Svc, run: int | None = None) -> dict:
        r = s.store.run(run) if run else project["last_run"]
        if not r or r["project_id"] != project["id"]:
            raise HTTPException(404, "el proyecto todavía no tiene un análisis terminado")
        if r["status"] != "done":
            raise HTTPException(409, "el análisis no ha terminado")
        return r

    Run = Annotated[dict, Depends(run_of)]

    def node_of(run: Run, s: Svc, id: str) -> str:
        g = s.graphs.get(run["id"])
        if id not in g.symbols and not (id.startswith("file:") and id[5:] in g.files) and id not in g.inc:
            raise HTTPException(404, "el elemento no existe en este análisis")
        return id

    Node = Annotated[str, Depends(node_of)]

    # --- sistema ---

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "data": str(data_root())}

    @app.get("/api/capabilities")
    def capabilities(s: Svc):
        ai = providers.from_env()
        return {
            "analyzers": [asdict(a.info) for a in s.registry.analyzers],
            "git": shutil.which("git") is not None,
            "ai": {
                "configured": ai is not None,
                "provider": ai.name if ai else "",
                "model": ai.model if ai else "",
                "local": bool(ai and ai.local),
            },
            "research": {"registries": ["PyPI", "npm", "OSV", "GitHub"], "search": s.research.search_configured},
            "execution": execution.status(),
            "binary": {"available": False, "reason": "No hay ningún adaptador de análisis binario implementado."},
            "data_dir": str(s.settings.data_dir),
        }

    @app.get("/api/fs")
    def browse(path: str = ""):
        """Lista carpetas para elegir un repositorio. No devuelve archivos salvo los comprimidos admitidos."""
        if not path:
            roots = [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")] if os.name == "nt" else ["/"]
            return {
                "path": "",
                "parent": None,
                "entries": [{"name": r, "path": r, "repo": False, "archive": False} for r in [*roots, str(Path.home())]],
            }
        base = Path(path)
        if not base.is_absolute() or path.startswith("\\\\") or not base.is_dir():
            raise HTTPException(400, "la carpeta no existe")
        entries = []
        try:
            for e in sorted(os.scandir(base), key=lambda e: e.name.lower()):
                try:
                    if e.is_dir() and not e.name.startswith((".", "$")):
                        entries.append(
                            {"name": e.name, "path": e.path, "repo": os.path.exists(os.path.join(e.path, ".git")), "archive": False}
                        )
                    elif e.name.lower().endswith(archive.SUFFIXES):
                        entries.append({"name": e.name, "path": e.path, "repo": False, "archive": True})
                except OSError:
                    continue
        except OSError as e:
            raise HTTPException(403, "no se puede leer la carpeta") from e
        return {"path": str(base), "parent": str(base.parent) if base.parent != base else "", "entries": entries[:1000]}

    # --- proyectos y análisis ---

    @app.get("/api/installed-games")
    def games():
        return installed_games()

    @app.post("/api/pick-folder")
    def pick_folder():
        """Abre el selector de carpetas de Windows en este equipo y devuelve lo elegido."""
        return {"path": ask_folder()}

    @app.get("/api/projects")
    def list_projects(s: Svc):
        return s.store.projects()

    @app.post("/api/projects", status_code=201)
    def add_project(body: NewProject, s: Svc):
        src = body.source.strip().strip('"')
        if re.match(r"^[a-z]+://", src) or src.startswith("git@"):
            name = re.sub(r"\.git$", "", src.rstrip("/").rsplit("/", 1)[-1])
            dest = s.settings.workspaces_dir / f"{re.sub(r'[^A-Za-z0-9._-]', '_', name)[:60]}-{uuid.uuid4().hex[:8]}"
            if shutil.which("git") is None and (gh := GITHUB_URL.match(src)):
                root = _download_github(gh[1], gh[2], dest, s.settings)
                return s.store.project(s.store.add_project(name, str(root), src))
            try:
                git.clone(src, dest)
            except git.GitError:
                if dest.exists():
                    _remove_tree(dest)
                raise
            pid = s.store.add_project(name, str(dest), src)
            s.store.save_settings(pid, {"head": git.resolve(dest, "HEAD")})  # la copia no cambia: se analiza siempre ese commit
            return s.store.project(pid)
        path = Path(src)
        if not path.is_absolute() or src.startswith("\\\\"):
            raise HTTPException(400, "indica una ruta local completa, por ejemplo D:\\proyectos\\mi-app, o una URL https de Git")
        if archive.is_archive(path):
            dest = s.settings.workspaces_dir / f"{re.sub(r'[^A-Za-z0-9._-]', '_', path.name.split('.')[0])[:60]}-{uuid.uuid4().hex[:8]}"
            archive.extract(path, dest, s.settings.max_archive_bytes)
            inner = list(dest.iterdir())
            root = inner[0] if len(inner) == 1 and inner[0].is_dir() else dest
            return s.store.project(s.store.add_project(path.name, str(root), str(path)))
        if not path.is_dir():
            raise HTTPException(400, "la carpeta no existe o no es un archivo .zip o .tar admitido")
        root = Path(os.path.realpath(path))
        if root.parent == root:
            raise HTTPException(400, "elige la carpeta del proyecto, no la raíz de una unidad")
        return s.store.project(s.store.add_project(root.name, str(root), "local"))

    @app.get("/api/projects/{pid}")
    def get_project(project: Project):
        return project

    @app.delete("/api/projects/{pid}", status_code=204)
    def delete_project(project: Project, s: Svc):
        """Borra el índice y, si la aplicación lo descargó, su copia. Nunca toca un repositorio local de la persona."""
        if any(r["status"] == "running" for r in s.store.runs(project["id"])):
            raise HTTPException(409, "cancela el análisis en curso antes de quitar el proyecto")
        s.execution.cancel(project["id"])
        s.store.delete_project(project["id"])
        root, base = Path(project["root"]), s.settings.workspaces_dir.resolve()
        if project["origin"] != "local" and base in root.parents:
            _remove_tree(base / root.relative_to(base).parts[0])

    @app.put("/api/projects/{pid}/settings")
    def save_settings(project: Project, body: ProjectSettings, s: Svc):
        s.store.save_settings(project["id"], {**project["settings"], "exclude": [e.strip() for e in body.exclude if e.strip()]})
        return s.store.project(project["id"])

    @app.post("/api/projects/{pid}/runs", status_code=202)
    def analyze(project: Project, body: AnalyzeBody, s: Svc):
        if not Path(project["root"]).is_dir():
            raise HTTPException(400, "la carpeta del proyecto ya no existe o su disco no está conectado")
        if body.ref:
            commit = git.resolve(Path(project["root"]), body.ref)
            if done := s.store.latest_run(project["id"], commit):
                return done  # un commit no cambia: se reutiliza su análisis
        return s.store.run(s.indexer.start(project, body.ref))

    @app.get("/api/projects/{pid}/runs")
    def runs(project: Project, s: Svc):
        return s.store.runs(project["id"])

    @app.get("/api/runs/{rid}")
    def run_status(rid: int, s: Svc):
        r = s.store.run(rid)
        if not r:
            raise HTTPException(404, "el análisis no existe")
        activity = s.indexer.activity(rid)
        done = max(r["done"], activity["done"]) if activity and r["total"] else r["done"]
        return {**r, "done": done, "activity": activity}

    @app.post("/api/runs/{rid}/cancel")
    def cancel(rid: int, s: Svc):
        return {"cancelled": s.indexer.cancel(rid)}

    @app.get("/api/projects/{pid}/refs")
    def refs(project: Project):
        return git.refs(Path(project["root"]))

    # --- exploración ---

    @app.get("/api/projects/{pid}/overview")
    def overview(run: Run, s: Svc):
        return s.insight.overview(run["id"])

    @app.get("/api/projects/{pid}/profile")
    def profile(project: Project, run: Run, s: Svc):
        """Qué es el proyecto, en qué piezas se divide y, si es un juego, sus escenas, controles y recursos."""
        data = s.pieces.profile(run["id"])
        return {
            **data,
            "name": data.get("title") or project["name"],
            "pieces": s.pieces.pieces(run["id"]),
            "entrypoints": s.insight.entrypoints(run["id"])[:6],
        }

    @app.get("/api/projects/{pid}/explain")
    def explain(project: Project, run: Run, s: Svc, path: str = ""):
        """Para qué sirve cada archivo o, con `path`, qué hace cada función de uno."""
        if not path:
            return s.explain.summary(project, run)
        if path not in s.graphs.get(run["id"]).files:
            raise HTTPException(404, "el archivo no pertenece al análisis")
        return s.explain.file(project, run, path)

    @app.post("/api/projects/{pid}/replicate")
    def replicate(project: Project, run: Run, body: ReplicateBody, s: Svc):
        return s.replicate.build(project, run, body)

    @app.get("/api/projects/{pid}/files")
    def files(run: Run, s: Svc):
        return [f.model_dump(exclude={"sha"}) for f in s.store.files(run["id"])]

    @app.get("/api/projects/{pid}/file")
    def file(project: Project, run: Run, path: str, s: Svc):
        return {**s.content.read(project, run, path), "symbols": s.store.symbols(run["id"], "path=?", path)}

    @app.get("/api/projects/{pid}/search")
    def search(
        project: Project,
        run: Run,
        s: Svc,
        q: Annotated[str, Query(min_length=1, max_length=200)],
        mode: Literal["symbol", "text"] = "symbol",
        kind: str = "",
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ):
        if mode == "text":
            return s.content.grep(project, run, q, limit)
        esc = q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        where = r"(id LIKE ? ESCAPE '\')"
        args: list[Any] = [f"sym:%::%{esc}%"]
        if kind:
            where, args = where + " AND kind=?", [*args, kind]
        hits = s.store.symbols(run["id"], where, *args)
        low = q.lower()
        hits.sort(
            key=lambda h: (
                h["name"].lower() != low,
                not h["name"].lower().startswith(low),
                low not in h["name"].lower(),
                len(h["qualname"]),
                h["path"],
            )
        )
        paths = [f.path for f in s.store.files(run["id"]) if low in f.path.lower() and f.status != "skipped"]
        return {"hits": hits[:limit], "total": len(hits), "files": sorted(paths, key=len)[:20]}

    @app.get("/api/projects/{pid}/symbol")
    def symbol(run: Run, node: Node, s: Svc):
        g = s.graphs.get(run["id"])
        answer = s.qa._symbol(run["id"], "", node)
        return {
            "node": g.node(node),
            "symbol": g.symbols.get(node),
            "sections": answer.sections,
            "limitations": answer.limitations,
            "children": [g.node(c) for c in g.children.get(node, [])],
        }

    @app.get("/api/projects/{pid}/calls")
    def calls(run: Run, node: Node, s: Svc, direction: Literal["callers", "callees"] = "callers"):
        return s.graphs.calls(run["id"], node, direction)

    @app.get("/api/projects/{pid}/impact")
    def impact(run: Run, node: Node, s: Svc):
        return s.graphs.impact(run["id"], [node])

    @app.get("/api/projects/{pid}/flow")
    def flow(run: Run, node: Node, s: Svc):
        return s.graphs.flow(run["id"], node)

    @app.get("/api/projects/{pid}/modules")
    def modules(run: Run, s: Svc):
        return s.graphs.modules(run["id"])

    @app.get("/api/projects/{pid}/modules/edge")
    def module_edge(run: Run, s: Svc, src: str, dst: str):
        return s.graphs.module_edges(run["id"], src, dst)

    @app.get("/api/projects/{pid}/graph")
    def graph(
        run: Run,
        s: Svc,
        level: Literal["file", "symbol"] = "file",
        focus: str = "",
        depth: Annotated[int, Query(ge=1, le=5)] = 1,
        external: bool = False,
        tests: bool = True,
        scope: str = "",
        limit: Annotated[int, Query(ge=10, le=600)] = 150,
    ):
        return s.graphs.view(run["id"], level, focus, depth, external, tests, scope, limit)

    @app.get("/api/projects/{pid}/routes")
    def routes(run: Run, s: Svc):
        return s.store.records(run["id"], "route")

    @app.get("/api/projects/{pid}/findings")
    def findings(run: Run, s: Svc):
        return {"findings": s.store.findings(run["id"]), "cycles": s.graphs.cycles(run["id"]), "orphans": s.graphs.orphans(run["id"])[:300]}

    @app.get("/api/projects/{pid}/dependencies")
    def dependencies(run: Run, s: Svc):
        return {
            "dependencies": s.insight.dependencies(run["id"]),
            "environment": s.insight.environment(run["id"]),
            "config": [c for c in s.store.records(run["id"], "config") if c["kind"] != "env"],
            "models": s.store.records(run["id"], "model"),
        }

    @app.get("/api/projects/{pid}/tests")
    def tests(run: Run, s: Svc):
        return s.insight.tests(run["id"])

    @app.get("/api/projects/{pid}/execution")
    def execution_state(project: Project, run: Run, s: Svc):
        return {"status": execution.status(), "job": s.execution.job(project["id"]), "result": s.execution.result(run["id"])}

    @app.get("/api/projects/{pid}/execution/plan")
    def execution_plan(project: Project, run: Run, s: Svc):
        return s.execution.plan(project, run)

    @app.post("/api/projects/{pid}/execution", status_code=202)
    def execute(project: Project, run: Run, body: ExecuteBody, s: Svc):
        if not body.consent:
            raise HTTPException(403, "hace falta tu autorización para ejecutar código del repositorio")
        return s.execution.start(project, run, body.packages, body.download, body.target, body.seconds)

    @app.post("/api/projects/{pid}/execution/cancel")
    def cancel_execution(project: Project, s: Svc):
        return {"cancelled": s.execution.cancel(project["id"])}

    @app.get("/api/projects/{pid}/execution/symbol")
    def execution_symbol(run: Run, node: Node, s: Svc):
        return s.execution.symbol(run["id"], node)

    @app.get("/api/projects/{pid}/report")
    def report(project: Project, run: Run, s: Svc, format: Literal["json", "md"] = "json"):
        sections = s.insight.report(run["id"])
        if format == "md":
            name = re.sub(r"[^A-Za-z0-9._-]", "_", project["name"])
            return PlainTextResponse(
                to_markdown(project["name"], run, sections),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="informe-{name}.md"'},
            )
        return sections

    # --- investigación ---

    @app.post("/api/projects/{pid}/ask")
    def ask(project: Project, run: Run, body: AskBody, s: Svc):
        answer = s.qa.answer(run["id"], body.question)
        if body.use_ai:
            provider = providers.from_env()
            if provider is None:
                raise HTTPException(409, "no hay ningún proveedor de IA configurado")
            if not provider.local and not body.allow_external:
                raise HTTPException(403, f"hace falta tu autorización para enviar fragmentos de código a {provider.name}")
            prompt, index = bundle(answer, s.content, project, run, provider.max_chars)
            answer.synthesis = synthesize(provider, prompt, index, set(s.graphs.get(run["id"]).files))
            answer.mode = "determinista + IA"
        data = answer.model_dump(mode="json")
        return {**data, "id": s.store.add_investigation(project["id"], run["id"], "pregunta", body.question, data)}

    @app.post("/api/projects/{pid}/ask/preview")
    def ask_preview(project: Project, run: Run, body: AskBody, s: Svc):
        """Texto exacto que se enviaría al proveedor de IA, para revisarlo antes de autorizar."""
        provider = providers.from_env()
        limit = provider.max_chars if provider else providers.MAX_CHARS
        prompt, index = bundle(s.qa.answer(run["id"], body.question), s.content, project, run, limit)
        return {"prompt": prompt, "files": sorted({e.path for e in index.values()}), "characters": len(prompt)}

    @app.get("/api/projects/{pid}/history")
    def history(project: Project, s: Svc):
        return s.store.investigations(project["id"])

    @app.get("/api/projects/{pid}/history/{iid}")
    def history_item(project: Project, iid: int, s: Svc):
        item = s.store.investigation(project["id"], iid)
        if not item:
            raise HTTPException(404, "la investigación no existe")
        return item

    @app.post("/api/projects/{pid}/compare")
    def compare(project: Project, body: CompareBody, s: Svc):
        for rid in (body.base, body.head):
            r = s.store.run(rid)
            if not r or r["project_id"] != project["id"] or r["status"] != "done":
                raise HTTPException(404, "uno de los análisis no existe o no ha terminado")
        return s.compare.compare(body.base, body.head)

    def dependency(run: dict, body: ResearchBody, s: Services) -> tuple[Dependency, set[str]]:
        options = [d for d in s.store.dependencies(run["id"]) if d.ecosystem == body.ecosystem and d.name == body.package]
        if not options:
            raise HTTPException(404, "esa dependencia no está declarada en el repositorio")
        names = {x["name"] for x in s.graphs.get(run["id"]).symbols.values()}
        return max(options, key=lambda d: bool(d.installed)), names

    @app.post("/api/projects/{pid}/research/plan")
    def research_plan(run: Run, body: ResearchBody, s: Svc):
        dep, private = dependency(run, body, s)
        return {"public": dep.public, "sent": s.research.plan(dep, minimize(body.question, private)) if dep.public else []}

    @app.post("/api/projects/{pid}/research")
    def research(project: Project, run: Run, body: ResearchBody, s: Svc):
        dep, private = dependency(run, body, s)
        data = s.research.run(dep, body.question, private).model_dump(mode="json")
        title = f"{dep.name}: {body.question}" if body.question else dep.name
        return {**data, "id": s.store.add_investigation(project["id"], run["id"], "documentación", title, data)}

    # --- interfaz compilada ---

    dist = RESOURCES / "frontend" / "dist"

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "ruta de API desconocida")
        target = (dist / path).resolve()
        if path and dist.resolve() in target.parents and target.is_file():
            return FileResponse(target)
        if (dist / "index.html").is_file():
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
        return PlainTextResponse("La interfaz no está compilada. Ejecuta scripts/build.ps1.", 503)

    return app


def ask_folder() -> str:
    try:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
    except Exception as e:  # sin escritorio o sin Tk
        raise HTTPException(501, "no se puede abrir el selector de carpetas aquí: escribe la ruta") from e
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        return (
            str(Path(p))
            if (p := filedialog.askdirectory(parent=root, title="Elige la carpeta del proyecto o del juego", mustexist=True))
            else ""
        )
    finally:
        root.destroy()


def _download_github(owner: str, repo: str, dest: Path, settings: Settings) -> Path:
    """Sin Git instalado: descarga el ZIP público de la rama principal y lo extrae con los mismos límites que cualquier otro."""
    dest.mkdir(parents=True)
    packed = dest.with_suffix(".zip")
    try:
        url = f"https://codeload.github.com/{owner}/{repo}/zip/HEAD"
        with (
            httpx.stream("GET", url, timeout=settings.http_timeout, follow_redirects=False, verify=system_context()) as r,
            packed.open("wb") as f,
        ):
            if r.status_code != 200:
                raise git.GitError("ese repositorio no existe, está vacío o es privado")
            size = 0
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > settings.max_archive_bytes:
                    raise git.GitError("el repositorio supera el tamaño máximo")
                f.write(chunk)
        archive.extract(packed, dest, settings.max_archive_bytes)
    except (httpx.HTTPError, git.GitError, archive.ArchiveError) as e:
        _remove_tree(dest)
        raise e if not isinstance(e, httpx.HTTPError) else git.GitError("no se pudo descargar el repositorio de GitHub") from e
    finally:
        packed.unlink(missing_ok=True)
    inner = list(dest.iterdir())
    return inner[0] if len(inner) == 1 and inner[0].is_dir() else dest


def _remove_tree(path: Path) -> None:
    def retry(fn, p, _):  # los objetos de Git son de solo lectura en Windows
        os.chmod(p, 0o700)
        fn(p)

    if path.exists():  # puede haberse borrado a mano o, en el navegador, no haberse traído aún a la memoria
        shutil.rmtree(path, onexc=retry)
