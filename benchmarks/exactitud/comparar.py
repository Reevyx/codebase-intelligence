"""Llamadas internas que aparecen o desaparecen entre dos análisis del mismo repositorio. Uso: python comparar.py DATOS_ANTES DATOS_DESPUÉS [CUÁNTAS]"""

import random
import sqlite3
import sys


def load(data: str) -> set[tuple]:
    db = sqlite3.connect(f"{data}/codeintel.db")
    last = db.execute("SELECT max(id) FROM runs").fetchone()[0]
    return set(db.execute("SELECT path,line,dst FROM edges WHERE run_id=? AND upper(kind)='CALLS' AND dst LIKE 'sym:%'", (last,)))


def main() -> None:
    before, after = load(sys.argv[1]), load(sys.argv[2])
    size = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    for mark, title, found in (("-", "perdidas", before - after), ("+", "ganadas", after - before)):
        print(f"{title}: {len(found)}")
        for path, line, dst in sorted(random.Random(1).sample(sorted(found), min(size, len(found)))):
            print(f"  {mark} {path}:{line} -> {dst[4:]}")


if __name__ == "__main__":
    main()
