"""Comprueba que el motor del navegador y el de escritorio dan el mismo resultado.

    backend/.venv/Scripts/python web/paridad.py <carpeta> [<carpeta> …]
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from codeintel.api.app import Services  # noqa: E402
from codeintel.config import Settings  # noqa: E402
from codeintel.services.replicate import ReplicateBody  # noqa: E402

bad = 0
for folder in map(lambda a: Path(a).resolve(), sys.argv[1:]):
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache" / "tmp", ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "web.json"
        subprocess.run(["node", str(ROOT / "web" / "probar.mjs"), str(folder), str(out)], check=True, capture_output=True)  # noqa: S603, S607
        web = json.loads(out.read_text("utf-8"))
        s = Services(Settings(data_dir=Path(tmp) / "d"))
        p = s.store.project(s.store.add_project(folder.name, str(folder), "local"))
        r = s.store.run(s.indexer.start(p, wait=True))
        here = {
            "archivos": r["meta"]["files"], "estados": r["meta"]["status"], "relaciones": r["meta"]["edges"], "símbolos": r["meta"]["symbols"],
            "perfil": s.pieces.profile(r["id"]), "piezas": s.pieces.pieces(r["id"]),
            "encargo": [x["text"] for x in s.replicate.build(p, r, ReplicateBody(detail="exacto"))["parts"]],
            "explicación": s.explain.summary(p, r), "funciones": [s.explain.file(p, r, f) for f in list(s.explain.summary(p, r)["files"])[:5]],
        }  # fmt: skip
        m, q = web["meta"], web["profile"]
        there = {
            "archivos": m["files"], "estados": m["status"], "relaciones": m["edges"], "símbolos": m["symbols"],
            "perfil": {k: q[k] for k in here["perfil"]}, "piezas": q["pieces"], "encargo": [x["text"] for x in web["exacto"]["parts"]],
            "explicación": web["explain"], "funciones": web["functions"],
        }  # fmt: skip
        diff = [k for k in here if json.loads(json.dumps(here[k])) != there[k]]
        bad += bool(diff)
        print(f"{folder.name}: {'DISTINTO en ' + ', '.join(diff) if diff else 'igual'} ({m['files']} archivos, {sum(m['edges'].values())} relaciones)")
sys.exit(bool(bad))
