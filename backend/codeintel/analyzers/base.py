"""Contrato de los analizadores y registro. Un analizador es puro: texto -> FileFacts, sin acceso a disco ni red."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Protocol

from ..models import FileFacts, NamedFact

COMPLEXITY_LIMIT = 15


@dataclass(frozen=True)
class AnalyzerInfo:
    """Declaración pública de capacidades; la interfaz la muestra tal cual."""

    name: str
    version: str  # cambiarla invalida la caché de hechos
    languages: tuple[str, ...]
    support: str  # full | syntax
    requires: tuple[str, ...]
    extracts: tuple[str, ...]
    limits: str
    confidence: str
    on_error: str
    tests: tuple[str, ...] = field(default=())


class Analyzer(Protocol):
    info: AnalyzerInfo

    def analyze(self, text: str, language: str) -> FileFacts: ...


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:20]


SQL_TABLE = re.compile(r"\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?[\"'`\[]?([A-Za-z_][\w.]*)", re.I)


def sql_tables(text: str) -> list[NamedFact]:
    return [
        NamedFact(name=m[1], line=text.count("\n", 0, m.start()) + 1, detail="sentencia CREATE TABLE") for m in SQL_TABLE.finditer(text)
    ]


class Registry:
    def __init__(self) -> None:
        self._by_lang: dict[str, Analyzer] = {}
        self.analyzers: list[Analyzer] = []

    def register(self, analyzer: Analyzer) -> None:
        self.analyzers.append(analyzer)
        for lang in analyzer.info.languages:
            self._by_lang[lang] = analyzer

    def get(self, language: str) -> Analyzer | None:
        return self._by_lang.get(language)
