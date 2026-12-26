"""Consultas sobre el grafo persistido: vecindarios, jerarquía de llamadas, alcance, impacto y flujos."""

from __future__ import annotations

import threading
from collections import OrderedDict, defaultdict
from collections.abc import Iterator

from ..analyzers.light import LIGHT
from ..graph.algorithms import group_edges, path_to, reach
from ..models import Confidence, Edge, EdgeKind, Epistemic, Evidence, node_label, node_path
from ..storage.db import Store
from .findings import cycles_of
from .knowledge import LAYERS, SINKS, category, ext_name

USAGE = {EdgeKind.CALLS, EdgeKind.REFERENCES, EdgeKind.INHERITS, EdgeKind.IMPLEMENTS}
RANK = {Confidence.HIGH: 0, Confidence.MEDIUM: 1, Confidence.LOW: 2}


class RunGraph:
    def __init__(self, store: Store, rid: int):
        self.edges = store.edges(rid)
        self.symbols = {s["id"]: s for s in store.symbols(rid)}
        self.files = {f.path: f for f in store.files(rid) if f.status != "skipped"}
        self.out: dict[str, list[Edge]] = defaultdict(list)
        self.inc: dict[str, list[Edge]] = defaultdict(list)
        for e in self.edges:
            self.out[e.src].append(e)
            self.inc[e.dst].append(e)
        self.links = [*self._file_links()]
        self.children: dict[str, list[str]] = defaultdict(list)
        for sid, s in self.symbols.items():
            self.children[f"sym:{s['path']}::{s['parent']}" if s["parent"] else f"file:{s['path']}"].append(sid)

    def _file_links(self) -> Iterator[Edge]:
        """Relaciones entre archivos: imports y, donde el lenguaje no los tiene (C#, C++, GDScript, Lua), usos entre clases."""
        for e in self.edges:
            if e.kind == EdgeKind.IMPORTS:
                yield e
            elif e.kind in USAGE and (a := node_path(e.src)) in self.files and self.files[a or ""].language in LIGHT:
                b = node_path(e.dst)
                if b and a != b:
                    yield e.model_copy(update={"src": f"file:{a}", "dst": f"file:{b}"})

    def adj(self, kinds: set[EdgeKind], reverse: bool = False) -> dict[str, set[str]]:
        out: dict[str, set[str]] = defaultdict(set)
        for e in self.edges:
            if e.kind in kinds:
                a, b = (e.dst, e.src) if reverse else (e.src, e.dst)
                out[a].add(b)
        return out

    def node(self, nid: str) -> dict:
        s = self.symbols.get(nid)
        path = node_path(nid)
        kind = s["kind"] if s else "file" if nid.startswith("file:") else "env" if nid.startswith("env:") else "external"
        cat = self.files[path].category if path in self.files else None
        return {
            "id": nid,
            "label": node_label(nid),
            "kind": kind,
            "path": path,
            "line": s["line"] if s else 1 if path else None,
            "end_line": s["end_line"] if s else None,
            "category": cat if path else category(nid),
        }

    def edge_between(self, a: str, b: str, kinds: set[EdgeKind]) -> Edge | None:
        options = [e for e in self.out.get(a, []) if e.dst == b and e.kind in kinds]
        return min(options, key=lambda e: (RANK[e.confidence], e.line)) if options else None


