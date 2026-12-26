"""Ejecutor. Corre en la distribución dedicada, como usuario sin privilegios y dentro de un cgroup con límites.

Recibe por la entrada una línea JSON con la petición y luego un tar con el repositorio. Emite una línea JSON por suceso.
El código ajeno solo corre en `contained(..., network=False)`. Si se cierra la entrada, mata todo lo que lanzó.
"""

import fcntl
import io
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tarfile
import threading
import time

HOME = "/var/lib/codeintel"
OUTPUT_HEAD, OUTPUT_TAIL, TRACE_LIMIT = 20_000, 100_000, 40_000_000
MB = 1024 * 1024
current = None  # proceso en marcha, para poder cancelarlo


class Stop(Exception):
    pass


def emit(**data):
    sys.stdout.write(json.dumps(data) + "\n")
    sys.stdout.flush()


def kill():
    p = current
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def clean():
    shutil.rmtree(run_dir, ignore_errors=True)
    try:
        os.unlink(f"{run_dir}.cerrojo")
    except FileNotFoundError:
        pass


def watch_input():
    """El servidor mantiene abierta la entrada mientras quiere el resultado."""
    while os.read(0, 4096):
        pass
    kill()
    clean()
    os._exit(130)


def seccomp():
    """Filtro de llamadas al sistema. El aislamiento de red no cubre AF_VSOCK, que en WSL comunica con Windows."""
    if os.uname().machine != "x86_64":
        raise Stop("El aislamiento solo está preparado para procesadores x86-64.")
    # unshare, mount, umount2, pivot_root, ptrace, bpf, perf_event_open, keyctl y familia, io_uring, módulos, kexec, userfaultfd, setns
    denied = [
        272,
        165,
        166,
        155,
        101,
        321,
        298,
        248,
        249,
        250,
        425,
        426,
        427,
        175,
        313,
        176,
        246,
        320,
        323,
        308,
        428,
        429,
        430,
        431,
        432,
        442,
    ]
    families = [1, 2, 10, 16]  # unix, inet, inet6, netlink
    allow, deny, kill_it = 0x7FFF0000, 0x00050001, 0x80000000
    code = [(0x20, 0, 0, 4), (0x15, 1, 0, 0xC000003E), (0x06, 0, 0, kill_it), (0x20, 0, 0, 0), (0x35, 0, 1, 0x40000000), (0x06, 0, 0, deny)]
    for nr in denied:
        code += [(0x15, 0, 1, nr), (0x06, 0, 0, deny)]
    for nr in (41, 53):  # socket, socketpair
        code += [(0x15, 0, len(families) + 3, nr), (0x20, 0, 0, 16)]
        code += [(0x15, len(families) - i, 0, f) for i, f in enumerate(families)]
        code += [(0x06, 0, 0, deny), (0x06, 0, 0, allow)]
    code.append((0x06, 0, 0, allow))
    fd = os.memfd_create("filtro")
    os.write(fd, b"".join(struct.pack("HBBI", *c) for c in code))
    os.lseek(fd, 0, os.SEEK_SET)
    return fd


