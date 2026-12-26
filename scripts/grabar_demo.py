"""Graba las respuestas reales del programa sobre el proyecto de ejemplo, para la demostración estática de GitHub Pages.

Uso: backend/.venv/Scripts/python.exe scripts/grabar_demo.py
Escribe frontend/demo/demo.json e informe.md. Consulta internet por las dependencias públicas del ejemplo
y ejecuta sus pruebas si el entorno aislado está instalado.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".cache" / "demo"
REPO = WORK / "tienda-ejemplo"
OUT = ROOT / "frontend" / "demo"
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from codeintel.api.app import create_app  # noqa: E402
from codeintel.config import Settings  # noqa: E402

EXAMPLES = [
    "¿Qué hace este repositorio?",
    "¿Cómo arranca la aplicación?",
    "¿Hay dependencias circulares?",
    "¿Cómo funciona el manejo de errores?",
    "¿Qué variables de entorno necesita?",
]


def prepare() -> None:
    def writable(fn, p, _):  # los objetos de Git son de solo lectura en Windows
        os.chmod(p, 0o700)
        fn(p)

    if WORK.exists():
        shutil.rmtree(WORK, onexc=writable)
    shutil.copytree(ROOT / "backend/tests/fixtures/shop", REPO, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "._*"))

    def git(*args: str) -> None:
        conf = ["safe.directory=*", "user.name=ejemplo", "user.email=ejemplo@example.invalid", "core.autocrlf=false"]
        subprocess.run(["git", *(x for c in conf for x in ("-c", c)), *args], cwd=REPO, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "Primera versión")
    git("tag", "v1")
    file = REPO / "backend/app/services/orders.py"
    extra = "\n\ndef order_label(order):\n    return f\"Pedido {order['id']}\"\n"
    file.write_text(file.read_text("utf-8") + extra, "utf-8", newline="\n")
    git("commit", "-q", "-am", "Añade la etiqueta del pedido")


def main() -> None:
    os.environ["CODEINTEL_AI_PROVIDER"] = ""
    prepare()
    pool: list[str] = []
    seen: dict[str, int] = {}
    index: dict[str, int] = {}

    def keep(key: str, data) -> None:
        text = json.dumps(data, ensure_ascii=False)
        if text not in seen:
            seen[text] = len(pool)
            pool.append(text)
        index[key] = seen[text]

    with TestClient(create_app(Settings(data_dir=WORK / "data"))) as c:

        def call(method: str, path: str, **kw):
            r = c.request(method, f"/api{path}", **kw)
            if r.status_code >= 400:
                raise RuntimeError(f"{method} {path}: {r.status_code} {r.text[:300]}")
            return r

        def analyze(ref: str) -> dict:
            run = call("POST", f"{base}/runs", json={"ref": ref}).json()
            while run["status"] == "running":
                time.sleep(0.2)
                run = call("GET", f"/runs/{run['id']}").json()
            assert run["status"] == "done", run
            return run

        def get(route: str, **params) -> dict | list:
            """La clave es la que pide la interfaz sin `run`: la demostración solo tiene un análisis principal."""
            data = call("GET", f"{base}{route}", params={**params, "run": main_run["id"]}).json()
            q = "&".join(f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in sorted(params.items()) if v != "")
            keep(f"GET {base}{route}?{q}", data)
            return data

        pid = call("POST", "/projects", json={"source": str(REPO)}).json()["id"]
        base = f"/projects/{pid}"
        refs = call("GET", f"{base}/refs").json()
        runs = {ref: analyze(ref) for ref in [*refs["refs"], *(x["sha"] for x in refs["commits"])]}
        runs[""] = main_run = analyze("")
        for ref, run in runs.items():
            keep(f"RUN {ref}", run)
        ids = sorted({r["id"] for r in runs.values()})
        for a, b in product(ids, ids):
            keep(f"COMPARE {a} {b}", call("POST", f"{base}/compare", json={"base": a, "head": b}).json())

        if call("GET", "/capabilities").json()["execution"]["available"]:
            body = {"consent": True, "download": False, "packages": [], "target": "", "seconds": 60}
            call("POST", f"{base}/execution", params={"run": main_run["id"]}, json=body)
            while (state := call("GET", f"{base}/execution").json())["job"]["status"] == "running":
                time.sleep(0.5)
            assert state["result"], state
        else:
            print("AVISO: sin entorno aislado; la demostración no tendrá ejecución")

        for path in (
            "/overview",
            "/files",
            "/modules",
            "/routes",
            "/findings",
            "/dependencies",
            "/tests",
            "/report",
            "/refs",
            "/runs",
            "/execution",
            "/execution/plan",
        ):
            get(path)
        keep("GET /projects?", call("GET", "/projects").json())
        keep("GET /capabilities?", call("GET", "/capabilities").json())

        files = [f["path"] for f in get("/files") if f["status"] != "skipped"]
        symbols = [s for p in files for s in get("/file", path=p)["symbols"]]
        nodes = [f"file:{p}" for p in files] + [s["id"] for s in symbols]
        for id in nodes:
            get("/symbol", id=id)
            get("/impact", id=id)
            get("/flow", id=id)
            get("/execution/symbol", id=id)
            for direction in ("callers", "callees"):
                get("/calls", id=id, direction=direction)
        modules = get("/modules")
        for e in modules["edges"]:
            get("/modules/edge", src=e["src"], dst=e["dst"])
        for level, ext, tests in product(("file", "symbol"), (False, True), (False, True)):
            scopes = [""] + [f"{m['id']}/" for m in modules["nodes"] if m["id"] != "(raíz)"]
            for scope in scopes:
                get("/graph", level=level, focus="", depth=1, external=ext, tests=tests, scope=scope)
            for id in nodes:
                if id.startswith("file:") == (level == "file"):
                    for depth in (1, 2, 3, 4):
                        get("/graph", level=level, focus=id, depth=depth, external=ext, tests=tests)

        shown = [*EXAMPLES, "¿Quién usa `OrderService`?"]
        for q in [*shown, *(f"¿Quién usa `{s['name']}`?" for s in symbols if s["kind"] not in ("variable", "constant"))]:
            if f"ASK {q}" not in index:
                answer = call("POST", f"{base}/ask", params={"run": main_run["id"]}, json={"question": q}).json()
                keep(f"ASK {q}", answer)
        deps = {(d["ecosystem"], d["name"]): d for d in get("/dependencies")["dependencies"]}
        for eco, name in deps:
            body = {"ecosystem": eco, "package": name, "question": ""}
            plan = call("POST", f"{base}/research/plan", json=body).json()
            keep(f"PLAN {eco} {name}", plan)
            if plan["public"]:
                try:
                    keep(f"RESEARCH {eco} {name}", call("POST", f"{base}/research", json=body).json())
                except RuntimeError as e:
                    print("sin investigar", name, e)
        history = call("GET", f"{base}/history").json()
        for h in history:
            keep(f"GET {base}/history/{h['id']}?", call("GET", f"{base}/history/{h['id']}").json())
        first = {q: i for i, q in enumerate(shown)}
        keep(f"GET {base}/history?", sorted((h for h in history if h["question"] in first), key=lambda h: first[h["question"]]))
        report = call("GET", f"{base}/report", params={"format": "md"}).text

    def scrub(text: str) -> str:
        """Quita las rutas de este equipo, también con las barras escapadas de JSON."""
        for path, name in ((REPO, "tienda-ejemplo"), (WORK / "data", "data"), (ROOT, "codebase-intelligence")):
            for form in (json.dumps(str(path))[1:-1], str(path), path.as_posix()):
                text = text.replace(form, name)
        return text

    pool = [scrub(t) for t in pool]
    OUT.mkdir(parents=True, exist_ok=True)
    text = f'{{"index":{json.dumps(index, ensure_ascii=False)},"pool":[{",".join(pool)}]}}'
    leaks = [w for w in (ROOT.name, Path.home().name, "Users\\\\", "/Users/") if w.lower() in (text + report).lower()]
    json.loads(text)
    (OUT / "demo.json").write_text(text, "utf-8", newline="\n")
    (OUT / "informe.md").write_text(scrub(report), "utf-8", newline="\n")
    print(f"{len(index)} respuestas, {len(pool)} distintas, {len(text) / 1e6:.1f} MB; posibles fugas: {leaks}")


if __name__ == "__main__":
    main()
