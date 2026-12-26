"""Reúne en frontend/engine/ todo lo que el análisis necesita para funcionar dentro del navegador.

Pyodide y sus paquetes se descargan una vez, se comprueban con las huellas de su propio índice y quedan en .cache/pyo.
Los analizadores compilados están en web/wheels (ver web/ruedas.sh). El programa es el mismo de backend/codeintel.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache" / "pyo"
OUT = ROOT / "frontend" / "engine"
VERSION = "314.0.8"
CDN = f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/"
CORE = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
}
NEED = ["fastapi", "httpx", "pydantic", "pyyaml", "packaging"]
PURE = {  # ruedas de PyPI sin código nativo
    "pathspec-1.1.1-py3-none-any.whl": (
        "https://files.pythonhosted.org/packages/f1/d9/7fb5aa316bc299258e68c73ba3bddbc499654a07f151cba08f6153988714/pathspec-1.1.1-py3-none-any.whl",
        "a00ce642f577bf7f473932318056212bc4f8bfdf53128c78bbd5af0b9b20b189",
    ),
}


def fetch(url: str, sha: str = "", name: str = "") -> Path:
    target = CACHE / VERSION / (name or url.rsplit("/", 1)[-1])
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "python"}), timeout=120) as r:  # noqa: S310
            target.write_bytes(r.read())
    got = hashlib.sha256(target.read_bytes()).hexdigest()
    if sha and got != sha:
        target.unlink()
        raise SystemExit(f"{target.name}: la huella no coincide ({got})")
    return target


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for f, sha in CORE.items():
        shutil.copy(fetch(CDN + f, sha), OUT / f)
    packages = json.loads((OUT / "pyodide-lock.json").read_text("utf-8"))["packages"]
    wheels: list[str] = []
    todo = list(NEED)
    while todo:
        p = packages[todo.pop().lower().replace("_", "-")]
        if p["file_name"] not in wheels:
            shutil.copy(fetch(CDN + p["file_name"], p["sha256"]), OUT)
            wheels.append(p["file_name"])
            todo += p["depends"]
    for name, (url, sha) in PURE.items():
        shutil.copy(fetch(url, sha, name), OUT)
        wheels.append(name)
    for w in sorted((ROOT / "web" / "wheels").glob("*.whl")):
        shutil.copy(w, OUT)
        wheels.append(w.name)
    code = ROOT / "backend" / "codeintel"
    with zipfile.ZipFile(OUT / "codeintel.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(code.rglob("*.py")):
            z.writestr(zipfile.ZipInfo(f"codeintel/{f.relative_to(code).as_posix()}", (2026, 1, 1, 0, 0, 0)), f.read_bytes(), zipfile.ZIP_DEFLATED)
    sys.path.insert(0, str(ROOT / "backend"))
    from codeintel.ingestion.classify import BUILD_DIRS, VENDORED_DIRS
    from codeintel.ingestion.sources import UNITY_CACHE

    rules = {"skip": sorted({".git", *VENDORED_DIRS, *BUILD_DIRS}), "unity": sorted(UNITY_CACHE)}  # carpetas que la página ni recorre
    (OUT / "motor.json").write_text(json.dumps({"version": VERSION, "wheels": wheels, "code": "codeintel.zip", **rules}), "utf-8")
    print(f"{OUT}: {len(list(OUT.iterdir()))} archivos, {sum(f.stat().st_size for f in OUT.iterdir()) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
