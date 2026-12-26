"""Analizador de Java sobre Tree-sitter: símbolos, imports, herencia, llamadas con el tipo del receptor y rutas de Spring."""

from __future__ import annotations

import re

import tree_sitter_java as tsjava
from tree_sitter import Language, Node, Parser

from ..models import FileFacts, ImportFact, NamedFact, RouteFact, SymbolFact, SymbolKind
from .base import AnalyzerInfo, sql_tables
from .javascript import MAX_NESTING, line, syntax_errors, txt
from .static import StaticWalker

LANGUAGE = Language(tsjava.language())
CLASSES = {
    "class_declaration": SymbolKind.CLASS,
    "interface_declaration": SymbolKind.INTERFACE,
    "annotation_type_declaration": SymbolKind.INTERFACE,
    "enum_declaration": SymbolKind.ENUM,
    "record_declaration": SymbolKind.CLASS,
}
# tipos de la biblioteca estándar cuyo último argumento es lo que guardan
HOLDERS = set(
    "List ArrayList LinkedList Set HashSet LinkedHashSet TreeSet SortedSet NavigableSet Collection Iterable Iterator ListIterator "
    "Queue Deque ArrayDeque PriorityQueue Stack Vector Stream Optional Map HashMap LinkedHashMap TreeMap SortedMap NavigableMap "
    "ConcurrentMap ConcurrentHashMap Entry Supplier Callable Future CompletableFuture AtomicReference ThreadLocal WeakReference "
    "SoftReference IdentityHashMap CopyOnWriteArrayList BlockingQueue LinkedBlockingQueue".split()
)
LITERAL = {
    "string_literal": "#String",
    "character_literal": "#char",
    "true": "#boolean",
    "false": "#boolean",
    "null_literal": "#null",
    "class_literal": "#Class",
    "lambda_expression": "#lambda",
    "method_reference": "#lambda",
}
LITERAL |= dict.fromkeys(("decimal_integer_literal", "hex_integer_literal", "octal_integer_literal", "binary_integer_literal"), "#int")
LITERAL |= dict.fromkeys(("decimal_floating_point_literal", "hex_floating_point_literal"), "#double")
COMPARE = {"==", "!=", "<", ">", "<=", ">=", "&&", "||"}
PLAIN = {"#String", "#char", "#boolean", "#null", "#int", "#long", "#double", "#float", "#byte", "#short"}
SPRING = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "DeleteMapping": "DELETE", "PatchMapping": "PATCH"}


def inner(n: Node | None) -> Node | None:
    while n is not None and n.type == "parenthesized_expression" and n.named_children:
        n = n.named_children[0]
    return n


def items(n: Node | None) -> list[Node]:
    return [c for c in n.named_children if "comment" not in c.type] if n is not None else []


