"""Lo que el análisis está haciendo, contado paso a paso para la pantalla de espera.

Solo se anota trabajo real: el archivo que se acaba de leer y lo que se encontró en él. Vive en memoria y no se guarda.
"""

from __future__ import annotations

from collections import deque
from typing import Any

from ..models import FileFacts, FileRecord

STEPS = (
    "Buscando los archivos",
    "Leyendo los archivos",
    "Reconociendo de qué está hecho",
    "Uniendo las piezas",
    "Buscando problemas",
    "Guardando el resultado",
)
LINES = 9
LANGUAGES = {
    "csharp": "C#", "cpp": "C++", "c": "C", "gdscript": "GDScript", "javascript": "JavaScript", "typescript": "TypeScript", "tsx": "TypeScript", "python": "Python", "go": "Go", "java": "Java",
    "rust": "Rust", "lua": "Lua", "html": "HTML", "css": "CSS", "scss": "CSS", "sql": "SQL", "json": "JSON", "yaml": "YAML", "toml": "TOML", "markdown": "documentación", "xml": "XML",
}  # fmt: skip


def count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# fichas que el motor pone junto a cada archivo: se leen, pero en la lista taparían a los que importan
COMPANIONS = (".meta", ".import", ".uid")


class Activity:
    def __init__(self) -> None:
        self.now = -1
        self.done = 0  # archivos leídos, al momento: en la base solo se anota cada cierto tiempo
        self.notes = [""] * len(STEPS)
        self.lines: deque[dict[str, str]] = deque(maxlen=LINES)

    def step(self, name: str) -> str:
        """Empieza un paso y da por hechos los anteriores."""
        self.now = STEPS.index(name)
        self.lines.clear()
        return name

    def note(self, text: str) -> None:
        """Resultado del paso en curso, en una frase corta."""
        self.notes[self.now] = text

    def line(self, text: str, detail: str = "") -> None:
        self.lines.append({"text": text, "detail": detail})

    def read(self, rec: FileRecord, facts: FileFacts | None, scene: dict[str, Any] | None) -> None:
        self.done += 1
        if not rec.path.endswith(COMPANIONS):
            self.line(rec.path, found(rec, facts, scene))

    def snapshot(self) -> dict[str, Any]:
        state = ["done" if i < self.now else "now" if i == self.now else "next" for i in range(len(STEPS))]
        return {
            "steps": [{"name": n, "note": t, "state": s} for n, t, s in zip(STEPS, self.notes, state, strict=True)],
            "lines": list(self.lines),
            "done": self.done,
        }


def found(rec: FileRecord, facts: FileFacts | None, scene: dict[str, Any] | None) -> str:
    if rec.status == "failed":
        return "no se pudo leer"
    if rec.category in {"binary", "generated"}:
        return "generado por un programa, se salta" if rec.category == "generated" else "no es texto, se salta"
    if scene:
        return f"{'prefabricado' if scene['prefab'] else 'escena'}, {count(scene['total'], 'objeto', 'objetos')}"
    name = LANGUAGES.get(rec.language or "", "")
    if facts:
        kinds = [str(s.kind.value) for s in facts.symbols]
        functions, classes = sum(k in {"function", "method"} for k in kinds), kinds.count("class")
        parts = [count(functions, "función", "funciones")] * bool(functions) + [count(classes, "clase", "clases")] * bool(classes)
        return ", ".join([*([name] if name else []), *(parts or [count(rec.loc, "línea", "líneas")])])
    return ", ".join([*([name] if name else []), *([count(rec.loc, "línea", "líneas")] if rec.loc else [])])
