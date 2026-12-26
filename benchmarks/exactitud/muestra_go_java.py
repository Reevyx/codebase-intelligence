"""Como `muestra.py`, para Go y Java. Uso: python muestra_go_java.py RAÍZ SALIDA PRODUCTO PRUEBAS [SEMILLA]"""

import json
import random
import re
import sys
from pathlib import Path

import tree_sitter_go as go
import tree_sitter_java as java
from tree_sitter import Language, Parser

LANGS = {".go": go.language(), ".java": java.language()}
TEST = re.compile(r"(^|/)(tests?|examples?|_examples|benchmarks?)/|_test\.go$|Tests?\.java$")
NAMED = {"function_declaration", "method_declaration", "class_declaration", "constructor_declaration", "interface_declaration", "enum_declaration"}


def target(n) -> tuple[str, int] | None:
    """Texto de lo llamado y línea donde está el nombre."""
    if n.type == "call_expression":
        f = n.child_by_field_name("function")
        return None if f.type in {"func_literal", "parenthesized_expression", "slice_type"} else (f.text.decode(), f.end_point[0] + 1)
    if n.type == "method_invocation":
        obj, name = n.child_by_field_name("object"), n.child_by_field_name("name")
        return (f"{obj.text.decode()}." if obj else "") + name.text.decode(), name.end_point[0] + 1
    if n.type == "object_creation_expression":
        t = n.child_by_field_name("type")
        return "new " + re.sub(r"<[\s\S]*", "", t.text.decode()), t.end_point[0] + 1
    if n.type == "explicit_constructor_invocation":
        return n.child_by_field_name("constructor").text.decode(), n.start_point[0] + 1
    return None


def label(text: str) -> str:
    """La misma etiqueta que usa el producto: `(…).m` si lo llamado no es una cadena simple de nombres."""
    if text.startswith("new ") and re.fullmatch(r"[\w.]+", text[4:].strip()):
        return "new " + text[4:].strip()
    flat = re.sub(r"\s+", "", text)
    return flat if re.fullmatch(r"[\w.]+", flat) else "(…)." + re.search(r"\w*$", flat).group()


def calls(root: Path, path: Path):
    rel = path.relative_to(root).as_posix()
    stack = [(Parser(Language(LANGS[path.suffix])).parse(path.read_bytes()).root_node, "")]
    while stack:
        n, scope = stack.pop()
        name = n.child_by_field_name("name") if n.type in NAMED else None
        inner = f"{scope}.{name.text.decode()}".strip(".") if name is not None else scope
        if found := target(n):
            text = label(found[0])
            yield {"path": rel, "line": found[1], "start": n.start_point[0] + 1, "text": text, "scope": scope[:80]}
        stack.extend((c, inner) for c in reversed(n.named_children))


def main() -> None:
    root, out, sizes = Path(sys.argv[1]), Path(sys.argv[2]), (int(sys.argv[3]), int(sys.argv[4]))
    rng = random.Random(int(sys.argv[5]) if len(sys.argv) > 5 else 2026)
    groups: dict[str, list] = {"producto": [], "resto": []}
    for p in sorted(p for p in root.rglob("*") if p.suffix in LANGS):
        groups["resto" if TEST.search(p.relative_to(root).as_posix()) else "producto"] += calls(root, p)
    picked = []
    for (group, found), n in zip(groups.items(), sizes, strict=True):
        print(f"{group}: {len(found)} llamadas, se eligen {n}")
        picked += [{"group": group, **c} for c in rng.sample(found, n)]
    for i, c in enumerate(picked, 1):
        c["id"] = i
    out.write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf8")


if __name__ == "__main__":
    main()