class GraphService:
    def __init__(self, store: Store, cache_size: int = 4):
        self.store, self.size = store, cache_size
        self._cache: OrderedDict[int, RunGraph] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, rid: int) -> RunGraph:
        """Los resultados de un análisis terminado son inmutables, así que se pueden cachear por id."""
        with self._lock:
            if rid not in self._cache:
                self._cache[rid] = RunGraph(self.store, rid)
            self._cache.move_to_end(rid)
            while len(self._cache) > self.size:
                self._cache.popitem(last=False)
            return self._cache[rid]

    # --- vistas ---

    def modules(self, rid: int) -> dict:
        """Mapa de arquitectura: directorios agregados, con la capa que sugiere la evidencia disponible."""
        g = self.get(rid)
        code = [p for p, f in g.files.items() if f.category in {"source", "test"} and f.loc]
        depth = _group_depth(code)
        members: dict[str, list[str]] = defaultdict(list)
        for p in code:
            members[_group(p, depth)].append(p)
        known = set(code)
        # una línea cuenta una vez, aunque en Go importar un paquete enlace con todos sus archivos
        lines = {
            (e.src[5:], e.line, _group(e.dst[5:], depth)): (e.src[5:], e.dst[5:])
            for e in g.links
            if e.dst.startswith("file:") and e.dst[5:] in known
        }
        imports = lines.values()
        weights = group_edges([(a, b) for a, b in imports if a in known and b in known], lambda p: _group(p, depth))
        routes: dict[str, int] = defaultdict(int)
        ext: dict[str, set[str]] = defaultdict(set)
        for e in g.edges:
            src = node_path(e.src) or ""
            if e.kind == EdgeKind.EXPOSES_ROUTE and src:
                routes[_group(src, depth)] += 1
            if e.kind == EdgeKind.IMPORTS and e.dst.startswith("ext:") and src in known and (c := category(e.dst)):
                ext[_group(src, depth)].add(c)
        nodes = []
        for name, paths in sorted(members.items()):
            layer, why, epistemic = _layer(name, paths, g, routes[name], ext[name])
            nodes.append(
                {
                    "id": name,
                    "label": name,
                    "files": len(paths),
                    "loc": sum(g.files[p].loc for p in paths),
                    "symbols": sum(len(g.children.get(f"file:{p}", [])) for p in paths),
                    "routes": routes[name],
                    "external": sorted(ext[name]),
                    "layer": layer,
                    "layer_reason": why,
                    "layer_epistemic": epistemic,
                    "sample": sorted(paths, key=lambda p: -g.files[p].loc)[:8],
                }
            )
        return {"depth": depth, "nodes": nodes, "edges": [{"src": a, "dst": b, "weight": w} for (a, b), w in weights.items()]}

    def module_edges(self, rid: int, src: str, dst: str) -> list[dict]:
        """Imports concretos que justifican una arista del mapa de arquitectura."""
        g = self.get(rid)
        depth = _group_depth([p for p, f in g.files.items() if f.category in {"source", "test"} and f.loc])
        found: dict[tuple[str, int], list[str]] = defaultdict(list)
        verb: dict[tuple[str, int], str] = {}
        for e in g.links:
            if e.dst.startswith("file:"):
                if _group(e.src[5:], depth) == src and _group(e.dst[5:], depth) == dst:
                    found[e.path, e.line].append(e.dst[5:])
                    verb[e.path, e.line] = "importa" if e.kind == EdgeKind.IMPORTS else "usa"
        return [
            {"path": p, "line": ln, "note": f"{verb[p, ln]} {to[0]}" + (f" y {len(to) - 1} más" if len(to) > 1 else "")}
            for (p, ln), to in list(found.items())[:200]
        ]

    def view(
        self,
        rid: int,
        level: str = "file",
        focus: str = "",
        depth: int = 1,
        external: bool = False,
        tests: bool = True,
        scope: str = "",
        limit: int = 150,
    ) -> dict:
        """Subgrafo acotado de archivos o símbolos. Sin foco, conserva los nodos más conectados e informa del recorte."""
        g = self.get(rid)
        kinds = {EdgeKind.IMPORTS} if level == "file" else USAGE
        if focus.startswith("sym:"):
            kinds = USAGE

        def keep(nid: str) -> bool:
            p = node_path(nid)
            if p is None:
                return external and nid.startswith("ext:")
            f = g.files.get(p)
            return f is not None and (tests or f.category != "test") and (not scope or p.startswith(scope) or nid == focus)

        edges = [
            e
            for e in (g.links if level == "file" and not focus.startswith("sym:") else g.edges)
            if (level == "file" or e.kind in kinds) and keep(e.src) and keep(e.dst)
        ]
        if focus:
            both: dict[str, set[str]] = defaultdict(set)
            for e in edges:
                both[e.src].add(e.dst)
                both[e.dst].add(e.src)
            chosen = {focus, *reach(both, [focus], depth, limit)}
            total = len(chosen)
        else:
            degree: dict[str, int] = defaultdict(int)
            for a, b in {(e.src, e.dst) for e in edges}:
                degree[a] += 1
                degree[b] += 1
            if level == "file":
                for p, f in g.files.items():
                    if f.category in {"source", "test"} and f.status != "listed" and keep(f"file:{p}"):
                        degree.setdefault(f"file:{p}", 0)
            total = len(degree)
            chosen = set(sorted(degree, key=lambda n: (-degree[n], n))[:limit])
        merged: dict[tuple[str, str, str], dict] = {}
        for e in edges:
            if e.src in chosen and e.dst in chosen:
                m = merged.setdefault(
                    (e.src, e.dst, e.kind.value),
                    {
                        "src": e.src,
                        "dst": e.dst,
                        "kind": e.kind.value,
                        "epistemic": e.epistemic.value,
                        "confidence": e.confidence.value,
                        "origin": e.origin,
                        "count": 0,
                        "path": e.path,
                        "line": e.line,
                    },
                )
                m["count"] += 1
        return {
            "nodes": [g.node(n) for n in sorted(chosen)],
            "edges": list(merged.values()),
            "total": total,
            "truncated": total > len(chosen) or len(chosen) >= limit,
        }

    def calls(self, rid: int, nid: str, direction: str) -> dict:
        """Un nivel de la jerarquía; la interfaz pide el siguiente al expandir."""
        g = self.get(rid)
        incoming = direction == "callers"
        kinds = {EdgeKind.CALLS, EdgeKind.REFERENCES}
        grouped: dict[str, list[Edge]] = defaultdict(list)
        for e in (g.inc if incoming else g.out).get(nid, []):
            if e.kind in kinds:
                grouped[e.src if incoming else e.dst].append(e)
        items = [
            {
                **g.node(n),
                "sites": [edge_dict(e) for e in sorted(es, key=lambda e: e.line)],
                "has_more": any(e.kind in kinds for e in (g.inc if incoming else g.out).get(n, [])),
            }
            for n, es in grouped.items()
        ]
        items.sort(key=lambda i: (i["kind"] == "external", i["sites"][0]["line"] if not incoming else 0, i["path"] or "", i["label"]))
        s = g.symbols.get(nid)
        unknown = []
        if not incoming and s:
            unknown = self.store.unresolved(rid, "path=? AND scope=? AND kind IN ('call','dynamic')", s["path"], s["qualname"])
        elif incoming and s:
            unknown = self.same_name_unresolved(rid, s["name"])
        return {
            "node": g.node(nid),
            "items": items,
            "unresolved": unknown[:50],
            "unresolved_total": len(unknown),
            "transitive": len(reach(g.adj(kinds, incoming), [nid])),
        }

    def same_name_unresolved(self, rid: int, name: str) -> list[dict]:
        """Llamadas sin destino conocido cuyo último segmento coincide: posibles usos que el análisis no puede confirmar."""
        escaped = name.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        return self.store.unresolved(rid, r"kind='call' AND text LIKE ? ESCAPE '\'", f"%.{escaped}")

    def expand(self, g: RunGraph, nid: str) -> list[str]:
        """El nodo y todo lo que contiene: cambiar una clase o un archivo afecta también a sus miembros."""
        out, stack = [], [nid]
        while stack:
            n = stack.pop()
            out.append(n)
            stack.extend(g.children.get(n, []))
        return out

    def impact(self, rid: int, ids: list[str], limit: int = 400) -> dict:
        g = self.get(rid)
        starts = sorted({m for n in ids for m in self.expand(g, n)})
        kinds = USAGE | {EdgeKind.IMPORTS}
        rev: dict[str, set[str]] = defaultdict(set)
        for e in g.edges:
            # Importar un archivo solo propaga el impacto cuando lo que cambia es el archivo completo
            if e.kind in USAGE or (e.kind == EdgeKind.IMPORTS and e.dst in ids):
                rev[e.dst].add(e.src)
        tree = reach(rev, starts, limit=limit)
        affected: list[dict] = []
        tests: list[dict] = []
        for n, (dist, prev) in sorted(tree.items(), key=lambda kv: (kv[1][0], kv[0])):
            link = g.edge_between(n, prev, kinds)
            node = g.node(n)
            item = {**node, "distance": dist, "via": node_label(prev), "edge": edge_dict(link) if link else None}
            (tests if node["category"] == "test" else affected).append(item)
        start_set = {*starts, *tree}
        routes = [r for r in self.store.records(rid, "route") if r["handler_id"] in start_set]
        names = {g.symbols[n]["name"] for n in starts if n in g.symbols and not g.symbols[n]["name"].startswith("__")}
        maybe = [u for name in sorted(names)[:30] for u in self.same_name_unresolved(rid, name)]
        return {
            "targets": [g.node(n) for n in ids],
            "direct": sum(a["distance"] == 1 for a in affected),
            "affected": affected,
            "tests": tests,
            "routes": routes,
            "possible": maybe[:60],
            "possible_total": len(maybe),
            "truncated": len(tree) >= limit,
            "note": "La ausencia de dependencias estáticas no garantiza que un cambio sea seguro: la reflexión, la inyección "
            "de dependencias, la configuración y los consumidores externos no aparecen aquí.",
        }

    def flow(self, rid: int, start: str, depth: int = 12) -> dict:
        """Caminos de llamada desde un símbolo hasta operaciones externas (datos, red, archivos…)."""
        g = self.get(rid)
        kinds = {EdgeKind.CALLS, EdgeKind.REFERENCES}
        tree = reach(g.adj(kinds), [start], depth)
        steps, seen = [], set()
        for n in tree:
            cat = category(n)
            if cat not in SINKS:
                continue
            for e in g.inc.get(n, []):
                if e.kind != EdgeKind.CALLS or (e.src != start and e.src not in tree) or (e.src, e.detail) in seen:
                    continue
                seen.add((e.src, e.detail))
                nodes = path_to(tree, e.src)
                hops = []
                for a, b in zip(nodes, nodes[1:], strict=False):
                    hop = g.edge_between(a, b, kinds)
                    hops.append({"from": g.node(a), "to": g.node(b), "edge": edge_dict(hop) if hop else None})
                hops.append({"from": g.node(e.src), "to": {**g.node(n), "label": e.detail or ext_name(n)}, "edge": edge_dict(e)})
                steps.append({"category": cat, "operation": e.detail or ext_name(n), "hops": hops})
        gaps = [
            u
            for n in [start, *tree]
            if (s := g.symbols.get(n))
            for u in self.store.unresolved(rid, "path=? AND scope=? AND kind='call'", s["path"], s["qualname"])
        ]
        env = [{**edge_dict(e), "name": e.dst[4:]} for n in [start, *tree] for e in g.out.get(n, []) if e.kind == EdgeKind.READS]
        return {
            "start": g.node(start),
            "reached": len(tree),
            "sinks": sorted(steps, key=lambda s: len(s["hops"]))[:80],
            "env": env,
            "unresolved": gaps[:60],
            "unresolved_total": len(gaps),
        }

    def orphans(self, rid: int) -> list[dict]:
        """Símbolos sin usos conocidos. Son candidatos, no código muerto demostrado."""
        g = self.get(rid)
        used = {e.dst for e in g.edges if e.kind in USAGE | {EdgeKind.EXPOSES_ROUTE, EdgeKind.TESTS} and e.src != e.dst}
        unknown = {u["text"].rsplit(".", 1)[-1] for u in self.store.unresolved(rid, "kind='call'")}
        out = []
        for sid, s in g.symbols.items():
            f = g.files.get(s["path"])
            if (
                s["kind"] not in {"function", "method", "class"}
                or sid in used
                or f is None
                or f.category != "source"
                or f.language not in {"python", "javascript", "typescript", "tsx"}
                or s["decorators"]
                or s["name"].startswith("__")
                or s["name"] in {"constructor", "main", "default", "render"}
                or s["name"] in unknown
            ):
                continue
            if s["kind"] == "class" and any(c in used for c in g.children.get(sid, [])):
                continue
            if s["kind"] == "method" and (s["bases"] or self._parent_has_bases(g, s)):
                continue  # puede sobrescribir un método invocado desde la clase base
            out.append({**g.node(sid), "exported": s["exported"], "lines": s["end_line"] - s["line"] + 1})
        return sorted(out, key=lambda o: (o["exported"], -o["lines"]))

    @staticmethod
    def _parent_has_bases(g: RunGraph, s: dict) -> bool:
        parent = g.symbols.get(f"sym:{s['path']}::{s['parent']}")
        return bool(parent and (parent["bases"] or parent["implements"]))

    def cycles(self, rid: int) -> list[dict]:
        return cycles_of(self.get(rid).edges)

    def hubs(self, rid: int, limit: int = 10) -> list[dict]:
        """Archivos de los que dependen más archivos distintos (sin contar pruebas)."""
        g = self.get(rid)
        fan: dict[str, set[str]] = defaultdict(set)
        proof: dict[str, list[Edge]] = defaultdict(list)
        for e in g.links:
            p = node_path(e.src)
            if e.dst.startswith("file:") and p in g.files and g.files[p].category != "test":
                fan[e.dst].add(e.src)
                proof[e.dst].append(e)
        ranked = sorted(fan.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:limit]
        out = []
        for n, srcs in ranked:
            ev = [edge_dict(e) for e in proof[n][:5]]
            out.append({**g.node(n), "dependents": len(srcs), "evidence": ev})
        return out


