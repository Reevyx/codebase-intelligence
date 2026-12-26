"""Comprensión del proyecto completo: resumen, puntos de entrada, arranque, pruebas e informe estructurado."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import PurePosixPath

from ..models import Claim, Confidence, EdgeKind, Epistemic, Evidence, Finding, Section, node_label, node_path
from ..storage.db import Store
from .graphs import USAGE, GraphService, edge_dict, edge_evidence
from .knowledge import category, ext_name

SECONDARY_DIRS = {
    "example",
    "examples",
    "sample",
    "samples",
    "demo",
    "demos",
    "doc",
    "docs",
    "test",
    "tests",
    "fixtures",
    "benchmark",
    "benchmarks",
}


def secondary(path: str) -> bool:
    """Ejemplos, documentación y pruebas no representan al proyecto aunque tengan manifiesto o arranque propios."""
    return any(p.lower() in SECONDARY_DIRS for p in path.split("/")[:-1])


ENTRY_RANK = {
    "campo main": 1,
    "ejecutable declarado": 0,
    "comando": 0,
    "bloque if": 2,
    "arranque de servidor": 0,
    "el servidor": 0,
    "montaje": 0,
    "instancia de aplicación": 1,
    "función main": 0,
    "script ejecutable": 3,
}


class InsightService:
    def __init__(self, store: Store, graphs: GraphService):
        self.store, self.graphs = store, graphs

    # --- piezas ---

    def entrypoints(self, rid: int) -> list[dict]:
        g = self.graphs.get(rid)
        out, seen = [], set()
        for e in self.store.records(rid, "entrypoint"):
            f = g.files.get(e["path"])
            if f is None or f.category == "test":
                continue
            target = None
            if e.get("declared") and e["name"] in g.files:
                target = f"file:{e['name']}"
            elif e.get("scope"):
                target = f"sym:{e['path']}::{e['scope']}"
            elif not e.get("declared"):
                target = f"file:{e['path']}"
            key = (e["path"], e["line"], e["name"])
            if key not in seen:
                seen.add(key)
                rank = next((r for k, r in ENTRY_RANK.items() if e["detail"].startswith(k)), 4)
                out.append({**e, "target": target, "rank": rank, "missing": bool(e.get("declared") and target is None)})
        return sorted(out, key=lambda e: (secondary(e["path"]), e["rank"], e["path"].count("/"), e["path"], e["line"]))

    def startup(self, rid: int, limit: int = 4) -> list[dict]:
        """Qué se ejecuta primero en cada punto de entrada, en orden de línea y con dos niveles de profundidad."""
        g = self.graphs.get(rid)
        out, seen = [], set()
        for e in self.entrypoints(rid):
            t = e["target"]
            if t is None or t in seen:
                continue
            seen.add(t)
            steps = []
            for edge in sorted((x for x in g.out.get(t, []) if x.kind == EdgeKind.CALLS), key=lambda x: x.line)[:14]:
                inner = [
                    edge_dict(x) | {"target": g.node(x.dst)}
                    for x in sorted(g.out.get(edge.dst, []), key=lambda x: x.line)
                    if x.kind == EdgeKind.CALLS and x.dst.startswith("sym:")
                ][:6]
                steps.append({**edge_dict(edge), "target": g.node(edge.dst), "then": inner})
            out.append({"entry": e, "steps": steps})
            if len(out) >= limit:
                break
        return out

    def tests(self, rid: int) -> dict:
        g = self.graphs.get(rid)
        files = [p for p, f in g.files.items() if f.category == "test"]
        targets: dict[str, set[str]] = defaultdict(set)
        for e in g.edges:
            if e.kind == EdgeKind.TESTS and (p := node_path(e.dst)):
                targets[p].add(node_path(e.src) or "")
        source = [
            p
            for p, f in g.files.items()
            if f.category == "source"
            and f.status in {"parsed", "partial"}
            and any(g.symbols[c]["kind"] != "variable" for c in g.children.get(f"file:{p}", []))
        ]
        frameworks = sorted({ext_name(e.dst) for e in g.edges if e.kind == EdgeKind.IMPORTS and category(e.dst) == "pruebas"})
        cases = sum(1 for s in g.symbols.values() if s["path"] in set(files) and s["name"].startswith("test"))
        return {
            "files": files,
            "frameworks": frameworks,
            "python_cases": cases,
            "covered": [{"path": p, "tests": sorted(targets[p])} for p in sorted(source) if p in targets],
            "uncovered": sorted((p for p in source if p not in targets), key=lambda p: -g.files[p].loc),
            "note": "Relación estática: indica qué archivos usa alguna prueba, no la cobertura de líneas ejecutadas.",
        }

    def external(self, rid: int, main_only: bool = False) -> list[dict]:
        g = self.graphs.get(rid)
        use: dict[str, list] = defaultdict(list)
        for e in g.edges:
            if main_only and secondary(node_path(e.src) or ""):
                continue
            if e.kind == EdgeKind.IMPORTS and e.dst.startswith("ext:") and g.files.get(node_path(e.src) or "") is not None:
                use[e.dst].append(e)
        rows = [
            {
                "id": n,
                "name": ext_name(n),
                "ecosystem": n.split(":")[1],
                "category": category(n),
                "files": len({e.src for e in es}),
                "evidence": [edge_dict(e) for e in es[:3]],
            }
            for n, es in use.items()
        ]
        return sorted(rows, key=lambda r: (-r["files"], r["name"]))

    def dependencies(self, rid: int) -> list[dict]:
        used = {(r["ecosystem"], r["name"]): r["files"] for r in self.external(rid)}
        return [
            {
                **d.model_dump(),
                "category": category(f"ext:{d.ecosystem}:{d.name.lower()}"),
                "used_by": used.get((d.ecosystem, d.name.lower() if d.ecosystem == "pypi" else d.name), 0),
            }
            for d in self.store.dependencies(rid)
        ]

    def environment(self, rid: int) -> list[dict]:
        out: dict[str, dict] = {}
        for e in self.store.records(rid, "env"):
            out.setdefault(e["name"], {"name": e["name"], "reads": [], "declared": []})["reads"].append(
                Evidence(path=e["path"], line=e["line"])
            )
        for c in self.store.records(rid, "config"):
            if c["kind"] == "env":
                out.setdefault(c["name"], {"name": c["name"], "reads": [], "declared": []})["declared"].append(
                    Evidence(path=c["path"], line=c["line"])
                )
        return [
            {**v, "reads": [x.model_dump() for x in v["reads"]], "declared": [x.model_dump() for x in v["declared"]]}
            for _, v in sorted(out.items())
        ]

    # --- secciones con evidencia ---

    def purpose(self, rid: int) -> Section:
        described = sorted(self.store.records(rid, "description"), key=lambda d: (secondary(d["path"]), d["path"].count("/"), d["path"]))
        described = [d for d in described if not secondary(d["path"])] or described
        claims = [
            Claim(text=f"El manifiesto describe «{d['name']}» así: {d['value']}", evidence=[Evidence(path=d["path"], line=d["line"])])
            for d in described[:5]
        ]
        g = self.graphs.get(rid)
        docs = [d for d in self.store.records(rid, "module_doc") if g.files.get(d["path"]) and g.files[d["path"]].category == "source"]
        entries = {e["path"] for e in self.entrypoints(rid)}
        docs.sort(key=lambda d: (secondary(d["path"]), d["path"] not in entries, d["path"].count("/"), d["path"]))
        claims += [
            Claim(text=f"`{d['path']}` se documenta como: {first_line(d['doc'])}", evidence=[Evidence(path=d["path"])]) for d in docs[:4]
        ]
        routes = self.store.records(rid, "route")
        if routes:
            frameworks = ", ".join(sorted({r["framework"] for r in routes}))
            claims.append(
                Claim(
                    text=f"Expone {len(routes)} rutas HTTP ({frameworks}).",
                    evidence=[Evidence(path=r["file"], line=r["line"], note=f"{r['method']} {r['path']}") for r in routes[:6]],
                )
            )
        cats: dict[str, list] = defaultdict(list)
        for r in self.external(rid, main_only=True):
            if r["category"] and r["category"] != "pruebas":
                cats[r["category"]].append(r)
        for cat, rows in sorted(cats.items(), key=lambda kv: -sum(r["files"] for r in kv[1])):
            names = ", ".join(r["name"] for r in rows[:5])
            claims.append(
                Claim(
                    text=f"Usa capacidades de {cat} mediante {names}.",
                    epistemic=Epistemic.INFERRED,
                    evidence=[Evidence(path=r["evidence"][0]["path"], line=r["evidence"][0]["line"], note=r["name"]) for r in rows[:5]],
                )
            )
        if not any(c.epistemic == Epistemic.OBSERVED for c in claims):
            claims.append(
                unknown(
                    "El propósito declarado no consta: no hay descripción en manifiestos ni documentación de módulo.",
                    "Un README revisado por el equipo o una descripción en el manifiesto lo aclararía.",
                )
            )
        return Section(title="Propósito y capacidades", claims=claims)

    def stack(self, rid: int) -> Section:
        run = self.store.run(rid) or {}
        g = self.graphs.get(rid)
        claims = []
        for row in run["meta"].get("languages", [])[:8]:
            lang = {"typescript": ("typescript", "tsx")}.get(row["language"], (row["language"],))
            top = max((f for f in g.files.values() if f.language in lang and f.category in {"source", "test"}), key=lambda f: f.loc)
            support = {
                "full": "",
                "syntax": " Solo se indexa su sintaxis básica.",
                "none": " No hay analizador: solo se listan los archivos.",
            }
            claims.append(
                Claim(
                    text=f"{row['language']}: {row['files']} archivos y {row['loc']} líneas.{support[row['support']]}",
                    evidence=[Evidence(path=top.path, note="archivo más extenso")],
                )
            )
        for r in [r for r in self.external(rid) if r["ecosystem"] in {"pypi", "npm"}][:12]:
            claims.append(
                Claim(
                    text=f"{r['name']} se importa en {r['files']} archivos" + (f" ({r['category']})." if r["category"] else "."),
                    evidence=[Evidence(path=e["path"], line=e["line"]) for e in r["evidence"]],
                )
            )
        return Section(title="Tecnologías", claims=claims)

    def architecture(self, rid: int) -> Section:
        m = self.graphs.modules(rid)
        claims = []
        for n in sorted(m["nodes"], key=lambda n: -n["loc"])[:20]:
            claims.append(
                Claim(
                    text=f"`{n['id']}`: {n['files']} archivos, {n['loc']} líneas. Capa: {n['layer']} ({n['layer_reason']}).",
                    epistemic=Epistemic(n["layer_epistemic"]),
                    confidence=Confidence.HIGH if n["layer_epistemic"] == "observed" else Confidence.MEDIUM,
                    evidence=[Evidence(path=p) for p in n["sample"][:3]],
                )
            )
        for e in sorted(m["edges"], key=lambda e: -e["weight"])[:12]:
            proof = self.graphs.module_edges(rid, e["src"], e["dst"])[:3]
            claims.append(
                Claim(
                    text=f"`{e['src']}` depende de `{e['dst']}` ({e['weight']} import{'s' if e['weight'] != 1 else ''}).",
                    evidence=[Evidence(**p) for p in proof],
                )
            )
        return Section(title="Arquitectura y responsabilidades", claims=claims, data={"modules": m})

    def startup_section(self, rid: int) -> Section:
        claims = []
        for s in self.startup(rid):
            e = s["entry"]
            claims.append(
                Claim(
                    text=f"Punto de entrada `{e['name']}` en `{e['path']}`: {e['detail']}.",
                    evidence=[Evidence(path=e["path"], line=e["line"])],
                    symbol=e["target"],
                )
            )
            for st in s["steps"]:
                inner = ", ".join(f"`{t['target']['label']}`" for t in st["then"][:4])
                claims.append(
                    Claim(
                        text=f"Después llama a `{st['detail'] or st['target']['label']}`"
                        + (f", que a su vez llama a {inner}." if inner else "."),
                        epistemic=Epistemic(st["epistemic"]),
                        confidence=Confidence(st["confidence"]),
                        symbol=st["target"]["id"],
                        evidence=[Evidence(path=st["path"], line=st["line"])],
                    )
                )
        if not claims:
            claims.append(
                unknown("No se identificó ningún punto de entrada.", "Puede ser una biblioteca, o arrancar desde una herramienta externa.")
            )
        return Section(title="Arranque y flujo de ejecución", claims=claims)

    def critical_paths(self, rid: int) -> Section:
        g = self.graphs.get(rid)
        fan: dict[str, set[str]] = defaultdict(set)
        for e in g.edges:
            src = g.files.get(node_path(e.src) or "")
            if e.kind in USAGE and e.dst.startswith("sym:") and src and src.category != "test" and e.src != e.dst:
                fan[e.dst].add(e.src)
        claims = []
        for n, srcs in sorted(fan.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:8]:
            ev = [edge_evidence(e) for e in g.inc[n] if e.kind in USAGE][:4]
            claims.append(
                Claim(
                    text=f"`{node_label(n)}` ({node_path(n)}) recibe usos desde {len(srcs)} lugares distintos.",
                    symbol=n,
                    evidence=[Evidence(path=node_path(n) or "", line=g.symbols[n]["line"], note="definición"), *ev],
                )
            )
        for r in self.store.records(rid, "route")[:40]:
            if not r["handler_id"]:
                continue
            sinks = self.graphs.flow(rid, r["handler_id"], 8)["sinks"]
            if sinks:
                s = sinks[0]
                chain = " → ".join([s["hops"][0]["from"]["label"], *(h["to"]["label"] for h in s["hops"])])
                claims.append(
                    Claim(
                        text=f"`{r['method']} {r['path']}` alcanza {s['category']}: {chain}",
                        epistemic=Epistemic.INFERRED,
                        evidence=[Evidence(path=h["edge"]["path"], line=h["edge"]["line"]) for h in s["hops"] if h["edge"]],
                        symbol=r["handler_id"],
                    )
                )
            if len(claims) >= 16:
                break
        return Section(title="Rutas de llamada críticas", claims=claims or [unknown("No hay llamadas internas resueltas suficientes.", "")])

    def integrations(self, rid: int) -> Section:
        claims = []
        for r in self.external(rid):
            if r["category"] in {"red", "persistencia", "procesos", "autenticación", "caché", "colas y tareas", "IA"}:
                claims.append(
                    Claim(
                        text=f"{r['name']}: {r['category']}, usado en {r['files']} archivos.",
                        epistemic=Epistemic.INFERRED,
                        evidence=[Evidence(path=e["path"], line=e["line"]) for e in r["evidence"]],
                    )
                )
        for v in self.environment(rid)[:25]:
            claims.append(
                Claim(
                    text=f"Variable de entorno `{v['name']}`"
                    + ("" if v["reads"] else ": declarada, sin lecturas detectadas en el código")
                    + ".",
                    evidence=[Evidence(**e) for e in (v["reads"] or v["declared"])[:3]],
                )
            )
        return Section(
            title="Dependencias externas e integraciones", claims=claims or [unknown("No se detectaron integraciones externas.", "")]
        )

    def persistence(self, rid: int) -> Section:
        claims = [
            Claim(text=f"Modelo o tabla `{m['name']}` ({m['detail']}).", evidence=[Evidence(path=m["path"], line=m["line"])])
            for m in self.store.records(rid, "model")[:40]
        ]
        for r in self.external(rid):
            if r["category"] == "persistencia":
                claims.append(
                    Claim(
                        text=f"El acceso a datos pasa por {r['name']} en {r['files']} archivos.",
                        epistemic=Epistemic.INFERRED,
                        evidence=[Evidence(path=e["path"], line=e["line"]) for e in r["evidence"]],
                    )
                )
        return Section(
            title="Modelos de datos y persistencia",
            claims=claims
            or [
                unknown(
                    "No se detectaron modelos ni librerías de persistencia conocidas.",
                    "Puede haber un almacén propio o una librería fuera del catálogo.",
                )
            ],
        )

    def testing(self, rid: int) -> Section:
        t = self.tests(rid)
        if not t["files"]:
            return Section(
                title="Pruebas y lagunas de verificación",
                claims=[Claim(text="No se encontraron archivos de prueba.", epistemic=Epistemic.INFERRED, confidence=Confidence.MEDIUM)],
            )
        total = len(t["covered"]) + len(t["uncovered"])
        claims = [
            Claim(
                text=f"Hay {len(t['files'])} archivos de prueba" + (f" con {', '.join(t['frameworks'])}" if t["frameworks"] else "") + ".",
                evidence=[Evidence(path=p) for p in t["files"][:5]],
            ),
            Claim(
                text=f"{len(t['covered'])} de {total} archivos con código son usados por alguna prueba. No equivale a cobertura de líneas.",
                epistemic=Epistemic.INFERRED,
                evidence=[Evidence(path=c["path"]) for c in t["covered"][:4]],
            ),
        ]
        if t["uncovered"]:
            claims.append(
                Claim(
                    text="Archivos extensos sin ninguna prueba relacionada: " + ", ".join(f"`{p}`" for p in t["uncovered"][:6]) + ".",
                    epistemic=Epistemic.INFERRED,
                    confidence=Confidence.MEDIUM,
                    evidence=[Evidence(path=p) for p in t["uncovered"][:6]],
                )
            )
        return Section(title="Pruebas y lagunas de verificación", claims=claims)

    def risks(self, rid: int) -> Section:
        by_rule: dict[str, list[Finding]] = defaultdict(list)
        for f in self.store.findings(rid):
            if f.severity in {"high", "medium"}:
                by_rule[f.rule].append(f)
        claims = []
        for items in by_rule.values():
            first = items[0]
            claims.append(
                Claim(
                    text=f"{first.title}"
                    + (f" ({len(items)} casos)" if len(items) > 1 else "")
                    + (f": {first.detail}" if first.detail else ""),
                    epistemic=first.epistemic,
                    evidence=[f.evidence[0] for f in items[:5] if f.evidence],
                )
            )
        for h in self.graphs.hubs(rid, 3):
            if h["dependents"] >= 8:
                claims.append(
                    Claim(
                        text=f"`{h['label']}` concentra dependencias: lo importan {h['dependents']} archivos.",
                        evidence=[Evidence(path=e["path"], line=e["line"]) for e in h["evidence"]],
                    )
                )
        return Section(
            title="Riesgos arquitectónicos",
            claims=claims
            or [
                Claim(
                    text="Las reglas disponibles no encontraron riesgos de severidad media o alta.",
                    epistemic=Epistemic.INFERRED,
                    confidence=Confidence.MEDIUM,
                )
            ],
        )

    def next_steps(self, rid: int) -> Section:
        run = self.store.run(rid) or {}
        meta, out = run["meta"], []
        calls = meta.get("calls", {})
        missing = calls.get("unresolved", 0)
        total = calls.get("outside", 0) + missing + calls.get("resolved", 0) + calls.get("external", 0)
        if missing:
            rows = self.store.unresolved(rid, "kind='call'")
            reasons = Counter(u["reason"].split(":")[0] for u in rows)
            typed = all(u["path"].endswith((".go", ".java")) for u in rows)  # allí los tipos ya están escritos
            out.append(
                Claim(
                    text=f"{missing} de {total} llamadas no tienen destino conocido; el motivo más frecuente es «{reasons.most_common(1)[0][0]}»."
                    + ("" if typed else " Añadir anotaciones de tipo en los puntos centrales aumentaría la precisión."),
                    epistemic=Epistemic.OBSERVED,
                )
            )
        dyn = self.store.unresolved(rid, "kind='dynamic'")
        if dyn:
            out.append(
                Claim(
                    text=f"Revisar a mano {len(dyn)} construcciones dinámicas que el análisis estático no puede seguir.",
                    evidence=[Evidence(path=u["path"], line=u["line"], note=u["text"]) for u in dyn[:5]],
                )
            )
        t = self.tests(rid)
        if t["uncovered"]:
            out.append(
                Claim(
                    text=f"Investigar `{t['uncovered'][0]}`: es el archivo más extenso sin pruebas relacionadas.",
                    epistemic=Epistemic.INFERRED,
                    evidence=[Evidence(path=t["uncovered"][0])],
                )
            )
        return Section(
            title="Próximas investigaciones", claims=out or [Claim(text="Sin lagunas destacadas.", epistemic=Epistemic.INFERRED)]
        )

    def summary(self, rid: int) -> Section:
        run = self.store.run(rid) or {}
        m = run["meta"]
        langs = ", ".join(r["language"] for r in m["languages"][:3]) or "ningún lenguaje de programación reconocido"
        entries = [e for e in self.entrypoints(rid) if not secondary(e["path"])]
        biggest = sorted((f for f in self.graphs.get(rid).files.values() if f.category == "source"), key=lambda f: -f.loc)[:3]
        claims = [
            Claim(
                text=f"Repositorio de {m['files']} entradas y {m['loc']} líneas de código, escrito sobre todo en {langs}.",
                evidence=[Evidence(path=f.path) for f in biggest],
            )
        ]
        if entries:
            # el mejor candidato de cada lenguaje, empezando por el lenguaje con más código
            files = self.graphs.get(rid).files
            order = {r["language"]: i for i, r in enumerate(m["languages"])}
            best: dict[str, dict] = {}
            for e in entries:
                best.setdefault(files[e["path"]].language, e)
            main = sorted(best.items(), key=lambda kv: order.get(kv[0], 99))[:3]
            names = ", ".join(f"`{e['path']}` ({e['detail']})" for _, e in main)
            claims.append(
                Claim(
                    text=(
                        f"Su punto de entrada parece ser {names}."
                        if len(main) == 1
                        else f"Sus puntos de entrada principales parecen ser {names}."
                    ),
                    epistemic=Epistemic.INFERRED,
                    evidence=[Evidence(path=e["path"], line=e["line"]) for _, e in main],
                )
            )
        bad = [f for f in self.graphs.get(rid).files.values() if f.status in {"failed", "partial"}]
        if bad:
            claims.append(
                Claim(
                    text=f"{len(bad)} archivos no se analizaron por completo; las conclusiones sobre ellos son limitadas.",
                    evidence=[Evidence(path=f.path, note=f.reason) for f in bad[:5]],
                )
            )
        return Section(title="Resumen ejecutivo", claims=claims)

    # --- vistas compuestas ---

    def overview(self, rid: int) -> dict:
        run = self.store.run(rid) or {}
        findings = self.store.findings(rid)
        return {
            "run": run,
            "summary": self.summary(rid).claims,
            "purpose": self.purpose(rid).claims,
            "entrypoints": self.entrypoints(rid)[:12],
            "hubs": self.graphs.hubs(rid, 8),
            "cycles": len(self.graphs.cycles(rid)),
            "routes": len(self.store.records(rid, "route")),
            "findings": dict(Counter(f.severity for f in findings)),
            "top_findings": [f for f in findings if f.severity in {"high", "medium"}][:6],
            "tests": {k: len(v) for k, v in self.tests(rid).items() if k in {"files", "covered", "uncovered"}},
        }

    def report(self, rid: int) -> list[Section]:
        return [
            self.summary(rid),
            self.purpose(rid),
            self.stack(rid),
            self.architecture(rid),
            self.startup_section(rid),
            self.critical_paths(rid),
            self.integrations(rid),
            self.persistence(rid),
            self.testing(rid),
            self.risks(rid),
            self.next_steps(rid),
        ]


def unknown(text: str, hint: str) -> Claim:
    return Claim(text=f"{text} {hint}".strip(), epistemic=Epistemic.UNKNOWN, confidence=Confidence.LOW)


def first_line(doc: str) -> str:
    return next((ln.strip() for ln in doc.splitlines() if ln.strip()), "")[:240]


LABELS = {
    Epistemic.OBSERVED: "observado",
    Epistemic.INFERRED: "inferido",
    Epistemic.DYNAMIC: "visto en ejecución",
    Epistemic.HYPOTHESIS: "hipótesis",
    Epistemic.UNKNOWN: "desconocido",
}


def _md(text: str) -> str:
    """El texto procede de un repositorio no confiable: se neutraliza el HTML al exportar."""
    return text.replace("<", "&lt;").replace("\n", " ")


def mermaid(modules: dict) -> str:
    keep = sorted(modules["nodes"], key=lambda n: -n["loc"])[:20]
    ids = {n["id"]: f"m{i}" for i, n in enumerate(keep)}
    lines = ["```mermaid", "flowchart LR"]
    lines += [f'  {ids[n["id"]]}["{PurePosixPath(n["id"]).as_posix().replace(chr(34), "")}<br/>{n["layer"]}"]' for n in keep]
    lines += [f"  {ids[e['src']]} -->|{e['weight']}| {ids[e['dst']]}" for e in modules["edges"] if e["src"] in ids and e["dst"] in ids]
    return "\n".join([*lines, "```"])


def to_markdown(name: str, run: dict, sections: list[Section]) -> str:
    git = run["meta"].get("git") or {}
    out = [
        f"# Informe de {_md(name)}",
        "",
        f"Análisis {run['id']}, terminado el {run['finished_at']} UTC." + (f" Commit `{git['commit'][:12]}`." if git else ""),
        "",
        "Cada afirmación indica cómo se sabe: *observado* en el código, *inferido* estáticamente, *hipótesis* sin verificar o *desconocido*.",
        "",
    ]
    for i, s in enumerate(sections, 1):
        out += [f"## {i}. {s.title}", ""]
        if "modules" in s.data:
            out += [mermaid(s.data["modules"]), ""]
        for c in s.claims:
            refs = ", ".join(f"`{e.path}:{e.line}`" for e in c.evidence)
            out.append(f"- {_md(c.text)} *({LABELS[c.epistemic]})*" + (f" Evidencia: {refs}" if refs else ""))
        out.append("")
    return "\n".join(out)
