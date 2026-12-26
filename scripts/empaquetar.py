"""Crea la aplicación para Windows: release/CodebaseIntelligence-Windows.zip, sin Python ni Node que instalar.

backend/.venv/Scripts/python scripts/empaquetar.py        (antes: npm run build en frontend)
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
WORK, OUT = ROOT / ".cache" / "pyinstaller", ROOT / "release"
NAME = "Codebase Intelligence"
LEEME = """Codebase Intelligence {version}

1. Descomprime esta carpeta donde quieras (por ejemplo, en tu disco externo).
2. Abre «{name}.exe».

Windows puede avisar de que no conoce al autor, porque el programa no está firmado.
Pulsa «Más información» y «Ejecutar de todas formas».

Tus proyectos se guardan en la carpeta «datos», junto al programa. Para desinstalar, borra la carpeta.
Al cerrar la ventana, el programa termina.

Código fuente: https://github.com/Reevyx/codebase-intelligence
"""


def main() -> None:
    from codeintel import __version__

    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("Falta compilar la interfaz: npm run build en frontend")
    launcher = WORK / "abrir.py"
    WORK.mkdir(parents=True, exist_ok=True)
    launcher.write_text("from codeintel.desktop import main\n\nmain()\n", "utf-8")
    sep = ";"
    PyInstaller.__main__.run([
        str(launcher), "--noconfirm", "--clean", "--onedir", "--windowed", f"--name={NAME}", f"--icon={ROOT / 'frontend/public/icon.ico'}",
        f"--paths={ROOT / 'backend'}", f"--distpath={WORK / 'dist'}", f"--workpath={WORK / 'build'}", f"--specpath={WORK}",
        f"--add-data={ROOT / 'frontend/dist'}{sep}frontend/dist", f"--add-data={ROOT / 'backend/codeintel/sandbox'}{sep}codeintel/sandbox",
        f"--splash={ROOT / 'scripts/abriendo.png'}", "--collect-submodules=uvicorn", *(f"--exclude-module={m}" for m in ("pytest", "mypy", "PIL", "numpy", "IPython", "setuptools")),
    ])  # fmt: skip
    folder = WORK / "dist" / NAME
    (folder / "LEEME.txt").write_text(LEEME.format(version=__version__, name=NAME), "utf-8-sig")
    for junk in folder.rglob("__pycache__"):
        shutil.rmtree(junk)
    OUT.mkdir(exist_ok=True)
    target = OUT / "CodebaseIntelligence-Windows.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                z.write(f, f"{NAME}/{f.relative_to(folder).as_posix()}")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (OUT / "CodebaseIntelligence-Windows.zip.sha256").write_text(f"{digest}  {target.name}\n", "utf-8")
    print(f"{target}: {target.stat().st_size / 1e6:.1f} MB\nsha256 {digest}")


if __name__ == "__main__":
    main()
