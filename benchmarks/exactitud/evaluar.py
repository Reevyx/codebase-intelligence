"""Compara el análisis con llamadas anotadas a mano. Uso (desde backend): python ../benchmarks/exactitud/evaluar.py REPO ANOTACION DATOS"""

import json
import sys
from collections import Counter
from pathlib import Path

from codeintel.api.app import Services
from codeintel.config import Settings


def judge(c: dict, edges: list, unresolved: set) -> str:
    """acierto | error | sin resolver. Un destino interno falso es un error, sea cual sea la verdad."""
    at = {c["line"], c["start"]}
    text = c["text"]
    here = [e for e in edges if e.line in at]
    inside = [e for e in here if e.dst.startswith("sym:")]
    if c["truth"] == "interno":
        want = "sym:" + c["target"]
        if any(e.dst in {want, want.removesuffix(".__init__")} for e in inside):
            return "acierto"
        if any(line in at and t == text for line, t in unresolved):
            return "sin resolver"
        return "error" if here else "sin resolver"
    if any(e.detail == text and not e.origin.startswith("instanciación") for e in inside):
        return "error"
    compound = any(x in text for x in "([`'\"")
    if c["truth"] == "dinámico":
        return "acierto"  # lo correcto es no afirmar un destino
    return "sin resolver" if any(line in at and (t == text or (compound and t.rsplit(".", 1)[-1] == text.rsplit(".", 1)[-1])) for line, t in unresolved) else "acierto"


def main() -> None:
    repo, truth, data = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text("utf8")), Path(sys.argv[3])
    s = Services(Settings(data_dir=data))
    p = s.store.project(s.store.add_project(repo.name, str(repo.resolve()), "local"))
    run = s.store.run(s.indexer.start(p, wait=True))
    assert run["status"] == "done", run["error"]
    table: Counter = Counter()
    for c in truth:
        edges = s.store.edges(run["id"], "kind='CALLS' AND path=?", c["path"])
        missing = {(u["line"], u["text"]) for u in s.store.rows("SELECT line,text FROM unresolved WHERE run_id=? AND path=?", run["id"], c["path"])}
        verdict = judge(c, edges, missing)
        table[c["group"], c["truth"], verdict] += 1
        if verdict != "acierto":
            print(f"{verdict:13} {c['id']:>3} {c['path']}:{c['line']} {c['text'][:60]} -> {c.get('target', c['truth'])}")
    print("\ngrupo      verdad     acierto  error  sin resolver")
    for g, t in sorted({k[:2] for k in table}):
        print(f"{g:10} {t:10} {table[g, t, 'acierto']:7} {table[g, t, 'error']:6} {table[g, t, 'sin resolver']:13}")
    print("total llamadas:", run["meta"].get("calls") or run["meta"].get("stats") or list(run["meta"]))


if __name__ == "__main__":
    main()
