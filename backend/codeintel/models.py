"""Contratos de datos compartidos por analizadores, enlazador, almacenamiento y API."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Epistemic(StrEnum):
    """Cómo se sabe algo. Toda conclusión del producto lleva una de estas etiquetas."""

    OBSERVED = "observed"  # leído directamente de la sintaxis o de un manifiesto
    INFERRED = "inferred"  # relación deducida estáticamente
    DYNAMIC = "dynamic"  # visto al ejecutar las pruebas en el entorno aislado
    HYPOTHESIS = "hypothesis"  # sin verificar
    UNKNOWN = "unknown"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class SymbolKind(StrEnum):
    CLASS = "class"
    INTERFACE = "interface"
    TYPE = "type"
    ENUM = "enum"
    FUNCTION = "function"
    METHOD = "method"
    VARIABLE = "variable"


class EdgeKind(StrEnum):
    IMPORTS = "IMPORTS"
    DEFINES = "DEFINES"
    CALLS = "CALLS"
    REFERENCES = "REFERENCES"
    INHERITS = "INHERITS"
    IMPLEMENTS = "IMPLEMENTS"
    READS = "READS"
    EXPOSES_ROUTE = "EXPOSES_ROUTE"
    TESTS = "TESTS"
    DEPENDS_ON = "DEPENDS_ON"


class Evidence(BaseModel):
    path: str
    line: int = 1
    end_line: int | None = None
    note: str = ""


# --- Hechos por archivo: salida de un analizador, independiente de la ruta y por tanto cacheable por hash ---


class SymbolFact(BaseModel):
    name: str
    qualname: str
    kind: SymbolKind
    line: int
    end_line: int
    signature: str = ""
    doc: str = ""
    parent: str | None = None
    exported: bool = False
    decorators: list[str] = Field(default_factory=list)
    bases: list[str] = Field(default_factory=list)
    implements: list[str] = Field(default_factory=list)
    type_hint: str = ""  # tipo de una variable de módulo: `db = Database()`
    returns: str = ""  # tipo que devuelve la función (ver «rutas de tipo» en ARCHITECTURE.md)
    attrs: dict[str, str] = Field(default_factory=dict)  # atributos de instancia con tipo conocido
    params: list[str] = Field(default_factory=list)  # tipos de los parámetros, para elegir entre sobrecargas de Java
    body_hash: str = ""
    complexity: int = 0


class ImportFact(BaseModel):
    module: str
    line: int
    level: int = 0  # imports relativos de Python
    names: list[tuple[str, str]] = Field(default_factory=list)  # (nombre original, alias local)
    module_alias: str | None = None  # nombre local ligado al módulo completo
    kind: str = "static"  # static | dynamic | type | reexport
    star: bool = False


class CallFact(BaseModel):
    callee: str  # expresión con puntos: "a.b.c"
    line: int
    scope: str = ""  # qualname de la función contenedora; "" = nivel de módulo
    binding: str = "free"  # free | self | super | typed | param | local | complex
    type_hint: str | None = None  # tipo del receptor cuando la sintaxis la revela (binding=typed)
    member: str = ""  # método invocado sobre self, super o el receptor tipado
    kind: str = "call"  # call | render | reference
    args: list[str] = Field(default_factory=list)  # tipos de los argumentos en Java; vacío si no se conocen


class RouteFact(BaseModel):
    method: str
    path: str
    line: int
    handler: str = ""
    framework: str = ""
    router: str = ""  # variable sobre la que se declara
    prefix: str = ""  # prefijo propio del router, ya incluido en `path`


class MountFact(BaseModel):
    """Un router colgado de otro: `app.include_router(child, prefix="/api")`."""

    parent: str
    child: str  # expresión con puntos, o `module:x` si se monta un módulo entero
    line: int
    prefix: str | None = None  # None: no se indicó
    scope: str = ""


class NamedFact(BaseModel):
    """Variable de entorno, modelo de datos, punto de entrada o construcción no resoluble."""

    name: str
    line: int
    detail: str = ""
    scope: str = ""


class DiagnosticFact(BaseModel):
    rule: str
    severity: str
    message: str
    line: int
    end_line: int | None = None


class FileFacts(BaseModel):
    language: str
    analyzer: str
    support: str = "full"  # full | light | syntax
    package: str = ""  # paquete declarado en Go y Java
    parse_ok: bool = True
    errors: list[NamedFact] = Field(default_factory=list)
    doc: str = ""
    symbols: list[SymbolFact] = Field(default_factory=list)
    imports: list[ImportFact] = Field(default_factory=list)
    exports: list[tuple[str, str]] = Field(default_factory=list)  # (nombre exportado, nombre local)
    calls: list[CallFact] = Field(default_factory=list)
    routes: list[RouteFact] = Field(default_factory=list)
    mounts: list[MountFact] = Field(default_factory=list)
    env: list[NamedFact] = Field(default_factory=list)
    models: list[NamedFact] = Field(default_factory=list)
    entrypoints: list[NamedFact] = Field(default_factory=list)
    unsupported: list[NamedFact] = Field(default_factory=list)
    diagnostics: list[DiagnosticFact] = Field(default_factory=list)
    refs: list[NamedFact] = Field(default_factory=list)  # usos por nombre (`Clase` o `Clase.metodo`) en los lenguajes ligeros


# --- Registros persistidos ---


class FileRecord(BaseModel):
    path: str
    language: str = ""
    category: str = "source"  # source|test|config|docs|generated|vendored|sensitive|binary|other
    size: int = 0
    sha: str = ""
    loc: int = 0
    status: str = "listed"  # parsed | partial | failed | skipped | listed
    reason: str = ""


class Edge(BaseModel):
    src: str
    dst: str
    kind: EdgeKind
    path: str
    line: int
    origin: str  # regla que la produjo
    epistemic: Epistemic = Epistemic.OBSERVED
    confidence: Confidence = Confidence.HIGH
    detail: str = ""


class Unresolved(BaseModel):
    path: str
    line: int
    kind: str
    text: str
    reason: str
    scope: str = ""


class Dependency(BaseModel):
    ecosystem: str  # pypi | npm | go | cargo
    name: str
    spec: str = ""
    installed: str = ""  # versión fijada en lockfile o con ==
    scope: str = "runtime"
    path: str
    line: int = 1
    public: bool = True  # False: ruta local, git o workspace. Nunca se consulta fuera.
    lock_path: str = ""


class Finding(BaseModel):
    rule: str
    severity: str  # high | medium | low | info
    title: str
    detail: str = ""
    epistemic: Epistemic = Epistemic.OBSERVED
    evidence: list[Evidence] = Field(default_factory=list)


class Claim(BaseModel):
    """Una afirmación de un informe o respuesta con su respaldo."""

    text: str
    epistemic: Epistemic = Epistemic.OBSERVED
    confidence: Confidence = Confidence.HIGH
    evidence: list[Evidence] = Field(default_factory=list)
    symbol: str | None = None


class Section(BaseModel):
    title: str
    claims: list[Claim] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)


def file_id(path: str) -> str:
    return f"file:{path}"


def sym_id(path: str, qualname: str) -> str:
    return f"sym:{path}::{qualname}"


def ext_id(ecosystem: str, name: str) -> str:
    return f"ext:{ecosystem}:{name}"


def node_path(node_id: str) -> str | None:
    """Ruta del archivo de un nodo interno; None para nodos externos."""
    if node_id.startswith("file:"):
        return node_id[5:]
    if node_id.startswith("sym:"):
        return node_id[4:].split("::", 1)[0]
    return None


def node_label(node_id: str) -> str:
    if node_id.startswith("sym:"):
        return node_id.split("::", 1)[1]
    return node_id.split(":", 1)[1]
