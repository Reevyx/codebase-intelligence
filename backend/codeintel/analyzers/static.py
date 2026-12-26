"""Base de los analizadores de Go y Java: recorrido con ámbitos y símbolos.

En estos lenguajes todo se declara antes de usarse, así que basta un recorrido en orden. Las rutas de tipo siguen la
gramática de JavaScript con tres formas más: `$x` es un nombre que no es local (campo, paquete o clase), `m(2)` una
llamada con dos argumentos y `f():1` el segundo resultado de una función de Go.
"""

from __future__ import annotations

import re

from tree_sitter import Node

from ..models import CallFact, DiagnosticFact, FileFacts, SymbolFact, SymbolKind
from .base import COMPLEXITY_LIMIT, digest
from .javascript import MAX_TYPE, line, txt, wrap

Names = dict[str, tuple[str, str | None]]


class StaticWalker:
    branches: set[str] = set()
    nested: set[str] = set()  # nodos cuyas ramas cuentan en otra función

    def __init__(self, facts: FileFacts):
        self.f = facts
        self.owner = ""
        self.blocks: list[Names] = []
        self.type_params: list[dict[str, str | None]] = [{}]
        self.seen: dict[str, int] = {}

    # --- recorrido ---

    def walk(self, n: Node) -> None:
        handler = getattr(self, f"on_{n.type}", None)
        if handler is None or not handler(n):
            for c in n.named_children:
                self.walk(c)

    def in_block(self, n: Node) -> bool:
        self.blocks.append({})
        for c in n.named_children:
            self.walk(c)
        self.blocks.pop()
        return True

    def declare(self, name: str, kind: str | None, origin: str = "local") -> None:
        if self.blocks and name and name != "_":
            self.blocks[-1][name] = (origin, kind if kind and len(kind) <= MAX_TYPE else None)

    def local(self, name: str) -> tuple[str, str | None] | None:
        return next((b[name] for b in reversed(self.blocks) if name in b), None)

    # --- símbolos ---

    def symbol(self, n: Node, name: str, kind: SymbolKind, owner: str | None = None, **kw) -> SymbolFact:
        owner = self.owner if owner is None else owner
        base = f"{owner}.{name}" if owner else name
        self.seen[base] = self.seen.get(base, 0) + 1
        body = n.child_by_field_name("body")
        raw = n.text or b""
        head = raw[: body.start_byte - n.start_byte] if body is not None else raw
        fact = SymbolFact(
            name=name,
            qualname=base if self.seen[base] == 1 else f"{base}#{self.seen[base]}",
            kind=kind,
            line=line(n),
            end_line=n.end_point[0] + 1,
            parent=owner or None,
            doc=self.doc(n),
            signature=re.sub(r"\s+", " ", head.decode("utf-8", "replace")).strip()[:300],
            body_hash=digest(re.sub(r"\s+", " ", txt(n))),
            complexity=self.complexity(body) if kind in {SymbolKind.FUNCTION, SymbolKind.METHOD} else 0,
            **kw,
        )
        self.f.symbols.append(fact)
        if fact.complexity > COMPLEXITY_LIMIT:
            self.f.diagnostics.append(
                DiagnosticFact(
                    rule="complex-function",
                    severity="medium",
                    line=fact.line,
                    end_line=fact.end_line,
                    message=f"`{fact.qualname}` tiene complejidad ciclomática {fact.complexity}",
                )
            )
        return fact

    @staticmethod
    def doc(n: Node) -> str:
        while n.parent is not None and n.parent.type in {"type_declaration", "var_declaration", "const_declaration"}:
            n = n.parent
        out: list[str] = []
        top, prev = n.start_point[0], n.prev_named_sibling
        while prev is not None and "comment" in prev.type and prev.end_point[0] >= top - 1:
            out.insert(0, re.sub(r"^\s*(//+|/?\*+/?) ?|\s*\*+/$", "", txt(prev), flags=re.M).strip())
            top, prev = prev.start_point[0], prev.prev_named_sibling
        return "\n".join(out)[:600]

    def complexity(self, body: Node | None) -> int:
        total, stack = 1, [body] if body is not None else []
        while stack:
            n = stack.pop()
            if n.type in self.branches or (n.type == "binary_expression" and txt(n.child_by_field_name("operator")) in {"&&", "||"}):
                total += 1
            stack.extend(c for c in n.named_children if c.type not in self.nested)
        return total

    # --- llamadas ---

    def call(self, n: Node, callee: str, binding: str, hint: str | None = None, member: str = "", kind: str = "call", args=()) -> None:
        self.f.calls.append(
            CallFact(
                callee=callee, line=line(n), scope=self.owner, binding=binding, type_hint=hint, member=member, kind=kind, args=list(args)
            )
        )

    # --- tipos ---

    def param_type(self, name: str) -> tuple[bool, str | None]:
        return next(((True, t[name]) for t in reversed(self.type_params) if name in t), (False, None))

    @staticmethod
    def capped(path: str | None) -> str | None:
        return path if path and len(path) <= MAX_TYPE else None

    wrap = staticmethod(wrap)
