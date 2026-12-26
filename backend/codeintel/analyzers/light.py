"""C#, C, C++, GDScript y Lua: símbolos, campos con su valor inicial, herencia y usos entre clases.

No hay inferencia de tipos completa: se anota de qué clase es cada receptor cuando el código lo dice (tipo declarado,
`GetComponent<T>()`, nombre de clase) y el enlazador solo une nombres únicos en el proyecto.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import Any

import tree_sitter_c_sharp as tscs
import tree_sitter_cpp as tscpp
import tree_sitter_gdscript as tsgd
import tree_sitter_lua as tslua
from tree_sitter import Language, Node, Parser

from ..models import DiagnosticFact, FileFacts, ImportFact, NamedFact, SymbolFact, SymbolKind
from .base import COMPLEXITY_LIMIT, AnalyzerInfo, digest, sql_tables
from .javascript import line, syntax_errors, txt
from .static import StaticWalker

K = SymbolKind
LIGHT = {"csharp", "c", "cpp", "gdscript", "lua"}
# macros de Unreal: no son C++ válido para la gramática; se tapan con espacios para conservar las posiciones
UE_CALL = re.compile(
    r"^[ \t]*(?:U(?:CLASS|STRUCT|ENUM|INTERFACE|PROPERTY|FUNCTION|DELEGATE|META)|GENERATED\w*BODY|DECLARE_\w+|IMPLEMENT_\w+)[ \t]*\(", re.M
)
UE_API = re.compile(r"\b[A-Z][A-Z0-9_]*_API\b")
BRANCHES = {
    "if_statement", "for_statement", "foreach_statement", "for_each_statement", "while_statement", "do_statement", "case_switch_label", "switch_expression_arm",
    "catch_clause", "conditional_expression", "elif_clause", "elseif_statement", "elseif_clause", "for_range_loop", "case_statement", "switch_section", "repeat_statement", "ternary_expression",
}  # fmt: skip
Env = dict[str, str]


def _ids(n: Node | None) -> Iterator[Node]:
    """Nombres de tipo dentro de una expresión de tipo: `Dictionary<string, Enemy[]>` -> Dictionary, Enemy."""
    stack = [n] if n is not None else []
    while stack:
        c = stack.pop()
        if c.type in {"identifier", "type_identifier"}:
            yield c
        stack.extend(c.named_children)


def _child(n: Node, *types: str) -> Node | None:
    return next((c for c in n.named_children if c.type in types), None)


class _Walker:
    def __init__(self, facts: FileFacts, text: str):
        self.f, self.text = facts, text
        self.owner = ""  # clase
        self.scope = ""  # símbolo que contiene la línea
        self.fields: dict[str, Env] = {}
        self.env: Env = {}
        self.seen: dict[str, int] = {}

    def symbol(
        self, n: Node, name: str, kind: SymbolKind, body: Node | None = None, owner: str | None = None, signature: str = "", **kw
    ) -> SymbolFact:
        owner = self.owner if owner is None else owner
        base = f"{owner}.{name}" if owner else name
        self.seen[base] = self.seen.get(base, 0) + 1
        raw = n.text or b""
        head = raw[: body.start_byte - n.start_byte] if body is not None else raw
        s = SymbolFact(
            name=name,
            qualname=base if self.seen[base] == 1 else f"{base}#{self.seen[base]}",
            kind=kind,
            line=line(n),
            end_line=n.end_point[0] + 1,
            parent=owner or None,
            doc=re.sub(r"</?\w+[^>]*>", "", StaticWalker.doc(n)).strip(" #-/\n"),
            signature=signature or re.sub(r"\s+", " ", head.decode("utf-8", "replace")).strip(" ;{=>")[:300],
            body_hash=digest(re.sub(r"\s+", " ", txt(n))) if body is not None else "",
            complexity=self.complexity(body) if body is not None and kind in {K.FUNCTION, K.METHOD} else 0,
            **kw,
        )
        self.f.symbols.append(s)
        if s.complexity > COMPLEXITY_LIMIT:
            self.f.diagnostics.append(
                DiagnosticFact(
                    rule="complex-function", severity="medium", line=s.line, end_line=s.end_line,
                    message=f"`{s.qualname}` tiene complejidad ciclomática {s.complexity}",
                )
            )  # fmt: skip
        return s

    @staticmethod
    def complexity(body: Node) -> int:
        total, stack = 1, [body]
        while stack:
            n = stack.pop()
            total += n.type in BRANCHES
            stack.extend(n.named_children)
        return total

    def ref(self, name: str, n: Node, call: bool = False) -> None:
        self.f.refs.append(NamedFact(name=name, line=line(n), scope=self.scope, detail="call" if call else "type"))

    def types(self, n: Node | None) -> None:
        for i in _ids(n):
            self.ref(txt(i), i)

    def type_of(self, name: str) -> str:
        return self.env.get(name) or self.fields.get(self.owner, {}).get(name, "")

    def inside(self, scope: str, body: Node | None, visit: Callable[[Node], None], env: Env | None = None) -> None:
        old = self.scope, self.env
        self.scope, self.env = scope, env if env is not None else self.env
        if body is not None:
            visit(body)
        self.scope, self.env = old

    def in_class(self, qual: str, body: Node | None, visit: Callable[[Node], None]) -> None:
        old = self.owner
        self.owner = qual
        self.inside(qual, body, visit, {})
        self.owner = old


def simple(type_text: str) -> str:
    """`List<Enemy>` no es un Enemy, pero `Enemy?`, `const Enemy*` y `Game.Enemy` sí."""
    t = re.sub(r"\b(const|struct|class|enum)\b|[*&?\s]", "", type_text)
    if m := re.fullmatch(r"(?:TObjectPtr|TWeakObjectPtr|TSubclassOf|\w*::?(?:unique|shared)_ptr|std::(?:unique|shared)_ptr)<(.+)>", t):
        t = m[1]
    return re.split(r"\.|::", t)[-1] if re.fullmatch(r"[\w.:]+", t) else ""


class CSharp(_Walker):
    KINDS = {
        "class_declaration": K.CLASS,
        "struct_declaration": K.CLASS,
        "record_declaration": K.CLASS,
        "interface_declaration": K.INTERFACE,
        "enum_declaration": K.ENUM,
    }

    def visit(self, n: Node) -> None:
        for c in n.named_children:
            self.node(c)

    def node(self, n: Node) -> None:
        t = n.type
        if t == "using_directive":
            if m := re.match(r"(?:global\s+)?using\s+(?:static\s+)?(?:\w+\s*=\s*)?([\w.]+)", txt(n)):
                self.f.imports.append(ImportFact(module=m[1], line=line(n)))
        elif t in {"namespace_declaration", "file_scoped_namespace_declaration"}:
            self.f.package = self.f.package or txt(n.child_by_field_name("name"))
            self.visit(n)
        elif t in self.KINDS:
            body = n.child_by_field_name("body")
            bases = [
                txt(_child(b, "identifier") or b) if b.type == "generic_name" else txt(b).split(".")[-1]
                for b in getattr(_child(n, "base_list"), "named_children", [])
            ]
            bases = [re.sub(r"[<(].*", "", b, flags=re.S) for b in bases]
            iface = {b for b in bases if re.match(r"I[A-Z]", b)}
            s = self.symbol(
                n, txt(n.child_by_field_name("name")), self.KINDS[t], body, bases=[b for b in bases if b not in iface], implements=[b for b in bases if b in iface],
                exported="public" in self.modifiers(n), decorators=self.attributes(n),
            )  # fmt: skip
            self.fields[s.qualname] = self.members(body)
            if t != "enum_declaration":
                self.in_class(s.qualname, body, self.visit)
        elif t in {"field_declaration", "event_field_declaration"}:
            decl = _child(n, "variable_declaration")
            if decl is not None:
                self.types(decl.child_by_field_name("type"))
                for v in (c for c in decl.named_children if c.type == "variable_declarator"):
                    self.symbol(
                        n,
                        txt(v.child_by_field_name("name")),
                        K.VARIABLE,
                        exported="public" in self.modifiers(n),
                        decorators=self.attributes(n),
                    )
                    self.visit(v)
        elif t == "property_declaration":
            self.types(n.child_by_field_name("type"))
            s = self.symbol(
                n, txt(n.child_by_field_name("name")), K.VARIABLE, exported="public" in self.modifiers(n), decorators=self.attributes(n)
            )
            self.inside(s.qualname, n.child_by_field_name("accessors") or n.child_by_field_name("value"), self.visit, {})
        elif t in {"method_declaration", "constructor_declaration"}:
            self.function(n)
        elif t == "local_function_statement":
            self.visit(n)
        else:
            self.expression(n)
            self.visit(n)

    @staticmethod
    def modifiers(n: Node) -> set[str]:
        return {txt(c) for c in n.named_children if c.type == "modifier"}

    @staticmethod
    def attributes(n: Node) -> list[str]:
        return [txt(a) for c in n.named_children if c.type == "attribute_list" for a in c.named_children][:12]

    @staticmethod
    def members(body: Node | None) -> Env:
        out: Env = {}
        for c in body.named_children if body is not None else []:
            if c.type == "field_declaration" and (d := _child(c, "variable_declaration")) is not None:
                for v in (x for x in d.named_children if x.type == "variable_declarator"):
                    out[txt(v.child_by_field_name("name"))] = simple(txt(d.child_by_field_name("type")))
            elif c.type == "property_declaration":
                out[txt(c.child_by_field_name("name"))] = simple(txt(c.child_by_field_name("type")))
        return out

    def function(self, n: Node) -> None:
        name, body = txt(n.child_by_field_name("name")), n.child_by_field_name("body")
        s = self.symbol(
            n, name, K.METHOD if self.owner else K.FUNCTION, body, exported="public" in self.modifiers(n), decorators=self.attributes(n)
        )
        if name == "Main":
            self.f.entrypoints.append(NamedFact(name=s.qualname, line=s.line, detail="función main", scope=s.qualname))
        env: Env = {}
        params = n.child_by_field_name("parameters")
        self.scope, old = s.qualname, self.scope
        self.types(n.child_by_field_name("returns"))
        for p in params.named_children if params is not None else []:
            self.types(p.child_by_field_name("type"))
            env[txt(p.child_by_field_name("name"))] = simple(txt(p.child_by_field_name("type")))
        self.scope = old
        self.inside(s.qualname, body, self.visit, env)

    def expression(self, n: Node) -> None:
        t = n.type
        if t == "variable_declaration":
            kind = n.child_by_field_name("type")
            for v in (c for c in n.named_children if c.type == "variable_declarator"):
                guess = simple(txt(kind))
                if guess == "var":
                    m = re.search(
                        r"=\s*(?:new\s+([\w.]+)|.*\b(?:GetComponent\w*|FindObjectOfType|FindFirstObjectByType|AddComponent|Instantiate)<([\w.]+)>)",
                        txt(v),
                    )
                    guess = (m[1] or m[2]).split(".")[-1] if m else ""
                self.env[txt(v.child_by_field_name("name"))] = guess
            if txt(kind) != "var":
                self.types(kind)
        elif t == "foreach_statement":
            self.env[txt(n.child_by_field_name("left"))] = simple(txt(n.child_by_field_name("type")))
        elif t in {"object_creation_expression", "cast_expression", "typeof_expression"}:
            self.types(n.child_by_field_name("type"))
        elif t == "type_argument_list":
            self.types(n)
        elif t == "member_access_expression":
            left = n.child_by_field_name("expression")
            if left is not None and left.type == "identifier" and txt(left)[:1].isupper() and not self.type_of(txt(left)):
                self.ref(txt(left), left)
        elif t == "invocation_expression":
            fn = n.child_by_field_name("function")
            if fn is None:
                return
            if fn.type == "identifier":
                self.ref(f"{self.owner}.{txt(fn)}" if self.owner else txt(fn), n, True)
            elif fn.type == "member_access_expression":
                member = re.sub(r"<.*", "", txt(fn.child_by_field_name("name")))
                target = self.receiver(txt(fn.child_by_field_name("expression")))
                if target:
                    self.ref(f"{target}.{member}", n, True)

    def receiver(self, left: str) -> str:
        if left in {"this", "base"}:
            return self.owner
        if m := re.fullmatch(r"(?:\w+\.)*GetComponent\w*<([\w.]+)>\(.*\)", left, re.S):
            return m[1].split(".")[-1]
        if m := re.fullmatch(r"([A-Z]\w*)\.(?:[Ii]nstance|Singleton|main|Main|Current)", left):
            return m[1]
        left = left.removeprefix("this.").rstrip("?!")
        if re.fullmatch(r"\w+", left):
            return self.type_of(left) or (left if left[:1].isupper() else "")
        return ""


class Cpp(_Walker):
    def visit(self, n: Node) -> None:
        for c in n.named_children:
            self.node(c)

    @staticmethod
    def declarator(n: Node | None) -> Node | None:
        """El declarador de función dentro de punteros y referencias: `Foo* Bar(int)`."""
        while n is not None and n.type != "function_declarator":
            n = n.child_by_field_name("declarator") or (
                n.named_children[0] if n.type == "reference_declarator" and n.named_children else None
            )
        return n

    def node(self, n: Node) -> None:
        t = n.type
        if t == "preproc_include":
            p = n.child_by_field_name("path")
            self.f.imports.append(
                ImportFact(module=txt(p).strip('"<>'), line=line(n), kind="static" if txt(p).startswith('"') else "system")
            )
        elif t in {"class_specifier", "struct_specifier", "enum_specifier"}:
            body, name = n.child_by_field_name("body"), txt(n.child_by_field_name("name"))
            if body is None or not name:
                return
            bases = [
                txt(b).split("<")[0].split("::")[-1]
                for b in getattr(_child(n, "base_class_clause"), "named_children", [])
                if b.type in {"type_identifier", "qualified_identifier", "template_type"}
            ]
            s = self.symbol(n, name, K.ENUM if t == "enum_specifier" else K.CLASS, body, bases=bases, exported=True)
            self.fields[s.qualname] = {}
            if t != "enum_specifier":
                self.in_class(s.qualname, body, self.visit)
        elif t == "function_definition":
            self.function(n, n.child_by_field_name("body"))
        elif (
            t in {"field_declaration", "declaration"}
            and self.declarator(n.child_by_field_name("declarator")) is not None
            and not self.env_active()
        ):
            self.function(n, None)
        elif t == "field_declaration":
            kind = n.child_by_field_name("type")
            self.types(kind)
            self.node(kind) if kind is not None and kind.type.endswith("_specifier") else None
            for i, d in enumerate(n.children):
                if n.field_name_for_child(i) == "declarator":
                    name = re.sub(r"[*&\s]|\[.*", "", txt(d))
                    if self.owner and re.fullmatch(r"\w+", name):
                        self.fields[self.owner][name] = simple(txt(kind))
                        self.symbol(n, name, K.VARIABLE, exported=True)
        else:
            self.expression(n)
            self.visit(n)

    def env_active(self) -> bool:
        return bool(self.scope) and self.scope != self.owner

    def function(self, n: Node, body: Node | None) -> None:
        d = self.declarator(n.child_by_field_name("declarator"))
        full = txt(d.child_by_field_name("declarator")) if d is not None else ""
        full = re.sub(r"<.*?>", "", full)
        if d is None or not re.fullmatch(r"[\w:~]+", full):
            self.visit(n)
            return
        *owner, name = full.split("::")
        cls = owner[-1] if owner else self.owner
        exported = "static" not in txt(n)[:20]
        if body is None and self.owner and name in self.seen:
            return
        s = self.symbol(n, name, K.METHOD if cls else K.FUNCTION, body, owner=cls, exported=exported)
        if name in {"main", "WinMain"} and body is not None:
            self.f.entrypoints.append(NamedFact(name=s.qualname, line=s.line, detail="función main", scope=s.qualname))
        env: Env = {}
        old_owner, old_scope = self.owner, self.scope
        self.owner, self.scope = cls, s.qualname
        self.types(n.child_by_field_name("type"))
        params = d.child_by_field_name("parameters")
        for p in params.named_children if params is not None else []:
            self.types(p.child_by_field_name("type"))
            env[re.sub(r"[*&\s]|\[.*", "", txt(p.child_by_field_name("declarator")))] = simple(txt(p.child_by_field_name("type")))
        self.inside(s.qualname, body, self.visit, env)
        self.owner, self.scope = old_owner, old_scope

    def expression(self, n: Node) -> None:
        if n.type == "declaration":
            kind = n.child_by_field_name("type")
            self.types(kind)
            for i, d in enumerate(n.children):
                if n.field_name_for_child(i) == "declarator":
                    name = re.sub(r"[*&\s]|[=({\[].*", "", txt(d), flags=re.S)
                    guess = simple(txt(kind))
                    if guess == "auto":
                        m = re.search(
                            r"(?:Cast|CreateDefaultSubobject|SpawnActor|GetComponentByClass|make_unique|make_shared)<([\w:]+)>|new\s+(\w+)",
                            txt(d),
                        )
                        guess = simple(m[1] or m[2]) if m else ""
                    self.env[name] = guess
        elif n.type in {"template_argument_list", "new_expression"}:
            self.types(n if n.type == "template_argument_list" else n.child_by_field_name("type"))
        elif n.type == "call_expression":
            fn = n.child_by_field_name("function")
            if fn is None:
                return
            if fn.type == "identifier":
                self.ref(f"{self.owner}.{txt(fn)}" if self.owner else txt(fn), n, True)
                if self.owner:
                    self.ref(txt(fn), n, True)
            elif fn.type == "field_expression":
                left = txt(fn.child_by_field_name("argument"))
                target = self.owner if left == "this" else self.type_of(left)
                if target:
                    self.ref(f"{target}.{txt(fn.child_by_field_name('field'))}", n, True)
            elif fn.type == "qualified_identifier":
                *owner, name = re.sub(r"<.*?>", "", txt(fn)).split("::")
                if owner and owner[-1] != "Super":
                    self.ref(f"{owner[-1]}.{name}", n, True)


# Godot 3 escribe `onready var` y `export var` como palabras propias, no como anotaciones.
GD_VARS = {"variable_statement", "const_statement", "export_variable_statement", "onready_variable_statement"}


class GDScript(_Walker):
    def visit(self, n: Node) -> None:
        for c in n.named_children:
            self.node(c)

    def begin(self, root: Node) -> None:
        name, base = None, None
        for c in root.named_children:
            if c.type == "class_name_statement":
                name, base = c, c.child_by_field_name("extends") or base
            elif c.type == "extends_statement":
                base = c
        bases = [txt(i) for i in _ids(base)][:1]
        if base is not None and (m := re.search(r'"(res://[^"]+)"', txt(base))):
            self.f.imports.append(ImportFact(module=m[1], line=line(base)))
        if name is not None:
            s = self.symbol(
                root, txt(name.child_by_field_name("name")), K.CLASS, signature=re.sub(r"\s+", " ", txt(name)), bases=bases, exported=True
            )
            self.owner = self.scope = s.qualname
        elif bases:
            self.ref(bases[0], base or root)
        self.fields[self.owner] = {txt(c.child_by_field_name("name")): self.guess(c) for c in root.named_children if c.type in GD_VARS}
        self.visit(root)

    @staticmethod
    def guess(n: Node) -> str:
        if (t := n.child_by_field_name("type")) is not None and t.type == "type":
            return simple(txt(t))
        m = re.match(r"([A-Z]\w*)\.new\(|.* as ([A-Z]\w*)$", txt(n.child_by_field_name("value")))
        return (m[1] or m[2]) if m else ""

    def node(self, n: Node) -> None:
        t = n.type
        if t in {"class_name_statement", "extends_statement"}:
            return
        if t in {"function_definition", "constructor_definition"}:
            name, body = txt(n.child_by_field_name("name")) or "_init", n.child_by_field_name("body")
            s = self.symbol(n, name, K.METHOD if self.owner else K.FUNCTION, body, exported=not name.startswith("_"))
            env: Env = {}
            params = n.child_by_field_name("parameters")
            old, self.scope = self.scope, s.qualname
            for p in params.named_children if params is not None else []:
                if p.type in {"typed_parameter", "typed_default_parameter"}:
                    kind = p.child_by_field_name("type")
                    self.types(kind)
                    env[txt(p.named_children[0])] = simple(txt(kind))
            self.types(n.child_by_field_name("return_type"))
            self.scope = old
            self.inside(s.qualname, body, self.visit, env)
        elif t == "class_definition":
            s = self.symbol(
                n,
                txt(n.child_by_field_name("name")),
                K.CLASS,
                n.child_by_field_name("body"),
                bases=[txt(i) for i in _ids(n.child_by_field_name("extends"))][:1],
            )
            self.in_class(s.qualname, n.child_by_field_name("body"), self.visit)
        elif t in GD_VARS:
            name = txt(n.child_by_field_name("name"))
            self.types(n.child_by_field_name("type"))
            if self.scope == self.owner:
                self.symbol(
                    n,
                    name,
                    K.VARIABLE,
                    exported="@export" in txt(n)[:60],
                    decorators=[txt(a) for a in getattr(_child(n, "annotations"), "named_children", [])],
                )
            else:
                self.env[name] = self.guess(n)
            self.visit(n)
        elif t in {"signal_statement", "enum_definition"}:
            name = txt(n.child_by_field_name("name"))
            if name:
                self.symbol(n, name, K.ENUM if t == "enum_definition" else K.VARIABLE, exported=True)
        elif t == "call":
            fn = n.named_children[0] if n.named_children else None
            name = txt(fn)
            if name in {"preload", "load"} and (m := re.search(r'\(\s*"(res://[^"]+)"', txt(n))):
                self.f.imports.append(ImportFact(module=m[1], line=line(n), kind="static" if name == "preload" else "dynamic"))
            elif fn is not None and fn.type == "identifier":
                self.ref(f"{self.owner}.{name}" if self.owner else name, n, True)
            self.visit(n)
        elif t == "attribute" and len(n.named_children) >= 2:
            left, right = n.named_children[0], n.named_children[1]
            name = txt(left)
            owner_kind = self.owner if name == "self" else self.type_of(name) or (name if name[:1].isupper() else "")
            if left.type == "identifier" and owner_kind:
                call = right.type == "attribute_call"
                self.ref(f"{owner_kind}.{txt(right.named_children[0])}" if call else owner_kind, n, call)
            self.visit(n)
        else:
            self.visit(n)


class Lua(_Walker):
    def visit(self, n: Node) -> None:
        for c in n.named_children:
            self.node(c)

    def begin(self, root: Node) -> None:
        tables = {
            re.split(r"[.:]", txt(c.child_by_field_name("name")))[0]
            for c in root.named_children
            if c.type == "function_declaration" and re.search(r"[.:]", txt(c.child_by_field_name("name")))
        }
        for c in root.named_children:
            if m := re.match(r"(?:local\s+)?(\w+)\s*=\s*(?:\{|setmetatable\()", txt(c)):
                if m[1] in tables:
                    self.symbol(c, m[1], K.CLASS, signature=txt(c).split("\n")[0][:120], exported=True)
        self.visit(root)

    def node(self, n: Node) -> None:
        if n.type == "function_declaration":
            *owner, name = re.split(r"[.:]", txt(n.child_by_field_name("name")))
            cls = ".".join(owner)
            s = self.symbol(
                n, name, K.METHOD if cls else K.FUNCTION, n.child_by_field_name("body"), owner=cls, exported=not txt(n).startswith("local")
            )
            if cls == "love" and name in {"load", "update", "draw"}:
                self.f.entrypoints.append(
                    NamedFact(name=s.qualname, line=s.line, detail=f"función que llama el motor: love.{name}", scope=s.qualname)
                )
            old, self.owner = self.owner, cls
            self.inside(s.qualname, n.child_by_field_name("body"), self.visit, {})
            self.owner = old
            return
        if n.type == "variable_declaration" and not self.scope and (m := re.match(r"local\s+(\w+)\s*(?::[^=]+)?=\s*(function\b)?", txt(n))):
            if m[2] or re.match(r"[A-Z][A-Z0-9_]+$", m[1]):
                self.symbol(n, m[1], K.FUNCTION if m[2] else K.VARIABLE, signature=txt(n).split("\n")[0][:200])
        if n.type == "function_call":
            name, args = txt(n.child_by_field_name("name")), txt(n.child_by_field_name("arguments"))
            if name == "require":
                self.f.imports.append(ImportFact(module=args.strip("()\"' []"), line=line(n)))
            elif re.fullmatch(r"\w+[.:]\w+", name):
                left, member = re.split(r"[.:]", name)
                self.ref(f"{self.owner if left == 'self' else left}.{member}", n, True)
            elif re.fullmatch(r"\w+", name):
                self.ref(name, n, True)
        self.visit(n)


WALKERS: dict[str, tuple[Language, type[_Walker]]] = {
    "csharp": (Language(tscs.language()), CSharp),
    "c": (Language(tscpp.language()), Cpp),
    "cpp": (Language(tscpp.language()), Cpp),
    "gdscript": (Language(tsgd.language()), GDScript),
    "lua": (Language(tslua.language()), Lua),
}


def blank_macros(text: str) -> str:
    """Tapa las macros de Unreal sin mover ni una columna."""
    if "GENERATED" not in text and "_API" not in text:
        return text
    out = list(text)
    for m in UE_CALL.finditer(text):
        depth, i = 0, m.end() - 1
        while i < len(text):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
            if depth == 0:
                break
        for j in range(m.start(), i):
            if out[j] != "\n":
                out[j] = " "
    for m in UE_API.finditer(text):
        out[m.start() : m.end()] = " " * (m.end() - m.start())
    return "".join(out)


class LightAnalyzer:
    info = AnalyzerInfo(
        name="tree-sitter-ligero",
        version="2",
        languages=tuple(WALKERS),
        support="light",
        requires=("tree-sitter-c-sharp", "tree-sitter-cpp", "tree-sitter-gdscript", "tree-sitter-lua"),
        extracts=("clases y funciones", "campos con su valor inicial", "herencia", "usos entre clases", "includes y require"),
        limits="Une clases por su nombre cuando es único en el proyecto. No resuelve sobrecargas, plantillas ni tipos deducidos.",
        confidence="Alta para los símbolos; media para las relaciones.",
        on_error="Recuperación parcial con lista de líneas con error.",
        tests=("tests/test_games.py",),
    )

    def analyze(self, text: str, language: str) -> FileFacts:
        grammar, walker = WALKERS[language]
        facts = FileFacts(language=language, analyzer=self.info.name, support="light")
        source = blank_macros(text) if language in {"c", "cpp"} else text
        root = Parser(grammar).parse(source.encode("utf-8", "replace")).root_node
        w: Any = walker(facts, text)
        getattr(w, "begin", w.visit)(root)
        if root.has_error:
            facts.errors = syntax_errors(root)
        facts.models += sql_tables(text)
        return facts
