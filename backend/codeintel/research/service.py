"""Investigación de dependencias en fuentes públicas, con citas, versiones y mínima divulgación."""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from urllib.parse import quote, urlencode, urlparse

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, Field

from ..models import Dependency, Evidence
from ..services.qa import STOP, plain, words
from .extract import parse_html, passages, relevant_links
from .web import Page, WebClient, WebError

HOUR = 3600.0
OSV_ECOSYSTEM = {"pypi": "PyPI", "npm": "npm", "go": "Go", "cargo": "crates.io"}
TRANSLATE = {
    "obsoleto": "deprecated",
    "obsoleta": "deprecated",
    "migrar": "migration",
    "migracion": "migration",
    "cambios": "changes",
    "cambio": "changes",
    "autenticacion": "authentication",
    "seguridad": "security",
    "configurar": "configuration",
    "errores": "errors",
    "error": "error",
    "instalar": "install",
    "consulta": "query",
    "consultas": "queries",
    "sesion": "session",
    "rutas": "routing",
    "ruta": "route",
    "estado": "state",
    "prueba": "testing",
    "pruebas": "testing",
    "tiempo": "timeout",
    "espera": "timeout",
    "validacion": "validation",
}


class SourceRef(BaseModel):
    id: str
    url: str
    title: str
    kind: str  # registro oficial | avisos de seguridad | versiones publicadas | documentación oficial | resultado de búsqueda
    primary: bool = True
    retrieved_at: str
    cached: bool = False
    excerpts: list[str] = Field(default_factory=list)


class WebClaim(BaseModel):
    text: str
    sources: list[str] = Field(default_factory=list)  # ids de SourceRef
    evidence: list[Evidence] = Field(default_factory=list)  # hechos del repositorio
    severity: str = ""


class Research(BaseModel):
    package: str
    ecosystem: str
    question: str
    installed: str = ""
    latest: str = ""
    repository: list[WebClaim] = Field(default_factory=list)
    external: list[WebClaim] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    unavailable: list[str] = Field(default_factory=list)
    sent: list[str] = Field(default_factory=list)


def version(raw: str) -> Version | None:
    try:
        return Version(raw.lstrip("v^~=> "))
    except InvalidVersion:
        return None


def minimize(question: str, private: set[str]) -> list[str]:
    """Términos genéricos de la pregunta: se eliminan rutas, identificadores del repositorio, literales y palabras vacías."""
    text = re.sub(r"`[^`]*`|\"[^\"]*\"|'[^']*'|\S*[/\\@]\S*|\S*_\S*|\b\w+\.\w+\b|\b[a-z]+[A-Z]\w*|\b[A-Z][a-z0-9]+[A-Z]\w*", " ", question)
    hidden = {plain(p) for p in private}
    out: list[str] = []
    for w in words(text):
        w = TRANSLATE.get(w, w)
        if len(w) > 2 and w not in STOP and w not in hidden and not w.isdigit() and w not in out:
            out.append(w)
    return out[:8]


