"""Benchmark con repositorios sintéticos. No corre por defecto: pytest -m perf -s."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

WORKER = Path(__file__).with_name("perf_worker.py")


@pytest.mark.perf
@pytest.mark.parametrize("files", [int(x) for x in os.environ.get("CODEINTEL_PERF_FILES", "500,2000").split(",")])
def test_synthetic_repository(files, tmp_path):
    p = subprocess.run([sys.executable, str(WORKER), str(files), str(tmp_path)], capture_output=True, text=True, encoding="utf-8", timeout=600,
                       cwd=WORKER.parents[1], env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(WORKER.parents[1])})  # fmt: skip
    assert p.returncode == 0, p.stderr[-3000:]
    r = json.loads(p.stdout.split("RESULTADO ")[1])
    print(json.dumps(r, ensure_ascii=False, indent=1))
    e = r["exactitud"]
    assert e["llamadas_resueltas"] == e["llamadas_reales"]
    assert e["imports_hallados"] == e["imports_reales"]
    # umbrales holgados: detectan regresiones graves, no miden velocidad
    assert r["sin_cambios_s"] < r["primer_analisis_s"]
    assert r["latencia_ms"]["buscar símbolo"] < 1000
