"""Mide un análisis completo en un proceso limpio e imprime el resultado en JSON. Uso: perf_worker.py <archivos> <carpeta>."""

import json
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
from fastapi.testclient import TestClient

from codeintel.api.app import create_app
from codeintel.config import Settings


def commit(repo: Path, files: dict[str, str]) -> None:
    """Crea un commit con git fast-import: un solo archivo en disco. Así un disco lento no falsea la medida."""
    out = [b"commit refs/heads/main\ncommitter perf <perf@example.invalid> 1700000000 +0000\ndata 4\nperf\n"]
    git = ["git", "-c", "safe.directory=*", "-C", str(repo)]
    if subprocess.run([*git, "rev-parse", "-q", "--verify", "main"], capture_output=True).returncode == 0:
        out.append(b"from refs/heads/main^0\n")
    for path, text in files.items():
        data = text.encode()
        out.append(b"M 100644 inline %s\ndata %d\n%s\n" % (path.encode(), len(data), data))
    subprocess.run([*git, "fast-import", "--quiet"], input=b"".join(out), check=True)


def generate(n: int) -> tuple[dict[str, str], dict]:
    """Mitad Python y mitad TypeScript. Cada módulo importa hasta tres anteriores y los usa en cinco funciones: el grafo exacto se conoce."""
    imports = calls = 0
    files = {}
    for i in range(n):
        py = i % 2 == 0
        k = i // 2
        deps = sorted({d for d in (k - 1, k // 2, k // 3) if 0 <= d < k})
        out = [
            f"from py.p{d // 50}.m{d} import f{d}_0, f{d}_1" if py else f'import {{ f{d}_0, f{d}_1 }} from "../p{d // 50}/m{d}";'
            for d in deps
        ]
        for f in range(5):
            body = [f"f{d}_{f % 2}(a)" for d in deps]
            if py:
                out += [
                    "",
                    "",
                    f"def f{k}_{f}(a):",
                    f'    """Función {f} del módulo {k}."""',
                    "    total = a",
                    *(f"    total += {c}" for c in body),
                ]
                out += [f"    total += {x} if a > {x} else 0" for x in range(5)] + ["    return total"]
            else:
                out += ["", f"export function f{k}_{f}(a: number): number {{", "  let total = a;", *(f"  total += {c};" for c in body)]
                out += [f"  if (a > {x}) total += {x};" for x in range(5)] + ["  return total;", "}"]
            calls += len(deps)
        ext = "py" if py else "ts"
        files[f"{ext}/p{k // 50}/m{k}.{ext}"] = "\n".join(out) + "\n"
        imports += len(deps)
    return files, {"imports": imports, "calls": calls}


class Peak(threading.Thread):
    """Memoria residente máxima del proceso y sus hijos, muestreada cada 50 ms."""

    def __init__(self):
        super().__init__(daemon=True)
        self.bytes, self.stop = 0, threading.Event()

    def run(self):
        me = psutil.Process()
        while not self.stop.wait(0.05):
            total = 0
            for p in [me, *me.children(recursive=True)]:
                try:
                    total += p.memory_info().rss
                except psutil.Error:
                    pass
            self.bytes = max(self.bytes, total)


def main(n: int, folder: Path) -> dict:
    repo = folder / "repo"
    files, truth = generate(n)
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(repo)], check=True)
    commit(repo, files)
    app = create_app(Settings(data_dir=folder / "data"))
    with TestClient(app) as c:
        pid = c.post("/api/projects", json={"source": str(repo)}).json()["id"]
        store = app.state.services.store

        def analyze() -> dict:
            head = subprocess.run(
                ["git", "-c", "safe.directory=*", "-C", str(repo), "rev-parse", "main"], capture_output=True, text=True, check=True
            )
            store.save_settings(pid, {"head": head.stdout.strip()})  # igual que un repositorio clonado desde una URL
            t = time.perf_counter()
            rid = c.post(f"/api/projects/{pid}/runs", json={}).json()["id"]
            while (r := c.get(f"/api/runs/{rid}").json())["status"] == "running":
                time.sleep(0.02)
            assert r["status"] == "done", r["error"]
            return {"run": r, "s": round(time.perf_counter() - t, 2)}

        peak = Peak()
        peak.start()
        first = analyze()
        peak.stop.set()
        same = analyze()
        changed = [f"py/p{k // 50}/m{k}.py" for k in range(0, n // 2, n // 20)]
        commit(repo, {f: files[f] + "\n# cambio\n" for f in changed})
        some = analyze()
        rid = some["run"]["id"]
        base = f"/api/projects/{pid}"
        target = c.get(f"{base}/search", params={"q": "f0_0", "run": rid}).json()["hits"][0]["id"]
        latency = {}
        for name, url, params in [
            ("abrir el resumen (primera vez)", "/overview", {}),
            ("buscar símbolo", "/search", {"q": f"f{n // 4}_1"}),
            ("buscar texto", "/search", {"q": "Función 3 del módulo 7.", "mode": "text"}),
            ("quién llama", "/calls", {"id": target, "direction": "callers"}),
            ("impacto", "/impact", {"id": target}),
            ("grafo de archivos", "/graph", {"level": "file"}),
            ("informe", "/report", {}),
        ]:
            times = []
            for _ in range(1 if "primera" in name else 5):
                t = time.perf_counter()
                r = c.get(base + url, params={**params, "run": rid})
                times.append((time.perf_counter() - t) * 1000)
                assert r.status_code == 200, r.text
            latency[name] = round(statistics.median(times), 1)
        m = first["run"]["meta"]
        return {
            "archivos": n, "lineas": m["loc"], "simbolos": sum(m["symbols"].values()),
            "exactitud": {"imports_reales": truth["imports"], "imports_hallados": m["edges"].get("IMPORTS"), "llamadas_reales": truth["calls"], "llamadas_resueltas": m["calls"].get("resolved")},
            "primer_analisis_s": first["s"], "fases_s": m["seconds"], "archivos_por_s": round(n / first["s"]),
            "sin_cambios_s": same["s"], "con_cambios_s": some["s"], "archivos_reanalizados": n - some["run"]["meta"]["cached"],
            "memoria_max_mb": round(peak.bytes / 2**20), "latencia_ms": latency,
            "base_datos_mb": round(sum(f.stat().st_size for f in (folder / "data").glob("*.db*")) / 2**20, 1),
        }  # fmt: skip


if __name__ == "__main__":
    result = main(int(sys.argv[1]), Path(sys.argv[2]))
    print("RESULTADO " + json.dumps(result, ensure_ascii=False))
