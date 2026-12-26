"""Interpreta la traza de una ejecución y la contrasta con el análisis estático.

La traza la escribe un proceso que comparte espacio con código ajeno: se valida y se trata como un dato, nunca como una orden.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from ..models import EdgeKind, sym_id
from .graphs import RunGraph

OUTCOMES = {"passed", "failed", "error", "skipped", "xfailed", "xpassed", "running"}
INIT = {"__init__", "__new__", "__post_init__"}
RETURNED = "función devuelta por otra o pasada como valor"
PROPERTY, IMPLICIT, UNRELATED = "lectura de una propiedad", "llamada implícita de Python", "sin relación estática"


def clean_trace(text: str, g: RunGraph) -> dict | None:
    """Acepta solo la forma esperada. Lo que no apunta a un archivo del análisis se descarta."""
    try:
        d = json.loads(text)
        codes = [(str(p), str(q)[:500], int(ln)) for p, q, ln in d["codes"]]
        n = len(codes)
        return {
            "finished": d["finished"] is True,
            "codes": codes,
            "edges": [(int(a), int(ln), int(b), max(int(c), 1)) for a, ln, b, c in d["edges"] if -1 <= int(a) < n and 0 <= int(b) < n],
            "lines": {str(p): {int(x) for x in xs} for p, xs in d["lines"].items() if p in g.files},
            "tests": [
                {
                    "id": str(t["id"])[:500],
                    "path": str(t["path"])[:500],
                    "line": max(int(t["line"]), 1),
                    "outcome": t["outcome"] if t["outcome"] in OUTCOMES else "error",
                    "seconds": round(float(t["seconds"]), 4),
                    "detail": str(t["detail"])[:3100],
                }
                for t in d["tests"]
            ],
            "errors": [{"path": str(e["path"])[:500], "detail": str(e["detail"])[:3100]} for e in d["errors"][:200]],
            "by_test": [(int(t), [int(c) for c in cs if 0 <= int(c) < n]) for t, cs in d["by_test"] if 0 <= int(t) < len(d["tests"])],
            "lost": [str(x)[:100] for x in d["lost"][:10]],
        }
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        return None


class _Names:
    """Traduce los nombres del intérprete a los identificadores del análisis."""

    def __init__(self, g: RunGraph):
        self.g = g
        self.by_name: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for sid, s in g.symbols.items():
            if s["kind"] != "variable":
                self.by_name[s["path"], re.sub(r"#\d+", "", s["qualname"])].append({**s, "id": sid})

    def find(self, path: str, qualname: str, line: int, enclosing: bool) -> str | None:
        """Con `enclosing`, una lambda o una función sin símbolo propio se atribuye a la que la contiene."""
        if path not in self.g.files:
            return None
        parts = [p for p in qualname.split(".") if p != "<locals>"]
        while parts:
            if not parts[-1].startswith("<"):
                options = [s for s in self.by_name.get((path, ".".join(parts)), []) if s["line"] <= line <= s["end_line"]]
                if options:
                    return max(options, key=lambda s: s["line"])["id"]
            if not enclosing:
                return None
            parts.pop()
        return f"file:{path}"


def interpret(g: RunGraph, trace: dict, executable: dict, folder: str, unresolved: list[dict]) -> tuple[dict, dict]:
    """(lo que se muestra, el índice para consultar un símbolo)"""
    names = _Names(g)
    src = [names.find(p, q, ln, True) for p, q, ln in trace["codes"]]
    dst = [names.find(p, q, ln, False) for p, q, ln in trace["codes"]]
    dst = [d if d in g.symbols and g.symbols[d]["kind"] in {"function", "method"} else None for d in dst]

    observed: dict[tuple[str, str], list[int]] = {}  # (llamador, destino) -> [línea, veces]
    at_line = set()  # (llamador, destino, línea)
    entered = set()  # llamadas desde bibliotecas, desde pytest o desde el propio intérprete
    for a, line, b, n in trace["edges"]:
        target = dst[b]
        if not target:
            continue
        if a < 0:
            entered.add(target)
        elif caller := src[a]:
            observed.setdefault((caller, target), [line, 0])[1] += n
            at_line.add((caller, target, line))
    ran = {d for d in dst if d}

    coverage: list[dict] = []
    for path, f in g.files.items():
        lines = executable.get(path)
        if f.category != "source" or f.language != "python" or not lines:
            continue
        hit = trace["lines"].get(path, set()) & set(lines)
        coverage.append({"path": path, "lines": len(lines), "hit": len(hit), "missing": ranges(sorted(set(lines) - hit))[:200]})
    coverage.sort(key=lambda c: (c["hit"] / c["lines"], -c["lines"]))

    for t in trace["tests"]:
        full = f"{folder}/{t['path']}" if folder else t["path"]
        t["path"] = full if full in g.files else t["path"] if t["path"] in g.files else ""
    tests = sorted(trace["tests"], key=lambda t: (t["outcome"] not in {"failed", "error", "running"}, -t["seconds"]))
    functions = {
        i
        for i, s in g.symbols.items()
        if s["kind"] in {"function", "method"} and (f := g.files[s["path"]]).category == "source" and f.language == "python"
    }

    ids = sorted({x for pair in observed for x in pair} | ran)
    at = {x: i for i, x in enumerate(ids)}
    by_symbol: dict[int, set[int]] = defaultdict(set)
    for t, cs in trace["by_test"]:
        for c in cs:
            if d := dst[c]:
                by_symbol[at[d]].add(t)
    index = {
        "ids": ids,
        "tests": [{k: t[k] for k in ("id", "path", "line", "outcome")} for t in trace["tests"]],
        "edges": [[at[a], line, at[b], n] for (a, b), (line, n) in observed.items()],
        "ran": sorted(at[x] for x in ran),
        "entered": sorted(at[x] for x in entered),
        "by_symbol": {str(k): sorted(v) for k, v in by_symbol.items()},
    }
    public = {
        "finished": trace["finished"],
        "outcomes": dict(Counter(t["outcome"] for t in trace["tests"])),
        "tests": tests[:500],
        "tests_total": len(tests),
        "errors": trace["errors"],
        "lost": trace["lost"],
        "coverage": coverage,
        "functions": {"total": len(functions), "executed": len(functions & ran)},
        "comparison": compare(g, observed, at_line, ran, trace["lines"], unresolved),
    }
    return public, index


def ranges(lines: list[int]) -> list[list[int]]:
    out: list[list[int]] = []
    for n in lines:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def compare(
    g: RunGraph,
    observed: dict[tuple[str, str], list[int]],
    at_line: set[tuple[str, str, int]],
    ran: set[str],
    lines: dict[str, set[int]],
    unresolved: list[dict],
) -> dict:
    """Contrasta cada llamada deducida por el análisis estático con lo visto al ejecutar.

    confirmed: ocurrió. override: ocurrió, pero en la versión de una subclase. indirect: la línea corrió y el destino también, con otro
    código en medio (un decorador, por ejemplo). opaque: la clase no tiene constructor propio que observar. unseen: la línea corrió y el
    destino no; puede ser un cortocircuito o un error del análisis.
    """
    up: dict[str, set[str]] = defaultdict(set)
    for e in g.edges:
        if e.kind == EdgeKind.INHERITS:
            up[e.src].add(e.dst)

    def ancestors(c: str) -> set[str]:
        seen, todo = {c}, [c]
        while todo:
            for b in up.get(todo.pop(), set()) - seen:
                seen.add(b)
                todo.append(b)
        return seen

    def owner(sid: str) -> str:
        s = g.symbols[sid]
        return sym_id(s["path"], s["parent"]) if s["parent"] else ""

    inits: dict[str, set[str]] = defaultdict(set)
    for sid, s in g.symbols.items():
        if s["name"] in INIT and s["parent"]:
            inits[owner(sid)].add(sid)
    by_caller: dict[str, set[str]] = defaultdict(set)
    for a, b in observed:
        by_caller[a].add(b)
    static: dict[tuple[str, str], list] = defaultdict(list)
    for e in g.edges:
        if e.kind == EdgeKind.CALLS and e.path.endswith(".py") and e.dst in g.symbols:
            static[e.src, e.dst].append(e)

    groups: dict[str, list[dict]] = {k: [] for k in ("confirmed", "override", "indirect", "opaque", "unseen")}
    explained: set[tuple[str, str]] = set()
    not_executed = 0
    for (a, b), sites in static.items():
        s, seen, verdict = g.symbols[b], by_caller.get(a, set()), ""
        # Un decorador pertenece a la función decorada en el análisis, pero lo ejecuta el código que la contiene.
        around = (owner(a) or f"file:{g.symbols[a]['path']}") if a in g.symbols else ""
        outer = {x for x in by_caller.get(around, ()) if any((around, x, e.line) in at_line for e in sites)}
        builders = {x for c in ancestors(b) for x in inits.get(c, ())} if s["kind"] == "class" else set()
        if s["kind"] == "class":
            if found := builders & (seen | outer):
                verdict = "confirmed"
                explained |= {(a, x) for x in found} | {(around, x) for x in found & outer}
        elif b in seen or b in outer:
            verdict = "confirmed"
            explained |= {(a, b)} | ({(around, b)} if b in outer else set())
        if s["kind"] == "method":
            if found := {x for x in seen if x != b and g.symbols[x]["name"] == s["name"] and owner(b) in ancestors(owner(x))}:
                verdict = verdict or "override"
                explained |= {(a, x) for x in found}
        hit = [e for e in sites if e.line in lines.get(e.path, ())]
        if not verdict:
            if not hit:
                not_executed += 1
                continue
            if s["kind"] not in {"function", "method"} and not builders:
                verdict = "opaque"
            else:
                verdict = "indirect" if b in ran or builders & ran else "unseen"
        e = (hit or sites)[0]
        groups[verdict].append({"src": a, "dst": b, "path": e.path, "line": e.line})

    # `@decorador` sin paréntesis es una referencia en el análisis: Python la llama en esa misma línea.
    for e in g.edges:
        if e.kind == EdgeKind.REFERENCES and e.src in g.symbols and e.dst in g.symbols:
            for x in (e.src, owner(e.src) or f"file:{e.path}"):
                if (x, e.dst, e.line) in at_line:
                    explained.add((x, e.dst))

    reasons = {(u["path"], u["line"]): u["reason"] for u in unresolved}
    new: list[dict] = []
    for (a, b), (line, n) in observed.items():
        if (a, b) in explained:
            continue
        path = a[5:] if a.startswith("file:") else g.symbols[a]["path"]
        s = g.symbols[b]
        if any(d.split(".")[-1] in {"property", "cached_property", "setter"} for d in s["decorators"]):
            why = PROPERTY
        elif re.fullmatch(r"__\w+__", s["name"]) and s["name"] not in INIT:
            why = IMPLICIT
        elif s["parent"] and owner(b) in g.symbols and g.symbols[owner(b)]["kind"] in {"function", "method"}:
            why = RETURNED
        else:
            why = reasons.get((path, line), UNRELATED)
        new.append({"src": a, "dst": b, "path": path, "line": line, "count": n, "why": why})
    new.sort(key=lambda x: (x["why"] in {PROPERTY, IMPLICIT}, -x["count"]))

    def rows(items: list[dict], limit: int = 200) -> list[dict]:
        return [{**i, "src": g.node(i["src"]), "dst": g.node(i["dst"])} for i in items[:limit]]

    return {
        "static": len(static),
        "not_executed": not_executed,
        **{k: len(v) for k, v in groups.items()},
        "observed": len(observed),
        "new": len(new),
        "new_reasons": dict(Counter(x["why"] for x in new).most_common(12)),
        "new_items": rows(new),
        "unseen_items": rows(groups["unseen"]),
    }
