"""Analizador de JavaScript, TypeScript y TSX sobre Tree-sitter (tolerante a errores de sintaxis)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import tree_sitter_javascript as tsjs
import tree_sitter_typescript as tsts
from tree_sitter import Language, Node, Parser

from ..models import CallFact, DiagnosticFact, FileFacts, ImportFact, MountFact, NamedFact, RouteFact, SymbolFact, SymbolKind
from .base import COMPLEXITY_LIMIT, AnalyzerInfo, digest, sql_tables

LANGS = {"javascript": Language(tsjs.language()), "typescript": Language(tsts.language_typescript()), "tsx": Language(tsts.language_tsx())}
FUNCTIONS = {
    "arrow_function",
    "function_expression",
    "function_declaration",
    "generator_function_declaration",
    "generator_function",
    "method_definition",
}
BRANCHES = {
    "if_statement",
    "for_statement",
    "for_in_statement",
    "while_statement",
    "do_statement",
    "switch_case",
    "catch_clause",
    "ternary_expression",
}
VERBS = {"get", "post", "put", "delete", "patch", "head", "options", "all"}
NEST_VERBS = {"Get", "Post", "Put", "Delete", "Patch", "All"}
SERVER_LIBS = {"express": "express", "fastify": "fastify", "koa-router": "koa", "@koa/router": "koa", "hono": "hono", "restify": "restify"}
TABLE_FACTORIES = {"pgTable", "mysqlTable", "sqliteTable"}


def txt(n: Node | None) -> str:
    return n.text.decode("utf-8", "replace") if n is not None and n.text is not None else ""


def line(n: Node) -> int:
    return n.start_point[0] + 1


def dotted(n: Node | None) -> str | None:
    parts: list[str] = []
    while n is not None and n.type in {"member_expression", "non_null_expression", "parenthesized_expression"}:
        if n.type != "member_expression":
            n = n.named_children[0] if n.named_children else None
            continue
        parts.append(txt(n.child_by_field_name("property")))
        n = n.child_by_field_name("object")
    if n is not None and n.type in {"identifier", "this", "super", "type_identifier", "nested_identifier"}:
        return ".".join([txt(n), *reversed(parts)])
    return None


def string(n: Node | None) -> str | None:
    if n is not None and n.type in {"string", "template_string"}:
        if any(c.type == "template_substitution" for c in n.children):
            return None
        return txt(n)[1:-1]
    return None


# Rutas de tipo de JavaScript: además de `Clase>atributo>método()`, un tipo propio del lenguaje se escribe `#String`,
# `T>{Array}` envuelve a T, `T>[]` toma un elemento, `T>!` espera una promesa,
# `T>@map,0` es el primer parámetro de la función que recibe `map` y `Tipo~` es un tipo con argumentos.
LITERALS = {
    "string": "#String",
    "template_string": "#String",
    "number": "#Number",
    "true": "#Boolean",
    "false": "#Boolean",
    "regex": "#RegExp",
    "array": "#Array",
}
PRIMITIVES = {"string": "#String", "number": "#Number", "boolean": "#Boolean", "symbol": "#Symbol", "bigint": "#BigInt"}
WRAPPERS = {
    **dict.fromkeys(("Array", "ReadonlyArray"), "Array"),
    **dict.fromkeys(("Set", "ReadonlySet", "WeakSet"), "Set"),
    **dict.fromkeys(("Map", "ReadonlyMap", "WeakMap"), "Map"),
    **dict.fromkeys(("Promise", "PromiseLike"), "Promise"),
    **dict.fromkeys(("Iterable", "IterableIterator", "Generator", "Iterator"), "Iterator"),
    "Record": "Record",
}
SAME_SHAPE = {"Readonly", "Partial", "Required", "NonNullable", "Pick", "Omit"}  # conservan los miembros del tipo que reciben
NOTHING = {"null", "undefined"}
BLOCKS = {"statement_block", "for_in_statement", "for_statement", "catch_clause", "switch_body"}  # cada uno tiene su ámbito
COMPARE = {"==", "===", "!=", "!==", "<", ">", "<=", ">=", "in", "instanceof"}
CALLBACKS = (
    set("map forEach filter find findIndex findLast findLastIndex some every flatMap reduce sort toSorted then use serial only".split())
    | VERBS
)
MAX_TYPE = 240  # una ruta más larga no se sigue
MAX_NESTING = 24


def wrap(inner: str | None, kind: str) -> str:
    return f"{inner}>{{{kind}}}" if inner else f"#{kind}"


def bare(n: Node | None) -> Node | None:
    """Sin paréntesis ni `!`."""
    while n is not None and n.type in {"parenthesized_expression", "non_null_expression"} and n.named_children:
        n = n.named_children[0]
    return n


def is_async(fn: Node) -> bool:
    return any(c.type == "async" for c in fn.children)


@dataclass
class Scope:
    qualname: str
    kind: str  # module | class | function
    names: dict[str, tuple[str, str | None]] = field(default_factory=dict)  # nombre -> (param|local, tipo)
    attrs: dict[str, str] = field(default_factory=dict)  # miembros y su tipo; vacío si no se conoce
    types: dict[str, str | None] = field(default_factory=dict)  # parámetros de tipo y su restricción
    fixed: set[str] = field(default_factory=set)  # atributos cuyo tipo ya no cambia
    returned: list[str | None] = field(default_factory=list)  # tipo de cada `return` de la función


class _Walker:
    def __init__(self, facts: FileFacts):
        self.f = facts
        self.ts = facts.language != "javascript"
        self.scopes = [Scope("", "module")]
        self.names: dict[str, int] = {}
        self.exported: set[str] = set()
        self.controller = ""

    @property
    def owner(self) -> str:
        return self.scopes[-1].qualname

    def _qual(self, name: str) -> str:
        base = f"{self.owner}.{name}" if self.owner else name
        self.names[base] = self.names.get(base, 0) + 1
        return base if self.names[base] == 1 else f"{base}#{self.names[base]}"

    def walk(self, n: Node) -> None:
        handler = getattr(self, f"on_{n.type}", None)
        if handler is None or not handler(n):
            for c in n.named_children:
                self.walk(c)

    # Los manejadores devuelven True cuando ya recorrieron a sus hijos.

    # --- tipos ---

    def _annotation(self, t: Node | None) -> str | None:
        """Ruta de un tipo escrito en TypeScript."""
        if t is None:
            return None
        kids = t.named_children
        if t.type in {"type_annotation", "parenthesized_type", "readonly_type"}:
            return self._annotation(kids[0]) if kids else None
        if t.type == "predefined_type":
            return PRIMITIVES.get(txt(t))
        if t.type == "type_identifier":
            return next((s.types[txt(t)] for s in reversed(self.scopes) if txt(t) in s.types), txt(t))
        if t.type == "nested_type_identifier":
            return re.sub(r"\s", "", txt(t))
        if t.type == "this_type":
            return self._this()
        if t.type == "array_type":
            return wrap(self._annotation(kids[0]), "Array")
        if t.type == "tuple_type":
            return "#Array"
        if t.type == "literal_type":
            return LITERALS.get(kids[0].type) if kids else None
        if t.type == "template_literal_type":
            return "#String"
        if t.type in {"type_predicate", "type_predicate_annotation"}:
            return "#Boolean"
        if t.type == "function_type":
            return wrap(self._annotation(t.child_by_field_name("return_type")), "Function")
        if t.type == "union_type":
            found = {self._annotation(k) for k in self._union(t)}
            if len(found) == 2 and None not in found:  # `T | Promise<T>`: solo se conoce después de esperarlo
                plain, promise = sorted(found, key=lambda x: len(x or ""))
                if promise == wrap(plain, "Promise"):
                    return wrap(plain, "Maybe")
            simple = [re.sub(r".+>\{(\w+)\}$", r"#\1", x or "") for x in found]
            if len(found) > 1 and all(x and ">" not in x and "|" not in x for x in simple):
                return "|".join(sorted(simple))
            return self._same(list(found))
        if t.type == "type_query":
            return dotted(kids[0]) if kids and not self._is_local((dotted(kids[0]) or "").split(".")[0]) else None
        if t.type == "lookup_type" and len(kids) == 2 and kids[1].type == "literal_type":
            owner, key = self._annotation(kids[0]), string(kids[1].named_children[0]) if kids[1].named_children else None
            return f"{owner}>{key}" if owner and key and re.fullmatch(r"[\w$]+", key) else None
        if t.type == "generic_type":
            name, args = txt(t.child_by_field_name("name")), t.child_by_field_name("type_arguments")
            return self._generic(name, args.named_children if args is not None else [])
        return None

    def _generic(self, name: str, args: list[Node]) -> str | None:
        if args and name in SAME_SHAPE:
            return self._annotation(args[0])
        if args and name == "Awaited":
            inner = self._annotation(args[0])
            return f"{inner}>!" if inner else None
        if args and name == "ReturnType" and args[0].type == "type_query":
            fn = self._annotation(args[0])
            return f"{fn}()" if fn and "." not in fn else None
        if kind := WRAPPERS.get(name):
            return wrap(self._annotation(args[-1] if kind in {"Map", "Record"} else args[0]) if args else None, kind)
        return f"{name}~"

    def _union(self, t: Node) -> list[Node]:
        """Alternativas de una unión, sin `null` ni `undefined`."""
        out: list[Node] = []
        for k in t.named_children:
            out += self._union(k) if k.type == "union_type" else [] if txt(k) in NOTHING else [k]
        return out

    @staticmethod
    def _same(found: list[str | None]) -> str | None:
        return found[0] if found and len(set(found)) == 1 else None

    def _is_local(self, name: str) -> bool:
        return any(name in s.names for s in self.scopes[1:])

    def _this(self) -> str | None:
        return next((s.qualname for s in reversed(self.scopes) if s.kind == "class"), None)

    def _type(self, n: Node | None, depth: int = 0) -> str | None:
        """Ruta del tipo de una expresión, o None si no se puede escribir."""
        n = bare(n)
        if n is None or depth > MAX_NESTING:
            return None
        found = self._expression(n, depth + 1)
        return found if found and len(found) <= MAX_TYPE else None

    def _expression(self, n: Node, depth: int) -> str | None:
        kids = n.named_children
        if n.type == "array" and kids:
            return wrap(self._same([self._type(k, depth) for k in kids if k.type != "comment"]), "Array")
        if n.type in LITERALS:
            return LITERALS[n.type]
        if n.type == "identifier":
            name = txt(n)
            return next((s.names[name][1] for s in reversed(self.scopes[1:]) if name in s.names), None if name in NOTHING else name)
        if n.type == "this":
            return self._this()
        if n.type in {"arrow_function", "function_expression"}:
            declared = self._annotation(n.child_by_field_name("return_type"))
            return wrap(declared, "Function")
        if n.type == "as_expression":
            return self._annotation(kids[1]) if len(kids) > 1 else self._type(kids[0], depth)  # `as const` no añade nodo
        if n.type == "satisfies_expression":
            return self._type(kids[0], depth)
        if n.type == "await_expression":
            inner = self._type(kids[0], depth) if kids else None
            return f"{inner}>!" if inner else None
        if n.type == "member_expression":
            owner = self._type(n.child_by_field_name("object"), depth)
            return f"{owner}>{txt(n.child_by_field_name('property'))}" if owner else None
        if n.type == "subscript_expression":
            owner = self._type(n.child_by_field_name("object"), depth)
            return f"{owner}>[]" if owner else None
        if n.type == "call_expression":
            return self._called(bare(n.child_by_field_name("function")), depth)
        if n.type == "new_expression":
            return self._constructed(n)
        if n.type == "ternary_expression":
            return self._either([n.child_by_field_name("consequence"), n.child_by_field_name("alternative")], depth)
        if n.type == "assignment_expression":
            return self._type(n.child_by_field_name("right"), depth)
        if n.type == "unary_expression":
            return {"!": "#Boolean", "typeof": "#String", "-": "#Number", "+": "#Number", "~": "#Number"}.get(
                txt(n.child_by_field_name("operator"))
            )
        if n.type == "binary_expression":
            left, right, op = n.child_by_field_name("left"), n.child_by_field_name("right"), txt(n.child_by_field_name("operator"))
            if op in {"||", "??"}:
                return self._either([left, right], depth)
            if op == "&&":
                return None  # puede quedarse en el valor de la izquierda
            if op in COMPARE:
                return "#Boolean"
            if op == "+":
                sides = {self._type(left, depth), self._type(right, depth)}
                return "#String" if "#String" in sides else "#Number" if sides == {"#Number"} else None
            return "#Number"
        return None

    def _either(self, options: list[Node | None], depth: int) -> str | None:
        found = [self._type(o, depth) for o in options if o is not None and txt(bare(o)) not in NOTHING]
        if len(found) == 2 and None not in found and found[0] != found[1]:
            literal = next((x for x in found if x and re.fullmatch(r"#\w+", x)), None)
            other = next((x for x in found if x != literal), None)
            return f"{other}>|{literal[1:]}" if literal and other else None  # `x.name ?? ""`: String si lo demás también lo es
        return self._same(found)

    def _called(self, fn: Node | None, depth: int) -> str | None:
        if fn is None:
            return None
        if fn.type == "identifier":
            if not self._is_local(txt(fn)):
                return f"{txt(fn)}()"
            known = self._type(fn, depth)
            return f"{known}>()" if known else None
        if fn.type == "member_expression":
            owner = self._type(fn.child_by_field_name("object"), depth)
            return f"{owner}>{txt(fn.child_by_field_name('property'))}()" if owner else None
        return None

    def _constructed(self, n: Node) -> str | None:
        name, args = dotted(n.child_by_field_name("constructor")), n.child_by_field_name("type_arguments")
        if name is None or name.split(".")[0] in {"this", "super"} or self._is_local(name.split(".")[0]):
            return None
        return self._generic(name, args.named_children) if args is not None else name

    def _type_params(self, n: Node, scope: Scope) -> None:
        params = n.child_by_field_name("type_parameters")
        for p in params.named_children if params is not None else []:
            name = txt(p.child_by_field_name("name"))
            scope.types[name] = None
            limit = p.child_by_field_name("constraint")
            if limit is not None and limit.named_children:
                self.scopes.append(scope)
                scope.types[name] = self._annotation(limit.named_children[0])
                self.scopes.pop()

    def _shape(self, body: Node | None) -> dict[str, str]:
        """Miembros de una interfaz o de un tipo objeto. Un método es una propiedad con tipo función."""
        out: dict[str, str] = {}
        for m in body.named_children if body is not None else []:
            name = txt(m.child_by_field_name("name"))
            if m.type == "property_signature":
                out[name] = self._annotation(m.child_by_field_name("type")) or ""
            elif m.type in {"method_signature", "abstract_method_signature"}:
                kind = self._annotation(m.child_by_field_name("return_type"))
                value = kind or "" if any(c.type == "get" for c in m.children) else wrap(kind, "Function")
                out[name] = value if out.get(name, value) == value else "#Function"  # sobrecargas con resultados distintos
        return out

    def _bind(self, pattern: Node, hint: str | None, declared: Node | None = None) -> list[tuple[str, str | None]]:
        """Nombres que liga un patrón y el tipo de cada uno."""
        if pattern.type in {"identifier", "shorthand_property_identifier_pattern"}:
            return [(txt(pattern), hint)]
        if pattern.type in {"assignment_pattern", "object_assignment_pattern"}:
            left = pattern.child_by_field_name("left")
            return self._bind(left, hint, declared) if left is not None else []
        if pattern.type == "array_pattern":
            item = f"{hint}>[]" if hint else None
            return [x for c in pattern.named_children for x in self._bind(c, None if c.type == "rest_pattern" else item)]
        if pattern.type == "rest_pattern":
            return [x for c in pattern.named_children for x in self._bind(c, hint)]
        if pattern.type != "object_pattern":
            return []
        while declared is not None and declared.type == "type_annotation":
            declared = declared.named_children[0] if declared.named_children else None
        inline = self._shape(declared) if declared is not None and declared.type == "object_type" else {}
        out: list[tuple[str, str | None]] = []
        for c in pattern.named_children:
            if c.type == "rest_pattern":
                out += self._bind(c, None)
                continue
            inner = c.child_by_field_name("value") if c.type == "pair_pattern" else c
            key = c.child_by_field_name("key") if c.type == "pair_pattern" else c.child_by_field_name("left") or c
            name = txt(key)
            simple = key is not None and key.type in {"property_identifier", "shorthand_property_identifier_pattern"}
            kind = inline.get(name) or (f"{hint}>{name}" if hint and simple else None)
            out += self._bind(inner, kind) if inner is not None else []
        return out

    def _returned(self, fn: Node, scope: Scope) -> str:
        """Tipo que devuelve la función: el anotado o, si no hay, el único que aparece en sus `return`."""
        if (declared := fn.child_by_field_name("return_type")) is not None:
            return self._annotation(declared) or ""
        if fn.child_by_field_name("body") is None or "generator" in fn.type or any(c.type == "*" for c in fn.children):
            return ""
        kind = self._same([k for k in scope.returned if k != ""])
        if is_async(fn):
            return wrap(f"{kind}>!" if kind and kind != "this" else None, "Promise")
        return kind or ""

    def _note_return(self, value: Node | None) -> None:
        """Apunta el tipo de un `return`; el texto vacío es `null` o nada."""
        v = bare(value)
        kind = "" if v is None or txt(v) in NOTHING else "this" if v.type == "this" else self._type(v)
        for s in reversed(self.scopes):
            if s.kind == "function":
                s.returned.append(kind)
                return

    def on_return_statement(self, n: Node) -> bool:
        self._note_return(n.named_children[0] if n.named_children else None)
        return False

    def _body(self, body: Node | None, scope: Scope) -> None:
        if body is None:
            return
        if body.type != "statement_block":
            self._note_return(body)
            self.walk(body)
            return
        self._locals(body, scope)
        for c in body.named_children:
            self.walk(c)

    def _block(self, n: Node) -> bool:
        top = self.scopes[-1]
        if top.kind == "class" or (top.kind == "module" and n.type in {"statement_block", "for_statement", "switch_body"}):
            return False
        scope = Scope(top.qualname, "module" if top.kind == "module" else "block")
        self.scopes.append(scope)
        self._locals(n, scope)
        for c in n.named_children:
            self.walk(c)
        self.scopes.pop()
        return True

    on_statement_block = _block
    on_for_in_statement = _block
    on_for_statement = _block
    on_switch_body = _block

    def _narrowed(self, test: Node | None) -> dict[str, str]:
        """Nombres cuyo tipo queda fijado si se cumple la condición: `x instanceof A`, `typeof x === "string"`, `Array.isArray(x)`."""
        n = bare(test)
        if n is None:
            return {}
        if n.type == "call_expression" and dotted(n.child_by_field_name("function")) == "Array.isArray":
            args = n.child_by_field_name("arguments")
            first = args.named_children[0] if args is not None and args.named_children else None
            return {txt(first): "#Array"} if first is not None and first.type == "identifier" else {}
        if n.type != "binary_expression":
            return {}
        left, right, op = bare(n.child_by_field_name("left")), bare(n.child_by_field_name("right")), txt(n.child_by_field_name("operator"))
        if op == "&&":
            return {**self._narrowed(left), **self._narrowed(right)}
        if left is None or right is None:
            return {}
        if op == "instanceof" and left.type == "identifier":
            name = dotted(right)
            return {txt(left): name} if name and not self._is_local(name.split(".")[0]) else {}
        if op in {"==", "==="} and left.type == "unary_expression" and txt(left.child_by_field_name("operator")) == "typeof":
            value, kind = bare(left.child_by_field_name("argument")), PRIMITIVES.get(string(right) or "")
            return {txt(value): kind} if value is not None and value.type == "identifier" and kind else {}
        return {}

    def _walk_narrowed(self, test: Node | None, then: Node | None) -> None:
        if then is None:
            return
        known = {k: v for k, v in self._narrowed(test).items() if self._is_local(k) and not self._assigned(then, k)}
        top = self.scopes[-1]
        kind = "block" if top.kind == "function" else top.kind
        self.scopes.append(Scope(top.qualname, kind, {k: ("local", v) for k, v in known.items()}, top.attrs))
        self.walk(then)
        self.scopes.pop()

    @staticmethod
    def _assigned(root: Node, name: str) -> bool:
        stack = [root]
        while stack:
            n = stack.pop()
            if n.type in {"assignment_expression", "augmented_assignment_expression"} and txt(n.child_by_field_name("left")) == name:
                return True
            stack.extend(n.named_children)
        return False

    def on_if_statement(self, n: Node) -> bool:
        test, then = n.child_by_field_name("condition"), n.child_by_field_name("consequence")
        if not self._narrowed(test):
            return False
        for c in n.named_children:
            if c == then:
                self._walk_narrowed(test, then)
            else:
                self.walk(c)
        return True

    on_ternary_expression = on_if_statement

    def on_binary_expression(self, n: Node) -> bool:
        left = n.child_by_field_name("left")
        if left is None or txt(n.child_by_field_name("operator")) != "&&" or not self._narrowed(left):
            return False
        self.walk(left)
        self._walk_narrowed(left, n.child_by_field_name("right"))
        return True

    # --- símbolos ---

    def _symbol(self, n: Node, name: str, kind: SymbolKind, **kw) -> str:
        qual = self._qual(name)
        self.f.symbols.append(
            SymbolFact(
                name=name,
                qualname=qual,
                kind=kind,
                line=line(n),
                end_line=n.end_point[0] + 1,
                parent=self.owner or None,
                doc=self._doc(n),
                **kw,
            )
        )
        return qual

    @staticmethod
    def _doc(n: Node) -> str:
        while n.parent is not None and n.parent.type in {"export_statement", "lexical_declaration", "variable_declaration"}:
            n = n.parent
        prev = n.prev_named_sibling
        if prev is not None and prev.type == "comment" and txt(prev).startswith("/**") and prev.end_point[0] >= n.start_point[0] - 1:
            return "\n".join(ln.strip().lstrip("*").strip() for ln in txt(prev)[3:-2].splitlines()).strip()[:600]
        return ""

    def _function(self, node: Node, name: str, whole: Node | None = None, kind: SymbolKind | None = None, given: str | None = None) -> None:
        whole = whole or node
        params = node.child_by_field_name("parameters") or node.child_by_field_name("parameter")
        body = node.child_by_field_name("body")
        in_class = self.scopes[-1].kind == "class"
        ret = txt(node.child_by_field_name("return_type"))
        ptxt = txt(params) if params is not None and params.type == "formal_parameters" else f"({txt(params)})"
        cx = self._complexity(body)
        qual = self._symbol(
            whole,
            name,
            kind or (SymbolKind.METHOD if in_class else SymbolKind.FUNCTION),
            signature=re.sub(r"\s+", " ", f"{name}{ptxt}{ret}")[:400],
            complexity=cx,
            body_hash=digest(re.sub(r"\s+", " ", ptxt + ret + txt(body))),
        )
        if cx > COMPLEXITY_LIMIT:
            self.f.diagnostics.append(
                DiagnosticFact(
                    rule="complex-function",
                    severity="medium",
                    line=line(node),
                    end_line=node.end_point[0] + 1,
                    message=f"`{qual}` tiene complejidad ciclomática {cx}",
                )
            )
        fact = self.f.symbols[-1]
        scope = Scope(qual, "function")
        self._type_params(node, scope)
        self.scopes.append(scope)
        self._params(params, scope, given)
        if name == "constructor" and in_class:
            self._own_attributes(params, scope)
        if params is not None:
            for c in params.named_children:
                if (v := c.child_by_field_name("value")) is not None:
                    self.walk(v)
        self._body(body, scope)
        fact.returns = self._result_type(node, name, scope)
        self.scopes.pop()

    def _result_type(self, node: Node, name: str, scope: Scope) -> str:
        """Con sobrecargas mandan ellas, y solo si todas devuelven lo mismo."""
        whole = node.parent if node.parent is not None and node.parent.type == "export_statement" else node
        found, prev = [], whole.prev_named_sibling
        while prev is not None:
            inner = prev.child_by_field_name("declaration") if prev.type == "export_statement" else prev
            if inner is None or inner.type not in {"function_signature", "method_signature", "comment"}:
                break
            if inner.type != "comment":
                if txt(inner.child_by_field_name("name")) != name:
                    break
                found.append(self._annotation(inner.child_by_field_name("return_type")))
            prev = prev.prev_named_sibling
        return (self._same(found) or "") if found else self._returned(node, scope)

    def _complexity(self, body: Node | None) -> int:
        total, stack = 1, [body] if body is not None else []
        while stack:
            n = stack.pop()
            if n.type in BRANCHES or (n.type == "binary_expression" and txt(n.child_by_field_name("operator")) in {"&&", "||", "??"}):
                total += 1
            stack.extend(c for c in n.named_children if c.type not in FUNCTIONS)
        return total

    def _params(self, params: Node | None, scope: Scope, given: str | None = None) -> None:
        """`given` es la función a la que se pasa un callback: da tipo a sus parámetros sin anotar."""
        if params is None:
            return
        if params.type == "identifier":
            scope.names[txt(params)] = ("param", given and f"{given},0")
            return
        for i, p in enumerate(params.named_children):
            target = p.child_by_field_name("pattern") or p.child_by_field_name("left") or p
            declared, default = p.child_by_field_name("type"), p.child_by_field_name("value")
            kind = (
                self._annotation(declared)
                if declared is not None
                else f"{given},{i}"
                if given
                else (self._type(default) if self.ts else None)
            )
            for name, known in self._bind(target, kind, declared):
                scope.names[name] = ("param", known)

    def _pattern(self, n: Node) -> list[str]:
        if n.type in {"identifier", "shorthand_property_identifier_pattern"}:
            return [txt(n)]
        if n.type == "pair_pattern":
            value = n.child_by_field_name("value")
            return self._pattern(value) if value is not None else []
        if n.type in {"assignment_pattern", "object_assignment_pattern"}:
            left = n.child_by_field_name("left")
            return self._pattern(left) if left is not None else []
        if n.type in {"object_pattern", "array_pattern", "rest_pattern"}:
            return [x for c in n.named_children for x in self._pattern(c)]
        return []

    def _declarations(self, root: Node, function: bool) -> list[tuple[Node, Node | None, Node | None, str]]:
        """Lo que se declara en este bloque, sin los interiores: patrón, anotación, valor y de dónde sale el valor."""
        out: list[tuple[Node, Node | None, Node | None, str]] = []
        stack = [(root, True)]
        while stack:
            n, here = stack.pop()
            if n.type == "variable_declarator" and (here or (n.parent is not None and n.parent.type == "variable_declaration")):
                target, value = n.child_by_field_name("name"), n.child_by_field_name("value")
                if target is not None and not (value is not None and self._function_value(value)):
                    out.append((target, n.child_by_field_name("type"), value, ""))
            elif n.type == "catch_clause" and n == root and (p := n.child_by_field_name("parameter")) is not None:
                out.append((p, None, p, "?"))
            elif n.type == "for_in_statement" and n == root and (p := n.child_by_field_name("left")) is not None:
                each = txt(n.child_by_field_name("operator")) == "of" and not any(c.type == "await" for c in n.children)
                out.append((p, None, n.child_by_field_name("right"), "of" if each else "?"))
            for c in reversed(n.named_children):
                inside = c.type in BLOCKS
                if c.type not in FUNCTIONS and c.type not in {"class_declaration", "class"} and (function or not inside):
                    stack.append((c, here and not inside))  # `var` se ve en toda la función
        return out

    def _assignments(self, root: Node, names: set[str]) -> tuple[list[tuple[str, Node | None]], set[str]]:
        """Asignaciones a `names` en cualquier punto del bloque y nombres que se declaran más adentro."""
        out: list[tuple[str, Node | None]] = []
        inner: set[str] = set()
        stack = [root]
        while stack:
            n = stack.pop()
            if n.type in {"assignment_expression", "augmented_assignment_expression"}:
                left, plain = n.child_by_field_name("left"), n.type == "assignment_expression"
                for x in self._pattern(left) if left is not None else []:
                    if x in names:
                        out.append(
                            (x, n.child_by_field_name("right") if plain and left is not None and left.type == "identifier" else None)
                        )
            elif n.type == "variable_declarator" and (t := n.child_by_field_name("name")) is not None:
                inner.update(self._pattern(t))
            elif n.type in {"for_in_statement", "catch_clause"}:
                if (t := n.child_by_field_name("left") or n.child_by_field_name("parameter")) is not None:
                    inner.update(self._pattern(t))
            elif n.type in {"formal_parameters", "arrow_function"}:
                for c in n.named_children if n.type == "formal_parameters" else [n.child_by_field_name("parameter")]:
                    if c is not None:
                        inner.update(self._pattern(c.child_by_field_name("pattern") or c.child_by_field_name("left") or c))
            stack.extend(reversed(n.named_children))
        return out, inner

    def _locals(self, root: Node, scope: Scope) -> None:
        """Variables de un bloque. Si un nombre recibe valores de tipos distintos, su tipo queda desconocido."""
        declared = self._declarations(root, scope.kind == "function")
        if not declared:
            return
        mine = {name for target, _, _, _ in declared for name in self._pattern(target)}
        fixed: set[str] = set()  # con anotación, o con valor inicial en TypeScript, lo que se asigne después es compatible
        for target, note, value, _ in declared:
            if note is not None or (self.ts and value is not None and txt(value) not in NOTHING):
                fixed.update(self._pattern(target))
        assigned, inner = self._assignments(root, mine - fixed) if mine - fixed else ([], set())
        scope.names.update(dict.fromkeys(mine, ("local", None)))
        unstable: set[str] = set()
        for attempt in range(8):  # un tipo puede depender de otra variable declarada después
            found: dict[str, set[str | None]] = {}
            for target, note, value, step in declared:
                kind = self._annotation(note) if note is not None else None if step == "?" else self._type(value)
                if step == "of":
                    kind = f"{kind}>[]" if kind else None
                if note is not None or not (value is None or txt(value) in NOTHING):
                    for name, known in self._bind(target, kind, note):
                        found.setdefault(name, set()).add(known)
            self.scopes.append(Scope(scope.qualname, "block", dict.fromkeys(inner - mine, ("local", None))))
            for name, value in assigned:
                if value is None or txt(value) not in NOTHING:
                    found.setdefault(name, set()).add(self._type(value))
            self.scopes.pop()
            changed = set()
            for name in mine:
                kinds = found.get(name, set())
                new = ("local", next(iter(kinds)) if len(kinds) == 1 and name not in unstable else None)
                if scope.names[name] != new:
                    scope.names[name] = new
                    changed.add(name)
            if not changed:
                return
            if attempt >= 3:  # se define a partir de sí misma
                unstable |= changed
        scope.names.update(dict.fromkeys(mine, ("local", None)))

    @staticmethod
    def _function_value(value: Node) -> Node | None:
        """Función asignada directamente o envuelta: `memo(() => …)`, `forwardRef(function …)`, `useCallback(…)`."""
        if value.type in FUNCTIONS:
            return value
        if value.type == "call_expression":
            args = value.child_by_field_name("arguments")
            callee = (dotted(value.child_by_field_name("function")) or "").rsplit(".", 1)[-1]
            if (
                args is not None
                and args.named_children
                and args.named_children[0].type in FUNCTIONS
                and callee in {"memo", "forwardRef", "useCallback", "asyncHandler", "catchAsync", "cache"}
            ):
                return args.named_children[0]
        return None

    def on_function_declaration(self, n: Node) -> bool:
        self._function(n, txt(n.child_by_field_name("name")) or "default")
        return True

    on_generator_function_declaration = on_function_declaration

    def _anonymous(self, n: Node) -> bool:
        """Callback sin nombre: sus llamadas pertenecen al símbolo contenedor, pero sus parámetros crean ámbito."""
        given = self._from_context(n)
        scope = Scope(self.owner, "function")
        params = n.child_by_field_name("parameters") or n.child_by_field_name("parameter")
        body = n.child_by_field_name("body")
        self._type_params(n, scope)
        self.scopes.append(scope)
        self._params(params, scope, given)
        self._body(body, scope)
        self.scopes.pop()
        return True

    def _from_context(self, n: Node) -> str | None:
        """`xs.map((x) => …)`: el tipo de `x` depende del receptor y del método."""
        call = n.parent.parent if n.parent is not None and n.parent.type == "arguments" else None
        fn = call.child_by_field_name("function") if call is not None else None
        if call is not None and call.type == "new_expression" and txt(call.child_by_field_name("constructor")) == "Promise":
            return None if self._is_local("Promise") else "#Promise>@new"
        if fn is not None and fn.type == "identifier":
            return None if self._is_local(txt(fn)) else f"{txt(fn)}>@call"
        if fn is None or fn.type != "member_expression":
            return None
        method = txt(fn.child_by_field_name("property"))
        owner = self._type(fn.child_by_field_name("object")) if method in CALLBACKS else None
        params = n.child_by_field_name("parameters")
        if method in {*VERBS, "use"} and params is not None and len(params.named_children) == 4:
            method = "error"  # express: `(err, req, res, next)`
        return f"{owner}>@{method}" if owner else None

    on_arrow_function = _anonymous
    on_function_expression = _anonymous
    on_generator_function = _anonymous

    def on_variable_declarator(self, n: Node) -> bool:
        target, value = n.child_by_field_name("name"), n.child_by_field_name("value")
        if target is None or value is None:
            return False
        if self._require(target, value):
            return True
        name = txt(target)
        if target.type == "identifier":
            if (fn := self._function_value(value)) is not None:
                self._function(fn, name, n)
                return True
            if self.owner == "" and self.scopes[-1].kind == "module":
                note = n.child_by_field_name("type")
                hint = (self._annotation(note) if note is not None else self._type(value)) or ""
                literal = value
                while literal.type in {"as_expression", "satisfies_expression", "parenthesized_expression"}:
                    literal = literal.named_children[0]
                if literal.type == "object":
                    qual = self._symbol(
                        n, name, SymbolKind.VARIABLE, signature=f"const {name}", type_hint=hint if note is not None else "", body_hash=""
                    )
                    scope = Scope(qual, "class", attrs=self.f.symbols[-1].attrs)
                    self.scopes.append(scope)
                    self._members(literal, scope)
                    self._object(literal)
                    self.scopes.pop()
                    return True
                self._symbol(
                    n,
                    name,
                    SymbolKind.VARIABLE,
                    signature=f"const {name}",
                    type_hint=hint,
                    body_hash=digest(re.sub(r"\s+", " ", txt(value))),
                )
                callee = dotted(value.child_by_field_name("function")) if value.type == "call_expression" else None
                if callee in {"express", "fastify", "Fastify"}:
                    self.f.entrypoints.append(NamedFact(name=name, line=line(n), detail=f"instancia de aplicación {callee}"))
        return False

    def _object(self, obj: Node) -> None:
        for p in obj.named_children:
            if p.type == "method_definition":
                self.walk(p)
            elif p.type == "pair" and (v := p.child_by_field_name("value")) is not None:
                key = txt(p.child_by_field_name("key")).strip("'\"")
                if v.type in FUNCTIONS and re.fullmatch(r"[\w$]+", key):
                    self._function(v, key, p)
                else:
                    self._reference(v)
                    self.walk(v)
            else:
                if p.type == "shorthand_property_identifier":
                    self._reference(p)
                self.walk(p)

    def _members(self, obj: Node, scope: Scope) -> None:
        """Miembros de un objeto literal: `{ sign, verify: check, db: new Database() }`."""
        for p in obj.named_children:
            if p.type == "shorthand_property_identifier":
                scope.attrs[txt(p)] = "" if self._is_local(txt(p)) else txt(p)
            elif p.type == "pair" and (v := p.child_by_field_name("value")) is not None and v.type not in FUNCTIONS:
                scope.attrs[txt(p.child_by_field_name("key")).strip("'\"")] = self._type(v) or ""

    def on_class_declaration(self, n: Node) -> bool:
        name = txt(n.child_by_field_name("name")) or "default"
        bases: list[str] = []
        implements: list[str] = []
        for h in n.named_children:
            if h.type != "class_heritage":
                continue
            for c in h.named_children:
                if c.type == "extends_clause":
                    bases += [d for x in c.named_children if (d := dotted(x))]
                elif c.type == "implements_clause":
                    implements += [re.sub(r"<.*", "", txt(x), flags=re.S) for x in c.named_children]
                elif d := dotted(c):
                    bases.append(d)
        body = n.child_by_field_name("body")
        members = body.named_children if body is not None else []
        shape = "".join(txt(m) for m in members if m.type != "method_definition")
        decorators = self._decorators(n)
        qual = self._symbol(
            n,
            name,
            SymbolKind.CLASS,
            bases=bases,
            implements=implements,
            body_hash=digest(shape),
            decorators=[d for d, _ in decorators],
            signature=f"class {name}"
            + (f" extends {', '.join(bases)}" if bases else "")
            + (f" implements {', '.join(implements)}" if implements else ""),
        )
        for d, _ in decorators:
            if d == "Entity":
                self.f.models.append(NamedFact(name=name, line=line(n), detail="decorador @Entity"))
        self.controller = next((a or "" for d, a in decorators if d == "Controller"), "")
        scope = Scope(qual, "class", attrs=self.f.symbols[-1].attrs)
        self._type_params(n, scope)
        self.scopes.append(scope)
        if body is not None:
            scope.attrs.update({k: v for k, v in self._shape(body).items() if k not in self._defined(members)})
        for m in members:
            key = m.child_by_field_name("name") or m.child_by_field_name("property")
            note, value = m.child_by_field_name("type"), m.child_by_field_name("value")
            if m.type in {"public_field_definition", "field_definition"} and not (value is not None and value.type in FUNCTIONS):
                scope.attrs[txt(key)] = (self._annotation(note) if note is not None else self._type(value)) or ""
                if note is not None or self.ts:  # TypeScript obliga a declarar el campo
                    scope.fixed.add(txt(key))
        for m in members:
            self.walk(m)
        self.scopes.pop()
        self.controller = ""
        return True

    on_abstract_class_declaration = on_class_declaration
    on_class = on_class_declaration

    @staticmethod
    def _defined(members: list[Node]) -> set[str]:
        return {txt(m.child_by_field_name("name")) for m in members if m.type == "method_definition"}

    def _own_attributes(self, params: Node | None, scope: Scope) -> None:
        """Propiedades declaradas en los parámetros del constructor de TypeScript."""
        cls = self.scopes[-2]
        for p in params.named_children if params is not None else []:
            if any(c.type in {"accessibility_modifier", "readonly"} for c in p.children):
                for name in self._pattern(p.child_by_field_name("pattern") or p):
                    cls.attrs[name] = scope.names.get(name, ("", None))[1] or ""
                    cls.fixed.add(name)

    def _assigned_attribute(self, name: str, value: Node) -> None:
        """`this.x = …`: en JavaScript es la única declaración que tiene el atributo."""
        cls = next((s for s in reversed(self.scopes) if s.kind == "class"), None)
        if cls is None or name in cls.fixed or txt(value) in NOTHING:
            return
        kind, known = self._type(value) or "", cls.attrs.get(name)
        if not known:
            cls.attrs[name] = kind
        elif kind and kind != known:
            cls.attrs[name] = ""
            cls.fixed.add(name)

    @staticmethod
    def _decorators(n: Node) -> list[tuple[str, str | None]]:
        """Decoradores hijos o hermanos anteriores, según cómo los coloque la gramática."""
        found = [c for c in n.children if c.type == "decorator"]
        prev = n.prev_named_sibling
        while prev is not None and prev.type == "decorator":
            found.append(prev)
            prev = prev.prev_named_sibling
        if n.parent is not None and n.parent.type == "export_statement":
            found += [c for c in n.parent.children if c.type == "decorator"]
        out = []
        for d in found:
            inner = d.named_children[0]
            if inner.type == "call_expression":
                args = inner.child_by_field_name("arguments")
                first = args.named_children[0] if args is not None and args.named_children else None
                out.append((dotted(inner.child_by_field_name("function")) or "", string(first)))
            else:
                out.append((dotted(inner) or "", None))
        return out

    def on_method_definition(self, n: Node) -> bool:
        name = txt(n.child_by_field_name("name"))
        for d, arg in self._decorators(n):
            if d in NEST_VERBS and self.scopes[-1].kind == "class":
                path = "/" + "/".join(p.strip("/") for p in (self.controller, arg or "") if p.strip("/"))
                self.f.routes.append(
                    RouteFact(method=d.upper(), path=path, line=line(n), framework="nestjs", handler=f"{self.owner}.{name}")
                )
        self._function(n, name, kind=SymbolKind.METHOD)
        if any(c.type == "get" for c in n.children) and self.scopes[-1].kind == "class":
            fact = next(s for s in reversed(self.f.symbols) if s.parent == (self.owner or None) and s.name == name)
            self.scopes[-1].attrs[name] = fact.returns
        return True

    def on_public_field_definition(self, n: Node) -> bool:
        value = n.child_by_field_name("value")
        if value is not None and value.type in FUNCTIONS:
            key = n.child_by_field_name("name") or n.child_by_field_name("property")
            self._function(value, txt(key), n, SymbolKind.METHOD)
            return True
        return False

    on_field_definition = on_public_field_definition

    def on_interface_declaration(self, n: Node) -> bool:
        name = txt(n.child_by_field_name("name"))
        bases = [
            re.sub(r"<.*", "", txt(x), flags=re.S) for c in n.named_children if c.type == "extends_type_clause" for x in c.named_children
        ]
        self._symbol(
            n, name, SymbolKind.INTERFACE, bases=bases, signature=f"interface {name}", body_hash=digest(re.sub(r"\s+", " ", txt(n)))
        )
        self._typed_shape(n, [n.child_by_field_name("body")])
        return True

    def _typed_shape(self, n: Node, parts: list[Node | None]) -> None:
        """Añade al último símbolo los miembros de sus tipos objeto y los demás tipos de la intersección (claves «&»)."""
        fact, scope = self.f.symbols[-1], Scope(self.owner, "function")
        self._type_params(n, scope)
        self.scopes.append(scope)
        if len(parts) == 1 and parts[0] is not None and parts[0].type not in {"object_type", "interface_body"}:
            fact.type_hint, parts = self._annotation(parts[0]) or "", []
        for i, p in enumerate(parts):
            if p is not None and p.type in {"object_type", "interface_body"}:
                fact.attrs.update(self._shape(p))
            elif p is not None and (other := self._annotation(p)):
                fact.attrs[f"&{i}"] = other
        self.scopes.pop()

    def on_type_alias_declaration(self, n: Node) -> bool:
        name = txt(n.child_by_field_name("name"))
        self._symbol(n, name, SymbolKind.TYPE, signature=re.sub(r"\s+", " ", txt(n))[:300], body_hash=digest(re.sub(r"\s+", " ", txt(n))))
        value = n.child_by_field_name("value")
        if value is not None:
            parts, stack = [], [value]
            while stack:
                p = stack.pop()
                if p.type in {"intersection_type", "parenthesized_type"}:
                    stack.extend(reversed(p.named_children))
                else:
                    parts.append(p)
            self._typed_shape(n, list(parts))
        return True

    def on_enum_declaration(self, n: Node) -> bool:
        name = txt(n.child_by_field_name("name"))
        self._symbol(n, name, SymbolKind.ENUM, signature=f"enum {name}", body_hash=digest(re.sub(r"\s+", " ", txt(n))))
        return True

    # --- módulos ---

    def on_import_statement(self, n: Node) -> bool:
        module = string(n.child_by_field_name("source"))
        if module is None:
            return True
        imp = ImportFact(module=module, line=line(n), kind="type" if any(c.type == "type" for c in n.children) else "static")
        for clause in n.named_children:
            if clause.type != "import_clause":
                continue
            for c in clause.named_children:
                if c.type == "identifier":
                    imp.names.append(("default", txt(c)))
                elif c.type == "namespace_import":
                    imp.module_alias = txt(c.named_children[0])
                elif c.type == "named_imports":
                    for s in c.named_children:
                        if s.type == "import_specifier":
                            name = txt(s.child_by_field_name("name"))
                            imp.names.append((name, txt(s.child_by_field_name("alias")) or name))
        self.f.imports.append(imp)
        return True

    def _require(self, target: Node, value: Node) -> bool:
        if value.type != "call_expression" or txt(value.child_by_field_name("function")) != "require":
            return False
        args = value.child_by_field_name("arguments")
        module = string(args.named_children[0]) if args is not None and args.named_children else None
        if module is None:
            return False
        imp = ImportFact(module=module, line=line(value))
        if target.type == "identifier":
            imp.module_alias = txt(target)
        else:
            for c in target.named_children:
                if c.type == "shorthand_property_identifier_pattern":
                    imp.names.append((txt(c), txt(c)))
                elif c.type == "pair_pattern":
                    imp.names.append((txt(c.child_by_field_name("key")), txt(c.child_by_field_name("value"))))
        self.f.imports.append(imp)
        return True

    def on_export_statement(self, n: Node) -> bool:
        source = string(n.child_by_field_name("source"))
        is_default = any(c.type == "default" for c in n.children)
        clause = next((c for c in n.named_children if c.type == "export_clause"), None)
        pairs = []
        for s in clause.named_children if clause is not None else []:
            name = txt(s.child_by_field_name("name"))
            pairs.append((name, txt(s.child_by_field_name("alias")) or name))
        if source is not None:
            ns = next((c for c in n.named_children if c.type == "namespace_export"), None)
            self.f.imports.append(
                ImportFact(
                    module=source,
                    line=line(n),
                    kind="reexport",
                    names=pairs,
                    star=clause is None and ns is None,
                    module_alias=txt(ns.named_children[0]) if ns is not None else None,
                )
            )
            return True
        self.f.exports += [(alias, name) for name, alias in pairs]
        decl = n.child_by_field_name("declaration")
        if decl is not None:
            if decl.type in {"lexical_declaration", "variable_declaration"}:
                for d in decl.named_children:
                    if d.type == "variable_declarator" and (t := d.child_by_field_name("name")) is not None:
                        self.f.exports += [(x, x) for x in self._pattern(t)]
            else:
                name = txt(decl.child_by_field_name("name")) or "default"
                self.f.exports.append(("default" if is_default else name, name))
        elif is_default and (value := n.child_by_field_name("value")) is not None:
            fn = self._function_value(value)
            if value.type == "identifier":
                self.f.exports.append(("default", txt(value)))
            elif fn is not None:
                self._function(fn, "default", value)
                self.f.exports.append(("default", "default"))
                return True
            elif value.type == "call_expression" and (args := value.child_by_field_name("arguments")) is not None:
                # export default connect(Componente) / memo(Componente)
                ids = [txt(a) for a in args.named_children if a.type == "identifier"]
                if len(ids) == 1:
                    self.f.exports.append(("default", ids[0]))
        return False

    def on_assignment_expression(self, n: Node) -> bool:
        left, right = dotted(n.child_by_field_name("left")) or "", n.child_by_field_name("right")
        if right is None:
            return False
        if left.startswith("this.") and left.count(".") == 1:
            self._assigned_attribute(left[5:], right)
        if left == "module.exports":
            if right.type == "identifier":
                self.f.exports.append(("default", txt(right)))
            elif right.type == "object":
                for p in right.named_children:
                    if p.type == "shorthand_property_identifier":
                        self.f.exports.append((txt(p), txt(p)))
                    elif p.type == "pair" and (v := p.child_by_field_name("value")) is not None and v.type == "identifier":
                        self.f.exports.append((txt(p.child_by_field_name("key")), txt(v)))
            elif right.type in FUNCTIONS:
                self._function(right, "default", n)
                self.f.exports.append(("default", "default"))
                return True
        elif re.fullmatch(r"(module\.)?exports\.[\w$]+", left):
            name = left.rsplit(".", 1)[1]
            if right.type in FUNCTIONS:
                self._function(right, name, n)
                self.f.exports.append((name, name))
                return True
            if right.type == "identifier":
                self.f.exports.append((name, txt(right)))
        elif left.endswith((".innerHTML", ".outerHTML")) and string(right) is None:
            self._diag("inner-html", "medium", f"asignación dinámica a `{left}`; riesgo de XSS si el dato es externo", n)
        return False

    # --- llamadas ---

    def _classify(self, n: Node) -> tuple[str, str | None, str]:
        """Cómo se llega al destino: por nombre, por `this`, por el tipo del receptor o de ninguna de esas maneras."""
        n = bare(n) or n
        if n.type == "super":
            return "super", None, "constructor"
        if n.type != "member_expression":
            name = txt(n)
            known = next((s.names[name][0] for s in reversed(self.scopes[1:]) if name in s.names), None)
            if known and (hint := self._type(n)) and re.fullmatch(r"#Promise>@new,[01]", hint):
                return "typed", hint, "call"  # `resolve` y `reject` los da el lenguaje
            return (
                (known, None, "") if known else ("free" if dotted(n) or n.type == "shorthand_property_identifier" else "complex", None, "")
            )
        obj, member = bare(n.child_by_field_name("object")), txt(n.child_by_field_name("property"))
        if obj is not None and obj.type in {"this", "super"}:
            return ("self" if obj.type == "this" else "super"), None, member
        root = (dotted(n) or "").split(".")[0]
        local = next((s.names[root][0] for s in reversed(self.scopes[1:]) if root in s.names), None)
        if root and root not in {"this", "super"} and not local:
            return "free", None, ""
        if hint := self._type(obj):
            return "typed", hint, member
        return local or "complex", None, ""

    def _call(self, callee: str, n: Node, kind: str = "call", at: Node | None = None) -> None:
        binding, hint, member = self._classify(at or n)
        if kind == "call" or binding in {"free", "self", "typed"}:
            self.f.calls.append(
                CallFact(callee=callee, line=line(n), scope=self.owner, binding=binding, type_hint=hint, member=member, kind=kind)
            )

    def _reference(self, n: Node) -> None:
        name = txt(n) if n.type == "shorthand_property_identifier" else dotted(n)
        if name and name not in {"this", "super", "undefined"}:
            self._call(name, n, "reference")

    def on_new_expression(self, n: Node) -> bool:
        if name := dotted(n.child_by_field_name("constructor")):
            self._call(name, n, at=n.child_by_field_name("constructor"))
        return False

    def on_call_expression(self, n: Node) -> bool:
        fn, args = n.child_by_field_name("function"), n.child_by_field_name("arguments")
        if fn is None:
            return False
        items = args.named_children if args is not None and args.type == "arguments" else []
        first = items[0] if items else None
        name = dotted(fn)
        if fn.type == "import" or name == "require":
            module = string(first)
            if module is not None:
                self.f.imports.append(ImportFact(module=module, line=line(n), kind="dynamic" if fn.type == "import" else "static"))
            else:
                self.f.unsupported.append(
                    NamedFact(name=txt(fn), line=line(n), scope=self.owner, detail="import dinámico con nombre calculado en ejecución")
                )
            return False
        if name is None:
            if fn.type == "subscript_expression":
                self.f.unsupported.append(
                    NamedFact(
                        name=re.sub(r"\s+", " ", txt(fn))[:80],
                        line=line(n),
                        scope=self.owner,
                        detail="llamada por índice calculado: destino desconocido",
                    )
                )
            elif fn.type == "member_expression":
                obj = bare(fn.child_by_field_name("object"))
                made = dotted(obj.child_by_field_name("constructor")) if obj is not None and obj.type == "new_expression" else None
                label = f"new {made}()" if made else "(…)"
                self._call(f"{label}.{txt(fn.child_by_field_name('property'))}", n, at=fn)
            for a in items:
                self._reference(a)
            return False
        self._call(name, n, at=fn)
        self._special(name, first, n)
        handled = self._route(name, items, n)
        for a in items:
            if a is not handled:
                self._reference(a)
        if handled is None:
            return False
        self.walk(fn)
        for a in items:
            if a is not handled:
                self.walk(a)
        return True

    def _special(self, name: str, first: Node | None, n: Node) -> None:
        last, arg = name.rsplit(".", 1)[-1], string(first)
        if name in {"eval", "Function"}:
            self._diag("dynamic-code", "high", f"`{name}` ejecuta código construido en tiempo de ejecución", n)
            self.f.unsupported.append(NamedFact(name=name, line=line(n), scope=self.owner, detail="código dinámico"))
        elif last == "listen" and "." in name:
            self.f.entrypoints.append(NamedFact(name=name, line=line(n), scope=self.owner, detail="el servidor empieza a escuchar"))
        elif last in {"createRoot", "hydrateRoot"} or name == "ReactDOM.render":
            self.f.entrypoints.append(NamedFact(name=name, line=line(n), scope=self.owner, detail="montaje de la interfaz React"))
        elif arg and (last in TABLE_FACTORIES or name in {"mongoose.model", "sequelize.define"}):
            self.f.models.append(NamedFact(name=arg, line=line(n), detail=f"definido con {name}"))
        elif (
            last in {"exec", "execSync"}
            and (
                "child_process" in name
                or any(i.module.endswith("child_process") and any(a == last for _, a in i.names) for i in self.f.imports)
            )
            and first is not None
            and arg is None
        ):
            self._diag("shell-exec", "medium", f"`{name}` ejecuta en el shell una orden no constante", n)

    def _route(self, name: str, items: list[Node], n: Node) -> Node | None:
        """Registra `app.get("/x", …, handler)`. Devuelve el manejador en línea si ya se recorrió como símbolo."""
        root, _, verb = name.rpartition(".")
        if root and items and (verb == "use" or (verb == "route" and len(items) == 2)):
            self._mount(root, items, n)
        if verb not in VERBS or not root or len(items) < 2:
            return None
        path = string(items[0])
        libs = [SERVER_LIBS[i.module] for i in self.f.imports if i.module in SERVER_LIBS]
        if path is None or not path.startswith("/") or not libs:
            return None
        last = items[-1]
        inline = last.type in FUNCTIONS
        label = f"{verb.upper()} {path}"
        handler = dotted(last) or ""
        if inline:
            self._function(last, label, given=self._from_context(last))
            handler = self.f.symbols[-1].qualname if self.f.symbols[-1].name == label else label
        self.f.routes.append(RouteFact(method=verb.upper(), path=path, line=line(n), handler=handler, framework=libs[0], router=root))
        return last if inline else None

    def _mount(self, root: str, items: list[Node], n: Node) -> None:
        """`app.use("/api", router)` o `app.use("/api", require("./routes"))`."""
        if not any(i.module in SERVER_LIBS for i in self.f.imports):
            return
        prefix = string(items[0])
        if prefix is not None and not prefix.startswith("/"):
            return
        for item in items if prefix is None else items[1:]:
            child = dotted(item)
            if item.type == "call_expression" and dotted(item.child_by_field_name("function")) == "require":
                args = item.child_by_field_name("arguments")
                module = string(args.named_children[0]) if args is not None and args.named_children else None
                child = f"module:{module}" if module else None
            if child:
                self.f.mounts.append(MountFact(parent=root, child=child, line=line(n), prefix=prefix, scope=self.owner))

    def on_jsx_opening_element(self, n: Node) -> bool:
        name = dotted(n.child_by_field_name("name"))
        if name and (name[0].isupper() or "." in name):
            self._call(name, n, "render", n.child_by_field_name("name"))
        return False

    on_jsx_self_closing_element = on_jsx_opening_element

    def on_jsx_expression(self, n: Node) -> bool:
        if n.named_children:
            self._reference(n.named_children[0])
        return False

    def on_jsx_attribute(self, n: Node) -> bool:
        if n.named_children and txt(n.named_children[0]) == "dangerouslySetInnerHTML":
            self._diag("inner-html", "medium", "uso de dangerouslySetInnerHTML; riesgo de XSS si el dato es externo", n)
        return False

    def on_member_expression(self, n: Node) -> bool:
        obj = txt(n.child_by_field_name("object"))
        if obj in {"process.env", "import.meta.env"}:
            self.f.env.append(NamedFact(name=txt(n.child_by_field_name("property")), line=line(n), scope=self.owner))
            return True
        return False

    def on_subscript_expression(self, n: Node) -> bool:
        if txt(n.child_by_field_name("object")) == "process.env" and (key := string(n.child_by_field_name("index"))):
            self.f.env.append(NamedFact(name=key, line=line(n), scope=self.owner))
        return False

    def on_catch_clause(self, n: Node) -> bool:
        body = n.child_by_field_name("body")
        if body is not None and not body.named_children:
            self._diag("swallowed-exception", "medium", "bloque catch vacío: el error se descarta sin registrarlo", n)
        return self._block(n)

    def _diag(self, rule: str, severity: str, message: str, n: Node) -> None:
        self.f.diagnostics.append(DiagnosticFact(rule=rule, severity=severity, message=message, line=line(n)))


def syntax_errors(root: Node, limit: int = 10) -> list[NamedFact]:
    out: list[NamedFact] = []
    stack = [root]
    while stack and len(out) < limit:
        n = stack.pop()
        if n.type == "ERROR" or n.is_missing:
            out.append(
                NamedFact(name="error de sintaxis", line=line(n), detail=f"falta `{n.type}`" if n.is_missing else "fragmento no reconocido")
            )
        elif n.has_error:
            stack.extend(reversed(n.children))
    return out


class JavaScriptAnalyzer:
    info = AnalyzerInfo(
        name="tree-sitter-js-ts",
        version="3",
        languages=("javascript", "typescript", "tsx"),
        support="full",
        requires=("tree-sitter", "tree-sitter-javascript", "tree-sitter-typescript"),
        extracts=(
            "símbolos",
            "imports y exports",
            "llamadas",
            "JSX",
            "herencia",
            "rutas HTTP",
            "variables de entorno",
            "modelos",
            "diagnósticos",
        ),
        limits="No ejecuta el comprobador de tipos de TypeScript: el tipo de un receptor se sigue por anotaciones, `new`, atributos y lo que devuelven las funciones del repositorio.",
        confidence="Alta para sintaxis; media para llamadas sobre receptores tipados o heredados.",
        on_error="Recuperación parcial: indexa lo reconocido, marca el archivo como parcial y lista las líneas con error.",
        tests=("tests/test_js_analyzer.py", "tests/test_linker.py"),
    )

    def analyze(self, text: str, language: str) -> FileFacts:
        facts = FileFacts(language=language, analyzer=self.info.name)
        root = Parser(LANGS[language]).parse(text.encode("utf-8", "replace")).root_node
        try:
            _Walker(facts).walk(root)
        except RecursionError:
            return FileFacts(
                language=language,
                analyzer=self.info.name,
                parse_ok=False,
                errors=[NamedFact(name="límite del analizador", line=1, detail="anidamiento excesivo")],
            )
        if root.has_error:
            facts.errors = syntax_errors(root)
        exported = {local for _, local in facts.exports}
        for s in facts.symbols:
            s.exported = s.qualname.split(".")[0] in exported
        first = root.named_children[0] if root.named_children else None
        if first is not None and first.type == "comment" and txt(first).startswith("/**"):
            facts.doc = re.sub(r"^\s*\*? ?", "", txt(first)[3:-2], flags=re.M).strip()[:600]
        if text.startswith("#!"):
            facts.entrypoints.append(NamedFact(name="shebang", line=1, detail="script ejecutable"))
        facts.models += sql_tables(text)
        return facts
