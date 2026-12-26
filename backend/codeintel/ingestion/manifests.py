"""Lectura de manifiestos: dependencias, configuración, puntos de entrada declarados, workspaces y alias."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import PurePosixPath
from typing import Any

import yaml
from pydantic import BaseModel, Field

from ..models import Dependency, NamedFact
from ..security.secrets import redact
from .classify import REQUIREMENTS


class ConfigEntry(BaseModel):
    kind: str  # script | service | ci | docker | env | build
    name: str
    value: str = ""
    path: str
    line: int = 1


class ManifestData(BaseModel):
    dependencies: list[Dependency] = Field(default_factory=list)
    config: list[ConfigEntry] = Field(default_factory=list)
    entrypoints: list[tuple[str, NamedFact]] = Field(default_factory=list)
    packages: dict[str, dict[str, Any]] = Field(default_factory=dict)  # paquete npm interno -> {dir, main}
    own: set[str] = Field(default_factory=set)  # paquetes de Python que define el propio repositorio
    aliases: list[tuple[str, str, list[str]]] = Field(default_factory=list)  # (ámbito, patrón, destinos)
    base_urls: dict[str, str] = Field(default_factory=dict)
    go_modules: dict[str, str] = Field(default_factory=dict)  # módulo de Go -> carpeta
    errors: list[tuple[str, str]] = Field(default_factory=list)
    descriptions: list[ConfigEntry] = Field(default_factory=list)
    globals: dict[str, str] = Field(default_factory=dict)  # nombre global de Godot -> script que lo define


def is_manifest(path: str) -> bool:
    n = PurePosixPath(path).name.lower()
    return (
        n
        in {
            "package.json",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "pyproject.toml",
            "poetry.lock",
            "uv.lock",
            "go.mod",
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "cargo.toml",
            "jsconfig.json",
            "procfile",
            "packages.config",
            ".env.example",
            ".env.sample",
            ".env.template",
        }
        or n.endswith((".csproj", ".vcxproj"))
        or REQUIREMENTS.search(path) is not None
        or (n.startswith("tsconfig") and n.endswith(".json"))
        or n == "dockerfile"
        or n.startswith("dockerfile.")
        or re.fullmatch(r"(docker-)?compose[\w.\-]*\.ya?ml", n) is not None
        or ".github/workflows/" in path
        or n == ".gitlab-ci.yml"
    )


def norm_pypi(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _line(text: str, needle: str, start: int = 0) -> int:
    i = text.find(needle, start)
    return text.count("\n", 0, i) + 1 if i >= 0 else 1


def _dir(path: str) -> str:
    d = str(PurePosixPath(path).parent)
    return "" if d == "." else d


def _join(base: str, rel: str) -> str:
    parts: list[str] = [p for p in base.split("/") if p]
    for p in rel.replace("\\", "/").split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p and p != ".":
            parts.append(p)
    return "/".join(parts)


def strip_jsonc(text: str) -> str:
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*[\s\S]*?\*/', lambda m: m.group(1) or "", text)
    return re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m.group(1) or "", text)


REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._\-]*)\s*(?:\[[^\]]*\])?\s*([^;#@]*)(@\s*\S+)?")


def _pep508(raw: str) -> tuple[str, str, bool] | None:
    m = REQ.match(raw)
    if not m:
        return None
    return m.group(1), m.group(2).strip(), not m.group(3)


def _pinned(spec: str) -> str:
    m = re.fullmatch(r"={2,3}\s*([\w.!+\-]+)", spec.strip())
    return m.group(1) if m else ""


class ManifestReader:
    def __init__(self) -> None:
        self.data = ManifestData()
        self.locks: list[tuple[str, str, str, str, str]] = []  # (ecosistema, dir, nombre, versión, ruta)

    def read(self, path: str, text: str) -> None:
        name = PurePosixPath(path).name.lower()
        try:
            if name == "package.json":
                self._package_json(path, text)
            elif name == "package-lock.json":
                for key, v in json.loads(text).get("packages", {}).items():
                    if key.startswith("node_modules/") and "/node_modules/" not in key and isinstance(v, dict):
                        self.locks.append(("npm", _dir(path), key[13:], str(v.get("version", "")), path))
            elif name == "yarn.lock":
                for m in re.finditer(r'^"?((?:@[^@/\s"]+/)?[^@\s"]+)@[^\n]*:\n\s+version:?\s+"?([^"\s]+)', text, re.M):
                    self.locks.append(("npm", _dir(path), m.group(1), m.group(2), path))
            elif name == "pnpm-lock.yaml":
                self._pnpm(path, text)
            elif name == "pyproject.toml":
                self._pyproject(path, text)
            elif name in {"poetry.lock", "uv.lock"}:
                for p in tomllib.loads(text).get("package", []):
                    self.locks.append(("pypi", _dir(path), norm_pypi(p["name"]), str(p.get("version", "")), path))
            elif REQUIREMENTS.search(path):
                self._requirements(path, text)
            elif name == "go.mod":
                if own := re.search(r"^module\s+\"?([^\s\"]+)", text, re.M):
                    self.data.go_modules[own[1]] = _dir(path)
                for i, ln in enumerate(text.splitlines(), 1):
                    if g := re.match(r"\s*(?:require\s+)?([\w.\-]+\.[\w.\-]+/\S+)\s+(v\S+)", ln):
                        self._dep("go", g[1], g[2], path, i, installed=g[2])
            elif name == "pom.xml":
                self._pom(path, text)
            elif name.startswith("build.gradle"):
                for g in re.finditer(r"^\s*(\w+)\s*\(?\s*[\"']([\w.\-]+):([\w.\-]+)(?::([^\"'@]+))?[\"']", text, re.M):
                    if re.search(r"(implementation|api|compile|compileOnly|runtime|runtimeOnly)$", g[1], re.I):
                        version, scope = g[4] or "", "dev" if g[1].startswith("test") else "runtime"
                        self._dep("maven", f"{g[2]}:{g[3]}", version, path, text.count("\n", 0, g.start(2)) + 1, scope)
            elif name.endswith((".csproj", ".vcxproj")) or name == "packages.config":
                for g in re.finditer(r"<(?:PackageReference\s+Include|package\s+id)=\"([^\"]+)\"(?:\s+[Vv]ersion=\"([^\"]*)\")?", text):
                    self._dep("nuget", g[1], g[2] or "", path, text.count("\n", 0, g.start()) + 1, installed=g[2] or "")
            elif name == "cargo.toml":
                self._cargo(path, text)
            elif name.startswith("tsconfig") or name == "jsconfig.json":
                self._tsconfig(path, text)
            elif name.startswith("dockerfile"):
                for i, ln in enumerate(text.splitlines(), 1):
                    if g := re.match(r"\s*(FROM|CMD|ENTRYPOINT|EXPOSE)\s+(.+)", ln, re.I):
                        self._cfg("docker", g[1].upper(), g[2], path, i)
            elif name == "procfile":
                for i, ln in enumerate(text.splitlines(), 1):
                    if ":" in ln:
                        k, _, v = ln.partition(":")
                        self._cfg("service", k, v, path, i)
            elif name.startswith(".env"):
                for i, ln in enumerate(text.splitlines(), 1):
                    if g := re.match(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*=", ln):
                        self._cfg("env", g[1], "", path, i)
            elif name.endswith((".yml", ".yaml")):
                self._yaml(path, text)
        except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError, RecursionError) as e:
            self.data.errors.append((path, f"manifiesto ilegible: {type(e).__name__}: {str(e)[:200]}"))

    def finish(self) -> ManifestData:
        """Asocia cada dependencia con el lockfile más cercano hacia la raíz."""
        index = {(e, d, n): (v, p) for e, d, n, v, p in self.locks}
        for dep in self.data.dependencies:
            if dep.name in self.data.packages:
                dep.public = False
            folder = _dir(dep.path)
            key = norm_pypi(dep.name) if dep.ecosystem == "pypi" else dep.name
            while True:
                if hit := index.get((dep.ecosystem, folder, key)):
                    dep.installed, dep.lock_path = hit
                    break
                if not folder:
                    break
                folder = _dir(folder)
        return self.data

    # --- formatos ---

    def _pom(self, path: str, text: str) -> None:
        """Dependencias de Maven. Con expresiones regulares: un XML ajeno puede traer entidades maliciosas."""
        clean = re.sub(r"<!--[\s\S]*?-->|<(build|profiles|dependencyManagement)>[\s\S]*?</\1>", lambda m: "\n" * m[0].count("\n"), text)
        props = dict(re.findall(r"<([\w.\-]+)>([^<>]*)</\1>", (re.search(r"<properties>([\s\S]*?)</properties>", clean) or [""] * 2)[1]))
        body = re.sub(r"<dependencies>[\s\S]*?</dependencies>", "", clean)
        own = set(re.findall(r"<groupId>\s*([^<\s]+)\s*</groupId>", body))
        for m in re.finditer(r"<dependency>([\s\S]*?)</dependency>", clean):
            f = {k: v.strip() for k, v in re.findall(r"<(groupId|artifactId|version|scope)>([^<]*)<", m[1])}
            group, artifact = f.get("groupId", ""), f.get("artifactId", "")
            version = re.sub(r"\$\{([^}]+)\}", lambda v: props.get(v[1], v[0]), f.get("version", ""))
            if group and artifact:
                local = group in own or group.startswith("${project")
                ln = clean.count("\n", 0, m.start(1)) + 1
                self._dep(
                    "maven", f"{group}:{artifact}", version, path, ln, "dev" if f.get("scope") == "test" else "runtime", public=not local
                )

    def _dep(
        self, eco: str, name: str, spec: str, path: str, line: int, scope: str = "runtime", installed: str = "", public: bool = True
    ) -> None:
        self.data.dependencies.append(
            Dependency(
                ecosystem=eco, name=name, spec=redact(spec)[0], path=path, line=line, scope=scope, installed=installed, public=public
            )
        )

    def _cfg(self, kind: str, name: str, value: str, path: str, line: int) -> None:
        self.data.config.append(ConfigEntry(kind=kind, name=name.strip(), value=redact(value.strip())[0][:300], path=path, line=line))

    def _entry(self, path: str, target: str, line: int, detail: str) -> None:
        self.data.entrypoints.append((path, NamedFact(name=target, line=line, detail=detail)))

    def _package_json(self, path: str, text: str) -> None:
        d = json.loads(text)
        for block, scope in (
            ("dependencies", "runtime"),
            ("devDependencies", "dev"),
            ("peerDependencies", "peer"),
            ("optionalDependencies", "optional"),
        ):
            start = max(text.find(f'"{block}"'), 0)
            for n, spec in (d.get(block) or {}).items():
                public = not re.match(r"(file|link|workspace|git|https?|portal)\b", str(spec)) and "/" not in str(spec)
                self._dep("npm", n, str(spec), path, _line(text, f'"{n}"', start), scope, public=public)
        start = max(text.find('"scripts"'), 0)
        for n, cmd in (d.get("scripts") or {}).items():
            self._cfg("script", n, str(cmd), path, _line(text, f'"{n}"', start))
        folder = _dir(path)
        if n := d.get("name"):
            self.data.packages[n] = {"dir": folder, "main": d.get("source") or d.get("module") or d.get("main") or ""}
        if desc := d.get("description"):
            self.data.descriptions.append(
                ConfigEntry(kind="description", name=d.get("name") or path, value=str(desc), path=path, line=_line(text, '"description"'))
            )
        if isinstance(d.get("main"), str):
            self._entry(path, _join(folder, d["main"]), _line(text, '"main"'), "campo main de package.json")
        b = d.get("bin")
        for target in [b] if isinstance(b, str) else (b or {}).values():
            self._entry(path, _join(folder, target), _line(text, '"bin"'), "ejecutable declarado en package.json")

    def _pnpm(self, path: str, text: str) -> None:
        d = yaml.safe_load(text) or {}
        for importer, blocks in (d.get("importers") or {".": d}).items():
            for block in ("dependencies", "devDependencies", "optionalDependencies"):
                for n, v in (blocks.get(block) or {}).items():
                    ver = v.get("version", "") if isinstance(v, dict) else v
                    self.locks.append(("npm", _join(_dir(path), importer), n, str(ver).split("(")[0], path))

    def _pyproject(self, path: str, text: str) -> None:
        d = tomllib.loads(text)
        proj = d.get("project") or {}
        groups: list[tuple[str, list]] = [("runtime", proj.get("dependencies") or [])]
        groups += [(f"extra:{k}", v) for k, v in (proj.get("optional-dependencies") or {}).items()]
        groups += [(f"group:{k}", v) for k, v in (d.get("dependency-groups") or {}).items()]
        for scope, reqs in groups:
            for raw in reqs:
                if isinstance(raw, str) and (r := _pep508(raw)):
                    self._dep("pypi", r[0], r[1], path, _line(text, raw), scope, _pinned(r[1]), r[2])
        poetry = (d.get("tool") or {}).get("poetry") or {}
        blocks = [("runtime", poetry.get("dependencies") or {})]
        blocks += [(f"group:{g}", (v or {}).get("dependencies") or {}) for g, v in (poetry.get("group") or {}).items()]
        for scope, deps in blocks:
            for n, spec in deps.items():
                if n.lower() != "python":
                    is_table = isinstance(spec, dict)
                    ver = spec.get("version", "") if is_table else str(spec)
                    self._dep("pypi", n, ver, path, _line(text, n), scope, public=not (is_table and not ver))
        for n, target in {**(proj.get("scripts") or {}), **(poetry.get("scripts") or {})}.items():
            if isinstance(target, str):
                self._entry(path, target, _line(text, target), f"comando «{n}» declarado en pyproject.toml")
        if own := proj.get("name") or poetry.get("name"):
            self.data.own.add(norm_pypi(str(own)))
        if desc := proj.get("description") or poetry.get("description"):
            self.data.descriptions.append(
                ConfigEntry(
                    kind="description", name=str(proj.get("name") or path), value=str(desc), path=path, line=_line(text, "description")
                )
            )
        if backend := (d.get("build-system") or {}).get("build-backend"):
            self._cfg("build", "build-backend", backend, path, _line(text, "build-backend"))

    def _requirements(self, path: str, text: str) -> None:
        scope = "dev" if re.search(r"dev|test|lint", path.rsplit("/", 1)[-1]) else "runtime"
        for i, ln in enumerate(text.splitlines(), 1):
            s = ln.strip()
            if not s or s.startswith(("#", "-", "git+", "http", ".", "/")):
                continue
            if r := _pep508(s):
                self._dep("pypi", r[0], r[1], path, i, scope, _pinned(r[1].split("--")[0]), r[2])

    def _cargo(self, path: str, text: str) -> None:
        d = tomllib.loads(text)
        for block, scope in (("dependencies", "runtime"), ("dev-dependencies", "dev")):
            for n, spec in (d.get(block) or {}).items():
                ver = spec.get("version", "") if isinstance(spec, dict) else str(spec)
                self._dep("cargo", n, ver, path, _line(text, n), scope, public=bool(ver))

    def _tsconfig(self, path: str, text: str) -> None:
        opts = json.loads(strip_jsonc(text)).get("compilerOptions") or {}
        folder = _dir(path)
        base = _join(folder, opts.get("baseUrl", "."))
        if "baseUrl" in opts:
            self.data.base_urls[folder] = base
        for pattern, targets in (opts.get("paths") or {}).items():
            self.data.aliases.append((folder, pattern, [_join(base, t) for t in targets]))

    def _yaml(self, path: str, text: str) -> None:
        d = yaml.safe_load(text)
        if not isinstance(d, dict):
            return
        if "services" in d and "compose" in path.lower():
            for n, svc in (d["services"] or {}).items():
                ln = _line(text, f"{n}:")
                self._cfg("service", n, str((svc or {}).get("image") or "compilado localmente"), path, ln)
                env = (svc or {}).get("environment") or {}
                for var in env if isinstance(env, dict) else [str(e).split("=")[0] for e in env]:
                    self._cfg("env", var, "", path, _line(text, str(var)))
        else:
            for n in d.get("jobs") or {}:
                self._cfg("ci", str(n), str(d.get("name") or ""), path, _line(text, f"{n}:"))
