"""Rutas de tipo, fixtures de pytest, paquete propio y prefijos de router. Cada caso salió de un fallo medido en código real."""

import pytest
from conftest import edges


def calls(analyze, tmp_path, files):
    s, _, run = analyze(tmp_path / "r", files)
    return edges(s, run, "CALLS"), {(u["text"], u["reason"]) for u in s.store.unresolved(run["id"], "kind='call'")}


MODEL = (
    "class Command:\n    def go(self): pass\n"
    "class Context:\n    parent: 'Context | None'\n    def __init__(self, command: Command):\n        self.command = command\n"
    "        self.late = None\n    def setup(self):\n        self.late = Command()\n"
    "    @property\n    def cmd(self) -> Command: return self.command\n"
    "    def make(self): return Command()\n"
)


@pytest.mark.parametrize(
    "body",
    [
        "def f(ctx: Context):\n    ctx.command.go()\n",
        "def f(ctx: Context):\n    while ctx.parent:\n        ctx = ctx.parent\n    ctx.command.go()\n",
        "def f(ctx: Context):\n    ctx.cmd.go()\n",
        "def f(ctx: Context):\n    ctx.late.go()\n",
        "def f(ctx: Context):\n    ctx.make().go()\n",
        "def f(ctx: Context):\n    c = ctx.make()\n    c.go()\n",
        "def build() -> Command: ...\ndef f():\n    c = build()\n    c.go()\n",
        "import typing as t\ndef f(x):\n    c = t.cast('Command', x)\n    c.go()\n",
        "async def build() -> Command: ...\nasync def f():\n    c = await build()\n    c.go()\n",
        "current: Command = object()\ndef f():\n    current.go()\n",
    ],
)
def test_types_are_followed(analyze, tmp_path, body):
    found, _ = calls(analyze, tmp_path, {"m.py": MODEL, "a.py": "from m import Command, Context\n" + body})
    assert ("sym:a.py::f", "sym:m.py::Command.go") in found


@pytest.mark.parametrize(
    "body",
    [
        "def f(build):\n    build().go()\n",  # parámetro con el mismo nombre que una función
        "async def later() -> Command: ...\ndef f():\n    later().go()\n",  # falta await
        "def wrap(fn): ...\n@wrap\ndef made() -> Command: ...\ndef f():\n    made().go()\n",  # el decorador puede cambiarlo todo
        "def either(x):\n    if x: return Command()\n    return Other()\ndef f():\n    either(1).go()\n",
        "def f(xs):\n    c = Command()\n    for c in xs:\n        c.go()\n",
        "def f():\n    return [c.go() for c in range(3)]\n",
        "def f():\n    return lambda Command: Command.go()\n",
        "import typing as t\ndef f(c: t.Any):\n    c.go()\n",
    ],
)
def test_unknown_types_are_not_guessed(analyze, tmp_path, body):
    code = "from m import Command\ndef build() -> Command: ...\nclass Other:\n    def go(self): pass\n" + body
    found, _ = calls(analyze, tmp_path, {"m.py": MODEL, "a.py": code})
    assert not {e for e in found if e[1].endswith(".go")}


def test_recursive_types_end(analyze, tmp_path):
    code = "def a(): return b()\ndef b(): return a()\ndef f():\n    a().x()\n"
    found, unresolved = calls(analyze, tmp_path, {"a.py": code})
    assert ("sym:a.py::f", "sym:a.py::a") in found and any(t == "a().x" for t, _ in unresolved)


def test_overloads_point_to_the_implementation(analyze, tmp_path):
    code = "import typing as t\n@t.overload\ndef p(a: int) -> int: ...\n@t.overload\ndef p(a: str) -> str: ...\ndef p(a): return a\ndef f(): p(1)\n"
    s, _, run = analyze(tmp_path / "r", {"a.py": code})
    assert [x["line"] for x in s.store.rows("SELECT line FROM symbols WHERE run_id=? AND name='p'", run["id"])] == [6]


def test_pytest_fixtures(analyze, tmp_path):
    found, unresolved = calls(
        analyze,
        tmp_path,
        {
            "lib.py": "class Runner:\n    def invoke(self): pass\nclass Local(Runner):\n    def only(self): pass\n",
            "tests/conftest.py": "import pytest\nfrom lib import Runner\n@pytest.fixture\ndef runner():\n    yield Runner()\n",
            "tests/test_a.py": "def test_a(runner, monkeypatch, strange):\n    runner.invoke()\n    monkeypatch.setenv('A', 'b')\n    strange.x()\n",
            "tests/sub/conftest.py": "import pytest\nfrom lib import Local\n@pytest.fixture\ndef runner():\n    return Local()\n",
            "tests/sub/test_b.py": "def test_b(runner):\n    runner.only()\n",
            "tests/test_c.py": "import pytest\n@pytest.mark.parametrize('runner', [1])\ndef test_c(runner):\n    runner.invoke()\n",
        },
    )
    assert ("sym:tests/test_a.py::test_a", "sym:lib.py::Runner.invoke") in found
    assert ("sym:tests/test_a.py::test_a", "ext:pypi:pytest") in found
    assert ("sym:tests/sub/test_b.py::test_b", "sym:lib.py::Local.only") in found
    assert not {e for e in found if e[0].endswith("test_c") and e[1].endswith("invoke")}
    assert ("strange.x", "fixture de pytest de tipo desconocido") in unresolved


