"""Comparación de dos análisis (commits, ramas o el directorio de trabajo) y su impacto."""

from __future__ import annotations

from collections import defaultdict

from ..models import EdgeKind, node_label, sym_id
from ..storage.db import Store
from .graphs import GraphService, RunGraph


class CompareService:
    def __init__(self, store: Store, graphs: GraphService):
        self.store, self.graphs = store, graphs

    def compare(self, base: int, head: int) -> dict:
        a, b = self.graphs.get(base), self.graphs.get(head)
        fa, fb = ({p: f for p, f in g.files.items() if f.sha} for g in (a, b))
        files = [{"path": p, "change": "añadido", "category": fb[p].category} for p in fb.keys() - fa.keys()]
        files += [{"path": p, "change": "eliminado", "category": fa[p].category} for p in fa.keys() - fb.keys()]
        files += [{"path": p, "change": "modificado", "category": fb[p].category} for p in fa.keys() & fb.keys() if fa[p].sha != fb[p].sha]
        touched = {f["path"] for f in files}
        symbols = self._symbols(a, b, touched)
        changed = [s["id"] for s in symbols if s["change"] != "eliminado"]
        removed = [s["id"] for s in symbols if s["change"] == "eliminado"]
        impact = self.graphs.impact(head, changed) if changed else None
        broken = self.graphs.impact(base, removed) if removed else None
        return {
            "files": sorted(files, key=lambda f: f["path"]),
            "symbols": symbols,
            "public": [s for s in symbols if s["exported"] and s["change"] != "cuerpo modificado"],
            "config": [f for f in files if f["category"] == "config"],
            "dependencies": self._records(base, head, "dependency", ("ecosystem", "name", "path"), ("spec", "installed")),
            "models": self._records(base, head, "model", ("path", "name"), ("detail",)),
            "routes": self._records(base, head, "route", ("method", "path", "file"), ("handler",)),
            "relations": self._relations(a, b),
            "impact": impact,
            "removed_impact": broken,
            "note": "Un cambio sin dependientes estáticos no es necesariamente seguro. Los símbolos renombrados aparecen como eliminado y añadido.",
        }

    @staticmethod
    def _symbols(a: RunGraph, b: RunGraph, touched: set[str]) -> list[dict]:
        old = {i: s for i, s in a.symbols.items() if s["path"] in touched}
        new = {i: s for i, s in b.symbols.items() if s["path"] in touched}
        out = []

        def add(s: dict, change: str, before: str = "") -> None:
            out.append(
                {
                    "id": sym_id(s["path"], s["qualname"]),
                    "label": s["qualname"],
                    "kind": s["kind"],
                    "path": s["path"],
                    "line": s["line"],
                    "end_line": s["end_line"],
                    "exported": s["exported"],
                    "change": change,
                    "before": before,
                    "after": s["signature"],
                }
            )

        for i in new.keys() - old.keys():
            add(new[i], "añadido")
        for i in old.keys() - new.keys():
            add(old[i], "eliminado")
        for i in new.keys() & old.keys():
            if old[i]["signature"] != new[i]["signature"]:
                add(new[i], "firma modificada", old[i]["signature"])
            elif old[i]["body_hash"] != new[i]["body_hash"]:
                add(new[i], "cuerpo modificado")
        return sorted(out, key=lambda s: (s["path"], s["line"]))

    @staticmethod
    def _relations(a: RunGraph, b: RunGraph) -> dict:
        def pairs(g: RunGraph) -> dict[tuple[str, str], dict]:
            return {
                (e.src, e.dst): {"src": node_label(e.src), "dst": node_label(e.dst), "path": e.path, "line": e.line}
                for e in g.edges
                if e.kind == EdgeKind.IMPORTS
            }

        pa, pb = pairs(a), pairs(b)
        return {
            "added": sorted((pb[k] for k in pb.keys() - pa.keys()), key=lambda r: (r["path"], r["line"]))[:300],
            "removed": sorted((pa[k] for k in pa.keys() - pb.keys()), key=lambda r: (r["path"], r["line"]))[:300],
        }

    def _records(self, base: int, head: int, kind: str, keys: tuple[str, ...], values: tuple[str, ...]) -> list[dict]:
        def index(rid: int) -> dict[tuple, list[dict]]:
            out: dict[tuple, list[dict]] = defaultdict(list)
            for r in self.store.records(rid, kind):
                out[tuple(r[k] for k in keys)].append(r)
            return out

        a, b, out = index(base), index(head), []
        for k in sorted(a.keys() | b.keys()):
            before = [[r[v] for v in values] for r in a.get(k, [])]
            after = [[r[v] for v in values] for r in b.get(k, [])]
            if before != after:
                row = (b.get(k) or a[k])[0]
                out.append(
                    {
                        **row,
                        "change": "añadido" if not before else "eliminado" if not after else "modificado",
                        "before": " ".join(filter(None, before[0])) if before else "",
                        "after": " ".join(filter(None, after[0])) if after else "",
                    }
                )
        return out
