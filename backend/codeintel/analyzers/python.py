"""Analizador de Python sobre el `ast` de la biblioteca estándar."""

from __future__ import annotations

import ast
import re
import warnings
from dataclasses import dataclass, field

from ..models import CallFact, DiagnosticFact, FileFacts, ImportFact, MountFact, NamedFact, RouteFact, SymbolFact, SymbolKind
from .base import COMPLEXITY_LIMIT, AnalyzerInfo, digest, sql_tables

FuncDef = ast.FunctionDef | ast.AsyncFunctionDef
HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options", "websocket"}
WEB_FRAMEWORKS = {"fastapi", "flask", "starlette", "sanic", "quart", "aiohttp", "bottle", "litestar"}
APP_CLASSES = {"FastAPI", "Flask", "Starlette", "Sanic", "Quart", "Typer", "Celery"}
MODEL_BASES = {"Model", "SQLModel", "DeclarativeBase", "Base", "Document"}
BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.comprehension, ast.match_case)


def dotted(node: ast.AST | None) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def literal(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


OPAQUE = {"Any", "object", "Union", "Literal", "type", "Type", "Callable", "TypeVar", "Self", "NoReturn", "Never", "None"}
WRAPPERS = {"Optional", "Annotated", "ClassVar", "Final", "Required", "NotRequired", "ReadOnly"}
CONTAINERS = {"str", "bytes", "bytearray", "int", "float", "list", "dict", "set", "frozenset", "tuple"}
LITERALS: tuple[tuple[type[ast.AST], str], ...] = (
    (ast.List, "list"),
    (ast.ListComp, "list"),
    (ast.Dict, "dict"),
    (ast.DictComp, "dict"),
    (ast.Set, "set"),
    (ast.SetComp, "set"),
    (ast.Tuple, "tuple"),
    (ast.JoinedStr, "str"),
)
CASTS = {"cast", "t.cast", "typing.cast"}
MAX_HINT = 160


def annotation_type(node: ast.AST | None, own: str = "") -> str | None:
    """Clase de una anotación: `X`, `m.X`, `X[...]`, `X | None`, `Optional[X]`, `Annotated[X, ...]`, `"X"`. `Self` es `own`."""
    if (text := literal(node)) is not None:
        try:
            return annotation_type(ast.parse(text, mode="eval").body, own)
        except SyntaxError:
            return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = [s for s in (node.left, node.right) if not (isinstance(s, ast.Constant) and s.value is None)]
        return annotation_type(sides[0], own) if len(sides) == 1 else None
    if isinstance(node, ast.Subscript):
        head = (dotted(node.value) or "").rsplit(".", 1)[-1]
        if head in WRAPPERS:
            inner = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) and node.slice.elts else node.slice
            return annotation_type(inner, own)
        return annotation_type(node.value, own)
    name = dotted(node)
    last = (name or "").rsplit(".", 1)[-1]
    if last == "Self":
        return own or None
    return None if last in OPAQUE else name


def constructed_type(value: ast.AST | None) -> str | None:
    """`Foo(...)` -> "Foo". Por convención, solo nombres en mayúscula cuentan como clase."""
    if isinstance(value, ast.Call) and (name := dotted(value.func)):
        last = name.rsplit(".", 1)[-1].lstrip("_")
        if last[:1].isupper():
            return name
    return None


def decorator_names(node: FuncDef | ast.ClassDef) -> list[str]:
    return [n for n in (dotted(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list) if n]


def _last(name: str) -> str:
    return name.rsplit(".", 1)[-1]


@dataclass
class Scope:
    qualname: str
    kind: str  # module | class | function
    params: set[str] = field(default_factory=set)
    local: dict[str, str | None] = field(default_factory=dict)  # nombre -> ruta de tipo; None: ligado, tipo desconocido
    first_param: str = ""
    owner: str = ""  # clase a la que pertenece `first_param`


def _walk_local(body: list[ast.stmt]):
    """Recorre un cuerpo sin entrar en funciones ni clases anidadas."""
    stack: list[ast.AST] = list(reversed(body))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, FuncDef | ast.ClassDef | ast.Lambda):
            stack.extend(reversed(list(ast.iter_child_nodes(n))))


