"""Go y Java: qué llamadas se siguen con los tipos declarados y, sobre todo, cuáles no se adivinan."""

import pytest
from test_types import calls

from codeintel.services.knowledge import category

GO = {
    "go.mod": "module ejemplo.com/tienda\n\ngo 1.22\n\nrequire github.com/spf13/cobra v1.8.0\n",
    "modelo/modelo.go": """package modelo

type Orden struct{ n int }

func (o *Orden) Ir() {}

type Base struct{ orden *Orden }

func (b *Base) Comun() *Orden { return b.orden }

type Contexto struct {
	Base
	Orden  *Orden
	Lista  []*Orden
	Mapa   map[string]*Orden
	Al     func() *Orden
	Accion func()
}

type Corredor interface{ Ir() }

type Filtro []string

func Nuevo() (*Contexto, error) { return &Contexto{}, nil }
""",
}


def go(analyze, tmp_path, body, imports='import "ejemplo.com/tienda/modelo"\n'):
    return calls(analyze, tmp_path, {**GO, "main.go": f"package main\n\n{imports}\n{body}\n"})


@pytest.mark.parametrize(
    "body",
    [
        "func f(c *modelo.Contexto) { c.Orden.Ir() }",
        "func f(c *modelo.Contexto) { c.Comun().Ir() }",
        "func f() { c, err := modelo.Nuevo(); _ = err; c.Orden.Ir() }",
        "func f(c modelo.Contexto) { for _, o := range c.Lista { o.Ir() } }",
        "func f(c modelo.Contexto) { for _, o := range c.Mapa { o.Ir() } }",
        'func f(c modelo.Contexto) { if o, ok := c.Mapa["a"]; ok { o.Ir() } }',
        "func f(c modelo.Contexto) { c.Al().Ir() }",
        "func f(x any) { x.(*modelo.Orden).Ir() }",
        "func f(x any) { switch o := x.(type) { case *modelo.Orden: o.Ir() } }",
        "func f() { o := &modelo.Orden{}; o.Ir() }",
        "func f() { o := new(modelo.Orden); o.Ir() }",
        "var o = modelo.Orden{}\nfunc f() { o.Ir() }",
    ],
)
def test_go_follows_declared_types(analyze, tmp_path, body):
    found, _ = go(analyze, tmp_path, body)
    assert ("sym:main.go::f", "sym:modelo/modelo.go::Orden.Ir") in found


def test_go_embedded_method_belongs_to_the_embedded_type(analyze, tmp_path):
    found, _ = go(analyze, tmp_path, "func f(c *modelo.Contexto) { c.Comun() }")
    assert ("sym:main.go::f", "sym:modelo/modelo.go::Base.Comun") in found


def test_go_conversion_points_to_the_type(analyze, tmp_path):
    found, _ = go(analyze, tmp_path, "func f(x []string) { _ = modelo.Filtro(x) }")
    assert ("sym:main.go::f", "sym:modelo/modelo.go::Filtro") in found


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("func f(ir func()) { ir() }", "parámetro"),
        ("func f(c *modelo.Contexto) { c.Accion() }", "campo con una función"),
    ],
)
def test_go_function_values_are_not_guessed(analyze, tmp_path, body, reason):
    found, missing = go(analyze, tmp_path, body)
    assert not [d for s, d in found if s == "sym:main.go::f"]
    assert any(reason in r for _, r in missing)


def test_go_interface_call_stays_in_the_interface(analyze, tmp_path):
    """`Orden` también tiene `Ir`, pero cuál se ejecuta solo se sabe al ejecutar."""
    found, _ = go(analyze, tmp_path, "func f(c modelo.Corredor) { c.Ir() }")
    assert {d for s, d in found if s == "sym:main.go::f"} == {"sym:modelo/modelo.go::Corredor.Ir"}


def test_go_libraries_are_external(analyze, tmp_path):
    imports = 'import (\n\t"strings"\n\t"github.com/spf13/cobra"\n)\n'
    found, missing = go(analyze, tmp_path, 'func f(c *cobra.Command) { strings.ToUpper("a"); c.Execute() }', imports)
    assert {d for s, d in found if s == "sym:main.go::f"} == {"ext:gostd:strings", "ext:go:github.com/spf13/cobra"}
    assert not missing


