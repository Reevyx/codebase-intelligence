"""Analizador de Go sobre Tree-sitter: símbolos, imports, llamadas con el tipo del receptor y rutas HTTP."""

from __future__ import annotations

import re

import tree_sitter_go as tsgo
from tree_sitter import Language, Node, Parser

from ..models import FileFacts, ImportFact, NamedFact, RouteFact, SymbolKind
from .base import AnalyzerInfo, sql_tables
from .javascript import MAX_NESTING, line, syntax_errors, txt
from .static import StaticWalker

LANGUAGE = Language(tsgo.language())
BASIC = set(
    "bool string int int8 int16 int32 int64 uint uint8 uint16 uint32 uint64 uintptr byte rune float32 float64 "
    "complex64 complex128 error".split()
)
VERBS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}
WEB = {"net/http": "net/http", "github.com/gorilla/mux": "gorilla/mux", "github.com/go-chi/chi": "chi", "github.com/gin-gonic/gin": "gin"}
WEB |= {"github.com/labstack/echo": "echo", "github.com/gofiber/fiber": "fiber"}
LITERAL = {
    "interpreted_string_literal": "#string",
    "raw_string_literal": "#string",
    "int_literal": "#int",
    "float_literal": "#float64",
    "rune_literal": "#rune",
    "true": "#bool",
    "false": "#bool",
}
COMPARE = {"==", "!=", "<", ">", "<=", ">=", "&&", "||"}


def inner(n: Node | None) -> Node | None:
    while n is not None and n.type in {"parenthesized_expression", "parenthesized_type"} and n.named_children:
        n = n.named_children[0]
    return n


def items(n: Node | None) -> list[Node]:
    return [c for c in n.named_children if c.type != "comment"] if n is not None else []


