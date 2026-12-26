import pytest

from codeintel.analyzers import default_registry

R = default_registry()


def run(lang, code):
    return R.get(lang).analyze(code, lang)


def names(f):
    return {s.qualname: s.kind.value for s in f.symbols}


def test_python_symbols_and_ranges():
    f = run(
        "python",
        "@dec\nclass A(Base):\n    x: int = 1\n    async def m(self, a, *, b=1) -> int:\n        def inner(): ...\n        return 1\n\nLIMIT = 3\n",
    )
    assert names(f) == {"A": "class", "A.m": "method", "A.m.inner": "function", "LIMIT": "variable"}
    a, m = f.symbols[0], f.symbols[1]
    assert (a.line, a.end_line, a.bases, a.decorators) == (1, 6, ["Base"], ["dec"])
    assert m.signature == "async def m(self, a, *, b=1) -> int"


def test_python_duplicate_definitions_get_distinct_names():
    assert set(names(run("python", "def f(): pass\ndef f(): pass\n"))) == {"f", "f#2"}


def test_python_body_hash_ignores_format_but_not_logic():
    a, b, c = (
        run("python", t).symbols[0].body_hash
        for t in ("def f(x):\n    return x+1\n", "def f( x ):\n\n    return x + 1  # nota\n", "def f(x):\n    return x+2\n")
    )
    assert a == b != c


@pytest.mark.parametrize("code", ["def f(:\n", "\x00", "(" * 5000])
def test_python_failure_is_reported_without_symbols(code):
    f = run("python", code)
    assert not f.parse_ok and f.errors and not f.symbols


def test_python_routes():
    f = run("python", 'from flask import Flask\napp = Flask(__name__)\n@app.route("/x", methods=["GET", "POST"])\ndef x(): ...\n')
    assert [(r.method, r.path, r.handler) for r in f.routes] == [("GET", "/x", "x"), ("POST", "/x", "x")]
    f = run("python", 'from django.urls import path\nfrom . import views\nurlpatterns = [path("a/", views.a)]\n')
    assert [(r.path, r.handler) for r in f.routes] == [("/a/", "views.a")]


def test_decorator_get_without_web_framework_is_not_a_route():
    assert run("python", '@cache.get("/x")\ndef f(): ...\n').routes == []


def test_python_diagnostics():
    f = run(
        "python",
        'import subprocess\ndef f(a=[]):\n    subprocess.run(a, shell=True)\n    eval(a)\n    db.execute(f"select {a}")\n    try: pass\n    except: pass\n',
    )
    assert {d.rule for d in f.diagnostics} == {"mutable-default", "shell-true", "dynamic-code", "sql-format", "swallowed-exception"}


def test_js_symbols_exports_and_doc():
    f = run(
        "typescript",
        "/** Suma. */\nexport function add(a: number): number { return a }\nexport default class K { static s = () => 1; get v() { return 1 } }\nenum E { A }\ntype T = string;\nconst api = { list() {}, make: () => 1 };\n",
    )
    assert names(f) == {
        "add": "function",
        "K": "class",
        "K.s": "method",
        "K.v": "method",
        "E": "enum",
        "T": "type",
        "api": "variable",
        "api.list": "method",
        "api.make": "method",
    }
    assert f.symbols[0].doc == "Suma." and dict(f.exports) == {"add": "add", "default": "K"}


def test_js_partial_recovery():
    f = run("typescript", "export const ok = () => 1;\nfunction rota( {\n  return 2;\n}\n")
    assert f.errors and "ok" in names(f)


def test_js_import_forms():
    f = run(
        "javascript",
        'import d, { a as b } from "x"; import * as n from "y"; const { p: q } = require("z"); import("w"); import(v); export { m } from "k";',
    )
    assert {i.module: (i.names, i.module_alias, i.kind) for i in f.imports} == {
        "x": ([("default", "d"), ("a", "b")], None, "static"),
        "y": ([], "n", "static"),
        "z": ([("p", "q")], None, "static"),
        "w": ([], None, "dynamic"),
        "k": ([("m", "m")], None, "reexport"),
    }
    assert [u.name for u in f.unsupported] == ["import"]


def test_js_nest_and_express_routes():
    f = run("typescript", '@Controller("users")\nexport class U {\n  @Get(":id")\n  one() {}\n}\n')
    assert [(r.method, r.path, r.handler) for r in f.routes] == [("GET", "/users/:id", "U.one")]
    f = run("javascript", 'const m = new Map(); m.get("/x", 1);')
    assert f.routes == []


def test_js_deep_nesting_does_not_crash():
    f = run("javascript", "f(" * 3000 + ")" * 3000)
    assert f.errors or not f.parse_ok or f.calls


@pytest.mark.parametrize(
    ("lang", "code", "expected"),
    [
        ("rust", "use std::fs;\nstruct S;\nimpl S { pub fn m(&self) {} }\nfn f() {}\n", {"S": "class", "S.m": "method", "f": "function"}),
        ("csharp", "using System;\nclass C { public void M() {} }\ninterface I {}", {"C": "class", "C.M": "method", "I": "interface"}),
    ],
)
def test_basic_languages(lang, code, expected):
    f = run(lang, code)
    assert names(f) == expected and f.support == ("light" if lang == "csharp" else "syntax") and (len(f.imports) == 1)