def contained(argv, binds, *, network=False, env=None, cwd="/work", workspace=0):
    """Orden de bubblewrap: solo se ve /usr en lectura y lo que se indique. Sin red salvo para descargar paquetes."""
    cmd = [
        "bwrap",
        "--unshare-user",
        "--disable-userns",
        "--unshare-ipc",
        "--unshare-pid",
        "--unshare-uts",
        "--unshare-cgroup",
        "--die-with-parent",
        "--new-session",
    ]
    if not network:
        cmd.append("--unshare-net")
    cmd += ["--uid", "1000", "--gid", "1000", "--hostname", "aislado", "--cap-drop", "ALL", "--clearenv"]
    cmd += ["--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64"]
    cmd += ["--dir", "/etc", "--proc", "/proc", "--dev", "/dev", "--size", str(256 * MB), "--tmpfs", "/tmp"]
    if os.path.isdir("/usr/lib/wsl"):
        cmd += ["--tmpfs", "/usr/lib/wsl"]
    for p in ("/etc/ld.so.cache", "/etc/alternatives", "/etc/passwd", "/etc/group", "/etc/localtime", "/etc/mime.types"):
        if os.path.exists(p):
            cmd += ["--ro-bind", p, p]
    if network:
        for p in ("/etc/ssl", "/etc/ca-certificates"):
            cmd += ["--ro-bind", p, p]
        cmd += ["--ro-bind", os.path.realpath("/etc/resolv.conf"), "/etc/resolv.conf"]
    if workspace:
        cmd += ["--size", str(workspace), "--tmpfs", "/work"]
    for kind, src, dst in binds:
        cmd += ["--bind" if kind == "rw" else "--ro-bind", src, dst]
    base = {"PATH": "/usr/bin:/bin", "HOME": "/tmp", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"}
    for k, v in {**base, **(env or {})}.items():
        cmd += ["--setenv", k, v]
    return [*cmd, "--remount-ro", "/", "--chdir", cwd, "--", *argv]


class Drain(threading.Thread):
    """Lee sin parar para no bloquear al proceso, pero guarda solo el principio y, si se pide, el final."""

    def __init__(self, stream, head, tail=0):
        super().__init__(daemon=True)
        self.stream, self.head, self.tail = stream, head, tail
        self.first, self.last, self.total = bytearray(), bytearray(), 0
        self.start()

    def run(self):
        while chunk := self.stream.read1(65536):
            self.total += len(chunk)
            room = max(self.head - len(self.first), 0)
            self.first += chunk[:room]
            if self.tail:
                self.last += chunk[room:]
                if len(self.last) > 2 * self.tail:
                    del self.last[: -self.tail]

    def text(self):
        cut = self.total > self.head + self.tail
        last = self.last[-self.tail :] if self.tail else b""
        gap = b"\n[... salida recortada ...]\n" if cut and self.tail else b""
        return bytes(self.first + gap + last).decode("utf-8", "replace")


def run(argv, seconds, fd=None):
    """(código, salida, bytes totales, segundos, agotado)"""
    global current
    t0, policy = time.monotonic(), seccomp()
    argv = [argv[0], "--seccomp", str(policy), *argv[1:]]
    current = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        pass_fds=(policy, fd) if fd else (policy,),
    )
    os.close(policy)
    if fd:
        os.close(fd)
    reader = Drain(current.stdout, OUTPUT_HEAD, OUTPUT_TAIL)
    expired = False
    try:
        current.wait(seconds)
    except subprocess.TimeoutExpired:
        expired = True
        kill()
        current.wait()
    reader.join(5)
    return current.returncode, reader.text(), reader.total, round(time.monotonic() - t0, 2), expired


def environment(req):
    """Entorno con los paquetes pedidos, reutilizable. La descarga tiene red pero no ve el repositorio; la instalación, al revés."""
    if not req["packages"]:
        return None
    env = f"{HOME}/envs/{req['env_key']}"
    if os.path.exists(f"{env}/completo"):
        os.utime(env)
        with open(f"{env}/completo") as f:
            emit(installed=json.load(f))
        return env
    if not req["download"]:
        raise Stop("Faltan los paquetes de las pruebas y no se autorizó su descarga.")
    shutil.rmtree(env, ignore_errors=True)
    wheels = f"{run_dir}/ruedas"
    os.mkdir(wheels)
    emit(phase="Descargando paquetes de PyPI")
    pip = ["/usr/bin/python3", "-I", "-m", "pip", "--disable-pip-version-check", "--no-input", "--no-cache-dir"]
    # Solo ruedas: un paquete con código fuente ejecutaría su instalador durante la descarga.
    code, out, *_ = run(
        contained(
            [*pip, "download", "--only-binary", ":all:", "--index-url", "https://pypi.org/simple", "-d", "/ruedas", "--", *req["packages"]],
            [("rw", wheels, "/ruedas")],
            network=True,
            cwd="/tmp",
        ),
        600,
    )
    if code:
        raise Stop("No se pudieron descargar los paquetes.\n" + out[-3000:])
    names = sorted(e.name for e in os.scandir(wheels))
    emit(phase="Instalando paquetes sin red", installed=names)
    os.mkdir(env)
    script = "python3 -m venv --without-pip /env && exec python3 -m pip --python /env/bin/python --disable-pip-version-check install --no-index --no-deps --no-compile /ruedas/*.whl"
    code, out, *_ = run(contained(["/bin/sh", "-c", script], [("ro", wheels, "/ruedas"), ("rw", env, "/env")], cwd="/tmp"), 600)
    if code:
        shutil.rmtree(env, ignore_errors=True)
        raise Stop("No se pudieron instalar los paquetes.\n" + out[-3000:])
    with open(f"{env}/completo", "w") as f:
        json.dump(names, f)
    old = sorted((e for e in os.scandir(f"{HOME}/envs") if e.is_dir()), key=lambda e: e.stat().st_mtime, reverse=True)[4:]
    for e in old:
        shutil.rmtree(e.path, ignore_errors=True)
    return env


def executable_lines(root):
    """Líneas que el intérprete puede ejecutar. Compilar no ejecuta nada, y se hace con la misma versión de Python."""
    found = {}
    for folder, _, names in os.walk(root):
        for n in names:
            if not n.endswith(".py"):
                continue
            path = os.path.join(folder, n)
            try:
                with open(path, "rb") as f:
                    todo = [compile(f.read(), path, "exec", dont_inherit=True)]
            except (SyntaxError, ValueError, OSError, RecursionError, MemoryError):
                continue
            lines = set()
            while todo:
                code = todo.pop()
                lines.update(ln for _, _, ln in code.co_lines() if ln)
                todo += [c for c in code.co_consts if type(c) is type(code)]
            found[os.path.relpath(path, root)] = sorted(lines)
    return found


