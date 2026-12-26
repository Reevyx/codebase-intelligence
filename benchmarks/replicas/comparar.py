"""Compara una réplica de un juego de Godot con su original, sin ejecutar ninguno de los dos.

    cd backend; .venv/Scripts/python ../benchmarks/replicas/comparar.py ORIGINAL REPLICA

Cuenta qué parte de lo que hay en el original está igual en la réplica: objetos de las escenas, sus valores, señales,
controles, ajustes, funciones y los números que usa cada función. También cuenta lo que la réplica añade.
"""

import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from codeintel.api.app import Services  # noqa: E402
from codeintel.config import Settings  # noqa: E402


def norm(v: str) -> str:
    """`1.0` y `1` son el mismo valor; los identificadores internos no cuentan."""
    v = re.sub(r"\d+\.\d+", lambda m: f"{float(m[0]):.4g}", v)
    return re.sub(r"\s+", " ", v).replace(".0)", ")").strip('" ')


def facts(folder: Path, data: Path) -> dict[str, Counter]:
    s = Services(Settings(data_dir=data))
    p = s.store.project(s.store.add_project(folder.name, str(folder), "local"))
    r = s.store.run(s.indexer.start(p, wait=True))
    q = s.pieces.profile(r["id"])
    out: dict[str, Counter] = {
        k: Counter() for k in ("objetos", "valores", "señales", "controles", "ajustes", "funciones", "números", "órdenes")
    }
    for sc in q["scenes"]:
        for o in sc["objects"]:
            who = (sc["name"], o["parent"], o["name"])
            out["objetos"][(*who, o["type"], *(Path(x).name for x in o["scripts"]))] += 1
            out["valores"].update((*who, k, norm(v)) for vs in o["values"].values() for k, v in vs.items())
        out["señales"].update((sc["name"], *x.values()) for x in sc["signals"])
    out["controles"].update((i["action"], k) for i in q["inputs"] for k in i["keys"])
    out["ajustes"].update((x["name"], norm(x["value"]).split(" ")[0]) for x in q["settings"])
    for x in s.graphs.get(r["id"]).symbols.values():
        if x["kind"] not in {"function", "method"}:
            continue
        lines = (folder / x["path"]).read_text("utf-8").splitlines()[x["line"] - 1 : x["end_line"]]
        body = re.sub(r"#.*", "", "\n".join(lines))
        who = (Path(x["path"]).name, x["name"])
        out["funciones"][who] += 1
        out["números"].update((*who, norm(n)) for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", body))
        out["órdenes"].update((*who, m) for m in re.findall(r"(\w+)\s*\(", body) if m not in {"func", "if", "and", "or", x["name"]})
    return out


def main() -> None:
    show = "-v" in sys.argv
    a, b = (Path(x).resolve() for x in [x for x in sys.argv[1:] if x != "-v"][:2])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        one, two = facts(a, Path(t) / "a"), facts(b, Path(t) / "b")
    print(f"{'':12}{'original':>9}{'iguales':>9}{'faltan':>8}{'sobran':>8}")
    for k in one:
        same = sum((one[k] & two[k]).values())
        lost, extra = one[k] - two[k], two[k] - one[k]
        print(f"{k:12}{one[k].total():>9}{same:>9}{lost.total():>8}{extra.total():>8}")
        if show:
            print(*(f"    falta {x}" for x in list(lost)[:12]), *(f"    sobra {x}" for x in list(extra)[:12]), sep="\n")


if __name__ == "__main__":
    main()