class _Walker(StaticWalker):
    branches = {
        "if_statement",
        "for_statement",
        "enhanced_for_statement",
        "while_statement",
        "do_statement",
        "catch_clause",
        "ternary_expression",
        "switch_label",
    }
    nested = {"class_body"}

    def __init__(self, facts: FileFacts):
        super().__init__(facts)
        self.classes: list[SymbolFact] = []
        self.prefix = ""  # ruta de @RequestMapping de la clase

    # --- tipos ---

    def annotation(self, t: Node | None) -> str | None:
        if t is None:
            return None
        if t.type == "type_identifier":
            name = txt(t)
            is_param, bound = self.param_type(name)
            return bound if is_param else name
        if t.type in {"integral_type", "floating_point_type", "boolean_type"}:
            return f"#{txt(t)}"
        if t.type == "scoped_type_identifier":
            return re.sub(r"\s|<.*?>|@\w+", "", txt(t))
        if t.type == "array_type":
            return self.wrap(self.annotation(t.child_by_field_name("element")), "Array")
        if t.type == "annotated_type":
            return self.annotation(items(t)[-1])
        if t.type == "generic_type":
            parts = items(t)
            base, args = self.annotation(parts[0]), items(parts[1]) if len(parts) > 1 else []
            if not base:
                return None
            if base.rsplit(".", 1)[-1] not in HOLDERS or not args:
                return f"{base}~"
            last = args[-1]
            if last.type == "wildcard":
                last = items(last)[-1] if items(last) else last
            return self.wrap(self.annotation(last) if last.type != "wildcard" else None, base) if self.annotation(last) else f"{base}~"
        return None

    def type(self, n: Node | None, depth: int = 0) -> str | None:
        n = inner(n)
        return self.capped(self.expression(n, depth + 1)) if n is not None and depth < MAX_NESTING else None

    def expression(self, n: Node, depth: int) -> str | None:
        if n.type in LITERAL:
            return "#long" if n.type.endswith("integer_literal") and txt(n)[-1:] in "lL" else LITERAL[n.type]
        if n.type == "identifier":
            known = self.local(txt(n))
            return known[1] if known else f"${txt(n)}"
        if n.type == "this":
            return f"^{self.classes[-1].qualname}" if self.classes else None
        if n.type == "field_access":
            full = re.sub(r"\s", "", txt(n))
            if re.fullmatch(r"[a-z]\w*(\.[a-z]\w*)+\.[A-Z]\w*", full) and not self.local(full.split(".")[0]):
                return full  # nombre completo: `org.x.Clase`
            field = n.child_by_field_name("field")
            owner = self.type(n.child_by_field_name("object"), depth)
            if field is not None and field.type == "this":  # `Externa.this`
                return owner.replace("$", "", 1) if owner else None
            return f"{owner}>{txt(field)}" if owner else None
        if n.type == "method_invocation":
            return self.called(n, depth)
        if n.type == "object_creation_expression":
            return self.annotation(n.child_by_field_name("type"))
        if n.type == "array_creation_expression":
            return self.wrap(self.annotation(n.child_by_field_name("type")), "Array")
        if n.type == "array_access":
            owner = self.type(n.child_by_field_name("array"), depth)
            return f"{owner}>[]" if owner else None
        if n.type == "cast_expression":
            return self.annotation(n.child_by_field_name("type"))
        if n.type == "assignment_expression":
            return self.type(n.child_by_field_name("right"), depth)
        if n.type == "instanceof_expression":
            return "#boolean"
        if n.type == "unary_expression":
            return "#boolean" if txt(n.child_by_field_name("operator")) == "!" else self.type(n.child_by_field_name("operand"), depth)
        if n.type == "update_expression":
            return self.type(items(n)[0], depth) if items(n) else None
        if n.type == "ternary_expression":
            found = {self.type(n.child_by_field_name(x), depth) for x in ("consequence", "alternative")} - {"#null"}
            return found.pop() if len(found) == 1 else None
        if n.type == "binary_expression":
            if txt(n.child_by_field_name("operator")) in COMPARE:
                return "#boolean"
            sides = {self.type(n.child_by_field_name(x), depth) for x in ("left", "right")}
            return "#String" if "#String" in sides else sides.pop() if len(sides) == 1 else None
        return None

    def called(self, n: Node, depth: int) -> str | None:
        obj, name, args = n.child_by_field_name("object"), txt(n.child_by_field_name("name")), items(n.child_by_field_name("arguments"))
        if name == "requireNonNull" and args:
            return self.type(args[0], depth)
        # con `?`, un método genérico externo podría devolver algo del repositorio: `mock(Foo.class)`
        loose = any((self.type(a, depth) or "") not in PLAIN for a in args)
        call = f"{name}({len(args)}{'?' if loose else ''})"
        if obj is None:
            return call
        if obj.type == "super":
            return f"^{self.classes[-1].qualname}>{call}" if self.classes else None
        owner = self.type(obj, depth)
        return f"{owner}>{call}" if owner else None

    # --- declaraciones ---

    def on_package_declaration(self, n: Node) -> bool:
        self.f.package = txt(items(n)[-1])
        return True

    def on_import_declaration(self, n: Node) -> bool:
        star, static = any(c.type == "asterisk" for c in n.children), any(c.type == "static" for c in n.children)
        name = re.sub(r"\s", "", txt(next(c for c in n.named_children if c.type in {"scoped_identifier", "identifier"})))
        last = name.rsplit(".", 1)[-1]
        self.f.imports.append(
            ImportFact(
                module=name, line=line(n), star=star, names=[] if star else [(last, last)], kind="java-static" if static else "static"
            )
        )
        return True

    def generics(self, n: Node) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for p in items(n.child_by_field_name("type_parameters")):
            name = next((txt(c) for c in p.named_children if c.type in {"type_identifier", "identifier"}), "")
            limit = next((c for c in p.named_children if c.type == "type_bound"), None)
            out[name] = None
            if limit is not None:
                self.type_params.append(out)
                out[name] = (self.annotation(items(limit)[0]) or "").rstrip("~") or None
                self.type_params.pop()
        return out

    def annotations(self, n: Node) -> list[tuple[str, str]]:
        mods = next((c for c in n.named_children if c.type == "modifiers"), None)
        return [
            (txt(a.child_by_field_name("name")), txt(a.child_by_field_name("arguments")))
            for a in items(mods)
            if a.type in {"marker_annotation", "annotation"}
        ]

    @staticmethod
    def public(n: Node) -> bool:
        mods = next((txt(c) for c in n.named_children if c.type == "modifiers"), "")
        return re.search(r"\b(public|protected)\b", mods) is not None

    @staticmethod
    def route_path(args: str) -> str:
        m = re.search(r'"([^"]*)"', args)
        return m[1].strip("/") if m else ""

    def bare_name(self, t: Node) -> str:
        return (self.annotation(t) or txt(t)).split(">")[0].rstrip("~")

    def type_declaration(self, n: Node) -> bool:
        kind = CLASSES[n.type]
        self.type_params.append(self.generics(n))
        bases, implements = [], []
        for c in n.named_children:
            if c.type == "superclass":
                bases += [self.base(x) for x in items(c)]
            elif c.type in {"super_interfaces", "extends_interfaces"}:
                found = [self.base(x) for t in items(c) for x in items(t)]
                if c.type == "extends_interfaces":
                    bases += found
                else:
                    implements += found
        marks = self.annotations(n)
        fact = self.symbol(
            n,
            txt(n.child_by_field_name("name")),
            kind,
            bases=bases,
            implements=implements,
            decorators=[a for a, _ in marks],
            exported=self.public(n),
        )
        if any(a in {"Entity", "Table"} for a, _ in marks):
            self.f.models.append(NamedFact(name=fact.name, line=line(n), detail="anotación @Entity"))
        before, self.prefix = self.prefix, next((self.route_path(x) for a, x in marks if a == "RequestMapping"), "")
        if n.type == "record_declaration":
            for p in items(n.child_by_field_name("parameters")):
                fact.attrs[txt(p.child_by_field_name("name"))] = self.annotation(p.child_by_field_name("type")) or ""
        self.members(n.child_by_field_name("body"), fact)
        self.prefix = before
        self.type_params.pop()
        return True

    def base(self, t: Node) -> str:
        """Nombre de una clase base, sin argumentos de tipo."""
        return re.sub(r"\s|<[\s\S]*>|@\w+", "", txt(t))

    on_class_declaration = on_interface_declaration = on_enum_declaration = on_record_declaration = type_declaration
    on_annotation_type_declaration = type_declaration

    def members(self, body: Node | None, fact: SymbolFact) -> None:
        outer, self.owner = self.owner, fact.qualname
        self.classes.append(fact)
        parts = [x for c in items(body) for x in (items(c) if c.type == "enum_body_declarations" else [c])]
        for m in parts:
            if m.type in {"field_declaration", "constant_declaration"}:
                for d in m.children_by_field_name("declarator"):
                    fact.attrs[txt(d.child_by_field_name("name"))] = self.declared(m, d) or ""
            elif m.type == "enum_constant":
                fact.attrs[txt(m.child_by_field_name("name"))] = f"^{fact.qualname}"
        for m in parts:
            self.walk(m)
        self.classes.pop()
        self.owner = outer

    def declared(self, n: Node, d: Node) -> str | None:
        t = n.child_by_field_name("type")
        if txt(t) == "var":
            return self.type(d.child_by_field_name("value"))
        kind = self.annotation(t)
        return self.wrap(kind, "Array") if d.child_by_field_name("dimensions") is not None else kind

    def on_enum_constant(self, n: Node) -> bool:
        args = items(n.child_by_field_name("arguments"))
        self.call(n, f"new {self.classes[-1].name}", "self", member="constructor", args=[self.type(a) or "" for a in args])
        for a in args:
            self.walk(a)
        if (body := n.child_by_field_name("body")) is not None:
            self.anonymous(body, self.classes[-1].qualname)
        return True

    def anonymous(self, body: Node, base: str) -> None:
        fact = self.symbol(body, f"{base.rsplit('.', 1)[-1]}$", SymbolKind.CLASS, bases=[base])
        fact.signature = f"clase anónima de {base}"
        self.members(body, fact)

    def method(self, n: Node) -> bool:
        name = txt(n.child_by_field_name("name"))
        self.type_params.append(self.generics(n))
        params: list[str] = []
        names: list[tuple[str, str | None]] = []
        given = n.child_by_field_name("parameters") or (self._record_header(n) if n.type == "compact_constructor_declaration" else None)
        for p in items(given):
            if p.type == "spread_parameter":
                kind = next(
                    (self.annotation(c) for c in p.named_children if c.type != "modifiers" and c.type != "variable_declarator"), None
                )
                decl = next((c for c in p.named_children if c.type == "variable_declarator"), None)
                params.append(f"{kind or ''}*")
                names.append((txt(decl.child_by_field_name("name")) if decl is not None else "", self.wrap(kind, "Array")))
            elif p.type == "formal_parameter":
                kind = self.declared(p, p)
                params.append(kind or "")
                names.append((txt(p.child_by_field_name("name")), kind))
        result = n.child_by_field_name("type")
        marks = self.annotations(n)
        fact = self.symbol(
            n,
            name,
            SymbolKind.METHOD,
            returns=self.annotation(result) or "",
            params=params,
            decorators=[a for a, _ in marks],
            exported=self.public(n) or (bool(self.classes) and self.classes[-1].kind is SymbolKind.INTERFACE),
        )
        for a, args in marks:
            if a in SPRING or a == "RequestMapping":
                path = "/" + "/".join(x for x in (self.prefix, self.route_path(args)) if x)
                self.f.routes.append(
                    RouteFact(method=SPRING.get(a, "ANY"), path=path, line=line(n), framework="spring", handler=fact.qualname)
                )
        if name == "main" and "static" in fact.signature:
            self.f.entrypoints.append(NamedFact(name=fact.qualname, line=line(n), detail="función main"))
        outer, self.owner = self.owner, fact.qualname
        self.blocks.append({})
        for x, kind in names:
            self.declare(x, kind, "param")
        if (body := n.child_by_field_name("body")) is not None:
            self.walk(body)
        self.blocks.pop()
        self.owner = outer
        self.type_params.pop()
        return True

    @staticmethod
    def _record_header(n: Node) -> Node | None:
        record = n.parent.parent if n.parent is not None else None
        return record.child_by_field_name("parameters") if record is not None else None

    on_method_declaration = on_constructor_declaration = on_compact_constructor_declaration = method

    def on_field_declaration(self, n: Node) -> bool:
        for d in n.children_by_field_name("declarator"):
            if (v := d.child_by_field_name("value")) is not None:
                self.walk(v)
        return True

    on_constant_declaration = on_field_declaration

    def on_local_variable_declaration(self, n: Node) -> bool:
        for d in n.children_by_field_name("declarator"):
            kind = self.declared(n, d)
            if (v := d.child_by_field_name("value")) is not None:
                self.walk(v)
            self.declare(txt(d.child_by_field_name("name")), kind)
        return True

    def on_enhanced_for_statement(self, n: Node) -> bool:
        value, t = n.child_by_field_name("value"), n.child_by_field_name("type")
        if value is not None:
            self.walk(value)
        kind = self.annotation(t)
        if txt(t) == "var":
            source = self.type(value)
            kind = f"{source}>[]" if source else None
        self.blocks.append({})
        self.declare(txt(n.child_by_field_name("name")), kind)
        if (body := n.child_by_field_name("body")) is not None:
            self.walk(body)
        self.blocks.pop()
        return True

    def on_resource(self, n: Node) -> bool:
        if (v := n.child_by_field_name("value")) is not None:
            self.walk(v)
        if (name := n.child_by_field_name("name")) is not None:
            self.declare(
                txt(name), self.type(v) if txt(n.child_by_field_name("type")) == "var" else self.annotation(n.child_by_field_name("type"))
            )
        return True

    def on_catch_clause(self, n: Node) -> bool:
        self.blocks.append({})
        for c in n.named_children:
            if c.type == "catch_formal_parameter":
                types = next((items(x) for x in c.named_children if x.type == "catch_type"), [])
                self.declare(txt(c.child_by_field_name("name")), self.annotation(types[0]) if len(types) == 1 else None)
            else:
                self.walk(c)
        self.blocks.pop()
        return True

    def on_instanceof_expression(self, n: Node) -> bool:
        if (name := n.child_by_field_name("name")) is not None:
            self.declare(txt(name), self.annotation(n.child_by_field_name("right")))
        return False

    def on_type_pattern(self, n: Node) -> bool:
        parts = items(n)
        if len(parts) == 2:
            self.declare(txt(parts[1]), self.annotation(parts[0]))
        return True

    def on_lambda_expression(self, n: Node) -> bool:
        self.blocks.append({})
        params, call = n.child_by_field_name("parameters"), n.parent.parent if n.parent is not None else None
        source = None
        if call is not None and call.type == "method_invocation" and n.prev_named_sibling is None:
            source = self.type(call.child_by_field_name("object"))
            source = f"{source}>@{txt(call.child_by_field_name('name'))}" if source else None
        given = [params] if params is not None and params.type == "identifier" else items(params)
        for i, p in enumerate(given):
            if p.type == "formal_parameter":
                self.declare(txt(p.child_by_field_name("name")), self.annotation(p.child_by_field_name("type")), "param")
            else:
                self.declare(txt(p), f"{source},{i}" if source else None, "param")
        if (body := n.child_by_field_name("body")) is not None:
            self.walk(body)
        self.blocks.pop()
        return True

    def _scoped(self, n: Node) -> bool:
        return self.in_block(n)

    on_block = on_constructor_body = on_for_statement = on_try_with_resources_statement = on_switch_block = _scoped

    # --- llamadas ---

    def args(self, n: Node) -> list[str]:
        return [self.type(a) or "" for a in items(n.child_by_field_name("arguments"))]

    def on_method_invocation(self, n: Node) -> bool:
        obj, name = inner(n.child_by_field_name("object")), txt(n.child_by_field_name("name"))
        args = self.args(n)
        if obj is None:
            self.call(n, name, "free", member=name, args=args)
        elif obj.type in {"super", "this"}:
            self.call(n, f"{obj.type}.{name}", "super" if obj.type == "super" else "self", member=name, args=args)
        else:
            text, hint = re.sub(r"\s+", "", txt(obj)), self.type(obj)
            known = self.local(text) if obj.type == "identifier" else None
            label = f"{text}.{name}" if re.fullmatch(r"[\w.]+", text) else f"(…).{name}"
            self.call(n, label, "typed" if hint else known[0] if known else "complex", hint, name if hint else "", args=args)
        return False

    def on_object_creation_expression(self, n: Node) -> bool:
        t = n.child_by_field_name("type")
        name = self.base(t) if t is not None else ""
        self.call(n, f"new {name}", "typed", (self.annotation(t) or name).split(">")[0].rstrip("~"), "constructor", args=self.args(n))
        for c in n.named_children:
            if c.type == "class_body":
                self.anonymous(c, name)
            else:
                self.walk(c)
        return True

    def on_explicit_constructor_invocation(self, n: Node) -> bool:
        which = txt(n.child_by_field_name("constructor"))
        self.call(n, which, "super" if which == "super" else "self", member="constructor", args=self.args(n))
        return False

    def on_method_reference(self, n: Node) -> bool:
        parts = [c for c in n.children if c.type not in {"::", "type_arguments"}]
        if len(parts) == 2:
            hint, member = self.type(parts[0]) or self.annotation(parts[0]), txt(parts[1])
            if parts[0].type == "super":
                self.call(n, f"super.{member}", "super", member=member, kind="reference")
            elif hint:
                self.call(n, txt(n), "typed", hint, "constructor" if member == "new" else member, "reference")
        return False


class JavaAnalyzer:
    info = AnalyzerInfo(
        name="tree-sitter-java",
        version="1",
        languages=("java",),
        support="full",
        requires=("tree-sitter", "tree-sitter-java"),
        extracts=("símbolos", "imports", "herencia", "llamadas con sobrecargas", "rutas de Spring", "modelos @Entity"),
        limits="No ejecuta el compilador: si varias sobrecargas encajan, o el método es de una interfaz con varias clases, no se elige.",
        confidence="Alta para tipos declarados; media para miembros heredados.",
        on_error="Recuperación parcial con lista de líneas con error.",
        tests=("tests/test_go_java.py",),
    )

    def analyze(self, text: str, language: str) -> FileFacts:
        facts = FileFacts(language=language, analyzer=self.info.name)
        root = Parser(LANGUAGE).parse(text.encode("utf-8", "replace")).root_node
        try:
            _Walker(facts).walk(root)
        except RecursionError:
            facts.parse_ok, facts.errors = False, [NamedFact(name="límite del analizador", line=1, detail="anidamiento excesivo")]
            return facts
        if root.has_error:
            facts.errors = syntax_errors(root)
        facts.models += sql_tables(text)
        return facts
