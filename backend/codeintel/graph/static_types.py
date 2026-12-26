"""Resolución de llamadas en Go y Java, donde los tipos están declarados. La usa `Linker`; la gramática de rutas está en ARCHITECTURE.md."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from ..ingestion.manifests import ManifestData
from ..models import CallFact, FileFacts, FileRecord, ImportFact, SymbolFact, SymbolKind, ext_id

STATIC = {"go", "java"}
MAX_DEPTH = 24
TYPES = {SymbolKind.CLASS, SymbolKind.INTERFACE, SymbolKind.ENUM, SymbolKind.TYPE}
GO_BUILTINS = set("append cap clear close complex copy delete imag len make max min new panic print println real recover".split())
GO_GENERIC = {"slices", "maps", "sync", "sync/atomic", "iter"}  # paquetes que pueden devolver tipos del repositorio
JAVA_LANG = set(
    "Object String StringBuilder StringBuffer CharSequence Class Math StrictMath System Thread Runnable Iterable Comparable Number Integer Long "
    "Short Byte Character Boolean Double Float Void Enum Record Process ProcessBuilder Runtime ThreadLocal ClassLoader Package Cloneable "
    "AutoCloseable Appendable Readable Throwable Exception RuntimeException Error StackTraceElement Override Deprecated SuppressWarnings "
    "FunctionalInterface SafeVarargs InheritableThreadLocal ThreadGroup Module SecurityManager ClassValue Character.UnicodeBlock".split()
)
JAVA_LANG_NAME = re.compile(r"\w+(Exception|Error)")
OBJECT = set("getClass hashCode equals toString notify notifyAll wait clone finalize".split())
ENUM = set("name ordinal compareTo getDeclaringClass values valueOf describeConstable".split())
JDK = ("java.", "javax.", "jdk.", "sun.", "com.sun.", "org.w3c.dom", "org.xml.sax", "org.ietf.jgss")
VALUES = {  # solo guardan un dato: importarlas no indica que se use la base de datos ni la red
    *("java.sql.Date", "java.sql.Time", "java.sql.Timestamp", "java.net.URI", "java.net.URISyntaxException"),
    *("java.net.URLEncoder", "java.net.URLDecoder", "java.net.MalformedURLException"),
}
PRIMITIVES = {"int": 3, "long": 4, "short": 2, "byte": 1, "char": 2, "float": 5, "double": 6, "boolean": 0}  # orden de ampliación
BOXES = {"int": "Integer", "char": "Character"} | {p: p.capitalize() for p in PRIMITIVES if p not in {"int", "char"}}
CLOSED = {*BOXES.values(), "String", "StringBuilder", "StringBuffer", "Class", "Void"}  # clases sin subclases
SAME = set(
    "stream parallelStream iterator listIterator filter sorted distinct limit skip subList descendingIterator descendingSet findFirst findAny "
    "values headSet tailSet subSet sequential parallel unordered reversed".split()
)
ITEM = set(
    "get next previous poll pollFirst pollLast peekFirst peekLast element first last getFirst getLast removeFirst removeLast orElse "
    "orElseThrow orElseGet take call join getValue getOrDefault put computeIfAbsent computeIfPresent firstElement lastElement getAndSet elementAt".split()
)
GIVES_ITEM = set(
    "forEach filter map mapToInt anyMatch allMatch noneMatch ifPresent removeIf flatMap peek orElse mapToObj ifPresentOrElse".split()
)
STRING = {
    **dict.fromkeys(
        "substring trim toLowerCase toUpperCase replace replaceAll replaceFirst concat strip repeat toString intern formatted "
        "join format valueOf stripLeading stripTrailing".split(),
        "String",
    ),
    **dict.fromkeys("length indexOf lastIndexOf compareTo compareToIgnoreCase hashCode codePointAt".split(), "int"),
    **dict.fromkeys("isEmpty isBlank equals equalsIgnoreCase startsWith endsWith contains matches".split(), "boolean"),
    "charAt": "char",
}
GIVES = {  # lo que devuelven los métodos que tiene todo objeto, enum o `Class`
    **dict.fromkeys("toString name getName getSimpleName getTypeName getCanonicalName getPackageName".split(), "String"),
    **dict.fromkeys("hashCode ordinal getModifiers".split(), "int"),
    **dict.fromkeys("equals isInstance isAssignableFrom isInterface isArray isPrimitive isEnum isAnonymousClass".split(), "boolean"),
    "getClass": "Class",
}
CALL = re.compile(r"(.*?)\((\d*)(\??)\)(?::(\d+))?$")
Key = tuple[str, str]  # (archivo, nombre calificado)


@dataclass(frozen=True)
class T:
    """Tipo o destino. `kind`: symbol | external | builtin | package | wrap | none."""

    kind: str
    path: str = ""
    qual: str = ""  # símbolo, o contenedor de `wrap`
    node: str = ""
    detail: str = ""
    elem: T | None = None
    generic: bool = False
    medium: bool = False
    reason: str = ""
    foreign: bool = False  # tipo sin determinar que ha salido de una librería


def none(reason: str) -> T:
    return T("none", reason=reason)


def lost(reason: str) -> T:
    return T("none", reason=reason, foreign=True)


class StaticResolver:
    def __init__(self, files: dict[str, FileRecord], facts: dict[str, FileFacts], manifests: ManifestData):
        self.files, self.m = files, manifests
        self.facts = {p: f for p, f in facts.items() if f.language in STATIC}
        self.symbols: dict[Key, SymbolFact] = {(p, s.qualname): s for p, f in self.facts.items() for s in f.symbols}
        self.packages: dict[Key, dict[str, list[Key]]] = defaultdict(lambda: defaultdict(list))  # (carpeta, paquete) -> nombre
        self.members: dict[tuple, list[Key]] = defaultdict(list)  # (dueño, método)
        self.java: dict[str, Key] = {}
        self.names: dict[str, set[str]] = defaultdict(set)  # todo lo que se puede escribir tras un punto, por lenguaje
        self.java_packages: set[str] = set()
        for p, f in sorted(self.facts.items()):
            self._index(p, f)
        self.by_folder: dict[str, list[str]] = defaultdict(list)
        for folder, package in self.packages:
            self.by_folder[folder].append(package)
        self.types: dict[tuple[str, str, str], T | None] = {}
        self.above: dict[Key, tuple[list[Key], list[T]]] = {}
        self.maven = sorted((d.name for d in manifests.dependencies if d.ecosystem == "maven"), key=len, reverse=True)
        self.go_deps = sorted((d.name for d in manifests.dependencies if d.ecosystem == "go"), key=len, reverse=True)

    def _index(self, p: str, f: FileFacts) -> None:
        folder = str(PurePosixPath(p).parent)
        if f.language == "java":
            self.java_packages.add(f.package)
        for s in f.symbols:
            self.names[f.language] |= {s.name, *s.attrs}
            key = (p, s.qualname)
            if f.language == "go":
                if s.parent:
                    self.members[(folder, f.package), s.parent, s.name].append(key)
                else:
                    self.packages[folder, f.package][s.name].append(key)
            elif s.kind in TYPES:
                self.java.setdefault(f"{f.package}.{s.qualname}".strip("."), key)
            else:
                self.members[(p, s.parent or ""), "", s.name].append(key)

    def _go(self, path: str) -> bool:
        return self.facts[path].language == "go"

    def _package(self, path: str) -> Key:
        return str(PurePosixPath(path).parent), self.facts[path].package

    # --- imports ---

    def imported(self, path: str, imp: ImportFact) -> tuple[list[str], T]:
        """Archivos del repositorio a los que apunta un import y, si no hay, su destino externo."""
        if not self._go(path):
            return self._java_import(imp)
        for module, root in sorted(self.m.go_modules.items(), key=lambda x: -len(x[0])):
            if imp.module == module or imp.module.startswith(module + "/"):
                folder = "/".join(x for x in (root, imp.module[len(module) :].strip("/")) if x) or "."
                names = [n for n in self.by_folder.get(folder, []) if not n.endswith("_test")]
                found = sorted(
                    {p for n in names for keys in self.packages[folder, n].values() for p, _ in keys if not p.endswith("_test.go")}
                )
                return found, T("package", folder, names[0]) if found else none("paquete del módulo sin archivos de Go indexados")
        if "." not in imp.module.split("/")[0]:
            return [], T("external", node=ext_id("gostd", imp.module), detail=imp.module)
        owner = next((d for d in self.go_deps if imp.module == d or imp.module.startswith(d + "/")), None)
        return [], T("external", node=ext_id("go", owner or "/".join(imp.module.split("/")[:3])), detail=imp.module)

    def _java_import(self, imp: ImportFact) -> tuple[list[str], T]:
        name = imp.module
        if imp.star and name in self.java_packages:
            found = sorted({p for full, (p, _) in self.java.items() if full.rpartition(".")[0] == name})
            return found, T("package", name)
        if t := self._full_name(name):
            return [t[0]], T("symbol", *t)
        if imp.kind == "java-static" and (t := self._full_name(name.rpartition(".")[0])):
            return [t[0]], T("symbol", *t)
        if any(p and (name == p or name.startswith(p + ".")) for p in self.java_packages) and not name.startswith(JDK):
            return [], none("clase de un paquete propio que no está entre los archivos indexados")
        return [], self._java_external(name if imp.star else name.rpartition(".")[0], name)

    def _full_name(self, name: str) -> Key | None:
        return self.java.get(name)

    def _java_external(self, package: str, detail: str, **kw) -> T:
        if detail in VALUES:
            return T("external", node=ext_id("jdk", detail), detail=detail, **kw)
        if (package + ".").startswith(JDK):
            return T("external", node=ext_id("jdk", package), detail=detail, **kw)
        if re.match(r"junit\b|org\.junit(?!\.jupiter)", package) and "junit:junit" in self.maven:
            return T("external", node=ext_id("maven", "junit:junit"), detail=detail, **kw)
        for d in self.maven:
            group = d.split(":")[0]
            if package == group or package.startswith(group + "."):
                return T("external", node=ext_id("maven", d), detail=detail, **kw)
        return T("external", node=ext_id("java", ".".join(package.split(".")[:3])), detail=detail, **kw)

    # --- nombres ---

    def _pick(self, path: str, keys: Iterable[Key]) -> T:
        """Varios archivos de Go pueden definir lo mismo para distintas plataformas."""
        options = sorted(keys, key=lambda k: (k[0] != path, k[0].endswith("_test.go"), k))
        return T("symbol", *options[0], medium=len(options) > 1 and options[0][0] != path)

    def _go_name(self, path: str, name: str) -> T:
        """Un nombre visto desde un archivo: del paquete, importado o alias de un paquete."""
        first, _, rest = name.partition(".")
        if not rest and (keys := self.packages[self._package(path)].get(first)):
            return self._pick(path, keys)
        for imp in self.facts[path].imports:
            if imp.star:
                t = self._in_package(path, self.imported(path, imp)[1], first)
                if t.kind == "symbol":
                    return t
                continue
            if imp.module_alias:
                names = {imp.module_alias}
            else:
                target = self.imported(path, imp)[1]
                last = re.sub(r"\.v\d+$", "", re.sub(r"/v\d+$", "", imp.module).rsplit("/", 1)[-1])
                names = (
                    {target.qual}
                    if target.kind == "package"
                    else {last, last.removeprefix("go-"), last.removesuffix("-go"), last.replace("-", "")}
                )
            if first in names:
                target = self.imported(path, imp)[1]
                return self._in_package(path, target, rest) if rest else target
        return none("nombre no definido ni importado en el paquete")

    def _in_package(self, path: str, package: T, name: str) -> T:
        if package.kind == "external":
            return replace(package, detail=f"{package.detail}.{name}", generic=package.detail in GO_GENERIC)
        if package.kind != "package":
            return package
        keys = self.packages[package.path, package.qual].get(name)
        return self._pick(path, keys) if keys else none(f"«{name}» no está definido en el paquete {package.path}")

    def _enclosing(self, path: str, scope: str) -> list[Key]:
        """Clases que contienen a `scope`, de dentro afuera."""
        parts, out = scope.split("."), []
        for i in range(len(parts), 0, -1):
            key = (path, ".".join(parts[:i]))
            if key in self.symbols and self.symbols[key].kind in TYPES:
                out.append(key)
        return out

    def _java_type(self, path: str, name: str, scope: str) -> T:
        first, _, rest = name.partition(".")
        t = self._java_simple(path, first, scope)
        if t.kind == "none" and rest and first[:1].islower():  # nombre completo: `java.util.List`
            parts = name.split(".")
            for i in range(len(parts), 1, -1):
                if key := self._full_name(".".join(parts[:i])):
                    return self._nested(T("symbol", *key), parts[i:])
            return self._java_external(name.rpartition(".")[0], name)
        return self._nested(t, rest.split(".") if rest else [])

    def _nested(self, t: T, rest: list[str]) -> T:
        for name in rest:
            if t.kind == "external":
                return replace(t, detail=".".join([t.detail, *rest]))
            if t.kind != "symbol":
                return t
            t = self._inner_class((t.path, t.qual), name) or none(f"«{name}» no es una clase de «{t.qual}»")
        return t

    def _inner_class(self, owner: Key, name: str) -> T | None:
        for p, q in self._mro(owner)[0]:
            s = self.symbols.get((p, f"{q}.{name}"))
            if s and s.kind in TYPES:
                return T("symbol", p, f"{q}.{name}")
        return None

    def _java_simple(self, path: str, name: str, scope: str) -> T:
        own = self.symbols.get((path, name))
        parts = scope.split(".")
        for i in range(len(parts), 0, -1):  # clase declarada dentro de un método
            s = self.symbols.get((path, ".".join([*parts[:i], name])))
            if s and s.kind in TYPES and self.symbols.get((path, ".".join(parts[:i])), s).kind is SymbolKind.METHOD:
                return T("symbol", path, s.qualname)
        for owner in self._enclosing(path, scope):
            if owner[1].rsplit(".", 1)[-1] == name:
                return T("symbol", *owner)
            s = self.symbols.get((path, f"{owner[1]}.{name}"))
            if s and s.kind in TYPES:
                return T("symbol", path, f"{owner[1]}.{name}")
        if own and own.kind in TYPES:
            return T("symbol", path, name)
        f = self.facts[path]
        for imp in f.imports:
            if not imp.star and imp.names and imp.names[0][1] == name:
                t = self._full_name(imp.module)
                if t or imp.kind != "java-static":
                    return T("symbol", *t) if t else self._java_import(imp)[1]
        if key := self._full_name(f"{f.package}.{name}".strip(".")):
            return T("symbol", *key)
        outside = []
        for imp in f.imports:
            if imp.star:
                if key := self._full_name(f"{imp.module}.{name}"):
                    return T("symbol", *key)
                if imp.module not in self.java_packages and imp.kind != "java-static":
                    outside.append(imp)
        for owner in self._enclosing(path, scope):  # clase interior heredada
            if (path, name) != owner and (t2 := self._inherited_class(owner, name)):
                return t2
            if name == "Entry" and any(t.kind == "external" and t.detail.startswith("java.util.") for t in self._mro(owner)[1]):
                return self._java_external("java.util", "java.util.Map.Entry")
        if name in JAVA_LANG or (JAVA_LANG_NAME.fullmatch(name) and not outside):
            return T("builtin", detail=name)
        if outside and name[:1].isupper():  # no está en el repositorio: solo puede venir de un import con asterisco
            return replace(self._java_external(outside[0].module, f"{outside[0].module}.{name}"), medium=len(outside) > 1)
        return none("nombre no definido ni importado en el archivo")

    def _inherited_class(self, owner: Key, name: str) -> T | None:
        if owner in self.above:
            return self._inner_class(owner, name)
        s = self.symbols[owner]
        for b in [*s.bases, *s.implements]:
            if b.split(".")[0] != name:
                t = self._java_type(owner[0], b, owner[1].rpartition(".")[0])
                if t.kind == "symbol" and (t.path, t.qual) != owner and (found := self._inner_class((t.path, t.qual), name)):
                    return found
        return None

    def base(self, path: str, name: str, scope: str) -> T:
        """Clase o interfaz de la que hereda un tipo de Java."""
        return self._java_type(path, name, scope)

    def _mro(self, key: Key) -> tuple[list[Key], list[T]]:
        """Tipos de los que `key` toma miembros, el más cercano primero, y los que quedan fuera del repositorio."""
        if key in self.above:
            return self.above[key]
        order: list[Key] = []
        outside: list[T] = []
        self.above[key] = [key], []  # corta los ciclos
        queue = [key]
        while queue and len(order) < 60:
            current = queue.pop(0)
            if current in order:
                continue
            order.append(current)
            s = self.symbols[current]
            if self._go(current[0]):
                found = [self.type_of(current[0], h, "") for k, h in s.attrs.items() if k.startswith("&")]
            else:
                found = [self._java_type(current[0], b, s.parent or "") for b in [*s.bases, *s.implements]]
            for t in found:
                if t.kind == "symbol":
                    queue.append((t.path, t.qual))
                elif not (t.kind == "builtin" and t.detail == "Object"):
                    outside.append(t)
        self.above[key] = order, outside
        return self.above[key]

    # --- tipos ---

    def type_of(self, path: str, hint: str, scope: str, depth: int = 0) -> T:
        key = (path, hint, scope)
        if key in self.types:
            return self.types[key] or none("el tipo se define a partir de sí mismo")
        if depth > MAX_DEPTH:
            return none("cadena de tipos demasiado larga")
        self.types[key] = None
        base, _, last = hint.rpartition(">")
        if last.endswith("}"):
            inner = self.type_of(path, base, scope, depth + 1)
            t = self._wrapped(path, last[1:-1], None if inner.kind == "none" else inner, scope)
        elif base:
            t = self._step(self.type_of(path, base, scope, depth + 1), last, path, depth)
        else:
            t = self._first(path, last, scope, depth)
        self.types[key] = t
        return t

    def _wrapped(self, path: str, kind: str, elem: T | None, scope: str) -> T:
        if kind == "Array" or self._go(path):
            return T("wrap", qual=kind, elem=elem)
        t = self._java_type(path, kind, scope)
        return t if t.kind == "symbol" else T("wrap", qual=kind.rsplit(".", 1)[-1], elem=elem, node=t.node, detail=t.detail)

    def _first(self, path: str, name: str, scope: str, depth: int) -> T:
        if name.startswith("#"):
            return T("builtin", detail=name[1:])
        if name.startswith("^"):
            return T("symbol", path, name[1:])
        if self._go(path):
            return self._go_first(path, name, depth)
        if m := CALL.fullmatch(name):
            t = self.unqualified(path, m[1], [""] * int(m[2] or 0), scope, True)
            return self._returned(t, m[1], bool(m[3]), depth)
        if name.startswith("$"):
            for owner in self._enclosing(path, scope):
                t = self._field(owner, name[1:], depth)
                if t.kind != "none":
                    return t
            for imp in self.facts[path].imports:
                if imp.kind == "java-static" and not imp.star and imp.names[0][1] == name[1:]:
                    cls = self._full_name(imp.module.rpartition(".")[0])
                    return self._field(cls, name[1:], depth) if cls else none("constante importada de fuera del repositorio")
        generic = name.endswith("~")
        t = self._java_type(path, name.strip("$~"), scope)
        return replace(t, generic=True) if generic and t.kind == "external" else t

    def _go_first(self, path: str, name: str, depth: int) -> T:
        call = CALL.fullmatch(name)
        t = self._go_name(path, (call[1] if call else name).strip("$~"))
        if call:
            return self._go_called(t, call, depth)
        return self._value(t, depth) if name.startswith("$") else self._alias(t, depth)

    def _alias(self, t: T, depth: int) -> T:
        """`type A = B` es B; `type L []T` conserva su nombre porque puede tener métodos propios."""
        if t.kind == "symbol" and self.symbols[t.path, t.qual].kind not in TYPES:
            return none(f"«{t.qual}» no es un tipo")
        return t

    def _value(self, t: T, depth: int) -> T:
        if t.kind != "symbol":
            return t
        s = self.symbols[t.path, t.qual]
        if s.kind is SymbolKind.VARIABLE:
            return self.type_of(t.path, s.type_hint, "", depth + 1) if s.type_hint else none(f"tipo de «{t.qual}» desconocido")
        if s.kind in {SymbolKind.FUNCTION, SymbolKind.METHOD}:
            return none(f"«{t.qual}» es una función")
        return t

    def _go_called(self, t: T, call: re.Match, depth: int) -> T:
        if t.kind == "symbol":
            s = self.symbols[t.path, t.qual]
            if s.kind in TYPES:
                return t  # conversión `T(x)`
            if s.kind is SymbolKind.VARIABLE:
                return self._step(self._value(t, depth), "()", t.path, depth)
            parts = s.returns.split(";")
            wanted = int(call[4]) if call[4] else 0
            if (call[4] is None and len(parts) > 1) or wanted >= len(parts) or not parts[wanted]:
                return none(f"no se sabe qué devuelve «{t.qual}»")
            return self.type_of(t.path, parts[wanted], "", depth + 1)
        if t.kind == "external":
            return self._outside(t, call[1])
        return t if t.kind == "none" else none("no se sabe qué devuelve")

    @staticmethod
    def _outside(t: T, name: str) -> T:
        """Lo que sale de una librería es de la librería, salvo que sea genérica."""
        if t.generic:
            return lost("resultado de un tipo genérico externo: puede ser del repositorio")
        return replace(t, detail=f"{t.detail}()" if t.detail.endswith(name) else f"{t.detail}.{name}()", medium=True)

    def _returned(self, t: T, name: str, loose: bool, depth: int) -> T:
        if t.kind == "external":
            return lost("resultado de una función externa que recibe tipos del repositorio") if loose else self._outside(t, t.detail)
        if t.kind == "builtin" and name in GIVES:
            return T("builtin", detail=GIVES[name])
        if t.kind != "symbol":
            return t if t.kind == "none" else lost("no se sabe qué devuelve")
        s = self.symbols[t.path, t.qual]
        return self.type_of(t.path, s.returns, t.qual, depth + 1) if s.returns else none(f"no se sabe qué devuelve «{t.qual}»")

    def _field(self, owner: Key, name: str, depth: int) -> T:
        for p, q in self._mro(owner)[0]:
            s = self.symbols[p, q]
            if name in s.attrs:
                return self.type_of(p, s.attrs[name], q, depth + 1) if s.attrs[name] else none(f"tipo de «{name}» desconocido")
        return none(f"«{name}» no se encontró en «{owner[1]}»")

    def _step(self, owner: T, member: str, path: str, depth: int) -> T:
        if owner.kind == "none":
            return owner
        if owner.kind == "wrap":
            return self._from_wrap(owner, member)
        call = CALL.fullmatch(member)
        name = call[1] if call else member
        if owner.kind == "package":
            t = self._in_package(path, owner, name)
            return self._go_called(t, call, depth) if call else self._value(t, depth)
        if owner.kind == "builtin":
            kind = STRING.get(name) if owner.detail == "String" and call else None
            return T("builtin", detail=kind) if kind else self._builtin_step(owner, name)
        if owner.kind == "external":
            if member == "[]" or member.startswith("@") or owner.generic:
                return lost("tipo definido fuera del repositorio")
            if call and call[3]:
                return lost("resultado de una función externa que recibe tipos del repositorio")
            return replace(owner, detail=f"{owner.detail}.{member}", medium=True)
        s = self.symbols[owner.path, owner.qual]
        if member in {"[]", "()", "[k]"} or member.startswith("@"):  # `type L []T`
            under = self.type_of(owner.path, s.type_hint, "", depth + 1) if s.type_hint else none("no es una colección conocida")
            return self._step(under, member, path, depth)
        if not call:
            t = self._field((owner.path, owner.qual), name, depth)
            if t.kind == "none" and not self._go(owner.path) and (nested := self._inner_class((owner.path, owner.qual), name)):
                return nested
            outside = self._mro((owner.path, owner.qual))[1]
            if t.kind == "none" and t.reason.startswith("«") and len(outside) == 1 and outside[0].kind == "external":
                return self._step(outside[0], member, path, depth)
            return t
        t = self.member(owner, name, [""] * int(call[2] or 0), True)
        if t.kind == "field":
            return self._step(self._field((owner.path, owner.qual), name, depth), "()", path, depth)
        return self._go_called(t, call, depth) if self._go(owner.path) else self._returned(t, name, bool(call[3]), depth)

    def _builtin_step(self, owner: T, name: str) -> T:
        if owner.detail in {"StringBuilder", "StringBuffer"} and name in {
            "append",
            "insert",
            "reverse",
            "delete",
            "deleteCharAt",
            "replace",
        }:
            return owner
        if name in GIVES:
            return T("builtin", detail=GIVES[name])
        if owner.detail == "System" and name in {"out", "err"}:
            return T("builtin", detail="PrintStream")
        return lost(f"tipo de «{name}» desconocido")

    def _from_wrap(self, owner: T, member: str) -> T:
        kind = owner.qual
        item = owner.elem or none("no se sabe qué guarda la colección")
        call = CALL.fullmatch(member)
        name = call[1] if call else member
        if member == "[k]":  # primera variable de `range`
            return item if kind == "Chan" else T("builtin", detail="int") if kind == "Array" else none("tipo de la clave desconocido")
        if member == "[]" or (member == "()" and kind == "Function"):
            return none("no se sabe qué guarda el mapa") if kind.endswith("Map") and owner.node else item
        if member.startswith("@"):
            method, _, index = member[1:].partition(",")
            if kind.endswith("Map"):
                return item if method == "forEach" and index == "1" else none("el destino llega como parámetro")
            return item if method in GIVES_ITEM and index == "0" else none("el destino llega como parámetro")
        if name == "entrySet":
            return T("wrap", qual="Set", node=owner.node, detail=owner.detail, elem=replace(owner, qual="Entry"))
        if name in SAME and call:
            return replace(owner, qual="Collection") if name == "values" else owner
        return item if name in ITEM and call else lost(f"tipo de «{name}» desconocido")

    # --- miembros ---

    def member(self, owner: T, name: str, args: list[str], returns_only: bool = False, path: str = "", scope: str = "") -> T:
        """Método `name` de un valor de tipo `owner`."""
        if owner.kind == "wrap":
            return (
                T("external", node=owner.node, detail=f"{owner.detail}.{name}", medium=True)
                if owner.node
                else T("builtin", detail=owner.qual)
            )
        if owner.kind == "package":
            return self._in_package(path, owner, name)
        if owner.kind == "external":
            return replace(owner, detail=f"{owner.detail}.{name}", medium=True)
        if owner.kind != "symbol":
            return owner
        key = (owner.path, owner.qual)
        return self._go_member(key, name) if self._go(owner.path) else self._java_member(key, name, args, returns_only, path, scope)

    def _go_member(self, key: Key, name: str) -> T:
        order, outside = self._mro(key)
        for p, q in order:
            if keys := self.members.get((self._package(p), q, name)):
                return replace(self._pick(p, keys), medium=(p, q) != key)
            if name in self.symbols[p, q].attrs:
                return T("field", reason=f"«{name}» es un campo con una función: la concreta se decide al ejecutar")
        s = self.symbols[key]
        if s.type_hint:  # `type A B`: A no hereda los métodos de B, pero un alias (`type A = B`) es el propio B
            t = self.type_of(key[0], s.type_hint, "")
            if t.kind in {"symbol", "external"} and f"type {s.name} =" not in f"type {s.signature.removeprefix('type ')}":
                return none(f"«{name}» no se encontró en «{key[1]}»")
            return self.member(t, name, [])
        if len(outside) == 1:
            return self.member(outside[0], name, [])
        return none(f"«{name}» no se encontró en «{key[1]}»")

    def _java_member(self, key: Key, name: str, args: list[str], returns_only: bool, path: str, scope: str) -> T:
        order, outside = self._mro(key)
        options: list[Key] = []
        seen: set[tuple] = set()
        for owner in order:
            for m in self.members.get((owner, "", name), []):
                shape = tuple(x.rsplit(".", 1)[-1] for x in self.symbols[m].params)
                if shape not in seen:  # lo que repite la firma está redefinido más abajo
                    seen.add(shape)
                    options.append(m)
        fits = [(m, r) for m in options if (r := self._fit(m, args, path, scope)) is not None]
        if len(fits) == 1:
            return T("symbol", *fits[0][0], medium=self.symbols[fits[0][0]].parent != key[1])
        if fits:
            if returns_only and len({self.symbols[m].returns for m, _ in fits}) == 1:
                return T("symbol", *fits[0][0])
            best = max(score for _, (score, _) in fits)
            top = [m for m, (score, _) in fits if score == best]
            doubt = {i for _, (_, unknown) in fits for i in unknown}
            same = all(len({self._at(m, i) for m, _ in fits}) == 1 for i in doubt)  # lo que no se sabe no cambia la elección
            if len(top) == 1 and same:
                return T("symbol", *top[0], medium=True)
            return none(f"«{name}» tiene {len(fits)} sobrecargas que encajan con estos argumentos")
        if options:
            return none(f"ninguna sobrecarga de «{name}» encaja con estos argumentos")
        s = self.symbols[key]
        if name in OBJECT or (s.kind is SymbolKind.ENUM and name in ENUM):
            return T("builtin", detail="Object")
        if any(name in self.symbols[k].attrs for k in order) and "record" in s.signature:
            return none(f"«{name}» es el método que Java genera para un campo del registro")
        if len(outside) == 1 and outside[0].kind in {"external", "builtin"}:
            t = outside[0]
            return replace(t, detail=f"{t.detail}.{name}", medium=True) if t.kind == "external" else t
        return none(f"«{name}» no se encontró en «{key[1]}»" + (" (tiene bases externas al repositorio)" if outside else ""))

    def _at(self, m: Key, i: int) -> str:
        params = self.symbols[m].params
        return params[min(i, len(params) - 1)] if params else ""

    def _fit(self, m: Key, args: list[str], path: str, scope: str) -> tuple[int, set[int]] | None:
        """Puntuación de una sobrecarga con estos argumentos y posiciones cuyo tipo no se conoce; None si no encaja."""
        params = self.symbols[m].params
        varargs = bool(params) and params[-1].endswith("*")
        if len(args) != len(params) and not (varargs and len(args) >= len(params) - 1):
            return None
        score, unknown = 0 if len(args) != len(params) or varargs else 1, set()
        for i, a in enumerate(args):
            param = self._at(m, i).rstrip("*")
            given = self.type_of(path, a, scope) if a and path else none("")
            if given.kind == "none":
                unknown.add(i)
                continue
            wanted = self.type_of(m[0], param, m[1]) if param else T("builtin", detail="Object")
            if given.kind == "external" and given.medium and wanted.kind != "symbol":  # lo que da una librería sin decir su tipo
                unknown.add(i)
                continue
            points = self._matches(given, wanted)
            if points is None and varargs and i == len(params) - 1 and len(args) == len(params):
                points = 1 if given.kind == "wrap" and given.qual == "Array" else None
            if points is None:
                return None
            score += points
        return score, unknown

    def _matches(self, given: T, wanted: T) -> int | None:
        if wanted.kind == "none":
            return 1
        if wanted.kind == "builtin" and wanted.detail == "Object":
            return 1
        if given.kind == "builtin":
            return self._matches_builtin(given.detail, wanted)
        if wanted.kind == "builtin":
            boxes = {"Iterable": "wrap"}
            return (
                1
                if boxes.get(wanted.detail) == given.kind or (given.kind != "wrap" and wanted.detail not in {*PRIMITIVES, "String"})
                else None
            )
        if given.kind == "wrap" or wanted.kind == "wrap":
            if given.kind == wanted.kind:
                if given.qual == wanted.qual:
                    return 4 if given.elem == wanted.elem else 3
                return None if "Array" in {given.qual, wanted.qual} else 2
            other = wanted if given.kind == "wrap" else given
            return None if other.kind == "symbol" and (given.qual == "Array" or wanted.qual == "Array") else 1
        if given.kind == wanted.kind == "symbol":
            if (given.path, given.qual) == (wanted.path, wanted.qual):
                return 4
            order, outside = self._mro((given.path, given.qual))
            if (wanted.path, wanted.qual) in order:
                return 3
            return 0 if outside else None
        if given.kind == wanted.kind == "external":
            return 4 if given.detail == wanted.detail else 1
        return None if given.kind == "external" else 1  # una clase de librería no hereda de una del repositorio

    @staticmethod
    def _matches_builtin(given: str, wanted: T) -> int | None:
        if given == "null":
            return None if wanted.kind == "builtin" and wanted.detail in PRIMITIVES else 1
        if given == "lambda":
            return (
                None
                if wanted.kind == "wrap" and wanted.qual == "Array"
                else None
                if wanted.kind == "builtin" and wanted.detail != "Runnable"
                else 1
            )
        if wanted.kind != "builtin":
            return None if given in PRIMITIVES or wanted.kind in {"symbol", "wrap"} else 1
        if given == wanted.detail:
            return 4
        if given in PRIMITIVES and wanted.detail in PRIMITIVES:
            low, high = PRIMITIVES[given], PRIMITIVES[wanted.detail]
            return 3 if low and high and low < high else None
        if given in PRIMITIVES:
            return 2 if BOXES[given] == wanted.detail else 1 if wanted.detail in {"Number", "Comparable"} else None
        if wanted.detail in PRIMITIVES:
            return 2 if BOXES[wanted.detail] == given else None
        if given == "String":
            return 2 if wanted.detail in {"CharSequence", "Comparable"} else None
        if wanted.detail in CLOSED or given == "Class" or given in BOXES.values():
            return 2 if given in BOXES.values() and wanted.detail in {"Number", "Comparable"} else None
        return 2 if wanted.detail in {"Throwable", "Exception", "RuntimeException", "CharSequence"} else 1

    def unqualified(self, path: str, name: str, args: list[str], scope: str, returns_only: bool = False) -> T:
        """`metodo(x)` en Java: de la propia clase, de las que la contienen o importado."""
        classes = self._enclosing(path, scope)
        for key in classes:
            order = self._mro(key)[0]
            if any((k, "", name) in self.members for k in order):
                return self._java_member(key, name, args, returns_only, path, scope)
        for imp in self.facts[path].imports:
            if imp.kind != "java-static":
                continue
            owner, wanted = (imp.module, name) if imp.star else (imp.module.rpartition(".")[0], imp.names[0][1])
            if wanted != name:
                continue
            if cls := self._full_name(owner):
                t = self._java_member(cls, name, args, returns_only, path, scope)
                if t.kind == "symbol" or not imp.star:
                    return t
            elif not imp.star:
                return self._java_external(owner.rpartition(".")[0], imp.module)
        outside = [t for key in classes for t in self._mro(key)[1]]
        stars = [i for i in self.facts[path].imports if i.kind == "java-static" and i.star and not self._full_name(i.module)]
        if name in OBJECT or (classes and self.symbols[classes[-1]].kind is SymbolKind.ENUM and name in ENUM):
            return T("builtin", detail="Object")
        if len(outside) + len(stars) == 1:
            if stars:
                return self._java_external(stars[0].module.rpartition(".")[0], f"{stars[0].module}.{name}")
            t = outside[0]
            return replace(t, detail=f"{t.detail}.{name}", medium=True) if t.kind == "external" else t
        return none("método no definido en la clase ni heredado de una clase conocida")

    # --- llamadas ---

    def call(self, path: str, c: CallFact) -> tuple[T, str]:
        """Destino de una llamada y cómo se ha obtenido."""
        if c.binding in {"param", "local"}:
            return none(
                "el destino llega como parámetro" if c.binding == "param" else "el receptor es una variable local sin tipo conocido"
            ), ""
        if c.binding == "complex":
            return none("expresión compuesta: se necesita inferencia de tipos"), ""
        if self._go(path):
            return self._go_call(path, c)
        if c.binding == "free":
            return self.unqualified(path, c.member, c.args, c.scope), "nombre resuelto en la clase o en los imports"
        if c.binding in {"self", "super"}:
            return self._own_member(path, c), "método de la propia clase o heredado"
        owner = self.type_of(path, c.type_hint or "", c.scope)
        if c.member == "constructor":
            return self.constructor(owner, c.args, path, c.scope), "instanciación"
        if owner.kind == "none":
            return self._foreign(owner, c, "java"), ""
        return self.member(owner, c.member, c.args, False, path, c.scope), "tipo del receptor"

    def _foreign(self, owner: T, c: CallFact, language: str) -> T:
        """Si ningún tipo del repositorio tiene ese miembro, la llamada sale de él aunque no se sepa a qué paquete."""
        return T("outside") if owner.foreign and c.member not in self.names[language] else owner

    def _own_member(self, path: str, c: CallFact) -> T:
        classes = self._enclosing(path, c.scope)
        if not classes:
            return none("`this` fuera de una clase conocida")
        if c.binding == "self":
            if c.member == "constructor":
                return self.constructor(T("symbol", *classes[0]), c.args, path, c.scope)
            return self._java_member(classes[0], c.member, c.args, False, path, c.scope)
        s = self.symbols[classes[0]]
        bases = [self._java_type(path, b, s.parent or "") for b in (s.bases if c.member == "constructor" else [*s.bases, *s.implements])]
        if c.member == "constructor":
            return self.constructor(bases[0], c.args, path, c.scope) if bases else T("builtin", detail="Object")
        found = [self.member(b, c.member, c.args, False, path, c.scope) for b in bases]
        return next((t for t in found if t.kind == "symbol"), found[0] if found else T("builtin", detail="Object"))

    def constructor(self, owner: T, args: list[str], path: str, scope: str) -> T:
        if owner.kind == "wrap":
            return T("external", node=owner.node, detail=owner.detail) if owner.node else T("builtin")
        if owner.kind != "symbol":
            return owner
        name = owner.qual.rsplit(".", 1)[-1]
        options = self.members.get(((owner.path, owner.qual), "", name), [])
        if not options:
            return owner
        fits = [(m, r) for m in options if (r := self._fit(m, args, path, scope)) is not None]
        best = max((score for _, (score, _) in fits), default=0)
        top = [m for m, (score, _) in fits if score == best]
        doubt = {i for _, (_, unknown) in fits for i in unknown}
        same = all(len({self._at(m, i) for m, _ in fits}) == 1 for i in doubt)
        if len(fits) == 1 or (len(top) == 1 and same):
            return T("symbol", *top[0], medium=len(fits) > 1)
        return owner  # la clase es segura; el constructor concreto, no

    def _go_call(self, path: str, c: CallFact) -> tuple[T, str]:
        if c.binding == "free":
            t = self._go_name(path, c.callee)
            if t.kind == "none" and c.callee in GO_BUILTINS:
                return T("builtin", detail=c.callee), ""
            if t.kind == "none" and re.fullmatch(r"(u?int|float|complex)\d*|string|bool|byte|rune|error|uintptr|any", c.callee):
                return T("builtin", detail=c.callee), ""
            return self._not_type(t, c), self._how(t, "nombre resuelto en el paquete")
        owner = self.type_of(path, c.type_hint or "", "")
        if owner.kind == "none":
            return self._foreign(owner, c, "go"), ""
        t = self.member(owner, c.member, [], False, path)
        if owner.kind == "package":
            return self._not_type(t, c), self._how(t, "función de un paquete del repositorio")
        return none(t.reason) if t.kind == "field" else t, "tipo del receptor"

    def _how(self, t: T, otherwise: str) -> str:
        return "conversión de tipo" if t.kind == "symbol" and self.symbols[t.path, t.qual].kind in TYPES else otherwise

    def _not_type(self, t: T, c: CallFact) -> T:
        if t.kind != "symbol":
            return t
        s = self.symbols[t.path, t.qual]
        if s.kind is SymbolKind.VARIABLE and c.kind == "call":
            return none(f"«{t.qual}» es una variable con una función: la concreta se decide al ejecutar")
        return t

    def handler(self, path: str, name: str) -> T:
        """Función que atiende una ruta de Go: `Listar` o `h.Listar`."""
        t = self._go_name(path, name) if self._go(path) else none("")
        return t if t.kind != "symbol" or self.symbols[t.path, t.qual].kind is SymbolKind.FUNCTION else none("")
