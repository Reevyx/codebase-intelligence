"""Exactitud del grafo sobre un repositorio con respuestas conocidas."""

from conftest import edges

B, W = "backend/app", "web/src"

# Todas las llamadas internas del repositorio de prueba, anotadas a mano.
EXPECTED_CALLS = {
    (f"file:{B}/main.py", f"sym:{B}/main.py::startup"),
    (f"file:{B}/main.py", f"sym:{B}/db.py::Database"),
    (f"file:{B}/main.py", f"sym:{B}/db.py::Database.__init__"),
    (f"sym:{B}/main.py::startup", f"sym:{B}/db.py::Database.connect"),
    (f"sym:{B}/main.py::startup", f"sym:{B}/main.py::configure"),
    (f"sym:{B}/api/orders.py::read_order", f"sym:{B}/services/orders.py::OrderService"),
    (f"sym:{B}/api/orders.py::read_order", f"sym:{B}/services/orders.py::OrderService.__init__"),
    (f"sym:{B}/api/orders.py::read_order", f"sym:{B}/services/orders.py::OrderService.find"),
    (f"sym:{B}/api/orders.py::create_order", f"sym:{B}/services/orders.py::OrderService"),
    (f"sym:{B}/api/orders.py::create_order", f"sym:{B}/services/orders.py::OrderService.__init__"),
    (f"sym:{B}/api/orders.py::create_order", f"sym:{B}/services/orders.py::OrderService.create"),
    (f"sym:{B}/services/orders.py::OrderService.find", f"sym:{B}/services/base.py::BaseService.log"),
    (f"sym:{B}/services/orders.py::OrderService.find", f"sym:{B}/db.py::Database.query"),
    (f"sym:{B}/services/orders.py::OrderService.create", f"sym:{B}/services/orders.py::OrderService.validate"),
    (f"sym:{B}/services/orders.py::OrderService.create", f"sym:{B}/db.py::Database.query"),
    (f"sym:{B}/db.py::get_db", f"sym:{B}/db.py::Database"),
    (f"sym:{B}/db.py::get_db", f"sym:{B}/db.py::Database.__init__"),
    (f"sym:{B}/cycle_a.py::ping", f"sym:{B}/cycle_b.py::pong"),
    (f"sym:{B}/cycle_b.py::pong", f"sym:{B}/cycle_a.py::ping"),
    ("sym:backend/tests/test_orders.py::test_find", f"sym:{B}/services/orders.py::OrderService"),
    ("sym:backend/tests/test_orders.py::test_find", f"sym:{B}/services/orders.py::OrderService.__init__"),
    ("sym:backend/tests/test_orders.py::test_find", f"sym:{B}/services/orders.py::OrderService.find"),
    ("sym:backend/tests/test_orders.py::test_find", f"sym:{B}/db.py::Database"),
    ("sym:backend/tests/test_orders.py::test_find", f"sym:{B}/db.py::Database.__init__"),
    (f"file:{W}/main.tsx", f"sym:{W}/App.tsx::App"),
    (f"sym:{W}/App.tsx::App", f"sym:{W}/api/client.ts::fetchOrders"),
    (f"sym:{W}/App.tsx::App", f"sym:{W}/api/client.ts::ApiClient"),
    (f"sym:{W}/App.tsx::App", f"sym:{W}/api/client.ts::ApiClient.constructor"),
    (f"sym:{W}/App.tsx::App", f"sym:{W}/api/client.ts::ApiClient.get"),
    (f"sym:{W}/App.tsx::App", f"sym:{W}/components/OrderList.tsx::OrderList"),
    (f"sym:{W}/api/client.ts::ApiClient.get", f"sym:{W}/api/client.ts::ApiClient.parse"),
    (f"file:{W}/api/client.ts", f"sym:{W}/api/client.ts::ApiClient"),
    (f"file:{W}/api/client.ts", f"sym:{W}/api/client.ts::ApiClient.constructor"),
    (f"sym:{W}/api/client.ts::fetchOrders", f"sym:{W}/api/client.ts::ApiClient.get"),
    (f"file:{W}/App.test.tsx", f"sym:{W}/api/client.ts::fetchOrders"),
    ("sym:web/server.js::GET /health", "sym:web/render.js::render"),
    ("sym:web/server.js::page", "sym:web/render.js::render"),
}