class _Walker(StaticWalker):
    branches = {"if_statement", "for_statement", "expression_case", "type_case", "communication_case"}

    # --- tipos ---

    def annotation(self, t: Node | None) -> str | None:
        t = inner(t)
        if t is None:
            return None
        if t.type == "type_identifier":
            name = txt(t)
            is_param, bound = self.param_type(name)
            return bound if is_param else f"#{name}" if name in BASIC else None if name == "any" else name
        if t.type == "qualified_type":
            return txt(t)
        if t.type == "pointer_type":
            return self.annotation(t.named_children[0])
        if t.type == "generic_type":
            base = self.annotation(t.child_by_field_name("type"))
            return f"{base}~" if base else None
        if t.type in {"slice_type", "array_type", "implicit_length_array_type"}:
            return self.wrap(self.annotation(t.child_by_field_name("element")), "Array")
        if t.type == "map_type":
            return self.wrap(self.annotation(t.child_by_field_name("value")), "Map")
        if t.type == "channel_type":
            return self.wrap(self.annotation(t.child_by_field_name("value")), "Chan")
        if t.type == "function_type":
            found = self.results(t.child_by_field_name("result"))
            return self.wrap(found[0] if len(found) == 1 else None, "Function")
        return None

    def results(self, r: Node | None) -> list[str | None]:
        if r is None:
            return []
        if r.type != "parameter_list":
            return [self.annotation(r)]
        out: list[str | None] = []
        for p in items(r):
            out += [self.annotation(p.child_by_field_name("type"))] * max(1, len(p.children_by_field_name("name")))
        return out

    def type(self, n: Node | None, depth: int = 0) -> str | None:
        n = inner(n)
        return self.capped(self.expression(n, depth + 1)) if n is not None and depth < MAX_NESTING else None

    def expression(self, n: Node, depth: int) -> str | None:
        if n.type in LITERAL:
            return LITERAL[n.type]
        if n.type in {"identifier", "type_identifier"}:
            known = self.local(txt(n))
            if known:
                return known[1]
            return f"#{txt(n)}" if txt(n) in BASIC else None if txt(n) in {"nil", "iota"} else f"${txt(n)}"
        if n.type == "selector_expression":
            owner = self.type(n.child_by_field_name("operand"), depth)
            return f"{owner}>{txt(n.child_by_field_name('field'))}" if owner else None
        if n.type == "composite_literal":
            return self.annotation(n.child_by_field_name("type"))
        if n.type == "unary_expression":
            kind, op = self.type(n.child_by_field_name("operand"), depth), txt(n.child_by_field_name("operator"))
            return "#bool" if op == "!" else (f"{kind}>[]" if kind else None) if op == "<-" else kind
        if n.type in {"type_assertion_expression", "type_conversion_expression"}:
            t = n.child_by_field_name("type")
            if n.type == "type_conversion_expression" and t is not None and t.type == "generic_type":
                return self.returned(t.child_by_field_name("type"), depth)  # `Nueva[int](1)` se lee igual que una conversión
            return self.annotation(t)
        if n.type == "index_expression":
            owner = self.type(n.child_by_field_name("operand"), depth)
            return f"{owner}>[]" if owner else None
        if n.type == "slice_expression":
            return self.type(n.child_by_field_name("operand"), depth)
        if n.type == "func_literal":
            found = self.results(n.child_by_field_name("result"))
            return self.wrap(found[0] if len(found) == 1 else None, "Function")
        if n.type == "binary_expression":
            return "#bool" if txt(n.child_by_field_name("operator")) in COMPARE else self.type(n.child_by_field_name("left"), depth)
        if n.type == "call_expression":
            return self.called(n, depth)
        return None

    def called(self, n: Node, depth: int) -> str | None:
        fn, args = inner(n.child_by_field_name("function")), items(n.child_by_field_name("arguments"))
        if fn is None:
            return None
        if fn.type == "identifier" and not self.local(txt(fn)):
            name = txt(fn)
            if name in {"make", "new"} and args:
                return self.annotation(args[0]) or (self.type(args[0], depth) or "").replace("$", "", 1) or None
            if name in {"append", "min", "max"} and args:
                return self.type(args[0], depth)
            if name in {"len", "cap", "copy"}:
                return "#int"
            if name in BASIC:
                return f"#{name}"
        if fn.type == "unary_expression" and txt(fn.child_by_field_name("operator")) == "*":  # `(*T)(x)`
            kind = self.type(fn.child_by_field_name("operand"), depth)
            return kind.replace("$", "", 1) if kind else None
        return self.returned(fn, depth)

    def returned(self, fn: Node | None, depth: int) -> str | None:
        if fn is None:
            return None
        if fn.type in {"identifier", "type_identifier"} and not self.local(txt(fn)):
            return f"{txt(fn)}()"
        kind = self.type(fn, depth)
        if not kind:
            return None
        return f"{kind}()" if fn.type == "selector_expression" else f"{kind}>()"

    def values(self, right: list[Node], wanted: int) -> list[str | None]:
        """Tipo de cada variable de `a, b := …`."""
        if len(right) == wanted:
            return [self.type(r) for r in right]
        kind = self.type(right[0]) if len(right) == 1 else None
        if kind and inner(right[0]).type == "call_expression" and kind.endswith("()"):  # type: ignore[union-attr]
            return [f"{kind}:{i}" for i in range(wanted)]
        return [kind, "#bool"][:wanted] if wanted == 2 else [None] * wanted  # `v, ok := m[k]`

    # --- declaraciones ---

    def on_package_clause(self, n: Node) -> bool:
        self.f.package = txt(n.named_children[0])
        self.f.doc = self.doc(n)
        return True

    def on_import_spec(self, n: Node) -> bool:
        alias, path = txt(n.child_by_field_name("name")), txt(n.child_by_field_name("path")).strip('"`')
        self.f.imports.append(
            ImportFact(module=path, line=line(n), star=alias == ".", module_alias=alias if alias not in {"", "."} else None)
        )
        return True

    def generics(self, n: Node) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        for p in items(n.child_by_field_name("type_parameters")):
            limit = items(p.child_by_field_name("type"))
            bound = txt(limit[0]) if len(limit) == 1 and limit[0].type in {"type_identifier", "qualified_type"} else ""
            for name in p.children_by_field_name("name"):
                out[txt(name)] = bound if bound and bound not in {"any", "comparable"} else None
        return out

    def params(self, n: Node | None) -> None:
        for p in items(n):
            kind = self.annotation(p.child_by_field_name("type"))
            if p.type == "variadic_parameter_declaration":
                kind = self.wrap(kind, "Array")
            for name in p.children_by_field_name("name"):
                self.declare(txt(name), kind, "param")

    def function(self, n: Node, kind: SymbolKind, owner: str = "", generics: dict[str, str | None] | None = None) -> bool:
        name = txt(n.child_by_field_name("name"))
        self.type_params.append({**self.generics(n), **(generics or {})})
        found = self.results(n.child_by_field_name("result"))
        fact = self.symbol(n, name, kind, owner, returns=";".join(x or "" for x in found), exported=name[:1].isupper())
        if name == "main" and self.f.package == "main" and not owner:
            self.f.entrypoints.append(NamedFact(name=name, line=line(n), detail="función main"))
        self.owner = fact.qualname
        self.blocks.append({})
        for part in ("receiver", "parameters", "result"):
            p = n.child_by_field_name(part)
            self.params(p if p is not None and p.type == "parameter_list" else None)
        if (body := n.child_by_field_name("body")) is not None:
            self.walk(body)
        self.blocks.pop()
        self.owner = ""
        self.type_params.pop()
        return True

    def on_function_declaration(self, n: Node) -> bool:
        return self.function(n, SymbolKind.FUNCTION)

    def on_method_declaration(self, n: Node) -> bool:
        receiver = re.sub(r"[()*]", " ", re.sub(r"\[.*", "", txt(n.child_by_field_name("receiver")), flags=re.S)).split()
        names = re.search(r"\[([^\]]*)\]", txt(n.child_by_field_name("receiver")))
        generics = dict.fromkeys(x.strip() for x in names[1].split(",")) if names else None
        return self.function(n, SymbolKind.METHOD, receiver[-1] if receiver else "", generics)

    def on_func_literal(self, n: Node) -> bool:
        self.blocks.append({})
        self.params(n.child_by_field_name("parameters"))
        if (body := n.child_by_field_name("body")) is not None:
            self.walk(body)
        self.blocks.pop()
        return True

    def on_type_spec(self, n: Node) -> bool:
        name, t = txt(n.child_by_field_name("name")), n.child_by_field_name("type")
        if t is None:
            return False
        if self.blocks:  # un tipo local no es un símbolo del paquete
            self.type_params[-1][name] = None
            return True
        self.type_params.append(self.generics(n))
        kind = {"struct_type": SymbolKind.CLASS, "interface_type": SymbolKind.INTERFACE}.get(t.type, SymbolKind.TYPE)
        attrs: dict[str, str] = {}
        methods: list[Node] = []
        fields = t.named_children[0].named_children if t.type == "struct_type" and t.named_children else t.named_children
        for i, m in enumerate(fields if kind is not SymbolKind.TYPE else []):
            if m.type == "field_declaration":
                known = self.annotation(m.child_by_field_name("type")) or ""
                names = [txt(x) for x in m.children_by_field_name("name")]
                attrs.update(dict.fromkeys(names, known))
                if not names and known:  # campo incrustado: aporta sus métodos y se usa con el nombre del tipo
                    attrs[f"&{i}"] = attrs[known.rstrip("~").rsplit(".", 1)[-1]] = known
            elif m.type == "method_elem":
                methods.append(m)
            elif m.type == "type_elem" and len(m.named_children) == 1 and (other := self.annotation(m.named_children[0])):
                attrs[f"&{i}"] = other
        hint = (self.annotation(t) or "") if kind is SymbolKind.TYPE else ""
        self.symbol(n, name, kind, "", attrs=attrs, type_hint=hint, exported=name[:1].isupper())
        for m in methods:
            found, label = self.results(m.child_by_field_name("result")), txt(m.child_by_field_name("name"))
            self.symbol(m, label, SymbolKind.METHOD, name, returns=";".join(x or "" for x in found), exported=label[:1].isupper())
        self.type_params.pop()
        return True

    on_type_alias = on_type_spec

    def on_var_spec(self, n: Node) -> bool:
        names, value = [txt(x) for x in n.children_by_field_name("name")], items(n.child_by_field_name("value"))
        declared = self.annotation(n.child_by_field_name("type"))
        if n.child_by_field_name("type") is not None:
            kinds = [declared] * len(names)
        else:
            kinds = self.values(value, len(names)) if value else [None] * len(names)
        for v in value:
            self.walk(v)
        for name, kind in zip(names, kinds, strict=False):
            if self.blocks:
                self.declare(name, kind)
            elif name != "_":
                self.symbol(n, name, SymbolKind.VARIABLE, "", type_hint=kind or "", exported=name[:1].isupper())
        return True

    on_const_spec = on_var_spec

    def on_short_var_declaration(self, n: Node) -> bool:
        left, right = items(n.child_by_field_name("left")), items(n.child_by_field_name("right"))
        kinds = self.values(right, len(left))
        for v in right:
            self.walk(v)
        for name, kind in zip(left, kinds, strict=False):
            if self.blocks and txt(name) not in self.blocks[-1]:  # si ya existe en este bloque conserva su tipo
                self.declare(txt(name), kind)
        return True

    def on_range_clause(self, n: Node) -> bool:
        right = n.child_by_field_name("right")
        kind, left = self.type(right), items(n.child_by_field_name("left"))
        if right is not None:
            self.walk(right)
        if any(c.type == ":=" for c in n.children):
            if left:
                self.declare(txt(left[0]), f"{kind}>[k]" if kind else None)
            if len(left) > 1:
                self.declare(txt(left[1]), f"{kind}>[]" if kind else None)
        return True

    def on_receive_statement(self, n: Node) -> bool:
        left, right = items(n.child_by_field_name("left")), n.child_by_field_name("right")
        for name, kind in zip(left, [self.type(right), "#bool"], strict=False):
            self.declare(txt(name), kind)
        return False

    def on_type_switch_statement(self, n: Node) -> bool:
        self.blocks.append({})
        alias, value = items(n.child_by_field_name("alias")), n.child_by_field_name("value")
        kind = self.type(value)
        for c in n.named_children:
            if c.type not in {"type_case", "default_case"}:
                if c != n.child_by_field_name("alias"):
                    self.walk(c)
                continue
            self.blocks.append({})
            options = c.children_by_field_name("type")
            if alias:
                self.declare(txt(alias[0]), self.annotation(options[0]) if len(options) == 1 else kind)
            for x in c.named_children:
                if x not in options:
                    self.walk(x)
            self.blocks.pop()
        self.blocks.pop()
        return True

    def _scoped(self, n: Node) -> bool:
        return self.in_block(n) if self.blocks else False

    on_block = on_if_statement = on_for_statement = on_expression_switch_statement = _scoped
    on_expression_case = on_default_case = on_communication_case = _scoped

    # --- llamadas ---

    def on_call_expression(self, n: Node) -> bool:
        fn, args = inner(n.child_by_field_name("function")), n.child_by_field_name("arguments")
        self.target(fn, n)
        given = items(args)
        name = txt(fn.child_by_field_name("field")) if fn is not None and fn.type == "selector_expression" else ""
        first = txt(given[0]).strip('"`') if given and given[0].type in {"interpreted_string_literal", "raw_string_literal"} else None
        if first is not None and txt(fn) in {"os.Getenv", "os.LookupEnv"}:
            self.f.env.append(NamedFact(name=first, line=line(n), scope=self.owner))
        if first is not None and name:
            self.route(n, name, first, given)
        for a in given:
            self.reference(a)
        return False

    def on_type_conversion_expression(self, n: Node) -> bool:
        t = n.child_by_field_name("type")
        if t is not None and t.type == "generic_type":
            self.target(t.child_by_field_name("type"), n)
        return False

    def target(self, fn: Node | None, n: Node, kind: str = "call") -> None:
        if fn is not None and fn.type == "index_expression":  # `Nueva[int](1)`
            fn = fn.child_by_field_name("operand")
        if fn is None or fn.type in {"func_literal", "unary_expression", "slice_type", "map_type", "array_type"}:
            return
        callee = re.sub(r"\s+", "", txt(fn))
        if fn.type in {"identifier", "type_identifier", "qualified_type"}:
            known = self.local(callee)
            self.call(n, callee, known[0] if known else "free", kind=kind)
        elif fn.type == "selector_expression":
            operand, member = inner(fn.child_by_field_name("operand")), txt(fn.child_by_field_name("field"))
            hint = self.type(operand)
            known = self.local(txt(operand)) if operand is not None and operand.type == "identifier" else None
            label = callee if re.fullmatch(r"[\w.]+", callee) else f"(…).{member}"
            self.call(n, label, "typed" if hint else known[0] if known else "complex", hint, member if hint else "", kind)
        else:
            self.call(n, "(…)", "complex", kind=kind)

    def reference(self, v: Node) -> None:
        """Función o método que se pasa como valor."""
        v = inner(v) or v
        if (v.type == "identifier" and not self.local(txt(v)) and txt(v) not in {"nil", "iota"}) or (
            v.type == "selector_expression" and self.type(v.child_by_field_name("operand"))
        ):
            self.target(v, v, "reference")

    def on_keyed_element(self, n: Node) -> bool:
        value = n.child_by_field_name("value")
        if value is not None:
            if value.named_children:
                self.reference(value.named_children[0])
            self.walk(value)
        return True

    def route(self, n: Node, name: str, path: str, given: list[Node]) -> None:
        libs = [WEB[m] for i in self.f.imports if (m := re.sub(r"/v\d+$", "", i.module)) in WEB]
        if not libs or not path.startswith("/") or len(given) < 2:
            return
        verb = name.upper() if name.upper() in VERBS else "ANY" if name in {"HandleFunc", "Handle"} else ""
        chain = n.parent
        outer = chain.parent if chain is not None and txt(chain.child_by_field_name("field")) == "Methods" else None
        if verb == "ANY" and outer is not None and outer.type == "call_expression":
            verb = txt(items(outer.child_by_field_name("arguments"))[0]).strip('"').removeprefix("http.Method").upper() or verb
        if verb:
            handler = txt(given[-1]) if given[-1].type in {"identifier", "selector_expression"} else ""
            self.f.routes.append(RouteFact(method=verb, path=path, line=line(n), handler=handler, framework=libs[-1]))


class GoAnalyzer:
    info = AnalyzerInfo(
        name="tree-sitter-go",
        version="1",
        languages=("go",),
        support="full",
        requires=("tree-sitter", "tree-sitter-go"),
        extracts=("símbolos", "imports", "llamadas", "campos incrustados", "rutas HTTP", "variables de entorno"),
        limits="No ejecuta el compilador: una llamada a través de una interfaz apunta al método de la interfaz, no a quien lo implementa, y los archivos por plataforma se tratan juntos.",
        confidence="Alta para funciones y métodos con receptor declarado; media para métodos heredados de un campo incrustado.",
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