JAVA = {
    "pom.xml": "<project><dependencies><dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId>"
    "<version>33.0</version></dependency></dependencies></project>",
    "src/main/java/modelo/Orden.java": "package modelo;\npublic class Orden { public void ir() {} public String nombre() { return null; } }\n",
    "src/main/java/modelo/Base.java": "package modelo;\npublic class Base { protected Orden comun() { return null; } }\n",
    "src/main/java/modelo/Contexto.java": """package modelo;
import java.util.*;
public class Contexto extends Base {
  public Orden orden = new Orden();
  public List<Orden> lista = new ArrayList<>();
  public Map<String, Orden> mapa = new HashMap<>();
  public static Contexto actual() { return null; }
  public Contexto con(String s) { return this; }
  public Contexto con(int n) { return this; }
  public Contexto con(Orden o) { return this; }
  public void pon(Object o) {}
  public void pon(Orden o) {}
  public static class Dentro {}
  public static class Hecha { public Hecha() {} public Hecha(int n) {} }
}
""",
}
ORDER, C = "sym:src/main/java/modelo/Orden.java::Orden", "sym:src/main/java/modelo/Contexto.java::Contexto"
A = "sym:src/main/java/app/A.java::A.f"


def java(analyze, tmp_path, body, imports="", params="Contexto c"):
    text = f"package app;\nimport modelo.*;\nimport java.util.*;\n{imports}\nclass A {{ void f({params}) {{ {body} }} }}\n"
    found, missing = calls(analyze, tmp_path, {**JAVA, "src/main/java/app/A.java": text})
    return {d for s, d in found if s == A}, missing


@pytest.mark.parametrize(
    "body",
    [
        "c.orden.ir();",
        "Contexto.actual().orden.ir();",
        'c.con("a").con(1).orden.ir();',
        "for (Orden o : c.lista) o.ir();",
        "for (var o : c.lista) o.ir();",
        "c.lista.get(0).ir();",
        "c.lista.forEach(o -> o.ir());",
        "c.lista.stream().filter(o -> true).findFirst().get().ir();",
        'c.mapa.get("a").ir();',
        "for (Map.Entry<String, Orden> e : c.mapa.entrySet()) e.getValue().ir();",
        "Object x = c; if (x instanceof Orden o) o.ir();",
        "Object x = c; ((Orden) x).ir();",
        "new modelo.Orden().ir();",
    ],
)
def test_java_follows_declared_types(analyze, tmp_path, body):
    assert f"{ORDER}.ir" in java(analyze, tmp_path, body)[0]


@pytest.mark.parametrize(
    ("body", "target"),
    [('c.con("a")', "con"), ("c.con(3)", "con#2"), ("c.con(new Orden())", "con#3"), ('c.pon("a")', "pon"), ("c.pon(c.orden)", "pon#2")],
)
def test_java_picks_the_overload_by_arguments(analyze, tmp_path, body, target):
    found, _ = java(analyze, tmp_path, body + ";")
    assert {d for d in found if ".con" in d or ".pon" in d} == {f"{C}.{target}"}


def test_java_ambiguous_overload_is_not_guessed(analyze, tmp_path):
    found, missing = java(analyze, tmp_path, "c.con(desconocido());")
    assert not found
    assert any("sobrecargas" in r for _, r in missing)


def test_java_inherited_method_and_external_receiver(analyze, tmp_path):
    imports = "import com.google.common.base.Splitter;"
    found, _ = java(analyze, tmp_path, 'c.comun(); Splitter.on(",").split("a"); Collections.sort(null);', imports)
    assert found == {"sym:src/main/java/modelo/Base.java::Base.comun", "ext:java:com.google.common", "ext:jdk:java.util"}


def test_java_constructors(analyze, tmp_path):
    """Sin constructor escrito, la relación es con la clase y con ninguna más."""
    assert java(analyze, tmp_path, "new Contexto.Dentro();")[0] == {f"{C}.Dentro"}
    assert java(analyze, tmp_path / "b", "new Contexto.Hecha(1);")[0] == {f"{C}.Hecha", f"{C}.Hecha.Hecha#2"}


