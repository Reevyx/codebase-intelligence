"""Indexado sintáctico básico para Rust y C#: símbolos e imports literales. Sin grafo de llamadas."""

from __future__ import annotations

import re
from dataclasses import dataclass

import tree_sitter_c_sharp as tscs
import tree_sitter_rust as tsrust
from tree_sitter import Language, Node, Parser

from ..models import FileFacts, ImportFact, NamedFact, SymbolFact, SymbolKind
from .base import AnalyzerInfo, digest, sql_tables
from .javascript import line, syntax_errors, txt

K = SymbolKind


@dataclass(frozen=True)
class Spec:
    language: Language
    symbols: dict[str, SymbolKind]
    imports: dict[str, str]  # tipo de nodo -> regex con el módulo en el grupo 1


SPECS = {
    "rust": Spec(
        Language(tsrust.language()),
        {"function_item": K.FUNCTION, "struct_item": K.CLASS, "enum_item": K.ENUM, "trait_item": K.INTERFACE, "type_item": K.TYPE},
        {"use_declaration": r"use\s+([^;{]+)"},
    ),
    "csharp": Spec(
        Language(tscs.language()),
        {
            "class_declaration": K.CLASS,
            "interface_declaration": K.INTERFACE,
            "enum_declaration": K.ENUM,
            "struct_declaration": K.CLASS,
            "record_declaration": K.CLASS,
            "method_declaration": K.METHOD,
            "constructor_declaration": K.METHOD,
        },
        {"using_directive": r"using\s+(?:static\s+)?([\w.]+)"},
    ),
}


class GenericAnalyzer:
    info = AnalyzerInfo(
        name="tree-sitter-basico",
        version="2",
        languages=tuple(SPECS),
        support="syntax",
        requires=("tree-sitter-rust", "tree-sitter-c-sharp"),
        extracts=("símbolos", "imports literales"),
        limits="Solo sintaxis. No resuelve imports entre archivos ni construye llamadas, herencia o rutas.",
        confidence="Alta para la existencia y posición de los símbolos.",
        on_error="Recuperación parcial con lista de líneas con error.",
        tests=("tests/test_generic_analyzer.py",),
    )

    def analyze(self, text: str, language: str) -> FileFacts:
        spec = SPECS[language]
        facts = FileFacts(language=language, analyzer=self.info.name, support="syntax")
        root = Parser(spec.language).parse(text.encode("utf-8", "replace")).root_node
        seen: dict[str, int] = {}
        stack: list[tuple[Node, str]] = [(root, "")]
        while stack:
            n, owner = stack.pop()
            if pattern := spec.imports.get(n.type):
                if m := re.search(pattern, txt(n)):
                    facts.imports.append(ImportFact(module=m[1].strip().removesuffix("::"), line=line(n)))
                continue
            if n.type == "impl_item":
                owner = re.sub(r"<.*", "", txt(n.child_by_field_name("type")))
            elif (kind := spec.symbols.get(n.type)) and (name := txt(n.child_by_field_name("name"))):
                if kind is K.FUNCTION and owner:
                    kind = K.METHOD
                base = f"{owner}.{name}" if owner else name
                seen[base] = seen.get(base, 0) + 1
                qual = base if seen[base] == 1 else f"{base}#{seen[base]}"
                body = n.child_by_field_name("body")
                head = text.encode("utf-8", "replace")[n.start_byte : body.start_byte if body else n.end_byte]
                facts.symbols.append(
                    SymbolFact(
                        name=name,
                        qualname=qual,
                        kind=kind,
                        line=line(n),
                        end_line=n.end_point[0] + 1,
                        parent=owner or None,
                        signature=re.sub(r"\s+", " ", head.decode("utf-8", "replace")).strip()[:300],
                        body_hash=digest(re.sub(r"\s+", " ", txt(n))),
                        exported=b"public" in head or head.startswith(b"pub"),
                    )
                )
                if name in {"main", "Main"}:
                    facts.entrypoints.append(NamedFact(name=qual, line=line(n), detail="función main"))
                owner = qual
            stack.extend((c, owner) for c in reversed(n.named_children))
        if root.has_error:
            facts.errors = syntax_errors(root)
        facts.models += sql_tables(text)
        return facts
