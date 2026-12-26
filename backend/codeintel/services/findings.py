"""Diagnósticos estáticos con evidencia. Los candidatos no verificables se etiquetan como hipótesis."""

from __future__ import annotations

from collections import defaultdict

from ..graph.algorithms import shortest_cycle, strongly_connected
from ..graph.linker import LinkResult, norm_pypi
from ..ingestion.manifests import ManifestData
from ..models import EdgeKind, Epistemic, Evidence, FileFacts, FileRecord, Finding, SymbolKind, node_path

TITLES = {
    "complex-function": "Función con complejidad alta",
    "mutable-default": "Argumento por defecto mutable",
    "dynamic-code": "Ejecución de código dinámico",
    "unsafe-yaml": "Carga de YAML insegura",
    "sql-format": "SQL construido con cadenas",
    "shell-true": "Orden ejecutada a través del shell",
    "shell-exec": "Orden ejecutada a través del shell",
    "swallowed-exception": "Excepción descartada en silencio",
    "bare-except": "Captura de excepciones sin tipo",
    "inner-html": "HTML insertado sin escapar",
}
SEVERITY = {"high": 0, "medium": 1, "low": 2, "info": 3}


def build_findings(
    files: list[FileRecord], facts: dict[str, FileFacts], link: LinkResult, manifests: ManifestData, secrets: list[tuple[str, str, int]]
) -> list[Finding]:
    out: list[Finding] = []
    category = {f.path: f.category for f in files}
    for path, kind, ln in secrets:
        test = category.get(path) == "test"
        out.append(
            Finding(
                rule="secret",
                severity="low" if test else "high",
                title=f"Posible {kind} en el código",
                detail="Detectado por patrón. El valor se oculta en toda la aplicación."
                + (" Está en un archivo de prueba: puede ser un dato ficticio." if test else ""),
                epistemic=Epistemic.INFERRED,
                evidence=[Evidence(path=path, line=ln)],
            )
        )
    for f in files:
        if f.category == "sensitive" and f.status != "skipped":
            out.append(
                Finding(
                    rule="sensitive-file",
                    severity="medium",
                    title="Archivo sensible dentro del repositorio",
                    detail="Se identificó por su nombre; no se ha leído su contenido.",
                    evidence=[Evidence(path=f.path)],
                )
            )
        if f.status in {"failed", "partial"}:
            ln = facts[f.path].errors[0].line if f.path in facts and facts[f.path].errors else 1
            out.append(
                Finding(
                    rule="parse-error",
                    severity="medium" if f.status == "failed" else "low",
                    title="Archivo no analizado" if f.status == "failed" else "Archivo analizado parcialmente",
                    detail=f.reason,
                    evidence=[Evidence(path=f.path, line=ln)],
                )
            )
    for path, ff in facts.items():
        for d in ff.diagnostics:
            sev = "low" if category.get(path) == "test" and d.severity != "high" else d.severity
            out.append(
                Finding(
                    rule=d.rule,
                    severity=sev,
                    title=TITLES.get(d.rule, d.rule),
                    detail=d.message,
                    evidence=[Evidence(path=path, line=d.line, end_line=d.end_line)],
                )
            )
    out += _cycles(link)
    out += _duplicates(facts, category)
    out += _dependencies(link, manifests, facts, category)
    return sorted(out, key=lambda x: (SEVERITY[x.severity], x.rule, x.evidence[0].path if x.evidence else ""))


def import_graph(edges) -> tuple[dict[str, set[str]], dict[tuple[str, str], Evidence]]:
    """Grafo archivo -> archivo de imports en ejecución (sin los que son solo de tipos)."""
    adj: dict[str, set[str]] = defaultdict(set)
    proof: dict[tuple[str, str], Evidence] = {}
    for e in edges:
        if e.kind == EdgeKind.IMPORTS and e.dst.startswith("file:") and e.origin != "import solo de tipos":
            a, b = e.src[5:], e.dst[5:]
            adj[a].add(b)
            proof.setdefault((a, b), Evidence(path=e.path, line=e.line, note=f"importa {b}"))
    return adj, proof


