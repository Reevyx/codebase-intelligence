"""Preguntas sobre el repositorio respondidas de forma determinista a partir de evidencia indexada."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

from pydantic import BaseModel, Field

from ..models import Claim, Confidence, EdgeKind, Epistemic, Evidence, Section, node_label
from ..storage.db import Store
from .graphs import USAGE, GraphService
from .insight import InsightService, first_line, unknown
from .knowledge import TOPICS


class Answer(BaseModel):
    question: str
    intent: str
    methods: list[str] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    confidence: Confidence = Confidence.HIGH
    mode: str = "determinista"
    target: str | None = None
    synthesis: dict | None = None


def plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def words(identifier: str) -> list[str]:
    """`getUserById` / `get_user_by_id` -> get, user, by, id."""
    spaced = re.sub(r"([a-z0-9])([A-Z])|([A-Z]+)([A-Z][a-z])", lambda m: f"{m[1] or m[3]} {m[2] or m[4]}", identifier)
    return [w for w in re.split(r"[^a-z0-9]+", plain(spaced)) if w]


STOP = set(
    "a al algo and are como con cual cuales cuando de del desde does donde el ella en es esta estan este esto for from funciona "
    "funcion function hace hacia hay how implementa implementada implementado implemented in is la las lo los me my no of on para pero por "
    "proyecto que quien repositorio repository se ser si sin sobre son su sus the this to un una usa used usan what when where which "
    "who why work works y codigo code clase class metodo method archivo file".split()
)

INTENTS: list[tuple[str, str]] = [
    (
        "impact",
        r"\bimpact|que (se )?rompe|se rompe|afecta|would break|what breaks|si (cambio|modifico|elimino|borro)|depende[n]? de\b|depends? on",
    ),
    (
        "callers",
        r"quien(es)? (llama|usa|utiliza|invoca)|(que|cuales) .{0,30}(llaman?|usan?|utilizan?|invocan?) (a |el |la |al )?|who (calls|uses)|which .{0,30}(calls?|uses?)\b|what (calls|uses)|callers?|donde se (usa|llama|utiliza)|where .{0,30}(used|called)",
    ),
    ("callees", r"(a que|que) .{0,20}llama\b|what does .{0,60}call|callees"),
    ("startup", r"arranca|arranque|inicia|startup|starts?\b|entry ?points?|punto[s]? de entrada|que pasa (al|despues)"),
    ("cycles", r"circular|ciclo|cycle"),
    ("tests", r"prueba|tests?\b|cobertura|coverage"),
    ("dependencies", r"dependencia|librer|paquete|dependenc|librar|package"),
    ("environment", r"variable[s]? de entorno|configura|environment|\benv\b|config"),
    ("routes", r"rutas?\b|endpoints?\b|\bapi\b|routes?\b"),
    ("models", r"modelos? de datos|tabla|esquema|schema|data models?|tables?\b"),
    ("architecture", r"arquitectura|architecture|modulo|modules?\b|capas|layers?\b|estructura|interactu"),
    (
        "purpose",
        r"que hace (este|el|todo)|para que sirve|what does (this|the entire|the whole)|proposito|purpose|resumen|overview|de que trata",
    ),
]
NEEDS_TARGET = {"impact", "callers", "callees"}


class QAService:
    def __init__(self, store: Store, graphs: GraphService, insight: InsightService):
        self.store, self.graphs, self.insight = store, graphs, insight

    def answer(self, rid: int, question: str) -> Answer:
        q = plain(question)
        target, others = self.find_target(rid, question)
        route = self.find_route(rid, question)
        intent = next((name for name, rx in INTENTS if re.search(rx, q) and (name not in NEEDS_TARGET or target)), "")
        topic = next((t for t, (keys, _, _) in TOPICS.items() if any(k in q for k in keys)), None)
        if route:
            a = self._route(rid, question, route)
        elif target and intent in NEEDS_TARGET:
            a = getattr(self, f"_{intent}")(rid, question, target)
        elif target and (intent in {"", "purpose"} or f"`{node_label(target)}`" in question):
            a = self._symbol(rid, question, target)
        elif topic and intent not in {"cycles", "tests", "startup", "models"}:
            a = self._topic(rid, question, topic)
        elif intent and intent not in NEEDS_TARGET:
            a = self._general(rid, question, intent)
        else:
            a = self._search(rid, question)
        a.target = a.target or target
        if others:
            a.limitations.append(
                "El nombre coincide con varios símbolos; se eligió el primero. Otros: "
                + ", ".join(f"`{node_label(o)}` ({o[4:].split('::')[0]})" for o in others[:5])
                + "."
            )
        run = self.store.run(rid) or {"meta": {}}
        bad = sum(run["meta"].get("status", {}).get(s, 0) for s in ("failed", "partial"))
        if bad:
            a.limitations.append(f"{bad} archivos no se analizaron por completo y podrían contener información relevante.")
        a.confidence = self._confidence(a)
        return a

    @staticmethod
    def _confidence(a: Answer) -> Confidence:
        claims = [c for s in a.sections for c in s.claims]
        solid = sum(bool(c.evidence) and c.epistemic in {Epistemic.OBSERVED, Epistemic.INFERRED} for c in claims)
        if not claims or not solid:
            return Confidence.LOW
        weak = sum(c.epistemic in {Epistemic.HYPOTHESIS, Epistemic.UNKNOWN} for c in claims)
        return Confidence.MEDIUM if weak * 3 >= len(claims) or a.intent == "búsqueda" else Confidence.HIGH

    # --- localizar de qué se habla ---

    def find_target(self, rid: int, question: str) -> tuple[str | None, list[str]]:
        quoted = re.findall(r"[`\"'«]([\w./$#-]+)(?:\(\))?[`\"'»]", question)
        # sin comillas solo cuentan identificadores inequívocos: con guion bajo, punto, mayúscula interior o paréntesis
        loose = re.findall(
            r"\b([A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+|\w*_\w+|[a-z]+[A-Z]\w*|[A-Z][a-z0-9]+[A-Z]\w*)\b|\b(\w+)\(\)", question
        )
        plain_words = [w for w in re.findall(r"[A-Za-z_]\w{2,}", question) if plain(w) not in STOP and w[0].isupper()]
        g = self.graphs.get(rid)
        for name in [*quoted, *(a or b for a, b in loose), *plain_words]:
            if f"file:{name}" in g.files or name in g.files:
                return f"file:{name}", []
            tail = name.rsplit(".", 1)[-1]
            hits = [
                s
                for s in self.store.symbols(rid, "name=? COLLATE BINARY", tail)
                if s["qualname"] == name or s["qualname"].endswith("." + name)
            ]
            if hits:
                order = {"class": 0, "interface": 0, "function": 1, "method": 2}
                hits.sort(
                    key=lambda s: (
                        g.files[s["path"]].category == "test" if s["path"] in g.files else True,
                        order.get(s["kind"], 3),
                        s["path"],
                    )
                )
                return hits[0]["id"], [h["id"] for h in hits[1:]]
        return None, []

    def find_route(self, rid: int, question: str) -> dict | None:
        paths = re.findall(r"(?<![\w.])/[\w\-/{}:<>\[\]]*", question)
        routes = self.store.records(rid, "route")
        verbs = {v for v in ("GET", "POST", "PUT", "DELETE", "PATCH") if re.search(rf"\b{v}\b", question)}

        def norm(p: str) -> str:
            return re.sub(r"\{[^}]*\}|:\w+|<[^>]*>|\[[^\]]*\]", "*", p).rstrip("/") or "/"

        for p in paths:
            found = [r for r in routes if norm(r["path"]) == norm(p)]
            if found:
                return next((r for r in found if r["method"] in verbs), found[0])
        return None

    # --- respuestas ---

    def _symbol(self, rid: int, question: str, target: str) -> Answer:
        g = self.graphs.get(rid)
        s = g.symbols.get(target)
        node = g.node(target)
        ev = Evidence(path=node["path"], line=node["line"] or 1, end_line=node["end_line"])
        claims = []
        if s:
            claims.append(
                Claim(
                    text=f"`{s['qualname']}` es {KINDS.get(s['kind'], s['kind'])} definida en `{s['path']}`, líneas {s['line']}–{s['end_line']}: `{s['signature']}`",
                    evidence=[ev],
                    symbol=target,
                )
            )
            if s["doc"]:
                claims.append(Claim(text=f"Su documentación dice: {first_line(s['doc'])}", evidence=[ev]))
            for e in g.out.get(target, []):
                if e.kind in {EdgeKind.INHERITS, EdgeKind.IMPLEMENTS}:
                    claims.append(
                        Claim(
                            text=f"{'Hereda de' if e.kind == EdgeKind.INHERITS else 'Implementa'} `{e.detail}`.",
                            evidence=[Evidence(path=e.path, line=e.line)],
                        )
                    )
        else:
            kids = [node_label(c) for c in g.children.get(target, [])]
            claims.append(
                Claim(
                    text=f"`{node['label']}` define {len(kids)} símbolos de primer nivel"
                    + (": " + ", ".join(f"`{k}`" for k in kids[:12]) if kids else "")
                    + ".",
                    evidence=[ev],
                )
            )
        return Answer(
            question=question,
            intent="explicar símbolo",
            target=target,
            methods=["Índice de símbolos", "Grafo de llamadas y referencias"],
            sections=[Section(title="Qué es", claims=claims), self._uses(rid, target, "callees"), self._uses(rid, target, "callers")],
            limitations=[STATIC],
            next_steps=[f"Consulta el impacto de cambiar `{node['label']}`."],
        )

    def _definition(self, rid: int, target: str) -> Section:
        n = self.graphs.get(rid).node(target)
        where = Evidence(path=n["path"], line=n["line"] or 1, end_line=n["end_line"])
        return Section(title="Definición", claims=[Claim(text=f"`{n['label']}` está en `{n['path']}`.", evidence=[where], symbol=target)])

    def _uses(self, rid: int, target: str, direction: str, limit: int = 25) -> Section:
        g = self.graphs.get(rid)
        incoming = direction == "callers"
        data = {}
        claims = []
        ids = (
            self.graphs.expand(g, target)
            if target.startswith("file:") or (g.symbols.get(target, {}).get("kind") in {"class", "interface"})
            else [target]
        )
        inside = set(ids)
        merged: dict[str, list[dict]] = defaultdict(list)
        unresolved = 0
        nodes = {}
        for i in ids:
            c = self.graphs.calls(rid, i, direction)
            unresolved += c["unresolved_total"]
            for item in c["items"]:
                if item["id"] not in inside:
                    merged[item["id"]] += item["sites"]
                    nodes[item["id"]] = item
        for nid, sites in list(merged.items())[:limit]:
            n = nodes[nid]
            where = f" en `{n['path']}`" if n["path"] else " (externo)"
            uses = sorted({(s["path"], s["line"]) for s in sites})
            verb = "Lo usa" if incoming else "Usa"
            claims.append(
                Claim(
                    text=f"{verb} `{n['label']}`{where}" + (f", {len(uses)} veces." if len(uses) > 1 else "."),
                    epistemic=Epistemic(sites[0]["epistemic"]),
                    confidence=Confidence(sites[0]["confidence"]),
                    symbol=nid,
                    evidence=[Evidence(path=p, line=ln) for p, ln in uses[:4]],
                )
            )
        if not claims:
            claims.append(
                unknown(
                    "No se encontraron usos." if incoming else "No se resolvió ninguna llamada saliente.",
                    "Puede invocarse de forma dinámica, por un framework o desde fuera del repositorio." if incoming else "",
                )
            )
        if unresolved:
            text = (
                f"Hay {unresolved} llamadas sin destino conocido cuyo nombre coincide; podrían ser usos adicionales."
                if incoming
                else f"Contiene {unresolved} llamadas cuyo destino no se pudo establecer."
            )
            claims.append(Claim(text=text, epistemic=Epistemic.UNKNOWN, confidence=Confidence.LOW))
        if len(merged) > limit:
            data["omitted"] = len(merged) - limit
        return Section(title="Quién lo usa" if incoming else "Qué usa", claims=claims, data=data)

    def _callers(self, rid: int, question: str, target: str) -> Answer:
        impact = self.graphs.impact(rid, [target])
        indirect = [a for a in impact["affected"] if a["distance"] > 1]
        sections = [self._definition(rid, target), self._uses(rid, target, "callers")]
        if indirect:
            sections.append(
                Section(
                    title="Usos indirectos",
                    claims=[
                        Claim(
                            text=f"`{a['label']}` llega a través de `{a['via']}` (a {a['distance']} pasos).",
                            epistemic=Epistemic.INFERRED,
                            symbol=a["id"],
                            evidence=[Evidence(path=a["edge"]["path"], line=a["edge"]["line"])] if a["edge"] else [],
                        )
                        for a in indirect[:20]
                    ],
                )
            )
        return Answer(
            question=question,
            intent="quién lo usa",
            target=target,
            methods=["Grafo inverso de llamadas", "Alcance transitivo"],
            sections=sections,
            limitations=[STATIC],
        )

    def _callees(self, rid: int, question: str, target: str) -> Answer:
        return Answer(
            question=question,
            intent="qué usa",
            target=target,
            methods=["Grafo de llamadas"],
            sections=[self._uses(rid, target, "callees")],
            limitations=[STATIC],
        )

    def _impact(self, rid: int, question: str, target: str) -> Answer:
        i = self.graphs.impact(rid, [target])
        claims = [
            Claim(
                text=f"`{a['label']}` depende de `{a['via']}`"
                + (" directamente." if a["distance"] == 1 else f" (a {a['distance']} pasos)."),
                epistemic=Epistemic(a["edge"]["epistemic"]) if a["edge"] else Epistemic.INFERRED,
                symbol=a["id"],
                confidence=Confidence(a["edge"]["confidence"]) if a["edge"] else Confidence.MEDIUM,
                evidence=[Evidence(path=a["edge"]["path"], line=a["edge"]["line"])] if a["edge"] else [],
            )
            for a in i["affected"][:30]
        ]
        sections = [
            Section(
                title=f"Código afectado ({len(i['affected'])}, {i['direct']} directos)",
                claims=claims or [unknown("No hay dependientes estáticos conocidos.", "")],
            )
        ]
        if i["routes"]:
            sections.append(
                Section(
                    title="Rutas HTTP afectadas",
                    claims=[
                        Claim(
                            text=f"{r['method']} {r['path']}",
                            epistemic=Epistemic.INFERRED,
                            evidence=[Evidence(path=r["file"], line=r["line"])],
                        )
                        for r in i["routes"][:20]
                    ],
                )
            )
        sections.append(
            Section(
                title="Pruebas relevantes",
                claims=[
                    Claim(
                        text=f"`{t['label']}` en `{t['path']}`",
                        epistemic=Epistemic.INFERRED,
                        symbol=t["id"],
                        evidence=[Evidence(path=t["edge"]["path"], line=t["edge"]["line"])] if t["edge"] else [],
                    )
                    for t in i["tests"][:20]
                ]
                or [
                    Claim(
                        text="Ninguna prueba alcanza este código según el análisis estático.",
                        epistemic=Epistemic.INFERRED,
                        confidence=Confidence.MEDIUM,
                    )
                ],
            )
        )
        if i["possible"]:
            sections.append(
                Section(
                    title="Posibles usos sin confirmar",
                    claims=[
                        Claim(
                            text=f"`{u['text']}`: {u['reason']}",
                            epistemic=Epistemic.HYPOTHESIS,
                            confidence=Confidence.LOW,
                            evidence=[Evidence(path=u["path"], line=u["line"])],
                        )
                        for u in i["possible"][:12]
                    ],
                )
            )
        return Answer(
            question=question,
            intent="impacto de un cambio",
            target=target,
            methods=["Grafo inverso", "Relación con pruebas y rutas"],
            sections=sections,
            limitations=[i["note"]],
            next_steps=["Ejecuta las pruebas relevantes antes y después del cambio."],
        )

    def _route(self, rid: int, question: str, r: dict) -> Answer:
        head = Claim(
            text=f"`{r['method']} {r['path']}` se declara con {r['framework']}"
            + (f" y la atiende `{node_label(r['handler_id'])}`." if r["handler_id"] else "; su manejador no se pudo resolver."),
            evidence=[Evidence(path=r["file"], line=r["line"])],
            symbol=r["handler_id"] or None,
        )
        sections = [Section(title="Declaración", claims=[head])]
        if r["handler_id"]:
            sections.append(self._uses(rid, r["handler_id"], "callees"))
            f = self.graphs.flow(rid, r["handler_id"])
            sections.append(
                Section(
                    title="Hasta dónde llegan los datos",
                    claims=[
                        Claim(
                            text=f"{s['category'].capitalize()}: "
                            + " → ".join(f"`{x}`" for x in [s["hops"][0]["from"]["label"], *(h["to"]["label"] for h in s["hops"])]),
                            epistemic=Epistemic.INFERRED,
                            confidence=Confidence.MEDIUM,
                            evidence=[Evidence(path=h["edge"]["path"], line=h["edge"]["line"]) for h in s["hops"] if h["edge"]],
                        )
                        for s in f["sinks"][:15]
                    ]
                    or [
                        unknown(
                            "No se alcanzó ninguna operación externa reconocida.",
                            f"Quedan {f['unresolved_total']} llamadas sin resolver en el camino.",
                        )
                    ],
                )
            )
        return Answer(
            question=question,
            intent="flujo de una ruta HTTP",
            target=r["handler_id"] or None,
            methods=["Rutas declaradas", "Alcance desde el manejador hasta librerías externas"],
            sections=sections,
            limitations=["Los prefijos añadidos al montar un router en otro archivo no se combinan con la ruta.", STATIC],
        )

    def _topic(self, rid: int, question: str, topic: str) -> Answer:
        _, roots, cats = TOPICS[topic]
        g = self.graphs.get(rid)
        libs = [
            Claim(
                text=f"Importa {r['name']} ({r['category']}) en {r['files']} archivos.",
                evidence=[Evidence(path=e["path"], line=e["line"]) for e in r["evidence"]],
            )
            for r in self.insight.external(rid)
            if r["category"] in cats
        ]
        fan: dict[str, int] = defaultdict(int)
        for e in g.edges:
            if e.kind in USAGE:
                fan[e.dst] += 1
        ranked = []
        for sid, s in g.symbols.items():
            f = g.files.get(s["path"])
            if f is None or f.category != "source" or s["kind"] == "variable":
                continue
            own = words(s["name"])
            score = 3 * sum(any(w == r or (len(r) > 3 and w.startswith(r)) for w in own) for r in roots) + sum(
                r in words(s["path"]) for r in roots
            )
            if score:
                ranked.append((score, fan[sid], sid, s))
        ranked.sort(key=lambda t: (-t[0], -t[1], t[2]))
        names = [
            Claim(
                text=f"`{s['qualname']}` en `{s['path']}`" + (f": {first_line(s['doc'])}" if s["doc"] else f": `{s['signature']}`"),
                symbol=sid,
                epistemic=Epistemic.INFERRED,
                confidence=Confidence.HIGH if sc >= 4 else Confidence.MEDIUM,
                evidence=[Evidence(path=s["path"], line=s["line"], end_line=s["end_line"])],
            )
            for sc, _, sid, s in ranked[:15]
        ]
        extra = []
        if topic == "manejo de errores":
            extra = [
                Section(
                    title="Errores descartados o capturados sin tipo",
                    claims=[
                        Claim(text=f.detail, evidence=f.evidence)
                        for f in self.store.findings(rid)
                        if f.rule in {"swallowed-exception", "bare-except"}
                    ][:12],
                )
            ]
        sections = [
            Section(title="Librerías relacionadas", claims=libs),
            Section(title="Símbolos relacionados por su nombre", claims=names),
            *extra,
        ]
        sections = [s for s in sections if s.claims] or [
            Section(
                title="Resultado",
                claims=[
                    unknown(
                        f"No se encontró evidencia de {topic}.",
                        "Puede existir con otros nombres o estar delegada en infraestructura externa.",
                    )
                ],
            )
        ]
        return Answer(
            question=question,
            intent=f"tema: {topic}",
            methods=["Catálogo de librerías", "Coincidencia de identificadores"],
            sections=sections,
            limitations=["La relación con el tema se deduce de nombres y librerías; conviene confirmar leyendo el código."],
        )

    def _general(self, rid: int, question: str, intent: str) -> Answer:
        i = self.insight
        build = {
            "purpose": lambda: [i.summary(rid), i.purpose(rid), i.architecture(rid)],
            "architecture": lambda: [i.architecture(rid)],
            "startup": lambda: [i.startup_section(rid)],
            "tests": lambda: [i.testing(rid)],
            "dependencies": lambda: [self._deps(rid)],
            "environment": lambda: [self._env(rid)],
            "routes": lambda: [self._routes(rid)],
            "models": lambda: [i.persistence(rid)],
            "cycles": lambda: [self._cycles(rid)],
        }[intent]
        return Answer(question=question, intent=LABEL[intent], methods=["Índice del repositorio", "Manifiestos"], sections=build())

    def _deps(self, rid: int) -> Section:
        claims = [
            Claim(
                text=f"{d['name']} {d['installed'] or d['spec'] or '(sin versión)'} · {d['ecosystem']}, {d['scope']}"
                + (f", importada en {d['used_by']} archivos." if d["used_by"] else "."),
                evidence=[Evidence(path=d["path"], line=d["line"])],
            )
            for d in self.insight.dependencies(rid)[:60]
        ]
        return Section(title="Dependencias declaradas", claims=claims or [unknown("No hay manifiestos con dependencias.", "")])

    def _env(self, rid: int) -> Section:
        claims = [
            Claim(
                text=f"`{v['name']}`: {len(v['reads'])} lecturas en el código"
                + (", declarada en la configuración." if v["declared"] else ", sin declarar en archivos de ejemplo."),
                evidence=[Evidence(**e) for e in [*v["reads"], *v["declared"]][:4]],
            )
            for v in self.insight.environment(rid)
        ]
        return Section(title="Variables de entorno", claims=claims or [unknown("No se detectaron variables de entorno.", "")])

    def _routes(self, rid: int) -> Section:
        claims = [
            Claim(
                text=f"`{r['method']} {r['path']}`" + (f" → `{node_label(r['handler_id'])}`" if r["handler_id"] else ""),
                symbol=r["handler_id"] or None,
                evidence=[Evidence(path=r["file"], line=r["line"])],
            )
            for r in self.store.records(rid, "route")[:80]
        ]
        return Section(title="Rutas HTTP", claims=claims or [unknown("No se detectaron rutas HTTP de los frameworks admitidos.", "")])

    def _cycles(self, rid: int) -> Section:
        claims = [
            Claim(text=" → ".join(f"`{p}`" for p in [*c["path"], c["path"][0]]), evidence=[Evidence(**e) for e in c["evidence"]])
            for c in self.graphs.cycles(rid)[:20]
            if c["path"]
        ]
        return Section(
            title="Dependencias circulares",
            claims=claims
            or [Claim(text="No hay ciclos entre los imports resueltos.", epistemic=Epistemic.INFERRED, confidence=Confidence.MEDIUM)],
        )

    def _search(self, rid: int, question: str) -> Answer:
        """Sin intención reconocida: símbolos cuyos nombres, documentación o ruta comparten términos con la pregunta."""
        terms = {w for w in words(question) if w not in STOP and len(w) > 2}
        g = self.graphs.get(rid)
        bags = {}
        freq: dict[str, int] = defaultdict(int)
        for sid, s in g.symbols.items():
            bag = {w: 3.0 for w in words(s["name"])}
            for w in words(s["path"]):
                bag.setdefault(w, 1.0)
            for w in words(s["doc"]):
                bag.setdefault(w, 1.0)
            bags[sid] = bag
            for w in bag:
                freq[w] += 1
        n = max(len(bags), 1)
        scored = []
        for sid, bag in bags.items():
            score = 0.0
            for t in terms:
                hit = max(
                    (v for w, v in bag.items() if w == t or (len(t) > 4 and (w.startswith(t[:-1]) or (len(w) > 4 and t.startswith(w))))),
                    default=0,
                )
                score += hit / (1 + freq.get(t, 0) / n * 20)
            if score > 0:
                f = g.files.get(g.symbols[sid]["path"])
                scored.append((score * (0.4 if f and f.category == "test" else 1), sid))
        scored.sort(key=lambda t: (-t[0], t[1]))
        claims = [
            Claim(
                text=f"`{g.symbols[sid]['qualname']}` en `{g.symbols[sid]['path']}`"
                + (f": {first_line(g.symbols[sid]['doc'])}" if g.symbols[sid]["doc"] else ""),
                symbol=sid,
                epistemic=Epistemic.HYPOTHESIS,
                confidence=Confidence.MEDIUM if sc >= 3 else Confidence.LOW,
                evidence=[Evidence(path=g.symbols[sid]["path"], line=g.symbols[sid]["line"], end_line=g.symbols[sid]["end_line"])],
            )
            for sc, sid in scored[:12]
        ]
        return Answer(
            question=question,
            intent="búsqueda",
            methods=["Coincidencia de términos con símbolos, documentación y rutas"],
            sections=[
                Section(
                    title="Candidatos",
                    claims=claims
                    or [
                        unknown(
                            "Ningún símbolo coincide con los términos de la pregunta.",
                            "Prueba con un nombre del código o en el idioma en que está escrito.",
                        )
                    ],
                )
            ],
            limitations=["No se reconoció el tipo de pregunta: estos son candidatos por coincidencia de nombres, no una respuesta."],
            next_steps=["Nombra un símbolo entre comillas invertidas, por ejemplo: ¿quién usa `NombreDeClase`?"],
        )


STATIC = "Análisis estático: no incluye llamadas por reflexión, inyección de dependencias ni receptores sin tipo conocido."
KINDS = {
    "class": "una clase",
    "interface": "una interfaz",
    "function": "una función",
    "method": "una operación (método)",
    "type": "una definición de tipo",
    "enum": "una enumeración",
    "variable": "una variable",
}
LABEL = {
    "purpose": "propósito",
    "architecture": "arquitectura",
    "startup": "arranque",
    "tests": "pruebas",
    "dependencies": "dependencias",
    "environment": "configuración",
    "routes": "rutas HTTP",
    "models": "modelos de datos",
    "cycles": "dependencias circulares",
}