def test_internal_calls_match_hand_annotated_truth(indexed):
    s, _, run = indexed
    found = {e for e in edges(s, run, "CALLS") if not e[1].startswith("ext:")}
    assert found - EXPECTED_CALLS == set(), "aristas inventadas"
    assert EXPECTED_CALLS - found == set(), "aristas perdidas"


def test_file_imports(indexed):
    s, _, run = indexed
    found = {(a[5:], b[5:]) for a, b in edges(s, run, "IMPORTS") if b.startswith("file:")}
    assert found == {
        (f"{B}/main.py", f"{B}/api/orders.py"),
        (f"{B}/main.py", f"{B}/db.py"),
        (f"{B}/api/orders.py", f"{B}/db.py"),
        (f"{B}/api/orders.py", f"{B}/services/__init__.py"),
        (f"{B}/services/__init__.py", f"{B}/services/orders.py"),
        (f"{B}/services/orders.py", f"{B}/db.py"),
        (f"{B}/services/orders.py", f"{B}/services/base.py"),
        (f"{B}/cycle_a.py", f"{B}/cycle_b.py"),
        (f"{B}/cycle_b.py", f"{B}/cycle_a.py"),
        (f"{B}/plugins.py", f"{B}/db.py"),
        ("backend/tests/test_orders.py", f"{B}/db.py"),
        ("backend/tests/test_orders.py", f"{B}/services/orders.py"),
        (f"{W}/main.tsx", f"{W}/App.tsx"),
        (f"{W}/App.tsx", f"{W}/api/index.ts"),
        (f"{W}/App.tsx", f"{W}/components/OrderList.tsx"),
        (f"{W}/App.tsx", f"{W}/api/types.ts"),
        (f"{W}/api/index.ts", f"{W}/api/client.ts"),
        (f"{W}/api/index.ts", f"{W}/api/types.ts"),
        (f"{W}/api/client.ts", f"{W}/api/types.ts"),
        (f"{W}/components/OrderList.tsx", f"{W}/api/types.ts"),
        (f"{W}/App.test.tsx", f"{W}/api/index.ts"),
        ("web/server.js", "web/render.js"),
    }


def test_every_edge_has_valid_origin_and_location(indexed):
    s, _, run = indexed
    g = s.graphs.get(run["id"])
    for e in g.edges:
        assert e.origin and e.path in g.files and 1 <= e.line <= g.files[e.path].loc
        for n in (e.src, e.dst):
            assert n in g.symbols or n.startswith(("ext:", "env:")) or n[5:] in g.files, n


def test_dynamic_constructs_are_reported_not_guessed(indexed):
    s, _, run = indexed
    dynamic = {(u["path"], u["text"]) for u in s.store.unresolved(run["id"], "kind='dynamic'")}
    assert (f"{B}/plugins.py", "importlib.import_module") in dynamic
    assert (f"{B}/plugins.py", "getattr(...)()") in dynamic
    assert ("web/server.js", "handlers[req.query.name]") in dynamic
    calls = {(u["text"], u["reason"]) for u in s.store.unresolved(run["id"], "path=? AND kind='call'", f"{B}/plugins.py")}
    assert ("handler", "el destino llega como parámetro") in calls