def test_java_class_declared_inside_a_method(analyze, tmp_path):
    found, _ = java(analyze, tmp_path, "class Local { void g() {} } new Local().g();")
    assert found == {f"{A}.Local", f"{A}.Local.g"}


def test_java_result_of_a_generic_library_is_not_guessed(analyze, tmp_path):
    imports = "import static com.google.common.truth.Truth.assertThat;"
    found, missing = java(analyze, tmp_path, "assertThat(c.orden).ir(); assertThat(c.orden).isNull();", imports)
    assert f"{ORDER}.ir" not in found
    assert [t for t, _ in missing] == ["(…).ir"]  # `isNull` no existe en el repositorio: seguro que sale de él


def test_manifests_and_routes(analyze, tmp_path):
    files = {
        "go.mod": "module x\n\nrequire github.com/go-chi/chi/v5 v5.0.1\n",
        "main.go": 'package main\n\nimport "github.com/go-chi/chi/v5"\n\nfunc listar() {}\n\n'
        'func main() {\n\tr := chi.NewRouter()\n\tr.Get("/ordenes", listar)\n}\n',
        "build.gradle": "dependencies {\n  implementation 'org.springframework:spring-web:6.1.0'\n  testImplementation 'junit:junit:4.13'\n}\n",
        "src/main/java/a/B.java": "package a;\nimport org.springframework.web.bind.annotation.*;\n@RestController\n"
        '@RequestMapping("/api")\nclass B {\n  @GetMapping("/uno")\n  String uno() { return ""; }\n}\n',
    }
    s, _, run = analyze(tmp_path / "r", files)
    found = {(r["method"], r["path"], r["handler_id"]) for r in s.store.records(run["id"], "route")}
    assert found == {("GET", "/ordenes", "sym:main.go::listar"), ("GET", "/api/uno", "sym:src/main/java/a/B.java::B.uno")}
    names = {(d["ecosystem"], d["name"]) for d in s.store.records(run["id"], "dependency")}
    assert {("go", "github.com/go-chi/chi/v5"), ("maven", "org.springframework:spring-web"), ("maven", "junit:junit")} <= names


@pytest.mark.parametrize("name", ["a.go", "A.java"])
def test_broken_files_do_not_stop_the_analysis(analyze, tmp_path, name):
    s, _, run = analyze(tmp_path / "r", {name: "package a\nfunc ( {{ class A { void f( }\n\x00", "b.py": "def f(): pass\n"})
    assert run["status"] == "done"
    assert any(x["path"] == "b.py" for x in s.store.rows("SELECT path FROM symbols WHERE run_id=?", run["id"]))


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        ("ext:gostd:database/sql", "persistencia"),
        ("ext:gostd:net/http/httptest", "pruebas"),
        ("ext:gostd:net/http", "red"),
        ("ext:gostd:net/url", None),
        ("ext:jdk:java.sql.Timestamp", None),
        ("ext:gostd:strings", None),
        ("ext:maven:junit:junit", "pruebas"),
        ("ext:jdk:java.sql", "persistencia"),
        ("ext:jdk:java.networking", None),
        ("ext:pypi:requests", "red"),
    ],
)
def test_library_categories(node, expected):
    assert category(node) == expected


def test_go_package_import_counts_once(analyze, tmp_path):
    files = {
        **GO,
        "modelo/otro.go": "package modelo\n\nfunc Otra() {}\n",
        "cmd/a.go": 'package main\n\nimport "ejemplo.com/tienda/modelo"\n\nvar _ = modelo.Nuevo\n',
    }
    s, _, run = analyze(tmp_path / "r", files)
    assert [e["weight"] for e in s.graphs.modules(run["id"])["edges"] if e["src"] == "cmd"] == [1]
    assert [x["note"] for x in s.graphs.module_edges(run["id"], "cmd", "modelo")] == ["importa modelo/modelo.go y 1 más"]