class _Visitor(ast.NodeVisitor):
    def __init__(self, facts: FileFacts, framework: str):
        self.f = facts
        self.framework = framework
        self.scopes: list[Scope] = [Scope("", "module")]
        self.names: dict[str, int] = {}
        self.prefixes: dict[str, str] = {}
        self.in_type_checking = False

    @property
    def scope(self) -> Scope:
        return self.scopes[-1]

    @property
    def owner(self) -> str:
        """Símbolo al que se atribuyen las llamadas del punto actual."""
        return self.scope.qualname

    # --- tipos ---

    def _bound(self, name: str) -> tuple[bool, str | None]:
        """(está ligado en una función que rodea este punto, ruta de tipo)"""
        for sc in reversed(self.scopes):
            if sc.kind == "function":
                if name == sc.first_param and sc.owner:
                    return True, sc.owner
                if name in sc.local:
                    return True, sc.local[name]
                if name in sc.params:
                    return True, None
        return False, None

    def _type(self, node: ast.AST | None) -> str | None:
        """Ruta de tipo de una expresión: clase, `función()` y, tras cada `>`, un atributo o una llamada a un método.

        Solo describe lo que se lee aquí; el enlazador la recorre entre archivos y la descarta si un tramo no se conoce.
        """
        hint: str | None = None
        if isinstance(node, ast.Constant):
            hint = type(node.value).__name__ if isinstance(node.value, str | bytes) else None
        elif isinstance(node, ast.Await):
            hint = self._type(node.value)
            hint = f"{hint}!" if hint and hint.endswith("()") else None
        elif isinstance(node, ast.IfExp):
            a, b = self._type(node.body), self._type(node.orelse)
            hint = a if a == b else None
        elif isinstance(node, ast.Name):
            hint = self._bound(node.id)[1]
        elif isinstance(node, ast.Attribute):
            base = self._type(node.value)
            hint = f"{base}>{node.attr}" if base else None
        elif isinstance(node, ast.Call):
            hint = self._call_type(node)
        else:
            hint = next((name for kind, name in LITERALS if isinstance(node, kind)), None)
        return hint if hint and len(hint) <= MAX_HINT else None

    def _call_type(self, node: ast.Call) -> str | None:
        name = dotted(node.func)
        if name and not self._bound(name.split(".")[0])[0]:
            if name in CASTS and len(node.args) == 2:
                return annotation_type(node.args[0], self._own_class())
            if name in CONTAINERS:
                return name
            return constructed_type(node) or (f"{name}()" if name != "super" else None)
        if isinstance(node.func, ast.Name):  # `cls()` dentro de un método de clase
            sc = self.scope
            return sc.owner if sc.owner and node.func.id == sc.first_param == "cls" else None
        if isinstance(node.func, ast.Attribute) and (base := self._type(node.func.value)):
            return f"{base}>{node.func.attr}()"
        return None

    def _own_class(self) -> str:
        return next((s.qualname for s in reversed(self.scopes) if s.kind == "class"), "")

    def _bind_locals(self, scope: Scope, body: list[ast.stmt]) -> None:
        """Rellena `scope.local`. Requiere que `scope` sea ya el ámbito actual."""
        nodes = list(_walk_local(body))
        shared = {name for n in nodes if isinstance(n, ast.Global | ast.Nonlocal) for name in n.names}
        declared = dict(scope.local)  # una anotación fija el tipo aunque la variable se reasigne
        for n in nodes:
            if (
                isinstance(n, ast.AnnAssign)
                and isinstance(n.target, ast.Name)
                and (kind := annotation_type(n.annotation, self._own_class()))
            ):
                declared.setdefault(n.target.id, kind)
        names = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        names |= {n.name for n in nodes if isinstance(n, ast.ExceptHandler) and n.name}
        scope.local = {**{n: None for n in names - shared}, **declared}
        found: dict[str, str | None] = {}

        def bind(target: ast.AST | None, value: ast.AST | None, kind: str | None) -> None:
            if not isinstance(target, ast.Name) or target.id in declared or target.id in shared:
                return
            if isinstance(value, ast.Constant) and value.value is None:
                return  # `x = None` y luego `x = Foo()`: es un Foo opcional
            name = target.id
            found[name] = kind if name not in found or found[name] == kind else None  # tipos distintos: ninguno
            scope.local[name] = found[name]

        loose: set[str] = set()
        for n in nodes:
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    bind(t, n.value, self._type(n.value))
                    if not isinstance(t, ast.Name | ast.Attribute):
                        loose |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
            elif isinstance(n, ast.NamedExpr):
                bind(n.target, n.value, self._type(n.value))
            elif isinstance(n, ast.withitem) and n.optional_vars is not None:
                bind(n.optional_vars, None, constructed_type(n.context_expr) if self._type(n.context_expr) else None)
            elif isinstance(n, ast.For | ast.AsyncFor | ast.comprehension):
                loose |= {x.id for x in ast.walk(n.target) if isinstance(x, ast.Name)}
            elif isinstance(n, ast.ExceptHandler) and n.name:
                caught = None if isinstance(n.type, ast.Tuple) else dotted(n.type)
                kind = caught if caught and not self._bound(caught.split(".")[0])[0] else None
                bind(ast.Name(n.name, ast.Store()), None, kind)
            elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                loose.add(n.name)
        for name in loose & (scope.local.keys() - declared.keys()):
            scope.local[name] = None  # también lo liga un bucle o un desempaquetado

    def _enter(self, node: FuncDef, qual: str) -> Scope:
        """Crea el ámbito de una función y lo deja como actual."""
        args = node.args
        every = [*args.posonlyargs, *args.args, *args.kwonlyargs, *(a for a in (args.vararg, args.kwarg) if a)]
        starred = {a.arg for a in (args.vararg, args.kwarg) if a}
        own = self._own_class()
        typed: dict[str, str | None] = {}
        for a in every:
            if a.arg not in starred and (kind := annotation_type(a.annotation, own)):
                typed[a.arg] = kind
        if args.vararg:
            typed[args.vararg.arg] = "tuple"
        if args.kwarg:
            typed[args.kwarg.arg] = "dict"
        decorators = [_last(d) for d in decorator_names(node)]
        if node.name.startswith("test") or "fixture" in decorators:  # pytest inyecta los fixtures por el nombre del parámetro
            given = " ".join(t for d in node.decorator_list for c in ast.walk(d) if (t := literal(c)))
            for a in every:
                if a.arg not in typed and a.annotation is None and not re.search(rf"\b{re.escape(a.arg)}\b", given):
                    typed[a.arg] = f"@{a.arg}"
        scope = Scope(qual, "function", {a.arg for a in every}, typed)
        if self.scope.kind == "class" and (first := [*args.posonlyargs, *args.args]) and "staticmethod" not in decorators:
            scope.first_param, scope.owner = first[0].arg, self.scope.qualname
            typed.pop(scope.first_param, None)
        self.scopes.append(scope)
        self._bind_locals(scope, node.body)
        return scope

    def _returned(self, node: FuncDef) -> str:
        """Tipo devuelto, por anotación o porque todos los `return` coinciden. Requiere el ámbito de la función."""
        nodes = list(_walk_local(node.body))
        yields = [n.value for n in nodes if isinstance(n, ast.Yield)]
        fixture = any(_last(d) == "fixture" for d in decorator_names(node))
        if node.returns is not None:
            note = node.returns
            if fixture and isinstance(note, ast.Subscript) and _last(dotted(note.value) or "") in {"Iterator", "Generator", "Iterable"}:
                note = note.slice.elts[0] if isinstance(note.slice, ast.Tuple) and note.slice.elts else note.slice
            return annotation_type(note, self._own_class()) or ""
        if yields and not fixture:
            return ""
        values = yields or [n.value for n in nodes if isinstance(n, ast.Return)]
        kinds = {self._type(v) for v in values if v is not None and not (isinstance(v, ast.Constant) and v.value is None)}
        return next(iter(kinds)) or "" if len(kinds) == 1 else ""

    def _qual(self, name: str) -> str:
        base = f"{self.scope.qualname}.{name}" if self.scope.qualname else name
        self.names[base] = self.names.get(base, 0) + 1
        return base if self.names[base] == 1 else f"{base}#{self.names[base]}"

    # --- definiciones ---

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for d in node.decorator_list:
            self.visit(d)
            self._reference(d.func if isinstance(d, ast.Call) else d)
        for b in [*node.bases, *(k.value for k in node.keywords)]:
            self.visit(b)
        qual = self._qual(node.name)
        bases = [b for b in (dotted(x.value if isinstance(x, ast.Subscript) else x) for x in node.bases) if b]
        own = [s for s in node.body if not isinstance(s, FuncDef | ast.ClassDef)]
        shape = "".join(ast.dump(x) for x in [*node.bases, *node.decorator_list, *own])
        is_enum = any(b.rsplit(".", 1)[-1] in {"Enum", "IntEnum", "StrEnum", "Flag"} for b in bases)
        is_protocol = any(b.rsplit(".", 1)[-1] == "Protocol" for b in bases)
        kind = SymbolKind.ENUM if is_enum else SymbolKind.INTERFACE if is_protocol else SymbolKind.CLASS
        self.f.symbols.append(
            SymbolFact(
                name=node.name,
                qualname=qual,
                kind=kind,
                line=self._start(node),
                end_line=node.end_lineno or node.lineno,
                signature=f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}",
                doc=(ast.get_docstring(node) or "")[:600],
                parent=self.owner or None,
                exported=not node.name.startswith("_"),
                decorators=[n for n in (dotted(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list) if n],
                bases=bases,
                body_hash=digest(shape),
            )
        )
        self._model(node, bases)
        fact = self.f.symbols[-1]
        self.scopes.append(Scope(qual, "class"))
        fact.attrs = self._attributes(node, own)
        for s in node.body:
            self.visit(s)
        self.scopes.pop()

    def _attributes(self, node: ast.ClassDef, own: list[ast.stmt]) -> dict[str, str]:
        declared: dict[str, str | None] = {}
        found: dict[str, str | None] = {}

        def add(name: str, value: ast.AST | None, kind: str | None) -> None:
            if not (isinstance(value, ast.Constant) and value.value is None):  # `self.db = None` solo dice que es opcional
                found[name] = kind if name not in found or found[name] == kind else None

        qual = self.scope.qualname
        for s in own:
            if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                declared[s.target.id] = annotation_type(s.annotation, qual)
            elif isinstance(s, ast.Assign):
                for t in s.targets:
                    if isinstance(t, ast.Name):
                        add(t.id, s.value, self._type(s.value))
        for m in node.body:
            if not isinstance(m, FuncDef):
                continue
            me = self._enter(m, f"{qual}.{m.name}").first_param
            targets: list[ast.expr]
            note: ast.expr | None
            for n in _walk_local(m.body):
                if isinstance(n, ast.AnnAssign):
                    targets, value, note = [n.target], n.value, n.annotation
                elif isinstance(n, ast.Assign):
                    targets, value, note = n.targets, n.value, None
                else:
                    continue
                for t in targets:
                    if me and isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == me:
                        if note is not None:
                            declared.setdefault(t.attr, annotation_type(note, qual))
                        else:
                            add(t.attr, value, self._type(value))
            self.scopes.pop()
        return {k: v for k, v in {**found, **declared}.items() if v}

    def _model(self, node: ast.ClassDef, bases: list[str]) -> None:
        for s in node.body:
            if isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in s.targets):
                self.f.models.append(NamedFact(name=node.name, line=node.lineno, detail=f"tabla {literal(s.value) or '?'}"))
                return
        for b in bases:
            root, _, last = b.rpartition(".")
            if (root in {"models", "db"} and last == "Model") or last == "SQLModel":
                self.f.models.append(NamedFact(name=node.name, line=node.lineno, detail=f"hereda de {b}"))
                return

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._function(node)

    def _start(self, node: FuncDef | ast.ClassDef) -> int:
        return min([node.lineno, *(d.lineno for d in node.decorator_list)])

    def _function(self, node: FuncDef) -> None:
        if any(_last(d) == "overload" for d in decorator_names(node)):
            return  # solo es una firma: la que se ejecuta es la última definición
        first_call = len(self.f.calls)
        for d in node.decorator_list:
            self.visit(d)
            self._reference(d.func if isinstance(d, ast.Call) else d)
        for default in [*node.args.defaults, *(d for d in node.args.kw_defaults if d)]:
            self.visit(default)
            if isinstance(default, ast.List | ast.Dict | ast.Set):
                self._diag("mutable-default", "low", f"`{node.name}` usa un valor mutable como argumento por defecto", default)
        for a in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
            if isinstance(a.annotation, ast.Subscript):  # Annotated[Session, Depends(get_db)]
                self.visit(a.annotation)
        header_calls = self.f.calls[first_call:]
        in_class = self.scope.kind == "class"
        qual = self._qual(node.name)
        for call in header_calls:
            call.scope = qual  # decoradores y valores por defecto son dependencias de la función, no del archivo
        args = node.args
        complexity = (
            1
            + sum(isinstance(n, BRANCHES) for n in _walk_local(node.body))
            + sum(len(n.values) - 1 for n in _walk_local(node.body) if isinstance(n, ast.BoolOp))
        )
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        self.f.symbols.append(
            SymbolFact(
                name=node.name,
                qualname=qual,
                kind=SymbolKind.METHOD if in_class else SymbolKind.FUNCTION,
                line=self._start(node),
                end_line=node.end_lineno or node.lineno,
                signature=f"{prefix} {node.name}({ast.unparse(args)}){returns}"[:400],
                doc=(ast.get_docstring(node) or "")[:600],
                parent=self.owner or None,
                exported=not node.name.startswith("_"),
                decorators=[n for n in (dotted(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list) if n],
                body_hash=digest(ast.dump(args) + "".join(ast.dump(s) for s in [*node.decorator_list, *node.body])),
                complexity=complexity,
            )
        )
        if complexity > COMPLEXITY_LIMIT:
            self.f.diagnostics.append(
                DiagnosticFact(
                    rule="complex-function",
                    severity="medium",
                    line=node.lineno,
                    end_line=node.end_lineno,
                    message=f"`{qual}` tiene complejidad ciclomática {complexity}",
                )
            )
        for d in node.decorator_list:
            self._route(d, qual)
        fact = self.f.symbols[-1]
        self._enter(node, qual)
        fact.returns = self._returned(node)
        for s in node.body:
            self.visit(s)
        self.scopes.pop()

    # --- imports ---

    def visit_If(self, node: ast.If) -> None:
        test = ast.dump(node.test)
        if "'__name__'" in test and "'__main__'" in test:
            self.f.entrypoints.append(NamedFact(name="__main__", line=node.lineno, detail='bloque if __name__ == "__main__"'))
        previous, self.in_type_checking = self.in_type_checking, self.in_type_checking or "TYPE_CHECKING" in test
        for s in node.body:
            self.visit(s)
        self.in_type_checking = previous
        self.visit(node.test)
        for s in node.orelse:
            self.visit(s)

    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            self.f.imports.append(
                ImportFact(
                    module=a.name,
                    line=node.lineno,
                    kind=self._import_kind(),
                    module_alias=a.asname or a.name.split(".")[0],
                    names=[] if a.asname or "." not in a.name else [("", a.name)],
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.f.imports.append(
            ImportFact(
                module=node.module or "",
                level=node.level,
                line=node.lineno,
                kind=self._import_kind(),
                names=[(a.name, a.asname or a.name) for a in node.names if a.name != "*"],
                star=any(a.name == "*" for a in node.names),
            )
        )

    def _import_kind(self) -> str:
        return "type" if self.in_type_checking else "static"

    # --- llamadas ---

    def _classify(self, name: str) -> tuple[str, str | None, str]:
        """(binding, type_hint, member) para una expresión con puntos."""
        root, _, rest = name.partition(".")
        for sc in reversed(self.scopes):
            if sc.kind != "function":
                continue
            if root == sc.first_param and sc.owner and rest:
                return ("typed", sc.owner, rest) if "." in rest else ("self", None, rest)
            if root in sc.local:
                hint = sc.local[root]
                if hint and rest:
                    return "typed", hint, rest
                return ("param" if root in sc.params else "local"), None, ""
            if root in sc.params:
                return "param", None, ""
        return "free", None, ""

    def visit_Lambda(self, node: ast.Lambda) -> None:
        a = node.args
        params = {x.arg for x in [*a.posonlyargs, *a.args, *a.kwonlyargs, *(v for v in (a.vararg, a.kwarg) if v)]}
        for default in [*a.defaults, *(d for d in a.kw_defaults if d)]:
            self.visit(default)
        self.scopes.append(Scope(self.owner, "function", params))
        self.visit(node.body)
        self.scopes.pop()

    def visit_Call(self, node: ast.Call) -> None:
        name = dotted(node.func)
        if name:
            binding, hint, member = self._classify(name)
            self.f.calls.append(CallFact(callee=name, line=node.lineno, scope=self.owner, binding=binding, type_hint=hint, member=member))
            self._special(node, name)
        elif isinstance(node.func, ast.Attribute):
            inner = node.func.value
            if isinstance(inner, ast.Call) and dotted(inner.func) == "super":
                self.f.calls.append(
                    CallFact(callee=f"super().{node.func.attr}", line=node.lineno, scope=self.owner, binding="super", member=node.func.attr)
                )
            elif hint := self._type(inner):
                shown = re.sub(r"!", "", hint).replace(">", ".")
                if constructed_type(inner) == hint:
                    shown += "()"
                self.f.calls.append(
                    CallFact(
                        callee=f"«{hint}».{node.func.attr}" if hint in CONTAINERS else f"{shown}.{node.func.attr}",
                        line=node.lineno,
                        scope=self.owner,
                        binding="typed",
                        type_hint=hint,
                        member=node.func.attr,
                    )
                )
            else:
                self.f.calls.append(CallFact(callee=f"(…).{node.func.attr}", line=node.lineno, scope=self.owner, binding="complex"))
        elif isinstance(node.func, ast.Call) and dotted(node.func.func) == "getattr":
            self.f.unsupported.append(
                NamedFact(name="getattr(...)()", line=node.lineno, scope=self.owner, detail="llamada por reflexión: destino desconocido")
            )
        for a in [*node.args, *(k.value for k in node.keywords)]:
            self._reference(a)
        self.generic_visit(node)

    def _reference(self, node: ast.AST) -> None:
        """Función o clase pasada como valor (callbacks, Depends, decoradores)."""
        if name := dotted(node):
            binding, hint, member = self._classify(name)
            if binding in {"free", "self", "typed"}:
                line = getattr(node, "lineno", 1)
                self.f.calls.append(
                    CallFact(callee=name, line=line, scope=self.owner, binding=binding, type_hint=hint, member=member, kind="reference")
                )

    def _special(self, node: ast.Call, name: str) -> None:
        last = name.rsplit(".", 1)[-1]
        arg = literal(node.args[0]) if node.args else None
        self._mount(node, name, last)
        if name in {"os.getenv", "os.environ.get", "getenv", "environ.get"} and arg:
            self.f.env.append(NamedFact(name=arg, line=node.lineno, scope=self.owner))
        elif name in {"importlib.import_module", "import_module", "__import__"}:
            if arg:
                level = len(arg) - len(arg.lstrip("."))
                self.f.imports.append(ImportFact(module=arg.lstrip("."), level=level, line=node.lineno, kind="dynamic"))
            else:
                self.f.unsupported.append(
                    NamedFact(name=name, line=node.lineno, scope=self.owner, detail="import dinámico con nombre calculado en ejecución")
                )
        elif name in {"eval", "exec"}:
            self._diag("dynamic-code", "high", f"`{name}` ejecuta código construido en tiempo de ejecución", node)
            self.f.unsupported.append(NamedFact(name=name, line=node.lineno, scope=self.owner, detail="código dinámico"))
        elif name in {"yaml.load"} and not any(k.arg == "Loader" for k in node.keywords) and len(node.args) < 2:
            self._diag("unsafe-yaml", "medium", "`yaml.load` sin Loader explícito", node)
        elif name == "uvicorn.run":
            self.f.entrypoints.append(NamedFact(name="uvicorn.run", line=node.lineno, detail="arranque de servidor ASGI", scope=self.owner))
        elif last in {"execute", "executemany"} and node.args and self._formatted(node.args[0]):
            self._diag("sql-format", "medium", "consulta SQL construida interpolando cadenas; verificar el origen del dato", node)
        for k in node.keywords:
            if k.arg == "shell" and isinstance(k.value, ast.Constant) and k.value.value is True:
                self._diag("shell-true", "medium", f"`{name}` se ejecuta con shell=True", node)
        if name in {"path", "re_path"} and self.framework == "django" and arg is not None and len(node.args) > 1:
            handler = dotted(node.args[1])
            if handler:
                self.f.routes.append(RouteFact(method="ANY", path="/" + arg, line=node.lineno, handler=handler, framework="django"))
            elif isinstance(node.args[1], ast.Call) and dotted(node.args[1].func) == "include" and node.args[1].args:
                if module := literal(node.args[1].args[0]):
                    self.f.mounts.append(MountFact(parent="", child=f"module:{module}", line=node.lineno, prefix="/" + arg))

    def _mount(self, node: ast.Call, name: str, last: str) -> None:
        """`app.include_router(router, prefix=…)` y `app.register_blueprint(bp, url_prefix=…)`."""
        keyword = {"include_router": "prefix", "register_blueprint": "url_prefix"}.get(last)
        if not keyword or "." not in name or not node.args or not (child := dotted(node.args[0])):
            return
        given = next((k.value for k in node.keywords if k.arg == keyword), None)
        prefix = None if given is None else literal(given)
        if given is not None and prefix is None:
            prefix = f"/‹{ast.unparse(given)[:60]}›"  # calculado en ejecución: se muestra, no se adivina
        self.f.mounts.append(MountFact(parent=name.rpartition(".")[0], child=child, line=node.lineno, prefix=prefix, scope=self.owner))

    @staticmethod
    def _formatted(node: ast.AST) -> bool:
        return (
            (isinstance(node, ast.JoinedStr) and any(isinstance(v, ast.FormattedValue) for v in node.values))
            or (
                isinstance(node, ast.BinOp)
                and isinstance(node.op, ast.Mod | ast.Add)
                and (literal(node.left) is not None or isinstance(node.left, ast.BinOp))
            )
            or (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "format"
                and literal(node.func.value) is not None
            )
        )

    def _route(self, d: ast.expr, handler: str) -> None:
        if self.framework not in WEB_FRAMEWORKS or not isinstance(d, ast.Call) or not isinstance(d.func, ast.Attribute):
            return
        verb = d.func.attr
        path = literal(d.args[0]) if d.args else next((literal(k.value) for k in d.keywords if k.arg in {"path", "rule"}), None)
        if path is None or verb not in HTTP_METHODS | {"route", "api_route"}:
            return
        methods = [verb.upper()]
        if verb in {"route", "api_route"}:
            listed = next((k.value for k in d.keywords if k.arg == "methods"), None)
            elts = listed.elts if isinstance(listed, ast.List | ast.Tuple | ast.Set) else []
            methods = [m.upper() for e in elts if (m := literal(e))] or ["GET"]
        router = dotted(d.func.value) or ""
        own = self.prefixes.get(router, "")
        for m in methods:
            self.f.routes.append(
                RouteFact(
                    method=m,
                    path=own + path or "/",
                    line=d.lineno,
                    handler=handler,
                    framework=self.framework,
                    router=router,
                    prefix=own,
                )
            )

    def visit_Assign(self, node: ast.Assign) -> None:
        kind = constructed_type(node.value)
        if kind and isinstance(node.value, ast.Call) and isinstance(node.targets[0], ast.Name):
            last, target = kind.rsplit(".", 1)[-1], node.targets[0].id
            if last in APP_CLASSES:
                self.f.entrypoints.append(
                    NamedFact(name=target, line=node.lineno, detail=f"instancia de aplicación {last}", scope=self.owner)
                )
            for k in node.value.keywords:
                if k.arg in {"prefix", "url_prefix"} and (p := literal(k.value)):
                    self.prefixes[target] = p
        if self.scope.kind == "module":
            logger = isinstance(node.value, ast.Call) and dotted(node.value.func) in {"logging.getLogger", "getLogger"}
            for t in node.targets:
                if isinstance(t, ast.Name) and (t.id.isupper() or kind or logger):
                    self.f.symbols.append(
                        SymbolFact(
                            name=t.id,
                            qualname=self._qual(t.id),
                            kind=SymbolKind.VARIABLE,
                            line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            signature=f"{t.id} = {kind}(…)" if kind else t.id,
                            exported=not t.id.startswith("_"),
                            type_hint=self._type(node.value) or "",
                            body_hash=digest(ast.dump(node.value)),
                        )
                    )
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if self.scope.kind == "module" and isinstance(node.target, ast.Name):
            kind, name = annotation_type(node.annotation), node.target.id
            if name.isupper() or (kind and kind not in CONTAINERS):
                self.f.symbols.append(
                    SymbolFact(
                        name=name,
                        qualname=self._qual(name),
                        kind=SymbolKind.VARIABLE,
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        signature=f"{name}: {ast.unparse(node.annotation)}"[:200],
                        exported=not name.startswith("_"),
                        type_hint=kind or "",
                        body_hash=digest(ast.dump(node)),
                    )
                )
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if dotted(node.value) in {"os.environ", "environ"} and (key := literal(node.slice)):
            self.f.env.append(NamedFact(name=key, line=node.lineno, scope=self.owner))
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        silent = all(
            isinstance(s, ast.Pass | ast.Continue) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)) for s in node.body
        )
        broad = node.type is None or dotted(node.type) in {"Exception", "BaseException"}
        if broad and silent:
            self._diag("swallowed-exception", "medium", "se captura cualquier excepción y se descarta sin registrarla", node)
        elif node.type is None:
            self._diag("bare-except", "low", "`except:` sin tipo captura también KeyboardInterrupt y SystemExit", node)
        self.generic_visit(node)

    def _diag(self, rule: str, severity: str, message: str, node: ast.expr | ast.ExceptHandler) -> None:
        self.f.diagnostics.append(DiagnosticFact(rule=rule, severity=severity, message=message, line=node.lineno))


class PythonAnalyzer:
    info = AnalyzerInfo(
        name="python-ast",
        version="3",
        languages=("python",),
        support="full",
        requires=("biblioteca estándar",),
        extracts=("símbolos", "imports", "llamadas", "herencia", "rutas HTTP", "variables de entorno", "modelos", "diagnósticos"),
        limits="Sintaxis admitida por el intérprete que ejecuta el servidor. Los tipos se deducen de anotaciones, "
        "constructores, literales, valores devueltos y fixtures de pytest; no se sigue el flujo de ejecución.",
        confidence="Alta para sintaxis; media para llamadas sobre receptores tipados o heredados.",
        on_error="Un error de sintaxis marca el archivo como fallido; no se inventan símbolos parciales.",
        tests=("tests/test_python_analyzer.py", "tests/test_linker.py"),
    )

    def analyze(self, text: str, language: str) -> FileFacts:
        facts = FileFacts(language=language, analyzer=self.info.name)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
            facts.doc = (ast.get_docstring(tree) or "")[:600]
            _Visitor(facts, self._framework(tree)).visit(tree)
        except SyntaxError as e:
            return FileFacts(
                language=language,
                analyzer=self.info.name,
                parse_ok=False,
                errors=[NamedFact(name="error de sintaxis", line=e.lineno or 1, detail=e.msg or "")],
            )
        except (RecursionError, MemoryError, ValueError) as e:
            return FileFacts(
                language=language,
                analyzer=self.info.name,
                parse_ok=False,
                errors=[NamedFact(name="límite del analizador", line=1, detail=type(e).__name__)],
            )
        facts.models += sql_tables(text)
        if text.startswith("#!"):
            facts.entrypoints.append(NamedFact(name="shebang", line=1, detail="script ejecutable"))
        return facts

    @staticmethod
    def _framework(tree: ast.Module) -> str:
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods = [a.name for a in n.names]
            elif isinstance(n, ast.ImportFrom) and n.level == 0:
                mods = [n.module or ""]
            else:
                continue
            for m in mods:
                if m.startswith("django.urls"):
                    return "django"
                if m.split(".")[0] in WEB_FRAMEWORKS:
                    return m.split(".")[0]
        return ""
