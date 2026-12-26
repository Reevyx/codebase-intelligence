"""Aplicación de escritorio: abre la interfaz en una ventana propia y termina cuando se cierra."""

from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn

from . import __version__
from .api.app import create_app
from .config import Settings, data_root

PORTS = range(8765, 8785)
log = logging.getLogger("codeintel.desktop")


def running(port: int) -> bool:
    """Hay ya una copia de esta misma versión abierta en ese puerto."""
    try:
        d = httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1, trust_env=False).json()
        return d.get("version") == __version__ and d.get("data") == str(data_root())
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def browser() -> str | None:
    """Edge viene con Windows; si no, Chrome. Ambos saben mostrar una página como ventana sin barras."""
    folders = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    options = [
        Path(f) / p for p in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe") for f in folders if f
    ]
    return next((str(p) for p in options if p.is_file()), None) or shutil.which("msedge") or shutil.which("chrome")


def close_splash() -> None:
    """Quita el aviso «Abriendo» que el ejecutable muestra mientras carga."""
    try:
        import pyi_splash  # type: ignore[import-not-found]  # solo existe dentro del ejecutable

        pyi_splash.close()
    except (ImportError, RuntimeError, OSError):
        pass


def show(url: str, profile: Path) -> bool:
    """Abre la ventana y espera a que se cierre. Falso si no hay con qué abrirla."""
    exe = browser()
    if not exe:
        return False
    args = [exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1360,880", "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--disable-sync"]  # fmt: skip
    started = time.monotonic()
    subprocess.run(args, check=False, stdin=subprocess.DEVNULL)
    if time.monotonic() - started < 3:  # se la pasó a otro proceso del mismo perfil: aquí no hay nada que esperar
        log.info("la ventana la gestiona otro proceso")
        return False
    return True


def message(url: str) -> None:
    """Sin ventana propia: la interfaz va al navegador y este aviso permite terminar."""
    webbrowser.open(url)
    import tkinter as tk

    root = tk.Tk()
    root.title("Codebase Intelligence")
    tk.Label(root, text="La aplicación está abierta en tu navegador.\nCierra esta ventana para terminar.", padx=28, pady=20).pack()
    tk.Button(root, text="Abrir otra vez", command=lambda: webbrowser.open(url), padx=12, pady=4).pack(pady=(0, 18))
    root.mainloop()


def main() -> None:
    settings = Settings()
    settings.ensure()
    logging.basicConfig(filename=settings.data_dir / "registro.txt", filemode="w", encoding="utf-8", level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")  # fmt: skip
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if sys.stdout is None:  # ejecutable sin consola
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    window = settings.data_dir / "ventana"
    if (port := next((p for p in PORTS if not free(p) and running(p)), None)) is not None:
        close_splash()
        show(f"http://127.0.0.1:{port}/", window)
        return
    port = next(p for p in PORTS if free(p))
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_config=None, access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.05)
    if not server.started:
        raise SystemExit("No se pudo iniciar. Mira registro.txt en la carpeta de datos.")
    url = f"http://127.0.0.1:{port}/"
    log.info("abierta en %s", url)
    close_splash()
    if "--sin-ventana" in sys.argv:
        thread.join()
    elif not show(url, window):
        message(url)
    server.should_exit = True
    thread.join(10)


if __name__ == "__main__":
    main()