class ResearchService:
    def __init__(self, web: WebClient):
        self.web = web

    @property
    def search_configured(self) -> bool:
        return bool(os.environ.get("BRAVE_API_KEY"))

    def plan(self, dep: Dependency, terms: list[str]) -> list[str]:
        """Lo que saldrá del equipo, para mostrarlo antes de consultar."""
        ver = dep.installed or "sin versión fijada"
        out = [f"Registro de {dep.ecosystem}: nombre del paquete «{dep.name}»"] if dep.ecosystem in {"pypi", "npm"} else []
        out.append(f"OSV (avisos de seguridad): «{dep.name}», {ver}")
        if dep.ecosystem in {"pypi", "npm"}:
            out.append("GitHub: versiones publicadas del repositorio público del paquete")
            out.append("Documentación oficial enlazada por el registro (los términos se comparan en tu equipo)")
        if self.search_configured and terms:
            out.append(f"Búsqueda web (Brave): «{dep.name} {' '.join(terms)}»")
        return out

    def run(self, dep: Dependency, question: str, private: set[str]) -> Research:
        if not dep.public:
            raise WebError(f"«{dep.name}» es una dependencia interna o privada; no se consulta en servicios externos")
        terms = [t for t in minimize(question, private) if t != dep.name.lower()]
        r = Research(package=dep.name, ecosystem=dep.ecosystem, question=question, installed=dep.installed, sent=self.plan(dep, terms))
        where = Evidence(path=dep.lock_path or dep.path, line=1 if dep.lock_path else dep.line)
        declared = Evidence(path=dep.path, line=dep.line)
        if dep.installed:
            r.repository.append(
                WebClaim(
                    text=f"El repositorio fija {dep.name} en la versión {dep.installed}.",
                    evidence=[declared, where] if dep.lock_path else [declared],
                )
            )
        else:
            r.repository.append(
                WebClaim(
                    text=f"El repositorio declara {dep.name} «{dep.spec or 'sin restricción'}», pero no fija la versión instalada.",
                    evidence=[declared],
                )
            )
        links: dict[str, str] = {}
        for step in (
            lambda: links.update(self._registry(r, dep)),
            lambda: self._advisories(r, dep),
            lambda: self._releases(r, links.get("repo", ""), terms),
            lambda: self._docs(r, links, set(terms)),
            lambda: self._search(r, dep, terms),
        ):
            try:
                step()
            except WebError as e:
                r.unavailable.append(str(e))
        return r

    @staticmethod
    def _source(
        r: Research, page: Page, title: str, kind: str, excerpts: list[str] | None = None, url: str = "", primary: bool = True
    ) -> str:
        sid = f"F{len(r.sources) + 1}"
        r.sources.append(
            SourceRef(
                id=sid,
                url=url or page.url,
                title=title or page.url,
                kind=kind,
                excerpts=excerpts or [],
                primary=primary,
                cached=page.cached,
                retrieved_at=datetime.fromtimestamp(page.retrieved_at, UTC).isoformat(timespec="seconds"),
            )
        )
        return sid

    def _registry(self, r: Research, dep: Dependency) -> dict[str, str]:
        if dep.ecosystem not in {"pypi", "npm"}:
            r.unavailable.append(f"no hay adaptador de registro para {dep.ecosystem}")
            return {}
        if dep.ecosystem == "pypi":
            page = self.web.get(f"https://pypi.org/pypi/{quote(dep.name)}/json", 6 * HOUR)
        else:
            page = self.web.get(f"https://registry.npmjs.org/{quote(dep.name, safe='@')}", 6 * HOUR)
        if page.status == 404:
            raise WebError(f"«{dep.name}» no existe en el registro público de {dep.ecosystem}")
        if page.status != 200:
            raise WebError(f"el registro de {dep.ecosystem} respondió con el estado {page.status}")
        d = page.json()
        return self._pypi(r, dep, page, d) if dep.ecosystem == "pypi" else self._npm(r, dep, page, d)

    def _versions(self, r: Research, dep: Dependency, latest: str, date: str, installed_date: str, src: str) -> None:
        r.latest = latest
        r.external.append(
            WebClaim(text=f"La última versión publicada es {latest}" + (f", del {date[:10]}." if date else "."), sources=[src])
        )
        mine, last = version(dep.installed) if dep.installed else None, version(latest)
        if mine and last:
            if mine >= last:
                r.external.append(WebClaim(text="La versión del repositorio está al día.", sources=[src]))
            else:
                gap = "mayor" if mine.major != last.major else "menor" if mine.minor != last.minor else "de corrección"
                r.external.append(
                    WebClaim(
                        text=f"La versión del repositorio ({dep.installed}{', del ' + installed_date[:10] if installed_date else ''}) está desactualizada: "
                        f"hay un salto de versión {gap} hasta {latest}.",
                        sources=[src],
                        severity="medium" if gap == "mayor" else "low",
                    )
                )

    def _pypi(self, r: Research, dep: Dependency, page: Page, d: dict) -> dict[str, str]:
        info, releases = d["info"], d.get("releases") or {}

        def when(v: str) -> str:
            return next((f["upload_time"] for f in releases.get(v) or []), "")

        src = self._source(
            r,
            page,
            f"{info['name']} en PyPI",
            "registro oficial",
            [info.get("summary") or ""],
            f"https://pypi.org/project/{quote(dep.name)}/",
        )
        self._versions(r, dep, info["version"], when(info["version"]), when(dep.installed), src)
        if any(f.get("yanked") for f in releases.get(dep.installed) or []):
            r.external.append(WebClaim(text=f"La versión {dep.installed} fue retirada por sus autores.", sources=[src], severity="high"))
        if any("Inactive" in c for c in info.get("classifiers") or []):
            r.external.append(WebClaim(text="El paquete se declara inactivo.", sources=[src], severity="high"))
        if info.get("requires_python"):
            r.external.append(WebClaim(text=f"La última versión requiere Python {info['requires_python']}.", sources=[src]))
        urls = {k.lower(): v for k, v in (info.get("project_urls") or {}).items() if v}
        docs = (
            next((v for k, v in urls.items() if "doc" in k), "")
            or info.get("docs_url")
            or info.get("home_page")
            or urls.get("homepage", "")
        )
        changes = next((v for k, v in urls.items() if re.search("change|release|history", k)), "")
        return {
            "docs": docs,
            "changelog": changes,
            "repo": next((v for v in urls.values() if re.match(r"https://github\.com/[^/]+/[^/]+", v)), ""),
        }

    def _npm(self, r: Research, dep: Dependency, page: Page, d: dict) -> dict[str, str]:
        latest, times = (d.get("dist-tags") or {}).get("latest", ""), d.get("time") or {}
        src = self._source(
            r, page, f"{dep.name} en npm", "registro oficial", [d.get("description") or ""], f"https://www.npmjs.com/package/{dep.name}"
        )
        self._versions(r, dep, latest, times.get(latest, ""), times.get(dep.installed, ""), src)
        versions = d.get("versions") or {}
        for v in dict.fromkeys(v for v in (dep.installed, latest) if v):
            if note := (versions.get(v) or {}).get("deprecated"):
                r.external.append(
                    WebClaim(text=f"La versión {v} está marcada como obsoleta: {str(note)[:300]}", sources=[src], severity="high")
                )
        repo = d.get("repository")
        url = (repo.get("url") if isinstance(repo, dict) else repo) or ""
        m = re.search(r"github\.com[/:]([^/]+/[^/#]+?)(?:\.git)?(?:#.*)?$", url)
        return {"docs": d.get("homepage") or "", "repo": f"https://github.com/{m[1]}" if m else ""}

    def _advisories(self, r: Research, dep: Dependency) -> None:
        eco = OSV_ECOSYSTEM.get(dep.ecosystem)
        if not eco:
            return
        if not dep.installed:
            r.unavailable.append("sin versión fijada no se puede determinar si algún aviso de seguridad afecta al repositorio")
            return
        page = self.web.post(
            "https://api.osv.dev/v1/query", {"package": {"name": dep.name, "ecosystem": eco}, "version": dep.installed.lstrip("v")}, HOUR
        )
        if page.status != 200:
            raise WebError(f"OSV respondió con el estado {page.status}")
        vulns = page.json().get("vulns") or []
        if not vulns:
            src = self._source(
                r,
                page,
                f"OSV: {dep.name} {dep.installed}",
                "avisos de seguridad",
                url="https://osv.dev/list?" + urlencode({"q": dep.name, "ecosystem": eco}),
            )
            r.external.append(
                WebClaim(text=f"OSV no registra avisos para {dep.name} {dep.installed}. Eso no garantiza que no existan.", sources=[src])
            )
        for v in vulns[:15]:
            fixed = sorted(
                {
                    e["fixed"]
                    for a in v.get("affected", [])
                    if a.get("package", {}).get("name", "").lower() == dep.name.lower()
                    for rng in a.get("ranges", [])
                    if rng.get("type") != "GIT"
                    for e in rng.get("events", [])
                    if "fixed" in e
                }
            )
            level = str((v.get("database_specific") or {}).get("severity", "")).lower()
            sev = {"critical": "high", "high": "high", "moderate": "medium", "medium": "medium", "low": "low"}.get(level, "medium")
            src = self._source(
                r,
                page,
                v["id"],
                "avisos de seguridad",
                [(v.get("summary") or v.get("details") or "")[:400]],
                f"https://osv.dev/vulnerability/{v['id']}",
            )
            alias = next((a for a in v.get("aliases", []) if a.startswith("CVE")), "")
            r.external.append(
                WebClaim(
                    text=f"{alias or v['id']}: {v.get('summary') or 'aviso sin resumen'}"
                    + (f" Corregido en {', '.join(fixed)}." if fixed else ""),
                    sources=[src],
                    severity=sev,
                )
            )

    def _releases(self, r: Research, repo: str, terms: list[str]) -> None:
        m = re.match(r"https://github\.com/([^/]+)/([^/#?]+)", repo)
        if not m:
            r.unavailable.append("el registro no enlaza un repositorio de GitHub; no se consultaron notas de versión")
            return
        page = self.web.get(
            f"https://api.github.com/repos/{m[1]}/{m[2].removesuffix('.git')}/releases?per_page=60",
            6 * HOUR,
            {"Accept": "application/vnd.github+json"},
        )
        if page.status in {403, 429}:
            raise WebError("GitHub limitó las consultas anónimas; inténtalo más tarde")
        if page.status != 200:
            raise WebError(f"GitHub respondió con el estado {page.status}")
        mine = version(r.installed) if r.installed else None
        newer = []
        for rel in page.json():
            tag = re.search(r"v?(\d+(?:\.\d+)+\S*)$", rel.get("tag_name") or "")
            v = version(tag[1]) if tag else None
            if v and not v.is_prerelease and (mine is None or v > mine):
                newer.append((v, rel))
        newer.sort(key=lambda t: t[0], reverse=True)
        want = {*terms, "breaking", "deprecat", "removed", "migration"}
        for _, rel in newer[:4]:
            blocks = [re.sub(r"[*_#`]|\[([^\]]*)\]\([^)]*\)", r"\1", ln).strip() for ln in (rel.get("body") or "").splitlines()]
            src = self._source(r, page, f"{m[2]} {rel['tag_name']}", "versiones publicadas", passages(blocks, want), rel["html_url"])
            r.external.append(WebClaim(text=f"{rel['tag_name']} se publicó el {(rel.get('published_at') or '')[:10]}.", sources=[src]))
        if mine and newer:
            r.external.append(
                WebClaim(
                    text=f"GitHub muestra {len(newer)} versiones estables posteriores a {r.installed} entre las 60 publicaciones más recientes.",
                    sources=[r.sources[-1].id],
                )
            )

    def _docs(self, r: Research, links: dict[str, str], terms: set[str]) -> None:
        start = links.get("docs", "").replace("http://", "https://", 1)
        if not start or urlparse(start).hostname in {"github.com", "www.github.com"}:
            r.unavailable.append("el registro no enlaza un sitio de documentación propio")
            return
        if not terms:
            return
        queue, found = [start], False
        seen: set[str] = set()
        while queue and len(seen) < 4:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            if not self.web.allowed(url):
                r.unavailable.append(f"{urlparse(url).hostname} no permite la consulta automática (robots.txt)")
                continue
            page = self.web.get(url, 24 * HOUR)
            if page.status != 200 or "html" not in page.content_type:
                continue
            title, blocks, anchors = parse_html(page.body, page.url)
            if ex := passages(blocks, terms):
                src = self._source(r, page, title, "documentación oficial", ex)
                r.external.append(WebClaim(text=f"La documentación oficial trata estos términos en «{title or page.url}».", sources=[src]))
                found = True
            if len(seen) == 1:
                queue += relevant_links(anchors, page.url, terms, 3)
        if not found:
            r.unavailable.append("ninguna página consultada de la documentación oficial menciona los términos de la pregunta")

    def _search(self, r: Research, dep: Dependency, terms: list[str]) -> None:
        key = os.environ.get("BRAVE_API_KEY")
        if not key or not terms:
            return
        page = self.web.get(
            "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": f"{dep.name} {' '.join(terms)}", "count": 5}),
            6 * HOUR,
            {"X-Subscription-Token": key, "Accept": "application/json"},
        )
        if page.status != 200:
            raise WebError(f"Brave Search respondió con el estado {page.status}")
        for hit in (page.json().get("web") or {}).get("results", [])[:5]:
            _, blocks, _ = parse_html(hit.get("description") or "", hit["url"])
            self._source(r, page, hit.get("title") or "", "resultado de búsqueda", blocks[:1], hit["url"], primary=False)