def edge_dict(e: Edge) -> dict:
    return {
        "kind": e.kind.value,
        "path": e.path,
        "line": e.line,
        "origin": e.origin,
        "epistemic": e.epistemic.value,
        "confidence": e.confidence.value,
        "detail": e.detail,
    }


def edge_evidence(e: Edge, note: str = "") -> Evidence:
    return Evidence(path=e.path, line=e.line, note=note or e.detail)


def _group(path: str, depth: int) -> str:
    parts = path.split("/")[:-1]
    return "/".join(parts[:depth]) or "(raíz)"


def _group_depth(paths: list[str]) -> int:
    """Menor profundidad que da un mapa legible (al menos 6 grupos), o la última que aún añade grupos."""
    best, previous = 1, 0
    for d in range(1, 8):
        n = len({_group(p, d) for p in paths})
        if n > 60:
            break
        if n > previous:
            best = d
        if n >= 6:
            break
        previous = n
    return best


def _layer(name: str, paths: list[str], g: RunGraph, routes: int, ext: set[str]) -> tuple[str, str, str]:
    if all(g.files[p].category == "test" for p in paths):
        return "Pruebas", "todos sus archivos son pruebas", Epistemic.OBSERVED
    if routes:
        return "API", f"declara {routes} rutas HTTP", Epistemic.OBSERVED
    parts = [p.lower() for p in name.split("/")]
    for layer, words in LAYERS:
        if parts[-1] in words:
            return layer, f"el directorio se llama «{parts[-1]}»", Epistemic.HYPOTHESIS
    if "persistencia" in ext and "interfaz" not in ext:
        return "Datos", "importa librerías de persistencia", Epistemic.INFERRED
    if "interfaz" in ext:
        return "Presentación", "importa librerías de interfaz", Epistemic.INFERRED
    for layer, words in LAYERS:
        if any(p in words for p in parts):
            return layer, "por el nombre de un directorio superior", Epistemic.HYPOTHESIS
    return "Sin clasificar", "no hay evidencia suficiente para asignar una capa", Epistemic.UNKNOWN
