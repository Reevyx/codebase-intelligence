"""Segunda opinión sobre una réplica: compara el texto de los archivos, sin pasar por el lector de la aplicación.

    python lineas.py ORIGINAL REPLICA [-v]

`comparar.py` usa el mismo lector que redacta el encargo, así que no ve lo que ese lector se calla. Esto sí.
"""

import re
import sys
from collections import Counter
from pathlib import Path


def line(text: str) -> str:
    text = re.sub(r" (?:unique_id|uid|load_steps|index|format)=[^\s\]]+", "", text)
    text = re.sub(r'(?:Sub|Ext)Resource\(\s*"?[^")]*"?\s*\)', "Recurso", text)
    text = re.sub(r'\bid="?\w+"?', "", re.sub(r'preload\("[^"]*"\)', "preload", text))
    return re.sub(r"\s+", "", re.sub(r"(?<![\w.])(\d+)\.0(?!\d)", r"\1", text))


def lines(path: Path) -> Counter:
    if not path.is_file():
        return Counter()
    text = path.read_text("utf-8")
    if path.suffix == ".tscn":  # un valor escrito en varias líneas es el mismo que en una
        text = re.sub(r'\n(?=[}\]"),]|\s)', "", text)
    else:
        text = re.sub(r"(?<=[\[{(,])\s*\n\s*|\n\s*(?=[\]})])", "", re.sub(r"\s#.*$", "", text, flags=re.M))
    found = (line(re.sub(r"\s#.*$", "", x)) for x in text.splitlines())
    return Counter(x for x in found if x and not x.startswith(("#", "[gd_scene", "[ext_")))


def main() -> None:
    a, b = Path(sys.argv[1]), Path(sys.argv[2])
    for kind in ("*.tscn", "*.gd"):
        pairs = [(lines(p), lines(b / p.relative_to(a)), p) for p in sorted(a.rglob(kind)) if "addons" not in p.parts]
        total, same = sum(x.total() for x, _, _ in pairs), sum((x & y).total() for x, y, _ in pairs)
        print(f"{kind:7} {len(pairs)} archivos, {same} de {total} líneas iguales, {sum((y - x).total() for x, y, _ in pairs)} de más")
        if "-v" in sys.argv:
            for x, y, p in pairs:
                for sign, d in (("-", x - y), ("+", y - x)):
                    for ln in list(d.elements())[:10]:
                        print(f"   {sign} {p.name}: {ln[:150]}")


if __name__ == "__main__":
    main()
