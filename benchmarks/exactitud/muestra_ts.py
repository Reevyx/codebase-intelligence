"""Como `muestra.py`, para JavaScript y TypeScript. Uso: python muestra_ts.py RAÍZ SALIDA CARPETA [SEMILLA]"""

import json
import random
import re
import sys
from pathlib import Path

import tree_sitter_javascript as js
import tree_sitter_typescript as ts
from tree_sitter import Language, Parser

LANGS = {".ts": ts.language_typescript(), ".tsx": ts.language_tsx(), ".js": js.language(), ".mjs": js.language(), ".jsx": js.language()}
TEST = re.compile(r"(^|/)(tests?|__tests__|runtime-tests|benchmarks?|examples?)/|\.(test|spec|bench)\.")
NAMED = {"function_declaration", "method_definition", "class_declaration", "variable_declarator"}


def calls(root: Path, path: Path):
    source = path.read_text("utf8", errors="replace")
    rel = path.relative_to(root).as_posix()
    stack = [(Parser(Language(LANGS[path.suffix])).parse(source.encode()).root_node, "")]
    while stack:
        n, scope = stack.pop()
        name = n.child_by_field_name("name") if n.type in NAMED else None
        inner = f"{scope}.{name.text.decode()}".strip(".") if name is not None else scope
        f = n.child_by_field_name("function" if n.type == "call_expression" else "constructor") if n.type in {"call_expression", "new_expression"} else None
        if f is not None and f.type != "import" and f.text != b"require":
            text = re.sub(r"\s+", "", f.text.decode()).replace("?.", ".").replace("!.", ".")
            yield {"path": rel, "line": f.end_point[0] + 1, "start": n.start_point[0] + 1, "text": text[:160], "scope": scope[:80]}
        stack.extend((c, inner) for c in reversed(n.named_children))


def main() -> None:
    root, out, folders = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3].split(",")
    rng = random.Random(int(sys.argv[4]) if len(sys.argv) > 4 else 2026)
    files = sorted(p for f in folders for p in (root / f).rglob("*") if p.suffix in LANGS and not p.name.endswith(".d.ts") and "node_modules" not in p.parts)
    groups: dict[str, list] = {"producto": [], "resto": []}
    for p in files:
        groups["resto" if TEST.search(p.relative_to(root).as_posix()) else "producto"] += calls(root, p)
    picked = []
    for (group, found), n in zip(groups.items(), (70, 30), strict=True):
        print(f"{group}: {len(found)} llamadas, se eligen {n}")
        picked += [{"group": group, **c} for c in rng.sample(found, n)]
    for i, c in enumerate(picked, 1):
        c["id"] = i
    out.write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf8")


if __name__ == "__main__":
    main()
