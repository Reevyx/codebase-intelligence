"""Elige llamadas al azar de un repositorio Python, sin consultar el análisis. Uso: muestra.py RAÍZ SALIDA [SEMILLA]"""

import ast
import json
import random
import sys
from pathlib import Path

GROUPS = {"producto": (("src",), 70), "resto": (("tests", "examples", "docs"), 30)}


def calls(root: Path, path: Path):
    tree = ast.parse(path.read_text(encoding="utf8"))

    def walk(node, scope):
        for child in ast.iter_child_nodes(node):
            named = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            if isinstance(child, ast.Call):
                f = child.func
                yield {
                    "path": path.relative_to(root).as_posix(),
                    # línea del nombre llamado: en una cadena de llamadas no es la de inicio
                    "line": f.end_lineno,
                    "start": child.lineno,
                    "text": ast.unparse(f)[:120],
                    "scope": scope,
                }
            yield from walk(child, f"{scope}.{child.name}".strip(".") if named else scope)

    yield from walk(tree, "")


def main() -> None:
    root, out = Path(sys.argv[1]), Path(sys.argv[2])
    rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 2026)
    picked = []
    for group, (folders, n) in GROUPS.items():
        found = [c for f in folders for p in sorted((root / f).rglob("*.py")) for c in calls(root, p)]
        print(f"{group}: {len(found)} llamadas, se eligen {n}")
        picked += [{"group": group, **c} for c in rng.sample(found, n)]
    for i, c in enumerate(picked, 1):
        c["id"] = i
    out.write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf8")


if __name__ == "__main__":
    main()