def cycles_of(edges) -> list[dict]:
    adj, proof = import_graph(edges)
    out = []
    for comp in strongly_connected(adj):
        path = shortest_cycle(adj, comp)
        steps = [proof[a, b] for a, b in zip(path, [*path[1:], path[0]], strict=True)] if path else []
        out.append({"members": comp, "path": path, "evidence": [s.model_dump() for s in steps]})
    return out


def _cycles(link: LinkResult) -> list[Finding]:
    out = []
    for c in cycles_of(link.edges):
        java = all(m.endswith(".java") for m in c["members"])
        route = " → ".join([*c["path"], c["path"][0]]) if c["path"] else ""
        out.append(
            Finding(
                rule="import-cycle",
                severity="low" if java else "medium" if len(c["members"]) < 6 else "high",
                title=f"Dependencia circular entre {len(c['members'])} archivos",
                detail=route + (". En Java compila y se ejecuta bien: solo indica clases muy acopladas." if java else ""),
                evidence=[Evidence(**e) for e in c["evidence"]],
            )
        )
    return out


def _duplicates(facts: dict[str, FileFacts], category: dict[str, str]) -> list[Finding]:
    groups: dict[str, list[Evidence]] = defaultdict(list)
    for path, f in facts.items():
        if category.get(path) == "test":
            continue
        for s in f.symbols:
            if s.kind in {SymbolKind.FUNCTION, SymbolKind.METHOD} and s.end_line - s.line >= 5 and s.body_hash:
                groups[s.body_hash].append(Evidence(path=path, line=s.line, end_line=s.end_line, note=s.qualname))
    return [
        Finding(
            rule="duplicate-function",
            severity="low",
            title=f"Función duplicada en {len(ev)} lugares",
            detail="Mismos parámetros y cuerpo: " + ", ".join(e.note for e in ev[:6]),
            evidence=ev[:20],
        )
        for ev in groups.values()
        if len(ev) > 1
    ]


def _dependencies(link: LinkResult, manifests: ManifestData, facts: dict[str, FileFacts], category: dict[str, str]) -> list[Finding]:
    out = []
    used: dict[tuple[str, str], Evidence] = {}
    for e in link.edges:
        if e.kind == EdgeKind.IMPORTS and e.dst.startswith(("ext:pypi:", "ext:npm:")) and e.origin != "import solo de tipos":
            _, eco, name = e.dst.split(":", 2)
            path = node_path(e.src) or ""
            if (eco, name) not in used or category.get(path) != "test":
                used[eco, name] = Evidence(path=path, line=e.line, note=f"importa {name}")
    declared = {(d.ecosystem, norm_pypi(d.name) if d.ecosystem == "pypi" else d.name): d for d in manifests.dependencies}
    ecosystems = {eco for eco, _ in declared}
    for (eco, name), ev in sorted(used.items()):
        if eco in ecosystems and (eco, name) not in declared and (eco != "npm" or f"@types/{name}" not in {n for _, n in declared}):
            out.append(
                Finding(
                    rule="undeclared-dependency",
                    severity="medium",
                    title=f"«{name}» se importa pero no está declarada",
                    detail="Puede llegar de forma transitiva, o el paquete puede llamarse distinto que el módulo.",
                    epistemic=Epistemic.HYPOTHESIS,
                    evidence=[ev],
                )
            )
    languages = {f.language for f in facts.values()}
    for (eco, name), d in sorted(declared.items()):
        relevant = (eco == "pypi" and "python" in languages) or (eco == "npm" and languages & {"javascript", "typescript", "tsx"})
        if relevant and d.scope == "runtime" and (eco, name) not in used and not name.startswith("@types/"):
            out.append(
                Finding(
                    rule="unused-dependency",
                    severity="info",
                    title=f"No se encontró ningún import de «{name}»",
                    detail="Candidata a revisión: puede usarse por configuración, como complemento o por línea de órdenes.",
                    epistemic=Epistemic.HYPOTHESIS,
                    evidence=[Evidence(path=d.path, line=d.line)],
                )
            )
    return out