def test_epistemic_labels(indexed):
    s, _, run = indexed
    by = {(e.src, e.dst): e for e in s.store.edges(run["id"], "kind='CALLS'")}
    direct = by[f"sym:{B}/main.py::startup", f"sym:{B}/main.py::configure"]
    typed = by[f"sym:{B}/services/orders.py::OrderService.find", f"sym:{B}/db.py::Database.query"]
    assert (direct.epistemic, direct.confidence) == ("observed", "high")
    assert (typed.epistemic, typed.confidence) == ("inferred", "medium")


def test_heritage_and_external(indexed):
    s, _, run = indexed
    assert edges(s, run, "INHERITS") >= {(f"sym:{B}/services/orders.py::OrderService", f"sym:{B}/services/base.py::BaseService")}
    assert edges(s, run, "IMPLEMENTS") == {(f"sym:{W}/api/client.ts::ApiClient", f"sym:{W}/api/client.ts::Transport")}
    assert (f"sym:{B}/db.py::Database.connect", "ext:stdlib:sqlite3") in edges(s, run, "CALLS")
    assert (f"sym:{W}/api/client.ts::ApiClient.get", "ext:web:fetch") in edges(s, run, "CALLS")


def test_shadowed_name_is_not_linked(analyze, tmp_path):
    s, _, run = analyze(
        tmp_path / "r", {"a.py": "def helper(): pass\ndef f(helper):\n    helper()\ndef g():\n    helper = 1\n    helper()\n"}
    )
    assert edges(s, run, "CALLS") == set()
    assert len(s.store.unresolved(run["id"], "kind='call'")) == 2


def test_ambiguous_type_is_not_linked(analyze, tmp_path):
    code = "class A:\n    def go(self): pass\nclass B:\n    def go(self): pass\ndef f(c):\n    x = A()\n    if c:\n        x = B()\n    x.go()\n"
    s, _, run = analyze(tmp_path / "r", {"a.py": code})
    assert not any(d.endswith(".go") for _, d in edges(s, run, "CALLS"))


def test_monorepo_package_and_ts_js_extension(analyze, tmp_path):
    s, _, run = analyze(
        tmp_path / "r",
        {
            "packages/core/package.json": '{"name": "@acme/core", "main": "dist/index.js"}',
            "packages/core/src/index.ts": "export function start() {}\n",
            "packages/app/package.json": '{"name": "@acme/app", "dependencies": {"@acme/core": "1.0.0"}}',
            "packages/app/a.ts": 'import { start } from "@acme/core";\nimport { b } from "./b.js";\nstart(); b();\n',
            "packages/app/b.ts": "export const b = () => 1;\n",
        },
    )
    assert edges(s, run, "CALLS") == {
        ("file:packages/app/a.ts", "sym:packages/core/src/index.ts::start"),
        ("file:packages/app/a.ts", "sym:packages/app/b.ts::b"),
    }
    assert [d.public for d in s.store.dependencies(run["id"])] == [False], "un paquete interno nunca se consulta fuera"


def test_circular_reexports_terminate(analyze, tmp_path):
    s, _, run = analyze(
        tmp_path / "r", {"a.ts": 'export * from "./b";\n', "b.ts": 'export * from "./a";\n', "c.ts": 'import { x } from "./a";\nx();\n'}
    )
    assert edges(s, run, "CALLS") == set()


def test_defaults_decorators_and_annotated_belong_to_the_function(analyze, tmp_path):
    """Regresión: `Depends(get_db)` se atribuía al archivo y el impacto no llegaba a la función."""
    code = (
        "from typing import Annotated\nfrom fastapi import Depends\ndef dep(): ...\ndef deco(f): return f\n"
        "def a(x=Depends(dep)): ...\ndef b(x: Annotated[int, Depends(dep)]): ...\n@deco\ndef c(): ...\n"
    )
    s, _, run = analyze(tmp_path / "r", {"m.py": code})
    assert edges(s, run, "REFERENCES") == {
        ("sym:m.py::a", "sym:m.py::dep"),
        ("sym:m.py::b", "sym:m.py::dep"),
        ("sym:m.py::c", "sym:m.py::deco"),
    }
