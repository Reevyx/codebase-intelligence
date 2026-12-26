"""Enlazador: convierte hechos por archivo en relaciones entre archivos y símbolos.

Regla central: si la sintaxis no permite establecer un destino, se registra como no resuelto con su motivo; nunca se crea
una arista por parecido de nombres. En C#, C++, GDScript y Lua se une un nombre de clase solo si es exacto y único en el
proyecto, y la relación queda marcada como inferida.
"""

from __future__ import annotations

import builtins
import posixpath
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from ..analyzers.light import LIGHT
from ..ingestion.manifests import ManifestData, norm_pypi
from ..models import (
    CallFact,
    Confidence,
    Edge,
    EdgeKind,
    Epistemic,
    FileFacts,
    FileRecord,
    ImportFact,
    SymbolFact,
    SymbolKind,
    Unresolved,
    ext_id,
    file_id,
    sym_id,
)
from .static_types import STATIC, StaticResolver, T

JS = {"javascript", "typescript", "tsx"}
JS_EXT = (".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".json", ".vue", ".svelte")
NODE_BUILTINS = set(
    "assert async_hooks buffer child_process cluster console constants crypto dgram dns domain events fs http "
    "http2 https inspector module net os path perf_hooks process punycode querystring readline repl stream "
    "string_decoder timers tls tty url util v8 vm wasi worker_threads zlib test sqlite".split()
)
JS_GLOBALS = set(
    "console Math JSON Object Array Promise Number String Boolean Date RegExp Error TypeError RangeError Map Set "
    "WeakMap WeakSet Symbol BigInt Reflect Proxy Intl parseInt parseFloat isNaN isFinite setTimeout setInterval "
    "clearTimeout clearInterval setImmediate queueMicrotask structuredClone encodeURIComponent "
    "decodeURIComponent encodeURI decodeURI process document window globalThis navigator location history "
    "URL URLSearchParams FormData Headers Request Response Blob File AbortController TextEncoder TextDecoder "
    "Buffer require module exports alert confirm Event CustomEvent requestAnimationFrame cancelAnimationFrame "
    "describe it test expect beforeEach afterEach beforeAll afterAll vi jest Uint8Array Function eval Image "
    "performance crypto React arguments".split()
)
WEB_IO = {"fetch", "localStorage", "sessionStorage", "indexedDB", "WebSocket", "XMLHttpRequest", "EventSource"}
PY_BUILTINS = set(dir(builtins))
IMPORT_TO_DIST = {
    "yaml": "pyyaml",
    "PIL": "pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
    "dotenv": "python-dotenv",
    "jwt": "pyjwt",
    "dateutil": "python-dateutil",
    "attr": "attrs",
    "magic": "python-magic",
    "serial": "pyserial",
    "git": "gitpython",
}
MAX_DEPTH = 12
# métodos de tipos básicos cuyo resultado es siempre otro tipo básico
BASIC_RETURNS = {
    **{
        ("str", m): "str"
        for m in "strip lstrip rstrip lower upper title capitalize casefold replace join format zfill ljust rjust center removeprefix removesuffix expandtabs swapcase".split()
    },
    **{("str", m): "list" for m in ("split", "rsplit", "splitlines")},
    ("str", "encode"): "bytes",
    ("bytes", "decode"): "str",
    **{("bytes", m): "bytes" for m in "strip lstrip rstrip replace join lower upper".split()},
    ("bytes", "splitlines"): "list",
    **{(c, "copy"): c for c in ("list", "dict", "set")},
}
# Tipos del lenguaje y del navegador que se usan sin importar, además de los de JS_GLOBALS
JS_LIB = re.compile(
    r"(HTML|SVG)\w*Element|\w+Event|\w*Array|(Readable|Writable|Transform)Stream\w*|\w+Observer|Element|Node|NodeList|Document|DocumentFragment"
    r"|ShadowRoot|EventTarget|DOMParser|DOMRect|Window|Storage|Crypto|CryptoKey|SubtleCrypto|ArrayBuffer|SharedArrayBuffer|DataView|BufferSource"
    r"|AbortSignal|MessagePort|MessageChannel|BroadcastChannel|Worker|WebSocket|EventSource|XMLHttpRequest|Cache|CacheStorage|FileReader|FileList"
    r"|DataTransfer|Iterator|Record|Assertion|CSSStyleDeclaration|HeadersInit|BodyInit|DOMException|\w+Error|WeakRef|Navigator|Location|History"
)


def _table(text: str) -> dict[tuple[str, str], str]:
    """`Tipo: Resultado = nombres; …` -> {(Tipo, nombre): Resultado}."""
    out = {}
    for row in text.strip().splitlines():
        owner, _, rest = row.strip().partition(": ")
        for part in rest.split("; "):
            kind, _, names = part.partition(" = ")
            out.update({(owner, name): kind for name in names.split()})
    return out


# Lo que devuelven las funciones y métodos del lenguaje. `=` es el propio receptor y `[]`, uno de sus elementos.
JS_RETURNS = _table(
    """
    : #Response>{Promise} = fetch; #String = String encodeURIComponent decodeURIComponent encodeURI decodeURI; #Number = Number parseInt parseFloat; #Boolean = Boolean isNaN isFinite; #Assertion = expect; #Array = Array; #Symbol = Symbol; #BigInt = BigInt
    String: #String = trim trimStart trimEnd toLowerCase toUpperCase toLocaleLowerCase toLocaleUpperCase slice substring substr replace replaceAll padStart padEnd repeat concat charAt at normalize toString valueOf fromCharCode fromCodePoint raw; #String>{Array} = split match; #Number = indexOf lastIndexOf charCodeAt codePointAt search localeCompare; #Boolean = includes startsWith endsWith; #Iterator = matchAll
    Number: #String = toString toFixed toPrecision toLocaleString; #Number = valueOf parseInt parseFloat; #Boolean = isInteger isNaN isFinite isSafeInteger
    Array: = = filter slice concat reverse sort splice toSorted toReversed toSpliced with fill copyWithin; [] = pop shift at find findLast; #Array = map flatMap flat from of; #String = join toString; #Number = indexOf lastIndexOf findIndex findLastIndex push unshift; #Boolean = includes some every isArray; #Iterator = entries; values = values
    Map: [] = get; = = set; #Boolean = has delete; #Iterator = entries keys; values = values
    Set: = = add; #Boolean = has delete; values = values keys
    Object: #String>{Array} = keys getOwnPropertyNames; #Array = entries values; #Boolean = is isFrozen
    Promise: = = catch finally; #Promise = then resolve all allSettled race any reject
    JSON: #String = stringify
    Date: #Number = now getTime getFullYear getMonth getDate getDay getHours getMinutes getSeconds getMilliseconds valueOf parse UTC; #String = toISOString toString toJSON toLocaleString toLocaleDateString toLocaleTimeString toUTCString
    RegExp: #Boolean = test; #String>{Array} = exec
    Math: #Number = abs ceil floor max min pow random round sqrt trunc sign log log2 log10 exp hypot sin cos tan atan2
    Response: #String>{Promise} = text; #Promise = json; #ArrayBuffer>{Promise} = arrayBuffer; #Blob>{Promise} = blob; #FormData>{Promise} = formData; #Uint8Array>{Promise} = bytes; #Response = clone redirect error
    Request: #String>{Promise} = text; #Promise = json; #ArrayBuffer>{Promise} = arrayBuffer; #Blob>{Promise} = blob; #FormData>{Promise} = formData; #Uint8Array>{Promise} = bytes; #Request = clone
    Headers: #String = get; #Boolean = has; #Iterator = entries keys values; #String>{Array} = getSetCookie
    URLSearchParams: #String = get toString; #String>{Array} = getAll; #Boolean = has; #Iterator = entries keys values
    URL: #String = toString toJSON; #Boolean = canParse; #URL = parse
    Blob: #String>{Promise} = text; #Promise = arrayBuffer; #Blob = slice; #ReadableStream = stream
    ReadableStream: #ReadableStreamDefaultReader = getReader; #ReadableStream = pipeThrough; #Promise = cancel pipeTo; #Array = tee
    ReadableStreamDefaultReader: #Promise = read cancel
    WritableStream: #WritableStreamDefaultWriter = getWriter
    vi: #Mock = fn spyOn mocked
    jest: #Mock = fn spyOn mocked
    AbortSignal: #AbortSignal = any timeout abort
    TextEncoder: #Uint8Array = encode
    TextDecoder: #String = decode
    document: #Element = createElement getElementById querySelector; #Array = querySelectorAll
    Element: #Element = querySelector closest; #Array = querySelectorAll; #String = getAttribute; #Boolean = hasAttribute matches; #DOMRect = getBoundingClientRect
    crypto: #String = randomUUID
    """
)
JS_PROPS = _table(
    """
    String: #Number = length
    Array: #Number = length
    Map: #Number = size
    Set: #Number = size
    Response: #Headers = headers; #ReadableStream = body; #Number = status; #String = statusText url; #Boolean = ok redirected bodyUsed
    Request: #Headers = headers; #ReadableStream = body; #String = method url mode cache credentials; #AbortSignal = signal
    URL: #String = href origin protocol host hostname port pathname search hash username password; #URLSearchParams = searchParams
    Error: #String = message name stack
    AbortController: #AbortSignal = signal
    document: #Element = body head documentElement activeElement; #String = title cookie
    window: #document = document; #Location = location; #Storage = localStorage sessionStorage
    globalThis: #document = document; #crypto = crypto
    crypto: #SubtleCrypto = subtle
    location: #String = href origin protocol host hostname port pathname search hash
    Location: #String = href origin protocol host hostname port pathname search hash
    Element: #String = innerHTML outerHTML textContent id className tagName innerText value; #DOMTokenList = classList; #CSSStyleDeclaration = style; #Element = parentElement firstElementChild lastElementChild; #Array = children childNodes
    File: #String = name type
    """
)
JS_SAME = {"Document": "document", "ShadowRoot": "Element", "DocumentFragment": "Element", "Window": "window", "Crypto": "crypto"}
ROUTING = {"get", "post", "put", "delete", "patch", "head", "options", "all", "use", "error"}
FRAMEWORK_CALLS = {"express": "express.Application", "express.Router": "express.Router", "fastify": "fastify.FastifyInstance"}
TEST_RUNNERS = {"ava", "tape", "node:test", "node:test.test", "node:test.it", "tap", "tap.test"}  # pasan `t` a cada prueba
HANDLER_PARAMS = {
    **dict.fromkeys(("express.Application", "express.Router"), ("Request", "Response", "NextFunction")),
    "fastify.FastifyInstance": ("FastifyRequest", "FastifyReply"),
    "hono.Hono": ("Context",),
    "koa": ("Context",),
}
# decoradores que no cambian lo que devuelve la función
TRANSPARENT = {
    "staticmethod",
    "classmethod",
    "property",
    "cached_property",
    "abstractmethod",
    "override",
    "final",
    "fixture",
    "cache",
    "lru_cache",
    "wraps",
}
PROPERTY = {"property", "cached_property"}
PYTEST_FIXTURES = {
    "tmp_path": ("stdlib", "pathlib", "pathlib.Path"),
    "capsys": ("pypi", "pytest", "pytest.CaptureFixture"),
    "capfd": ("pypi", "pytest", "pytest.CaptureFixture"),
    "caplog": ("pypi", "pytest", "pytest.LogCaptureFixture"),
    "monkeypatch": ("pypi", "pytest", "pytest.MonkeyPatch"),
    "request": ("pypi", "pytest", "pytest.FixtureRequest"),
    "recwarn": ("pypi", "pytest", "pytest.WarningsRecorder"),
}


@dataclass(frozen=True)
class Target:
    """Resultado de resolver un nombre."""

    kind: str  # module | symbol | external | builtin | none
    path: str = ""
    qual: str = ""
    node: str = ""  # nodo externo
    detail: str = ""
    inferred: bool = False
    medium: bool = False
    reason: str = ""
    elem: Target | None = None  # lo que contiene un Array, un Map o una Promise
    generic: bool = False  # tipo externo con argumentos: puede guardar valores del repositorio

    @property
    def node_id(self) -> str:
        if self.kind == "module":
            return file_id(self.path)
        return sym_id(self.path, self.qual) if self.kind == "symbol" else self.node


def none(reason: str) -> Target:
    return Target("none", reason=reason)


@dataclass
class LinkResult:
    edges: list[Edge] = field(default_factory=list)
    unresolved: list[Unresolved] = field(default_factory=list)
    routes: list[dict] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)


