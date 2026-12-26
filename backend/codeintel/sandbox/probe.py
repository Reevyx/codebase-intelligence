"""Comprueba el aislamiento desde dentro, justo antes de cada ejecución. Si algo falla, el código ajeno no llega a correr."""

import json
import os
import socket
import subprocess


def reachable(host, port):
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


def writable(path):
    try:
        with open(os.path.join(path, ".prueba"), "w"):
            return True
    except OSError:
        return False


def lines(path):
    with open(path) as f:
        return f.read().splitlines()


def windows_channel():
    try:
        socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM).close()
        return True
    except OSError:
        return False


def runs_windows_programs():
    """WSL ejecuta cualquier archivo que empiece por MZ. Se intenta con uno vacío: aquí nadie debe atenderlo."""
    with open("/tmp/prueba.exe", "wb") as f:
        f.write(b"MZ" + bytes(1022))
    os.chmod("/tmp/prueba.exe", 0o700)
    try:
        return subprocess.run(["/tmp/prueba.exe"], capture_output=True, timeout=10, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


status = dict(x.split(":\t", 1) for x in lines("/proc/self/status") if ":\t" in x)
interfaces = {x.split(":")[0].strip() for x in lines("/proc/net/dev")[2:]}
visible = {int(p) for p in os.listdir("/proc") if p.isdigit()}
checks = {
    "Sin conexión a internet": not reachable("1.1.1.1", 443) and not reachable("8.8.8.8", 53),
    "Sin red local ni ruta hacia Windows": interfaces <= {"lo"} and len(lines("/proc/net/route")) <= 1,
    "Sin acceso a los discos de Windows": not os.path.exists("/mnt"),
    "Sin canal directo con Windows": not windows_channel(),
    "Sin poder lanzar programas de Windows": not any(os.path.exists(p) for p in ("/init", "/run/WSL", "/usr/lib/wsl/drivers"))
    and "WSL_INTEROP" not in os.environ
    and not runs_windows_programs(),
    "Sistema de solo lectura": not any(writable(p) for p in ("/", "/usr", "/usr/lib", "/etc", "/src", "/trace")),
    "Usuario sin privilegios": os.getuid() != 0
    and not int(status["CapEff"], 16)
    and not int(status["CapBnd"], 16)
    and status["NoNewPrivs"].strip() == "1",
    "Sin ver los procesos de fuera": len(visible) <= 4 and max(visible) < 50,
}
print(json.dumps(checks))
