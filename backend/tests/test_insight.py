"""Consultas, preguntas e informe sobre el repositorio de prueba."""

import re

import pytest

B = "backend/app"


def test_cycles(indexed):
    s, _, run = indexed
    c = s.graphs.cycles(run["id"])
    assert [x["members"] for x in c] == [[f"{B}/cycle_a.py", f"{B}/cycle_b.py"]]
    assert {(e["path"], e["line"]) for e in c[0]["evidence"]} == {(f"{B}/cycle_a.py", 1), (f"{B}/cycle_b.py", 1)}


def test_impact_reaches_routes_and_tests(indexed):
    s, _, run = indexed
    i = s.graphs.impact(run["id"], [f"sym:{B}/db.py::Database.query"])
    labels = {a["label"]: a["distance"] for a in i["affected"]}
    assert labels["OrderService.find"] == 1 and labels["read_order"] == 2
    assert [t["label"] for t in i["tests"]] == ["test_find"]
    assert {(r["method"], r["path"]) for r in i["routes"]} == {("GET", "/orders/{order_id}"), ("POST", "/orders")}


def test_flow_from_route_to_database(indexed):
    s, _, run = indexed
    f = s.graphs.flow(run["id"], "sym:web/src/App.tsx::App")
    assert any(x["category"] == "red" and [h["to"]["label"] for h in x["hops"]][-1] == "fetch" for x in f["sinks"])
    f = s.graphs.flow(run["id"], f"sym:{B}/main.py::startup")
    db = next(x for x in f["sinks"] if x["category"] == "persistencia")
    assert db["operation"] == "sqlite3.connect" and db["hops"][0]["from"]["label"] == "startup"


def test_orphans(indexed):
    s, _, run = indexed
    names = {o["label"] for o in s.graphs.orphans(run["id"])}
    assert {"make_slug", "slugify", "load"} <= names and not names & {"startup", "read_order", "page", "render", "App"}


def test_findings(indexed):
    s, _, run = indexed
    by = {}
    for f in s.store.findings(run["id"]):
        by.setdefault(f.rule, []).append(f)
    assert {e.path for e in by["duplicate-function"][0].evidence} == {f"{B}/plugins.py", "tools/slug.py"}
    assert len(by["swallowed-exception"]) == 2 and by["sensitive-file"][0].evidence[0].path == ".env"
    unused = {re.search("«(.+)»", f.title)[1] for f in by["unused-dependency"]}
    assert "leftpad-py" in unused and "react" not in unused and "fastapi" not in unused
    assert all(f.epistemic == "hypothesis" for f in by["unused-dependency"])


def test_every_claim_in_the_report_points_to_a_real_line(indexed):
    s, _, run = indexed
    files = s.graphs.get(run["id"]).files
    sections = s.insight.report(run["id"])
    assert len(sections) == 11
    for c in (c for x in sections for c in x.claims):
        for e in c.evidence:
            assert e.path in files and 1 <= e.line <= max(files[e.path].loc, 1), (c.text, e)
        if c.epistemic == "observed" and not re.match(r"\d+ de \d+ llamadas", c.text):
            assert c.evidence, c.text


@pytest.mark.parametrize(
    ("question", "intent", "expected"),
    [
        ("¿Quién llama a `Database.query`?", "quién lo usa", "OrderService.find"),
        ("Which functions call `render`?", "quién lo usa", "page"),
        ("¿Qué se rompe si cambio OrderService?", "impacto de un cambio", "read_order"),
        ("¿Qué pasa cuando se invoca GET /orders/{id}?", "flujo de una ruta HTTP", "OrderService.find"),
        ("¿Cómo arranca la aplicación?", "arranque", "startup"),
        ("¿Qué hace este repositorio?", "propósito", "Interfaz de la tienda"),
        ("¿Hay dependencias circulares?", "dependencias circulares", "cycle_a.py"),
        ("¿Cómo funciona el manejo de errores?", "tema: manejo de errores", "descarta"),
        ("¿Qué librerías usa el proyecto?", "dependencias", "fastapi 0.110.0"),
        ("¿Qué variables de entorno necesita?", "configuración", "DATABASE_URL"),
        ("What does ApiClient do?", "explicar símbolo", "Cliente HTTP mínimo"),
        ("listado de pedidos orders list", "búsqueda", "OrderList"),
    ],
)
def test_questions(indexed, question, intent, expected):
    s, _, run = indexed
    a = s.qa.answer(run["id"], question)
    assert a.intent == intent
    text = " ".join(c.text for x in a.sections for c in x.claims)
    assert expected in text


def test_unknown_question_does_not_invent(indexed):
    s, _, run = indexed
    a = s.qa.answer(run["id"], "¿Cómo se integra con blockchain cuántica?")
    assert a.confidence == "low" and a.sections[0].claims[0].epistemic == "unknown"


def test_markdown_escapes_repository_html(indexed):
    from codeintel.models import Claim, Section
    from codeintel.services.insight import to_markdown

    _, _, run = indexed
    md = to_markdown("x", run, [Section(title="t", claims=[Claim(text="<img src=x onerror=alert(1)>")])])
    assert "<img" not in md


def test_module_map_attributes_libraries_to_their_own_directory(indexed):
    s, _, run = indexed
    m = {n["id"]: n for n in s.graphs.modules(run["id"])["nodes"]}
    assert m["backend/app"]["external"] == ["persistencia", "servidor web"]
    assert m["web/src"]["external"] == ["interfaz", "pruebas"] and m["tools"]["external"] == []
    assert (m["backend/app"]["layer"], m["backend/app"]["layer_epistemic"]) == ("API", "observed")
    assert m["backend/tests"]["layer"] == "Pruebas"


def test_summary_names_the_entry_point_of_the_main_language_first(indexed):
    s, _, r = indexed
    claim = next(c for c in s.insight.summary(r["id"]).claims if "punto" in c.text and "entrada" in c.text)
    assert claim.text.index(".py`") < claim.text.index(".go`")
    assert claim.epistemic == "inferred"


def test_examples_do_not_describe_the_project(analyze, tmp_path):
    s, _, r = analyze(tmp_path / "r", {
        "pyproject.toml": '[project]\nname = "lib"\ndescription = "La biblioteca"\n',
        "src/lib/__init__.py": "def f():\n    pass\n",
        "examples/a/pyproject.toml": '[project]\nname = "ejemplo"\ndescription = "Un ejemplo"\n[project.scripts]\nejemplo = "a:main"\n',
        "examples/a/a.py": "import redis\n",
    })  # fmt: skip
    texts = [c.text for c in s.insight.purpose(r["id"]).claims + s.insight.summary(r["id"]).claims]
    assert any("La biblioteca" in t for t in texts)
    assert not any("ejemplo" in t.lower() or "redis" in t for t in texts)