def test_own_package_is_internal_even_if_an_example_depends_on_it(analyze, tmp_path):
    files = {
        "pyproject.toml": '[project]\nname = "tool"\n',
        "src/tool/__init__.py": "from . import json as json\nfrom .core import run as run\n",
        "src/tool/core.py": "def run(): pass\n",
        "src/tool/json.py": "def loads(): pass\n",
        "examples/x/pyproject.toml": '[project]\nname = "x"\ndependencies = ["tool"]\n',
        "tests/test_t.py": "import tool\ndef test_t():\n    tool.run()\n    tool.json.loads()\n",
    }
    found, _ = calls(analyze, tmp_path, files)
    assert {b for a, b in found if a.endswith("test_t")} == {"sym:src/tool/core.py::run", "sym:src/tool/json.py::loads"}


def test_methods_inherited_from_outside(analyze, tmp_path):
    code = (
        "import socketserver\nclass S(socketserver.TCPServer):\n    pass\nclass D(dict):\n    pass\nclass P(dict, socketserver.TCPServer):\n    pass\n"
        "def f():\n    S().serve_forever()\n    D().items()\n    P().whatever()\n"
    )
    found, unresolved = calls(analyze, tmp_path, {"a.py": code})
    assert ("sym:a.py::f", "ext:stdlib:socketserver") in found
    assert {t for t, _ in unresolved} == {"P().whatever"}


def routes(analyze, tmp_path, files):
    s, _, run = analyze(tmp_path / "r", files)
    return {(r["method"], r["path"], r["file"]) for r in s.store.records(run["id"], "route")}


def test_fastapi_prefixes_across_files(analyze, tmp_path):
    files = {
        "app/main.py": (
            "from fastapi import FastAPI\nfrom .api import router as api\nfrom . import health\napp = FastAPI()\n"
            "app.include_router(api, prefix='/v1')\napp.include_router(health.router, prefix=settings.base)\n"
        ),
        "app/api.py": "from fastapi import APIRouter\nfrom .orders import router as orders\nrouter = APIRouter(prefix='/api')\nrouter.include_router(orders)\n",
        "app/orders.py": "from fastapi import APIRouter\nrouter = APIRouter(prefix='/orders')\n@router.get('/{id}')\ndef read(id): ...\n@router.get('')\ndef all(): ...\n",
        "app/health.py": "from fastapi import APIRouter\nrouter = APIRouter()\n@router.get('/ok')\ndef ok(): ...\n",
        "app/__init__.py": "",
    }
    assert routes(analyze, tmp_path, files) == {
        ("GET", "/v1/orders/{id}", "app/orders.py"),
        ("GET", "/v1/orders", "app/orders.py"),
        ("GET", "/‹settings.base›/ok", "app/health.py"),
    }


def test_flask_register_prefix_replaces_the_blueprint_one(analyze, tmp_path):
    files = {
        "a.py": (
            "from flask import Flask\nfrom b import bp, other\ndef create():\n    app = Flask(__name__)\n"
            "    app.register_blueprint(bp, url_prefix='/new')\n    app.register_blueprint(other)\n    return app\n"
        ),
        "b.py": "from flask import Blueprint\nbp = Blueprint('b', __name__, url_prefix='/old')\nother = Blueprint('o', __name__, url_prefix='/o')\n"
        "@bp.route('/x')\ndef x(): ...\n@other.route('/y')\ndef y(): ...\n",
    }
    assert routes(analyze, tmp_path, files) == {("GET", "/new/x", "b.py"), ("GET", "/o/y", "b.py")}


def test_django_include(analyze, tmp_path):
    files = {
        "site/urls.py": "from django.urls import include, path\nurlpatterns = [path('shop/', include('shop.urls'))]\n",
        "shop/urls.py": "from django.urls import path\nfrom . import views\nurlpatterns = [path('cart/', views.cart)]\n",
        "shop/views.py": "def cart(request): ...\n",
        "shop/__init__.py": "",
    }
    assert routes(analyze, tmp_path, files) == {("ANY", "/shop/cart/", "shop/urls.py")}


def test_express_prefixes_across_files(analyze, tmp_path):
    router = "const express = require('express')\nconst router = express.Router()\nrouter.get('/{0}', (req, res) => res.end())\nmodule.exports = router\n"
    files = {
        "package.json": "{}",
        "app.js": "const express = require('express')\nconst users = require('./users')\nconst app = express()\n"
        "app.use('/users', users)\napp.use('/api', require('./items'))\napp.use(express.json())\n",
        "users.js": router.replace("{0}", ":id"),
        "items.js": router.replace("{0}", "all"),
    }
    assert routes(analyze, tmp_path, files) == {("GET", "/users/:id", "users.js"), ("GET", "/api/all", "items.js")}