def main(stdin):
    req = json.loads(stdin.readline())
    data = stdin.read(req["tar_bytes"])
    threading.Thread(target=watch_input, daemon=True).start()
    repo, trace = f"{run_dir}/repo", f"{run_dir}/trace"
    os.mkdir(repo)
    os.mkdir(trace)
    emit(phase="Copiando el repositorio al entorno aislado")
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(repo, filter="data")
    del data
    for name, text in req["programs"].items():
        with open(f"{trace}/{name}", "w") as f:
            f.write(text)
    for name, text in req["metadata"].items():  # solo nombre y versión, para importlib.metadata
        os.makedirs(f"{trace}/{os.path.dirname(name)}", exist_ok=True)
        with open(f"{trace}/{name}", "w") as f:
            f.write(text)

    binds = [("ro", repo, "/src"), ("ro", trace, "/trace")]
    emit(phase="Comprobando el aislamiento")
    code, out, *_ = run(contained(["/usr/bin/python3", "-I", "/trace/probe.py"], binds, workspace=16 * MB), 30)
    try:
        checks = json.loads(out)
    except ValueError:
        raise Stop("No se pudo comprobar el aislamiento, así que no se ha ejecutado nada.\n" + out[-1500:]) from None
    checks["Límite de memoria y de procesos"] = limited()
    emit(isolation=checks)
    if code or not all(checks.values()):
        failed = ", ".join(k for k, ok in checks.items() if not ok)
        raise Stop(f"El aislamiento no es completo ({failed}), así que no se ha ejecutado nada.")
    if req["check_only"]:
        return {"checked": True}

    env = environment(req)
    if env:
        binds.append(("ro", env, "/env"))
    python = "/env/bin/python" if env else "/usr/bin/python3"
    emit(phase="Ejecutando las pruebas", executable=executable_lines(repo))
    r, w = os.pipe()
    reader = Drain(os.fdopen(r, "rb"), TRACE_LIMIT)
    variables = {
        "PYTHONPATH": ":".join(["/trace", *("/work/" + p if p else "/work" for p in req["roots"])]),
        "CI_TRACE_FD": str(w),
        "CI_TRACE_SECONDS": str(req["seconds"]),
    }
    argv = ["/bin/sh", "-c", 'cp -R /src/. /work/ && cd "/work/$0" && exec "$@"', req["folder"], python, "-m", "pytest", *req["args"]]
    code, out, total, seconds, expired = run(contained(argv, binds, env=variables, workspace=512 * MB), req["seconds"] + 15, w)
    reader.join(10)
    return {
        "exit_code": code,
        "output": out,
        "output_bytes": total,
        "seconds": seconds,
        "timed_out": expired or code == 124,
        "killed": oom_kills(),
        "trace": reader.text() if reader.total <= TRACE_LIMIT else "",
        "python": sys.version.split()[0],
    }


def group():
    with open("/proc/self/cgroup") as f:
        return "/sys/fs/cgroup" + f.read().strip().split("::", 1)[1]


def limited():
    try:
        return all(open(f"{group()}/{n}").read().strip() != "max" for n in ("memory.max", "pids.max", "memory.swap.max"))
    except OSError:
        return False


def oom_kills():
    try:
        return int(dict(x.split() for x in open(f"{group()}/memory.events"))["oom_kill"])
    except (OSError, KeyError, ValueError):
        return 0


if os.getuid() == 0:
    sys.exit("el ejecutor no corre como root")
os.umask(0o077)
os.makedirs(f"{HOME}/runs", exist_ok=True)


def locked(folder):
    """Cerrojo que el núcleo suelta cuando muere el proceso, incluso tras un corte de luz. None si lo tiene otro."""
    fd = os.open(f"{folder}.cerrojo", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


for stale in list(os.scandir(f"{HOME}/runs")):  # copias que dejó una ejecución muerta sin poder limpiar
    if stale.is_dir(follow_symlinks=False) and (fd := locked(stale.path)) is not None:
        shutil.rmtree(stale.path, ignore_errors=True)
        os.unlink(f"{stale.path}.cerrojo")
        os.close(fd)
run_dir = f"{HOME}/runs/{os.getpid()}-{time.time_ns()}"
lock = locked(run_dir)  # antes de crear la carpeta: nadie la verá sin dueño
os.mkdir(run_dir)
try:
    emit(result=main(sys.stdin.buffer))
except Stop as e:
    emit(error=str(e))
except Exception as e:
    emit(error=f"Fallo del ejecutor: {type(e).__name__}: {e}")
finally:
    kill()
    clean()