class Linker:
    def __init__(self, files: list[FileRecord], facts: dict[str, FileFacts], manifests: ManifestData):
        self.files = {f.path: f for f in files}
        self.facts = facts
        self.m = manifests
        self.symbols: dict[str, dict[str, SymbolFact]] = {p: {s.qualname: s for s in f.symbols} for p, f in facts.items()}
        self.exports = {p: dict(f.exports) for p, f in facts.items()}
        self.py_index: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self._index_python()
        self.declared = {norm_pypi(d.name) for d in manifests.dependencies if d.ecosystem == "pypi"}
        self.targets: dict[tuple[str, int], Target] = {}
        self.aliases: dict[str, dict[str, tuple[ImportFact, str]]] = {}
        self.stars: dict[str, list[ImportFact]] = {}
        for p, f in facts.items():
            self._collect_aliases(p, f)
        self.types: dict[tuple[str, str, str], Target | None] = {}  # None: en curso
        self.mro_cache: dict[tuple[str, str], tuple[list[tuple[str, str]], list[Target]]] = {}
        self.mounts: dict[tuple[str, str], list[tuple[tuple[str, str], str | None]]] = {}
        self.static = StaticResolver(self.files, facts, manifests)
        self.out = LinkResult()
        self.seen: set[tuple] = set()
        self._names: dict[str, dict[str, list[tuple[str, str]]]] | None = None
        self._stems: dict[str, list[str]] | None = None

    # --- índices ---

    def _index_python(self) -> None:
        packages = {str(PurePosixPath(p).parent) for p in self.facts if p.endswith("/__init__.py")}
        for path, f in self.facts.items():
            if f.language != "python":
                continue
            parts = re.sub(r"\.pyi?$", "", path).split("/")
            if parts[-1] == "__init__":
                parts.pop()
            for i in range(len(parts)):
                root = "/".join(parts[:i])
                if not root or root not in packages:
                    self.py_index[".".join(parts[i:])].append((root, path))

    def _collect_aliases(self, path: str, f: FileFacts) -> None:
        env: dict[str, tuple[ImportFact, str]] = {}
        stars = []
        for imp in f.imports:
            if imp.star:
                stars.append(imp)
            if imp.kind == "reexport":
                for original, public in imp.names:
                    env.setdefault(f"export {public}", (imp, original))
                if imp.module_alias:
                    env.setdefault(f"export {imp.module_alias}", (imp, "*"))
                continue
            if imp.module_alias:
                env[imp.module_alias] = (imp, "*")
            for original, alias in imp.names:
                if original:
                    env[alias] = (imp, original)
        self.aliases[path], self.stars[path] = env, stars

    # --- módulos ---

    def module(self, path: str, imp: ImportFact) -> Target:
        key = (path, id(imp))
        if key not in self.targets:
            lang = self.facts[path].language
            if lang == "python":
                self.targets[key] = self._py_module(path, imp.module, imp.level)
            elif lang in JS:
                self.targets[key] = self._js_module(path, imp.module)
            elif lang in LIGHT:
                self.targets[key] = self._light_module(path, imp, lang)
            else:
                self.targets[key] = none(f"resolución de imports no implementada para {lang}")
        return self.targets[key]

    def _py_module(self, path: str, module: str, level: int = 0) -> Target:
        if level:
            base = path.split("/")[:-1]
            if level - 1 > len(base):
                return none("import relativo por encima de la raíz del repositorio")
            base = base[: len(base) - (level - 1)]
            stem = "/".join([*base, *(module.split(".") if module else [])])
            for candidate in (f"{stem}.py", f"{stem}/__init__.py" if stem else "__init__.py", f"{stem}.pyi"):
                if candidate in self.facts:
                    return Target("module", candidate)
            if any(p.startswith(stem + "/") for p in self.facts):
                return Target("module", stem, detail="paquete sin __init__")
            return none("módulo relativo no encontrado entre los archivos indexados")
        top = module.split(".")[0]
        if top in sys.stdlib_module_names:
            return Target("external", node=ext_id("stdlib", top), detail=module)
        here = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        options = self.py_index.get(module, [])
        own = norm_pypi(IMPORT_TO_DIST.get(top, top)) in self.m.own  # un ejemplo puede declarar como dependencia al propio paquete
        near = [(r, p) for r, p in options if not r or here.startswith(r + "/")]
        if near:
            best = max(len(r) for r, _ in near)
            top_options = [p for r, p in near if len(r) == best]
            return Target("module", sorted(top_options)[0], medium=len(top_options) > 1)
        dist = norm_pypi(IMPORT_TO_DIST.get(top, top))
        if options and own:
            return Target("module", min(options, key=lambda o: (len(o[0]), o[1]))[1])
        if options and dist not in self.declared:
            return Target("module", min(options, key=lambda o: (len(o[0]), o[1]))[1], inferred=True, medium=True)
        if any(name.startswith(module + ".") for name in self.py_index) and dist not in self.declared:
            return none("paquete local sin __init__ (espacio de nombres)")
        return Target("external", node=ext_id("pypi", dist), detail=module)

    def _js_file(self, stem: str) -> str | None:
        stem = stem.strip("/")
        if stem in self.files:
            return stem
        options = [stem + e for e in JS_EXT] + [f"{stem}/index{e}" if stem else f"index{e}" for e in JS_EXT]
        if m := re.fullmatch(r"(.+)\.([mc]?)jsx?", stem):  # TypeScript importa «x.js» y el archivo es «x.ts»
            options += [f"{m[1]}.{m[2]}ts", f"{m[1]}.tsx"]
        return next((o for o in options if o in self.files), None)

    def _js_module(self, path: str, spec: str) -> Target:
        spec = spec.split("?")[0]
        if spec.startswith("."):
            base = path.split("/")[:-1]
            for part in spec.split("/"):
                if part == "..":
                    if not base:
                        return none("import relativo por encima de la raíz del repositorio")
                    base.pop()
                elif part and part != ".":
                    base.append(part)
            hit = self._js_file("/".join(base))
            return Target("module", hit) if hit else none("el archivo importado no está entre los indexados")
        if spec.startswith("node:") or spec.split("/")[0] in NODE_BUILTINS:
            return Target("external", node=ext_id("node", spec.removeprefix("node:").split("/")[0]), detail=spec)
        for scope, pattern, dests in sorted(self.m.aliases, key=lambda a: -len(a[0])):
            if scope and not path.startswith(scope + "/"):
                continue
            head, star, tail = pattern.partition("*")
            if spec == pattern or (star and spec.startswith(head) and spec.endswith(tail)):
                middle = spec[len(head) : len(spec) - len(tail)] if star else ""
                for d in dests:
                    if hit := self._js_file(d.replace("*", middle)):
                        return Target("module", hit)
        parts = spec.split("/")
        package = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
        if info := self.m.packages.get(package):
            sub = spec[len(package) :].strip("/")
            for c in [sub, f"src/{sub}"] if sub else [info["main"], "src/index", "index", "src/main"]:
                if c and (hit := self._js_file(f"{info['dir']}/{c.removeprefix('./')}")):
                    return Target("module", hit)
            return none(f"paquete interno «{package}» sin archivo de entrada reconocible")
        for scope, base_url in self.m.base_urls.items():
            if (not scope or path.startswith(scope + "/")) and (hit := self._js_file(f"{base_url}/{spec}")):
                return Target("module", hit)
        if spec.startswith(("@/", "~/", "#")):
            return none("alias de importación sin configuración reconocida")
        return Target("external", node=ext_id("npm", package), detail=spec)

    # --- nombres ---

    def lookup(self, path: str, name: str, scope: str = "", depth: int = 0) -> Target:
        """Resuelve una expresión con puntos vista desde `path`, dentro de `scope`."""
        if depth > MAX_DEPTH:
            return none("cadena de reexportaciones demasiado larga")
        parts = name.split(".")
        table = self.symbols.get(path, {})
        pieces = scope.split(".") if scope else []
        for i in range(len(pieces), 0, -1):  # funciones anidadas; el cuerpo de una clase no es ámbito de sus métodos
            outer = ".".join(pieces[:i])
            holder = table.get(outer)
            if holder and holder.kind in {SymbolKind.FUNCTION, SymbolKind.METHOD} and f"{outer}.{parts[0]}" in table:
                return self._member(path, f"{outer}.{parts[0]}", parts[1:], depth)
        if parts[0] in table and "." not in parts[0]:
            return self._member(path, parts[0], parts[1:], depth)
        if hit := self.aliases.get(path, {}).get(parts[0]):
            return self._through_import(path, hit, parts, depth)
        for star in self.stars.get(path, []):
            if star.kind != "reexport":
                mod = self.module(path, star)
                if mod.kind == "module":
                    found = self.exported(mod.path, parts, depth + 1)
                    if found.kind != "none":
                        return found
        return none("nombre no definido ni importado en el archivo")

    def _through_import(self, path: str, hit: tuple[ImportFact, str], parts: list[str], depth: int) -> Target:
        imp, original = hit
        rest = parts[1:]
        if original == "*" and any(o == "" for o, _ in imp.names):  # `import a.b` liga `a`
            for i in range(len(parts), 0, -1):
                mod = self._py_module(path, ".".join(parts[:i]))
                if mod.kind == "module":
                    return self.exported(mod.path, parts[i:], depth + 1) if parts[i:] else mod
            mod = self.module(path, imp)
            return Target("external", node=mod.node, detail=".".join(parts)) if mod.kind == "external" else mod
        mod = self.module(path, imp)
        if mod.kind == "external":
            detail = ".".join([mod.detail, *([original] if original not in {"*", "default"} else []), *rest])
            return Target("external", node=mod.node, detail=detail)
        if mod.kind == "none":
            return mod
        wanted = rest if original == "*" else [original, *rest]
        if not wanted:
            return mod
        found = self.exported(mod.path, wanted, depth + 1)
        if found.kind == "none" and original == "*" and self.facts[path].language in JS:
            # `const x = require("./x")` donde el módulo exporta un único valor por defecto
            default = self.exported(mod.path, ["default", *rest], depth + 1)
            if default.kind != "none":
                return default
        if (mod.inferred or mod.medium) and found.kind == "symbol":
            return Target("symbol", found.path, found.qual, inferred=True, medium=True)
        return found

    def exported(self, path: str, parts: list[str], depth: int) -> Target:
        """Resuelve `parts` como nombre público del módulo `path`."""
        if depth > MAX_DEPTH:
            return none("cadena de reexportaciones demasiado larga")
        facts = self.facts.get(path)
        if facts is None or facts.language == "python":
            stem = path.removesuffix("/__init__.py")
            if facts is not None:
                if parts[0] in self.symbols[path]:
                    return self._member(path, parts[0], parts[1:], depth)
                hit = self.aliases[path].get(parts[0])
                if hit and self.module(path, hit[0]).path != path:  # `from . import json` en un __init__ apunta al submódulo
                    return self._through_import(path, hit, parts, depth + 1)
            for sub in (f"{stem}/{parts[0]}.py", f"{stem}/{parts[0]}/__init__.py"):
                if sub in self.facts:
                    return self.exported(sub, parts[1:], depth + 1) if parts[1:] else Target("module", sub)
            if facts is not None:
                for star in self.stars[path]:
                    mod = self.module(path, star)
                    if mod.kind == "module" and (t := self.exported(mod.path, parts, depth + 1)).kind != "none":
                        return t
            return none(f"«{parts[0]}» no está definido en {path}")
        if (local := self.exports[path].get(parts[0])) is not None:
            return self.lookup(path, ".".join([local, *parts[1:]]), "", depth + 1)
        if hit := self.aliases[path].get(f"export {parts[0]}"):
            return self._through_import(path, hit, parts, depth + 1)
        for star in self.stars[path]:
            mod = self.module(path, star)
            if mod.kind == "module" and (t := self.exported(mod.path, parts, depth + 1)).kind != "none":
                return t
        return none(f"«{parts[0]}» no figura entre las exportaciones de {path}")

    def _member(self, path: str, qual: str, rest: list[str], depth: int) -> Target:
        if not rest:
            return Target("symbol", path, qual)
        s = self.symbols[path][qual]
        if s.kind in {SymbolKind.CLASS, SymbolKind.INTERFACE, SymbolKind.ENUM} and len(rest) == 1:
            return self.method(path, qual, rest[0])
        if f"{qual}.{rest[0]}" in self.symbols[path]:
            return self._member(path, f"{qual}.{rest[0]}", rest[1:], depth)
        if s.kind == SymbolKind.VARIABLE and re.fullmatch(r"[\w$.]+", s.attrs.get(rest[0], "")) and depth < MAX_DEPTH:
            hit = self.lookup(path, ".".join([s.attrs[rest[0]], *rest[1:]]), s.parent or "", depth + 1)  # `{ sign, verify: check }`
            if hit.kind != "none":
                return hit
        if s.kind == SymbolKind.VARIABLE and s.attrs.get(rest[0]) and len(rest) > 1 and depth < MAX_DEPTH:
            return self.typed(path, s.attrs[rest[0]], ".".join(rest[1:]), qual, depth + 1)
        if s.type_hint and depth < MAX_DEPTH:
            return self.typed(path, s.type_hint, ".".join(rest), "", depth + 1)
        if s.kind == SymbolKind.CLASS and rest[0] in s.attrs and depth < MAX_DEPTH:
            return self.typed(path, f"{qual}>{rest[0]}", ".".join(rest[1:]), "", depth + 1)
        return none(f"miembro «{'.'.join(rest)}» de «{qual}» sin tipo conocido")

    def typed(self, path: str, hint: str, member: str, scope: str, depth: int = 0) -> Target:
        """Método `member` (o `a.b.método`) de un valor cuya ruta de tipo es `hint`."""
        *chain, last = member.split(".")
        cls = self.type_of(path, ">".join([hint, *chain]), scope, depth)
        if cls.kind == "external":
            return Target("external", node=cls.node, detail=f"{cls.detail}.{last}", inferred=True, medium=True)
        if cls.kind == "builtin":
            return cls
        if cls.kind == "module" and self.facts[path].language in JS:
            return self.exported(cls.path, [last], depth + 1)
        if cls.kind != "symbol" or not self._has_members(cls):
            return none(cls.reason or f"tipo «{hint}» no resuelto: no es una clase")
        t = self.method(cls.path, cls.qual, last)
        return Target(t.kind, t.path, t.qual, t.node, t.detail, True, True, t.reason)

    def _is_class(self, t: Target) -> bool:
        return self.symbols[t.path][t.qual].kind in {SymbolKind.CLASS, SymbolKind.INTERFACE, SymbolKind.ENUM}

    def _has_members(self, t: Target) -> bool:
        """En JavaScript también tienen miembros los objetos literales y los tipos objeto."""
        s = self.symbols[t.path][t.qual]
        return self._is_class(t) or (s.kind in {SymbolKind.VARIABLE, SymbolKind.TYPE} and self.facts[t.path].language in JS)

    def type_of(self, path: str, hint: str, scope: str = "", depth: int = 0) -> Target:
        """Recorre una ruta de tipo. Devuelve la clase, o `none` en cuanto un tramo no se puede establecer."""
        key = (path, hint, scope)
        if key in self.types:
            return self.types[key] or none("el tipo se define a partir de sí mismo")
        if depth > MAX_DEPTH:
            return none("cadena de tipos demasiado larga")
        self.types[key] = None
        base, _, last = hint.rpartition(">")
        if last.endswith("}"):  # `T>{Array}`: aunque no se conozca T, sigue siendo un Array
            inner = self.type_of(path, base, scope, depth + 1)
            self.types[key] = Target("builtin", detail=last[1:-1], elem=None if inner.kind == "none" else inner)
            return self.types[key] or none("")
        js = self.facts[path].language in JS
        t = self._step(self.type_of(path, base, scope, depth + 1), last, depth, js) if base else self._base_type(path, last, scope, depth)
        self.types[key] = t
        return t

    def _base_type(self, path: str, name: str, scope: str, depth: int) -> Target:
        if self.facts[path].language in JS:
            return self._js_base(path, name, scope, depth)
        if name.startswith("@"):
            return self._fixture(path, name[1:], scope, depth)
        call = name.rstrip("!").endswith("()")
        bare = name.rstrip("!").removesuffix("()")
        t = self.lookup(path, bare, scope, depth + 1)
        if t.kind == "none":
            if not call and bare in PY_BUILTINS:
                return Target("builtin", detail=bare)
            return none(f"tipo «{bare}» no resuelto: {t.reason}")
        if call:
            return self._result(t, name.endswith("!"), depth)
        if t.kind == "symbol" and not self._is_class(t):
            return none(f"tipo «{bare}» no resuelto: no es una clase")
        return t

    def _js_base(self, path: str, name: str, scope: str, depth: int) -> Target:
        if name.startswith("#"):
            return Target("builtin", detail=name[1:])
        if "|" in name:  # `string | number`: tenga el tipo que tenga, el método es del lenguaje
            parts = [self._js_base(path, x, scope, depth + 1) for x in name.split("|")]
            return Target("builtin", detail="Union") if all(x.kind == "builtin" for x in parts) else none("puede tener varios tipos")
        call, generic = name.endswith("()"), name.endswith("~")
        plain = name.removesuffix("()").removesuffix("~")
        t = self.lookup(path, plain, scope, depth + 1) if plain else none("tipo desconocido")
        if t.kind == "none" and t.reason.startswith("nombre no definido"):
            if call:
                kind = JS_RETURNS.get(("", plain))
                return self.type_of(path, kind, "", depth + 1) if kind else none(f"no se sabe qué devuelve «{plain}»")
            if plain in JS_GLOBALS or JS_LIB.fullmatch(plain):
                return Target("builtin", detail=plain)
        return self._js_value(t, call, depth, generic)

    def _js_value(self, t: Target, call: bool, depth: int, generic: bool = False) -> Target:
        """Tipo de un valor ya localizado, o de lo que devuelve si se le llama."""
        if t.kind == "external":
            if not call:
                return replace(t, generic=generic)
            if t.detail.rsplit(".", 1)[-1] == "expect":  # las aserciones se encadenan sobre sí mismas
                return t
            if t.detail in FRAMEWORK_CALLS:
                return replace(t, detail=FRAMEWORK_CALLS[t.detail])
            return none("resultado de una función externa: tipo desconocido")
        if t.kind != "symbol":
            return none(t.reason or "un módulo no se puede llamar") if call else t
        s = self.symbols[t.path][t.qual]
        if s.kind in {SymbolKind.VARIABLE, SymbolKind.TYPE} and s.type_hint:
            t = self.type_of(t.path, s.type_hint, s.parent or "", depth + 1)
            return self._js_called(t) if call else t
        if not call:
            return t if self._has_members(t) else none(f"«{t.qual}» es una función, no un valor con métodos conocidos")
        if s.kind in {SymbolKind.FUNCTION, SymbolKind.METHOD}:
            return self.type_of(t.path, s.returns, t.qual, depth + 1) if s.returns else none(f"no se sabe qué devuelve «{t.qual}»")
        return none(f"no se sabe qué devuelve «{t.qual}»")

    @staticmethod
    def _js_called(t: Target) -> Target:
        if t.kind == "builtin" and t.detail == "Function" and t.elem:
            return t.elem
        return none("no se sabe qué devuelve esa función")

    def _js_step(self, owner: Target, member: str, depth: int) -> Target:
        unknown = none("el destino llega como parámetro" if member.startswith("@") else owner.reason or f"tipo de «{member}» desconocido")
        if member == "!":  # `await x` sobre algo que no es una promesa devuelve x
            return (owner.elem or unknown) if owner.kind == "builtin" and owner.detail in {"Promise", "Maybe"} else owner
        if owner.kind == "builtin" and owner.detail == "Maybe":
            return none("puede ser una promesa o su valor")
        if member.startswith("@") and owner.kind == "external":
            return self._handler_param(owner, member)
        if member == "()":
            return self._js_called(owner)
        if member.startswith("|"):
            return owner if owner.kind == "builtin" and owner.detail == member[1:] else none("puede tener varios tipos")
        if owner.kind == "builtin":
            return self._js_builtin(owner, member, depth) or unknown
        if member == "[]" or member.startswith("@"):
            return unknown
        call, name = member.endswith("()"), member.removesuffix("()")
        if owner.kind == "module":
            return self._js_value(self.exported(owner.path, [name], depth + 1), call, depth)
        if owner.kind == "external":
            if owner.detail.rsplit(".", 1)[-1] == "expect":
                return owner
            if owner.detail.endswith((".vi", ".jest")) and member in {"fn()", "spyOn()"}:
                return Target("builtin", detail="Mock")
            if call and f"{owner.detail}.{name}" in FRAMEWORK_CALLS:
                return replace(owner, detail=FRAMEWORK_CALLS[f"{owner.detail}.{name}"])
            if call or owner.generic:
                return none(f"tipo de «{name}» definido fuera del repositorio")
            return Target("external", node=owner.node, detail=f"{owner.detail}.{name}", inferred=True, medium=True)
        if owner.kind != "symbol" or not self._has_members(owner):
            return unknown
        for p, q in self.mro(owner.path, owner.qual)[0]:
            s = self.symbols[p].get(q)
            found = self.symbols[p].get(f"{q}.{name}")
            if found and call and name not in (s.attrs if s else {}):
                if found.returns == "this":
                    return owner
                return self._js_value(Target("symbol", p, f"{q}.{name}"), True, depth)
            if s and name in s.attrs:
                if not s.attrs[name]:
                    break
                if re.fullmatch(r"[\w$.]+", s.attrs[name]) and s.kind == SymbolKind.VARIABLE:  # `{ sign, verify: check }`
                    return self._js_value(self.lookup(p, s.attrs[name], s.parent or "", depth + 1), call, depth)
                t = self.type_of(p, s.attrs[name], q, depth + 1)
                return self._js_called(t) if call else t
            if found:
                break
        return none(f"tipo de «{name}» desconocido en «{owner.qual}»")

    @staticmethod
    def _handler_param(owner: Target, member: str) -> Target:
        """Parámetros de `app.get("/x", (req, res) => …)` en los frameworks conocidos."""
        method, _, index = member[1:].partition(",")
        if method in {"call", "serial", "only"} and index == "0" and owner.detail in TEST_RUNNERS:
            return Target("external", node=owner.node, detail=f"{owner.detail}.t", inferred=True, medium=True)
        kinds = HANDLER_PARAMS.get(owner.detail, ())
        i = int(index) - (method == "error")
        if method not in ROUTING or not 0 <= i < len(kinds):
            return none("el destino llega como parámetro")
        return Target("external", node=owner.node, detail=f"{owner.detail.split('.')[0]}.{kinds[i]}", inferred=True, medium=True)

    def _js_builtin(self, owner: Target, member: str, depth: int) -> Target | None:
        kind = "Element" if re.fullmatch(r"(HTML|SVG)\w*Element", owner.detail) else JS_SAME.get(owner.detail, owner.detail)
        items = kind in {"Array", "Set", "Iterator"}
        if kind == "Mock" or (kind == "Assertion" and not member.endswith("()")):
            return owner
        if member == "[]":
            return Target("builtin", detail="String") if kind == "String" else owner.elem if items or kind == "Record" else None
        if member.startswith("@"):
            method, _, index = member[1:].partition(",")
            if method == "new":
                return Target("builtin", detail="Function")
            if method == "then":
                return owner.elem if kind == "Promise" and index == "0" else None
            if kind == "Array" and (index == "0") != (method == "reduce") or (method in {"sort", "toSorted"} and index == "1"):
                return owner.elem if index in {"0", "1"} else None
            return owner.elem if method == "forEach" and index == "0" and kind in {"Set", "Map"} else None
        if kind == "Record":
            return None
        if (kind, member) in JS_RETURNS and (kind, member) not in JS_PROPS:
            return Target("builtin", detail="Function")  # `response.clone.bind(response)`
        row = JS_RETURNS.get((kind, member[:-2])) if member.endswith("()") else JS_PROPS.get((kind, member))
        if row in {"=", "values"}:
            return owner if row == "=" else Target("builtin", detail="Iterator", elem=owner.elem)
        if row == "[]":
            return owner.elem
        # el resultado es siempre un tipo del lenguaje: da igual desde qué archivo se mire
        return self.type_of(next(p for p, f in self.facts.items() if f.language in JS), row, "", depth + 1) if row else None

    def _step(self, owner: Target, member: str, depth: int, js: bool = False) -> Target:
        """Tipo de un atributo, o de lo que devuelve un método, de un valor de tipo `owner`."""
        if js:
            return self._js_step(owner, member, depth)
        name, call = member.rstrip("!").removesuffix("()"), "()" in member
        if owner.kind == "builtin":
            kind = BASIC_RETURNS.get((owner.detail, name)) if call else None
            return Target("builtin", detail=kind) if kind else none(f"tipo de «{name}» desconocido")
        if owner.kind == "external":
            return none(f"tipo de «{name}» definido fuera del repositorio")
        if owner.kind != "symbol" or not self._is_class(owner):
            return none(owner.reason or "el receptor no es una clase")
        for p, q in self.mro(owner.path, owner.qual)[0]:
            cls = self.symbols[p].get(q)
            if not call and cls and name in cls.attrs:
                return self.type_of(p, cls.attrs[name], q, depth + 1)
            if found := self.symbols[p].get(f"{q}.{name}"):
                is_property = any(d.rsplit(".", 1)[-1] in PROPERTY for d in found.decorators)
                if call != is_property:
                    return self._result(Target("symbol", p, f"{q}.{name}"), member.endswith("!"), depth)
                break
        return none(f"tipo de «{name}» desconocido en «{owner.qual}»")

    def _result(self, t: Target, awaited: bool, depth: int) -> Target:
        if t.kind == "external" and t.detail == "logging.getLogger":
            return Target("external", node=t.node, detail="logging.Logger")
        if t.kind != "symbol":
            return none("resultado de una función externa: tipo desconocido" if t.kind == "external" else t.reason)
        s = self.symbols[t.path][t.qual]
        if self._is_class(t):
            return t
        if not s.returns:
            return none(f"no se sabe qué devuelve «{t.qual}»")
        if s.signature.startswith("async def") != awaited:
            return none(f"«{t.qual}» devuelve un valor que hay que esperar")
        if any(d.rsplit(".", 1)[-1] not in TRANSPARENT for d in s.decorators):
            return none(f"un decorador puede cambiar lo que devuelve «{t.qual}»")
        return self.type_of(t.path, s.returns, t.qual, depth + 1)

    def _fixture(self, path: str, name: str, scope: str, depth: int) -> Target:
        """pytest busca primero en el archivo y luego en los `conftest.py` de sus carpetas, de dentro afuera."""
        folder = path.split("/")[:-1]
        places = [path, *("/".join([*folder[:i], "conftest.py"]) for i in range(len(folder), -1, -1))]
        for p in dict.fromkeys(places):
            s = self.symbols.get(p, {}).get(name)
            if s and (p, name) != (path, scope) and any(d.rsplit(".", 1)[-1] == "fixture" for d in s.decorators):
                return self._result(Target("symbol", p, name), s.signature.startswith("async def"), depth)
        if known := PYTEST_FIXTURES.get(name):
            return Target("external", node=ext_id(known[0], known[1]), detail=known[2])
        return none("fixture de pytest de tipo desconocido")

    def mro(self, path: str, qual: str) -> tuple[list[tuple[str, str]], list[Target]]:
        """Clases ancestro conocidas y bases que quedan fuera del repositorio."""
        if (path, qual) in self.mro_cache:
            return self.mro_cache[path, qual]
        order: list[tuple[str, str]] = []
        outside: list[Target] = []
        queue = [(path, qual)]
        while queue and len(order) < 50:
            current = queue.pop(0)
            if current in order:
                continue
            order.append(current)
            s = self.symbols.get(current[0], {}).get(current[1])
            for key, other in s.attrs.items() if s else []:  # `type A = B & C`
                if key.startswith("&"):
                    t = self.type_of(current[0], other, s.parent or "" if s else "", 1)
                    if t.kind == "symbol":
                        queue.append((t.path, t.qual))
                    else:
                        outside.append(t)
            for b in s.bases if s else []:
                t = self.lookup(current[0], b, current[1].rpartition(".")[0])
                if t.kind == "symbol":
                    queue.append((t.path, t.qual))
                elif t.kind == "none" and b in PY_BUILTINS and self.facts[current[0]].language == "python":
                    outside.append(Target("builtin", detail=b))
                elif t.kind == "none" and self.facts[current[0]].language in JS and (b in JS_GLOBALS or JS_LIB.fullmatch(b)):
                    outside.append(Target("builtin", detail=b))
                else:
                    outside.append(t)
        self.mro_cache[path, qual] = order, outside
        return order, outside

    def method(self, path: str, qual: str, member: str, skip_self: bool = False) -> Target:
        order, outside = self.mro(path, qual)
        for p, q in order[1:] if skip_self else order:
            if f"{q}.{member}" in self.symbols.get(p, {}):
                return Target("symbol", p, f"{q}.{member}", inferred=True, medium=(p, q) != (path, qual))
        if self.facts[path].language in JS:
            if any(member in self.symbols[p][q].attrs for p, q in order if q in self.symbols.get(p, {})):
                return none(f"«{member}» es una propiedad o un método de interfaz: la función concreta se decide al ejecutar")
            if member in {"call", "apply", "bind"} or (len(outside) == 1 and outside[0].kind == "builtin"):
                return outside[0] if outside else Target("builtin", detail="Function")
        # si no está en ninguna clase del repositorio y solo hay una base externa, tiene que venir de ella
        bases = [
            b for b in outside if b.node not in {ext_id("stdlib", "typing"), ext_id("stdlib", "abc"), ext_id("pypi", "typing-extensions")}
        ]
        if len(bases) == 1 and bases[0].kind == "external":
            return Target("external", node=bases[0].node, detail=f"{bases[0].detail}.{member}", inferred=True, medium=True)
        if (
            len(bases) == 1
            and bases[0].kind == "builtin"
            and self.facts[path].language == "python"
            and hasattr(getattr(builtins, bases[0].detail), member)
        ):
            return bases[0]
        return none(f"«{member}» no se encontró en «{qual}»" + (" (tiene bases externas al repositorio)" if outside else ""))

    # --- construcción ---

    def run(self) -> LinkResult:
        counts: dict[str, int] = defaultdict(int)
        self.mounts = self._mounts()
        for path, f in self.facts.items():
            self._imports(path, f)
            self._heritage(path, f)
            for c in f.calls:
                counts[self._call(path, c)] += 1
            for e in f.env:
                self._edge(self._src(path, e.scope), f"env:{e.name}", EdgeKind.READS, path, e.line, "acceso a variable de entorno")
            for u in f.unsupported:
                self.out.unresolved.append(Unresolved(path=path, line=u.line, kind="dynamic", text=u.name, reason=u.detail, scope=u.scope))
            self._routes(path, f)
            if f.refs:
                self._light(path, f)
        for d in self.m.dependencies:
            name = norm_pypi(d.name) if d.ecosystem == "pypi" else d.name
            self._edge(file_id(d.path), ext_id(d.ecosystem, name), EdgeKind.DEPENDS_ON, d.path, d.line, "manifiesto", detail=d.spec)
        self.out.stats = dict(counts)
        return self.out

    # --- C#, C++, GDScript y Lua: nombres únicos en el proyecto ---

    def _light_index(self) -> dict[str, dict[str, list[tuple[str, str]]]]:
        """familia -> nombre (`Clase`, `Clase.metodo` o función suelta) -> dónde se define."""
        if self._names is None:
            self._names = defaultdict(lambda: defaultdict(list))
            for path, f in self.facts.items():
                if f.language in LIGHT:
                    table = self._names["cpp" if f.language == "c" else f.language]
                    for s in f.symbols:
                        if s.kind != SymbolKind.VARIABLE and "#" not in s.qualname:
                            short = ".".join(s.qualname.split(".")[-2:]) if s.kind == SymbolKind.METHOD else s.name
                            table[short].append((path, s.qualname))
            for name, path in self.m.globals.items():
                for s in self.facts[path].symbols if path in self.facts else []:
                    if s.parent is None or s.kind == SymbolKind.METHOD:
                        self._names["gdscript"][f"{name}.{s.name}"].append((path, s.qualname))
        return self._names

    def _light_find(self, path: str, name: str) -> tuple[str, str] | None:
        lang = self.facts[path].language
        found = self._light_index()["cpp" if lang == "c" else lang].get(name, [])
        if len(found) > 1:  # en C++ manda la definición con cuerpo sobre la declaración de la cabecera
            found = [x for x in found if self.symbols[x[0]][x[1]].body_hash] or found
        return found[0] if len(found) == 1 else None

    def _light(self, path: str, f: FileFacts) -> None:
        for r in f.refs:
            hit = self._light_find(path, r.name)
            if hit is None and "." in r.name:  # método heredado o de otra clase base: al menos se sabe la clase
                owner = r.name.split(".")[0]
                hit = self._light_find(path, owner)
                if hit is None and owner in self.m.globals and self.m.globals[owner] in self.files:
                    self._edge(
                        self._src(path, r.scope),
                        file_id(self.m.globals[owner]),
                        EdgeKind.REFERENCES,
                        path,
                        r.line,
                        "usa un script global",
                        inferred=True,
                    )
                    continue
            if hit is None or (hit[0] == path and hit[1] == r.scope):
                continue
            kind = self.symbols[hit[0]][hit[1]].kind
            call = r.detail == "call" and kind in {SymbolKind.METHOD, SymbolKind.FUNCTION}
            if hit[0] == path and not call:
                continue
            self._edge(
                self._src(path, r.scope),
                sym_id(*hit),
                EdgeKind.CALLS if call else EdgeKind.REFERENCES,
                path,
                r.line,
                "nombre único en el proyecto",
                inferred=True,
                confidence=Confidence.MEDIUM,
                detail=r.name,
            )
            if self._is_test(path) and not self._is_test(hit[0]):
                self._edge(
                    file_id(path),
                    file_id(hit[0]),
                    EdgeKind.TESTS,
                    path,
                    r.line,
                    "archivo de prueba que usa la clase",
                    inferred=True,
                    confidence=Confidence.MEDIUM,
                )

    def _light_module(self, path: str, imp: ImportFact, lang: str) -> Target:
        name = imp.module
        if lang == "csharp":
            inner = any(
                f.package and (f.package == name or f.package.startswith(name + ".")) for f in self.facts.values() if f.language == "csharp"
            )
            return Target("builtin") if inner else Target("external", node=ext_id("csharp", name.split(".")[0]), detail=name)
        if lang in {"c", "cpp"}:
            if imp.kind == "system":
                return Target("external", node=ext_id("cpp", name))
            options = self._by_suffix(name)
            near = posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
            hit = near if near in self.files else options[0] if len(options) == 1 else ""
            generated = name.endswith(".generated.h")
            return Target("module", hit) if hit else Target("builtin") if generated else Target("external", node=ext_id("cpp", name))
        if lang == "gdscript":
            options = self._by_suffix(name.removeprefix("res://"))
            return Target("module", options[0]) if options else none("el archivo no está en el proyecto")
        last = re.split(r"[./]", name)[-1]
        stem = "/".join(re.split(r"[./]", name))
        for tail in (
            f"{stem}.lua",
            f"{stem}.luau",
            f"{stem}/init.lua",
            f"{stem}/init.luau",
            f"{last}.lua",
            f"{last}.luau",
            f"{last}/init.lua",
            f"{last}/init.luau",
        ):
            options = self._by_suffix(tail)
            if len(options) == 1:
                return Target("module", options[0], inferred=stem != last)
        return Target("external", node=ext_id("lua", name)) if re.fullmatch(r"[\w.\-]+", name) else none("ruta de require calculada")

    def _by_suffix(self, tail: str) -> list[str]:
        if self._stems is None:
            self._stems = defaultdict(list)
            for p in self.files:
                self._stems[posixpath.basename(p)].append(p)
        return [p for p in self._stems.get(posixpath.basename(tail), []) if p == tail or p.endswith("/" + tail)]

    def _src(self, path: str, scope: str) -> str:
        return sym_id(path, scope) if scope and scope in self.symbols[path] else file_id(path)

    def _edge(
        self,
        src: str,
        dst: str,
        kind: EdgeKind,
        path: str,
        ln: int,
        origin: str,
        *,
        inferred: bool = False,
        confidence: Confidence = Confidence.HIGH,
        detail: str = "",
    ) -> None:
        key = (src, dst, kind, ln)
        if key not in self.seen:
            self.seen.add(key)
            self.out.edges.append(
                Edge(
                    src=src,
                    dst=dst,
                    kind=kind,
                    path=path,
                    line=ln,
                    origin=origin,
                    detail=detail,
                    confidence=confidence,
                    epistemic=Epistemic.INFERRED if inferred else Epistemic.OBSERVED,
                )
            )

    def _is_test(self, path: str) -> bool:
        return path in self.files and self.files[path].category == "test"

    def _imports(self, path: str, f: FileFacts) -> None:
        for imp in f.imports:
            label = "." * imp.level + imp.module
            group: list[str] = []
            if f.language in STATIC:
                group, found = self.static.imported(path, imp)
                t = Target("module", group[0]) if group else Target(found.kind, node=found.node, detail=found.detail, reason=found.reason)
            else:
                t = self.module(path, imp)
            if t.kind == "none":
                self.out.unresolved.append(Unresolved(path=path, line=imp.line, kind="import", text=label, reason=t.reason))
                continue
            origin = {"dynamic": "import dinámico literal", "type": "import solo de tipos", "reexport": "reexportación"}.get(
                imp.kind, "sentencia import"
            )
            detail = ", ".join(o for o, _ in imp.names if o)[:200]
            confidence = Confidence.MEDIUM if t.medium else Confidence.HIGH
            targets = group or ([t.path] if t.kind == "module" and t.path in self.files else [])
            if len(group) > 1:
                origin = "import de un paquete: incluye todos sus archivos"
            if t.kind == "module" and f.language == "python":  # `from paquete import submodulo`
                stem = t.path.removesuffix("/__init__.py")
                subs = [
                    s
                    for o, _ in imp.names
                    if o and o not in self.symbols.get(t.path, {})
                    for s in (f"{stem}/{o}.py", f"{stem}/{o}/__init__.py")
                    if s in self.facts
                ]
                named = [o for o, _ in imp.names if o]
                targets = subs if subs and len(subs) == len(named) else [*targets, *subs]
            for dst in targets:
                if dst != path:
                    self._edge(
                        file_id(path),
                        file_id(dst),
                        EdgeKind.IMPORTS,
                        path,
                        imp.line,
                        origin,
                        inferred=t.inferred,
                        confidence=confidence,
                        detail=detail,
                    )
                    if self._is_test(path) and not self._is_test(dst):
                        self._edge(
                            file_id(path),
                            file_id(dst),
                            EdgeKind.TESTS,
                            path,
                            imp.line,
                            "archivo de prueba que importa el módulo",
                            inferred=True,
                            confidence=Confidence.MEDIUM,
                        )
            if t.kind == "external":
                self._edge(file_id(path), t.node, EdgeKind.IMPORTS, path, imp.line, origin, detail=detail or t.detail)

    def _heritage(self, path: str, f: FileFacts) -> None:
        for s in f.symbols:
            if f.language in LIGHT:
                for b in [*s.bases, *s.implements]:
                    if hit := self._light_find(path, b):
                        kind = EdgeKind.IMPLEMENTS if b in s.implements else EdgeKind.INHERITS
                        self._edge(
                            sym_id(path, s.qualname), sym_id(*hit), kind, path, s.line, "declaración de clase", inferred=True, detail=b
                        )
                continue
            for names, kind in ((s.bases, EdgeKind.INHERITS), (s.implements, EdgeKind.IMPLEMENTS)):
                for b in names:
                    t = (
                        self._static(self.static.base(path, b, s.parent or ""))
                        if f.language in STATIC
                        else self.lookup(path, b, s.parent or "")
                    )
                    if t.kind in {"symbol", "external"}:
                        self._edge(sym_id(path, s.qualname), t.node_id, kind, path, s.line, "declaración de clase", detail=b)
                    elif t.kind != "builtin" and b not in PY_BUILTINS and b not in JS_GLOBALS:
                        self.out.unresolved.append(
                            Unresolved(path=path, line=s.line, kind="base", text=b, reason=t.reason, scope=s.qualname)
                        )

    def _class_of(self, path: str, scope: str) -> str | None:
        parts = scope.split(".")
        for i in range(len(parts), 0, -1):
            q = ".".join(parts[:i])
            s = self.symbols[path].get(q)
            if s and (s.kind == SymbolKind.CLASS or (s.kind == SymbolKind.VARIABLE and i < len(parts))):
                return q
        return None

    @staticmethod
    def _static(t: T) -> Target:
        kind = "none" if t.kind in {"wrap", "package", "field"} else t.kind
        return Target(kind, t.path, t.qual, t.node, t.detail, inferred=t.medium, medium=t.medium, reason=t.reason or "destino desconocido")

    def _call(self, path: str, c: CallFact) -> str:
        """Crea la arista o registra el motivo por el que no se puede. Devuelve la categoría para las métricas."""
        origin, root = "nombre resuelto en el ámbito léxico", c.callee.split(".")[0]
        is_js = self.facts[path].language in JS
        if self.facts[path].language in STATIC:
            found, origin = self.static.call(path, c)
            t = self._static(found)
            if t.kind in {"builtin", "outside"}:  # `outside`: sale del repositorio, pero no se sabe a qué paquete
                return t.kind
            if t.kind == "symbol" and origin.startswith("tipo "):
                t = replace(t, inferred=True)
        elif c.binding in {"self", "super"}:
            cls = self._class_of(path, c.scope)
            t = self.method(path, cls, c.member, c.binding == "super") if cls else none("`self`/`this` fuera de una clase conocida")
            if is_js and cls and c.binding == "super" and c.member == "constructor" and t.kind != "symbol":
                above = self.mro(path, cls)[0][1:2]  # la clase base no escribe constructor: se ejecuta el implícito
                t = Target("symbol", *above[0], inferred=True) if above else t
            if t.kind == "builtin":
                return "builtin"
            origin = "método de la propia clase o heredado"
        elif c.binding == "typed" and c.type_hint:
            if not is_js and c.type_hint in PY_BUILTINS and c.type_hint not in self.symbols[path]:
                return "builtin"  # métodos de str, dict, Map…
            t = self.typed(path, c.type_hint, c.member, c.scope)
            if t.kind == "builtin":
                return "builtin"
            origin = "tipo del receptor por fixture de pytest" if c.type_hint.startswith("@") else "tipo del receptor"
        elif c.binding == "free":
            t = self.lookup(path, c.callee, c.scope)
            if t.kind == "none" and t.reason.startswith("nombre no definido"):
                if is_js and root in WEB_IO:
                    t = Target("external", node=ext_id("web", root), detail=c.callee)
                elif not is_js and root == "open":
                    t = Target("external", node=ext_id("stdlib", "io"), detail="open")
                elif root in (JS_GLOBALS if is_js else PY_BUILTINS):
                    return "builtin"
            if t.kind == "builtin":
                return "builtin"
            if t.inferred:
                origin = "tipo de una variable de módulo o herencia"
        else:
            t = none(
                {"param": "el destino llega como parámetro", "local": "el receptor es una variable local sin tipo conocido"}.get(
                    c.binding, "expresión compuesta: se necesita inferencia de tipos"
                )
            )
        if t.kind == "none":
            if c.kind == "reference":
                return "reference_ignored"
            self.out.unresolved.append(Unresolved(path=path, line=c.line, kind="call", text=c.callee, reason=t.reason, scope=c.scope))
            return "unresolved"
        src = self._src(path, c.scope)
        if c.kind == "reference":
            if t.kind != "symbol" or t.node_id == src or self.symbols[t.path][t.qual].kind == SymbolKind.VARIABLE:
                return "reference_ignored"
            kind, origin = EdgeKind.REFERENCES, "símbolo pasado como valor"
        else:
            kind = EdgeKind.CALLS
            if c.kind == "render":
                origin = "elemento JSX"
        confidence = Confidence.MEDIUM if t.medium else Confidence.HIGH
        self._edge(
            src,
            t.node_id,
            kind,
            path,
            c.line,
            origin,
            inferred=t.inferred,
            confidence=confidence,
            detail=t.detail if t.kind == "external" else c.callee,
        )
        if t.kind == "symbol":
            s = self.symbols[t.path][t.qual]
            if s.kind == SymbolKind.CLASS and kind == EdgeKind.CALLS and self.facts[path].language not in STATIC:
                init = self.method(t.path, t.qual, "constructor" if is_js else "__init__")
                if init.kind == "symbol":
                    self._edge(
                        src,
                        init.node_id,
                        kind,
                        path,
                        c.line,
                        "instanciación: ejecuta el constructor",
                        inferred=True,
                        confidence=confidence,
                        detail=c.callee,
                    )
            if c.member == "constructor" and s.kind == SymbolKind.METHOD and s.parent and self.facts[path].language in STATIC:
                self._edge(src, sym_id(t.path, s.parent), kind, path, c.line, "instanciación", inferred=True, confidence=confidence)
            if self._is_test(path) and not self._is_test(t.path):
                self._edge(
                    src, t.node_id, EdgeKind.TESTS, path, c.line, "prueba que usa el símbolo", inferred=True, confidence=Confidence.MEDIUM
                )
        return "external" if t.kind == "external" else "resolved"

    def _router(self, path: str, name: str, scope: str = "") -> tuple[str, str]:
        """Identidad de un router: dónde está definido, aunque se use con otro nombre."""
        if name.startswith("module:"):
            js = self.facts[path].language in JS
            t = self._js_module(path, name[7:]) if js else self._py_module(path, name[7:])
            if t.kind == "module" and js:
                t = self.exported(t.path, ["default"], 0)
                return (t.path, t.qual) if t.kind == "symbol" else ("", "")
            return (t.path, "") if t.kind == "module" else ("", "")
        t = self.lookup(path, name, scope) if name else none("")
        if t.kind == "module" and self.facts[path].language in JS:  # `const users = require("./users")`
            t = self.exported(t.path, ["default"], 0)
        return (t.path, t.qual) if t.kind == "symbol" else (path, name)

    def _mounts(self) -> dict[tuple[str, str], list[tuple[tuple[str, str], str | None]]]:
        out: dict[tuple[str, str], list[tuple[tuple[str, str], str | None]]] = defaultdict(list)
        for path, f in self.facts.items():
            for m in f.mounts:
                child = self._router(path, m.child, m.scope)
                if child[0]:
                    out[child].append((self._router(path, m.parent, m.scope), m.prefix))
        return out

    def _mounted(self, path: str, r: dict) -> list[dict]:
        """La ruta con los prefijos de los routers que la contienen; una por cada sitio donde se monta."""
        overrides = r["framework"] in {"flask", "quart"}  # aquí el prefijo del registro sustituye al propio

        def places(key: tuple[str, str], tail: str, own: str, seen: frozenset) -> list[str]:
            above = [m for m in self.mounts.get(key, []) if m[0] not in seen and m[0] != key]
            out = []
            for parent, prefix in above[:4]:
                rest = tail.removeprefix(own) if overrides and prefix is not None else tail
                joined = f"{prefix.rstrip('/')}/{rest.lstrip('/')}" if prefix and rest else prefix or rest
                out += places(parent, joined, "", seen | {key})
            return out or [tail]

        found = places(self._router(path, r.get("router", "")), r["path"], r.get("prefix", ""), frozenset())
        return [{**{k: v for k, v in r.items() if k not in {"router", "prefix"}}, "path": p or "/"} for p in dict.fromkeys(found)]

    def _routes(self, path: str, f: FileFacts) -> None:
        routes = [r.model_dump() for r in f.routes]
        if m := re.search(r"(?:^|/)app/((?:.+/)?)route\.[jt]sx?$", path):  # manejadores de ruta de Next.js
            url = "/" + re.sub(r"\([^)]*\)/", "", m[1]).rstrip("/")
            routes += [
                {"method": s.name, "path": url, "line": s.line, "handler": s.qualname, "framework": "nextjs"}
                for s in f.symbols
                if s.name in {"GET", "POST", "PUT", "DELETE", "PATCH"} and s.exported
            ]
        for r in [m for declared in routes for m in self._mounted(path, declared)]:
            h = r["handler"]
            t = Target("symbol", path, h) if h in self.symbols[path] else self.lookup(path, h) if h else none("")
            if h and f.language == "go":
                t = self._static(self.static.handler(path, h))
            node = t.node_id if t.kind == "symbol" else ""
            if node:
                self._edge(
                    file_id(path),
                    node,
                    EdgeKind.EXPOSES_ROUTE,
                    path,
                    r["line"],
                    f"declaración de ruta ({r['framework']})",
                    detail=f"{r['method']} {r['path']}",
                )
            self.out.routes.append({**r, "file": path, "handler_id": node})
