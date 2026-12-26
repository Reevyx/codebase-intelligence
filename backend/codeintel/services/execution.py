"""Análisis dinámico: ejecuta las pruebas de un repositorio Python en una distribución de WSL dedicada y aislada.

El código ajeno nunca corre en este proceso ni en Windows. Sin el entorno preparado y comprobado, la función queda desactivada.
"""

from __future__ import annotations

import configparser
import hashlib
import io
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement

from ..config import FROZEN, PROJECT_ROOT, data_root
from ..ingestion.sources import Entry, GitSource, LocalSource, Source
from ..security.secrets import is_sensitive_name
from ..storage.db import Store
from .graphs import GraphService, RunGraph
from .indexer import decode, stable_hash
from .insight import secondary
from .trace import clean_trace, interpret

log = logging.getLogger("codeintel.execution")

DISTRO = "codeintel-sandbox"
PROGRAMS = Path(__file__).resolve().parents[1] / "sandbox"
MARKER = (data_root() if FROZEN else PROJECT_ROOT) / "sandbox" / "estado.json"
MEMORY, PIDS = 1536 * 1024 * 1024, 256
MAX_REPO, MAX_FILE, MAX_SECONDS = 200_000_000, 20_000_000, 900
SETUP = "Solo está en la instalación desde el código fuente, con scripts\\sandbox.ps1." if FROZEN else "Prepáralo con scripts\\sandbox.ps1."
PYTEST_CONFIG = ("pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")

# Lo único que corre como root: crea el cgroup con los límites y suelta los privilegios antes de leer nada del repositorio.
PRELUDE = f"""set -e
cd /sys/fs/cgroup
for old in codeintel-*; do rmdir "$old" 2>/dev/null || true; done
echo "+memory +pids" > cgroup.subtree_control
g=codeintel-$$; mkdir $g
echo {MEMORY} > $g/memory.max; echo 0 > $g/memory.swap.max; echo {PIDS} > $g/pids.max
echo $$ > $g/cgroup.procs
cd /
exec setpriv --reuid=ejecutor --regid=ejecutor --clear-groups --no-new-privs --inh-caps=-all --bounding-set=-all \
env -i PATH=/usr/bin:/bin LANG=C.UTF-8 python3 -I -c 'import sys
n = int(sys.stdin.buffer.readline())
exec(compile(sys.stdin.buffer.read(n), "runner.py", "exec"))'"""


class ExecutionError(ValueError):
    pass


# --- disponibilidad ---


def fingerprint() -> str:
    """Identifica la preparación del entorno. Si cambia el guion, hay que repetirla."""
    return hashlib.sha256((PROGRAMS / "provision.sh").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def _registered() -> bool:
    """Consulta el registro: preguntar a `wsl` despertaría la máquina virtual."""
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                with winreg.OpenKey(root, winreg.EnumKey(root, i)) as k:
                    if winreg.QueryValueEx(k, "DistributionName")[0] == DISTRO:
                        return True
    except OSError:
        return False
    return False


def status() -> dict:
    def off(reason: str) -> dict:
        return {"available": False, "reason": f"{reason} Mientras tanto, el código analizado nunca se ejecuta."}

    if not shutil.which("wsl"):
        return off("Este equipo no tiene WSL, que es donde se aísla la ejecución.")
    if not _registered():
        return off(f"Falta el entorno aislado. {SETUP}")
    try:
        marker = json.loads(MARKER.read_text("utf-8"))
        ok = marker["fingerprint"] == fingerprint() and marker["checks"] and all(v is True for v in marker["checks"].values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return off(f"El entorno aislado existe, pero su aislamiento no está comprobado. {SETUP}")
    if not ok:
        return off(f"El entorno aislado no superó la comprobación o está desactualizado. {SETUP}")
    return {"available": True, "reason": "Entorno aislado en WSL, sin red ni acceso a tus discos. Se comprueba antes de cada ejecución."}


# --- comunicación con el ejecutor ---


def exchange(request: dict, tar: bytes, on_event: Callable[[dict], None], cancelled: threading.Event, limit: float) -> dict:
    """Lanza el ejecutor y entrega sus sucesos. Cerrar su entrada basta para que mate todo lo que lanzó."""
    programs = {n: (PROGRAMS / n).read_text("utf-8") for n in ("ci_trace.py", "probe.py")}
    runner = (PROGRAMS / "runner.py").read_bytes()
    head = json.dumps({**request, "programs": programs, "tar_bytes": len(tar)}).encode()
    env = {k: v for k, v in os.environ.items() if k != "WSLENV"}  # WSLENV pasaría variables de Windows a Linux
    p = subprocess.Popen(
        ["wsl", "-d", DISTRO, "-u", "root", "--cd", "/", "--exec", "/bin/sh", "-c", PRELUDE],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**env, "WSL_UTF8": "1"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    stdin, stdout, stderr = p.stdin, p.stdout, p.stderr
    if stdin is None or stdout is None or stderr is None:
        raise ExecutionError("No se pudo hablar con WSL.")
    errors: list[bytes] = []
    collector = threading.Thread(target=lambda: errors.append(stderr.read()[-4000:]), daemon=True)
    collector.start()
    done, expired = threading.Event(), threading.Event()

    def close() -> None:
        try:
            stdin.close()
        except (OSError, ValueError):
            pass

    def guard() -> None:
        end = time.monotonic() + limit
        while not done.wait(0.3):
            if time.monotonic() > end:
                expired.set()
            if cancelled.is_set() or expired.is_set():
                close()
                if not done.wait(10):
                    p.kill()
                return

    threading.Thread(target=guard, daemon=True).start()
    outcome: dict | None = None
    try:
        try:
            stdin.write(f"{len(runner)}\n".encode() + runner + head + b"\n")
            stdin.write(tar)
            stdin.flush()
        except (OSError, ValueError):
            pass  # el motivo está en la salida de error
        for line in stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if "result" in event or "error" in event:
                outcome = event
                break
            on_event(event)
    finally:
        done.set()
        close()
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
    if cancelled.is_set():
        raise ExecutionError("Ejecución cancelada.")
    if expired.is_set():
        raise ExecutionError("El entorno aislado no respondió a tiempo.")
    if outcome is None:
        collector.join(2)
        detail = b"".join(errors).decode("utf-8", "replace").strip()
        raise ExecutionError(f"El entorno aislado se cerró sin dar resultados (código {p.returncode}). {detail[-800:]}")
    if "error" in outcome:
        raise ExecutionError(str(outcome["error"]))
    return outcome["result"]


def check_isolation() -> dict:
    """Ejecuta solo la comprobación del aislamiento y deja constancia para `status()`."""
    seen: dict[str, bool] = {}
    MARKER.unlink(missing_ok=True)
    exchange({"check_only": True, "metadata": {}}, make_tar({}), lambda e: seen.update(e.get("isolation", {})), threading.Event(), 180)
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    data = {"fingerprint": fingerprint(), "checks": seen, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    MARKER.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    return data


def make_tar(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


# --- preparación ---


def parse_packages(items: list[str]) -> list[str]:
    """Solo nombres y versiones: una URL o una opción de pip permitirían descargar código de cualquier sitio."""
    out = set()
    for text in filter(None, (i.strip() for i in items)):
        try:
            r = Requirement(text)
        except InvalidRequirement:
            raise ExecutionError(f"«{text[:80]}» no es un paquete válido. Escribe el nombre y, si quieres, la versión: pytest>=8") from None
        if r.url:
            raise ExecutionError(f"«{text[:80]}» apunta a una dirección. Solo se admiten paquetes de PyPI.")
        out.add(str(r))
    return sorted(out, key=str.lower)


def import_roots(paths: list[str]) -> list[str]:
    """Carpetas desde las que se importan los paquetes del repositorio. "" es la raíz."""
    packages = {p.rsplit("/", 1)[0] for p in paths if p.endswith("/__init__.py")}
    tops = {p for p in packages if (p.rsplit("/", 1)[0] if "/" in p else "") not in packages}
    roots = {p.rsplit("/", 1)[0] for p in tops if "/" in p}
    if any(p.startswith("src/") and p.endswith(".py") for p in paths):
        roots.add("src")
    return ["", *sorted(roots, key=lambda r: (r.count("/"), r))[:30]]


def fake_metadata(project: dict) -> dict[str, str]:
    """Para `importlib.metadata.version("paquete")` sin instalar el repositorio: nombre y versión, si están escritos."""
    name, version = project.get("name"), project.get("version")
    if not (isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", name)):
        return {}
    if not (isinstance(version, str) and re.fullmatch(r"[A-Za-z0-9.+!_-]{1,60}", version)):
        return {}
    folder = f"{re.sub(r'[-_.]+', '_', name)}-{version}.dist-info"
    return {f"{folder}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"}


KEEP_VALUE = ("-m", "-k", "--ignore", "--ignore-glob", "--deselect", "--import-mode")
KEEP_FLAG = ("--strict", "--strict-markers", "--strict-config", "--doctest-modules")


def kept_options(value: Any) -> list[str]:
    """De las opciones que el repositorio añade a pytest, solo las que eligen qué pruebas se ejecutan y cómo se importan.

    Las demás suelen exigir complementos (cobertura, paralelismo) que faltan o falsean la traza.
    """
    try:
        words = [str(x) for x in value] if isinstance(value, list) else shlex.split(str(value or ""))
    except ValueError:
        return []
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w in KEEP_FLAG or (w.startswith("--") and "=" in w and w.split("=")[0] in KEEP_VALUE):
            out.append(w)
        elif w in KEEP_VALUE and i + 1 < len(words):
            out += [w, words[i + 1]]
            i += 1
        i += 1
    return out


def repo_options(name: str, text: str, tool: Any) -> Any:
    """`addopts` tal como está escrito en el archivo de configuración."""
    if name == "pyproject.toml":
        block = tool.get("pytest") if isinstance(tool, dict) else None
        options = block.get("ini_options", block) if isinstance(block, dict) else {}
        return options.get("addopts", "") if isinstance(options, dict) else ""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(text)
    except configparser.Error:
        return ""
    return parser.get("tool:pytest" if name == "setup.cfg" else "pytest", "addopts", fallback="")


def pytest_args(targets: list[str], kept: list[str] | None = None) -> list[str]:
    return ["-q", "--color=no", "-p", "ci_trace", "-p", "no:cacheprovider", "-o", "addopts=", *(kept or []), *targets]


class ExecutionService:
    def __init__(self, store: Store, graphs: GraphService):
        self.store, self.graphs = store, graphs
        self._jobs: dict[int, dict] = {}
        self._cancel: dict[int, threading.Event] = {}
        self._lock = threading.Lock()

    # --- plan: qué se ejecutaría exactamente ---

    def plan(self, project: dict, run: dict) -> dict:
        g = self.graphs.get(run["id"])
        tests = [p for p, f in g.files.items() if f.category == "test" and f.language == "python"]
        folder, meta, kept = self._folder(project, run, g)
        packages, omitted = self._packages(run, str(meta.get("name") or ""), folder)
        return {
            "supported": bool(tests),
            "reason": "" if tests else "No hay archivos de prueba en Python. De momento solo se ejecutan pruebas de Python con pytest.",
            "tests": len(tests),
            "folder": folder,
            "kept_options": kept,
            "command": f"python -m pytest {shlex.join(pytest_args([], kept))}",
            "packages": packages,
            "omitted_packages": omitted,
            "requires_python": str(meta.get("requires-python") or ""),
            "memory_mb": MEMORY // 1024 // 1024,
            "max_seconds": MAX_SECONDS,
        }

    def _packages(self, run: dict, own: str, folder: str) -> tuple[list[str], list[str]]:
        """Dependencias declaradas que hacen falta para las pruebas. Las demás se nombran, para poder añadirlas."""
        found: dict[str, str] = {}
        omitted = set()
        declared = [d for d in self.store.dependencies(run["id"]) if d.ecosystem == "pypi"]

        def near(path: str) -> bool:
            """Las del proyecto que se prueba: su carpeta, la raíz o una carpeta «requirements». No las de ejemplos."""
            return re.sub(r"(^|/)requirements$", "", path.rpartition("/")[0]) in {"", folder}

        # El manifiesto manda sobre los archivos de versiones fijadas.
        declared = [d for d in declared if near(d.path)] or [d for d in declared if not secondary(d.path)]
        declared.sort(key=lambda d: (not d.path.endswith("pyproject.toml"), d.path.count("/"), d.path, d.line))
        for d in declared:
            key = re.sub(r"[-_.]+", "-", d.name).lower()
            if key == re.sub(r"[-_.]+", "-", own).lower():
                continue
            if not d.public or not (d.scope in {"runtime", "dev"} or re.search(r"test|dev", d.scope)):
                omitted.add(d.name)
                continue
            try:
                text = parse_packages([f"{d.name}{d.spec}"])[0]
            except (ExecutionError, IndexError):
                text = d.name
            if key not in found or found[key].lower() == d.name.lower():  # una versión concreta mejora un nombre suelto
                found[key] = text
        if found:
            found.setdefault("pytest", "pytest")
        return sorted(found.values(), key=str.lower), sorted(omitted - set(found))

    def _folder(self, project: dict, run: dict, g: RunGraph) -> tuple[str, dict, list[str]]:
        """Carpeta con la configuración de pytest más cercana a la raíz, datos de su pyproject.toml y opciones que se conservan."""
        wanted = {p for p in g.files if p.rsplit("/", 1)[-1] in PYTEST_CONFIG}
        source = self._source(project, run)
        entries = [e for e in source.entries() if not e.skip and e.path in wanted] if run["ref"] else [Entry(p) for p in wanted]
        found, meta = [], {}
        for e, raw in source.read_many(sorted(entries, key=lambda e: (e.path.count("/"), e.path))[:200]):
            text = (decode(raw) if isinstance(raw, bytes) else "") or ""
            parent, _, name = e.path.rpartition("/")
            data: dict[str, Any] = {}
            if name == "pyproject.toml":
                try:
                    data = tomllib.loads(text)
                except tomllib.TOMLDecodeError:
                    continue
                if isinstance(p := data.get("project"), dict):
                    meta[parent] = p
            tool = data.get("tool")
            marks = {"pytest.ini": "", "tox.ini": "[pytest]", "setup.cfg": "[tool:pytest]"}
            if (isinstance(tool, dict) and "pytest" in tool) or (name in marks and marks[name] in text):
                found.append((len(Path(parent).parts), PYTEST_CONFIG.index(name), parent, repo_options(name, text, tool)))
        _, _, folder, options = min(found, key=lambda f: f[:3]) if found else (0, 0, "", "")
        return folder, meta.get(folder) or meta.get("") or {}, kept_options(options)

    def _source(self, project: dict, run: dict) -> Source:
        root, exclude = Path(project["root"]), project["settings"].get("exclude", [])
        return GitSource(root, run["commit_sha"], exclude) if run["ref"] else LocalSource(root, exclude)

    def _collect(self, project: dict, run: dict, g: RunGraph) -> tuple[dict[str, bytes], list[str]]:
        """Archivos que se copian al entorno aislado. Los sensibles se quedan fuera, y se rechaza un código distinto del analizado."""
        source = self._source(project, run)
        entries, left_out, total = [], [], 0
        for e in source.entries():
            if e.skip:
                continue
            if is_sensitive_name(e.path.rsplit("/", 1)[-1]) or e.size > MAX_FILE:
                left_out.append(e.path)
                continue
            total += e.size
            if total > MAX_REPO:
                raise ExecutionError(f"El repositorio supera {MAX_REPO // 1_000_000} MB. Añade exclusiones en los ajustes.")
            entries.append(e)
        files, changed = {}, []
        for e, raw in source.read_many(entries):
            if not isinstance(raw, bytes):
                left_out.append(e.path)
                continue
            files[e.path] = raw
            if e.path.endswith(".py"):
                record = g.files.get(e.path)
                if record is None or (record.sha and record.sha != stable_hash(decode(raw) or "")):
                    changed.append(e.path)
        if changed:
            names = ", ".join(changed[:3]) + (" y otros" if len(changed) > 3 else "")
            raise ExecutionError(f"El código cambió desde el análisis ({names}). Vuelve a analizar antes de ejecutar.")
        return files, left_out

    @staticmethod
    def _targets(target: str, folder: str, g: RunGraph) -> list[str]:
        def exists(p: str) -> bool:
            return p in g.files or any(f.startswith(p + "/") for f in g.files)

        out = []
        for t in target.split():
            path, sep, name = t.partition("::")
            path = path.replace("\\", "/").rstrip("/")
            full = path if exists(path) else f"{folder}/{path}" if folder else path
            if t.startswith("-") or not exists(full):
                raise ExecutionError(f"«{t[:120]}» no es una carpeta ni un archivo del repositorio.")
            out.append(f"/work/{full}{sep}{name}")
        return out

    # --- ejecución ---

    def start(
        self, project: dict, run: dict, packages: list[str], download: bool, target: str = "", seconds: int = 300, wait: bool = False
    ) -> dict:
        state = status()
        if not state["available"]:
            raise ExecutionError(state["reason"])
        plan = self.plan(project, run)
        if not plan["supported"]:
            raise ExecutionError(plan["reason"])
        options = {
            "packages": parse_packages(packages),
            "download": download,
            "targets": self._targets(target, plan["folder"], self.graphs.get(run["id"])),
            "seconds": max(10, min(seconds, MAX_SECONDS)),
            "folder": plan["folder"],
            "kept": plan["kept_options"],
        }
        with self._lock:
            if any(j["status"] == "running" for j in self._jobs.values()):
                raise ExecutionError("Ya hay una ejecución en marcha. Espera a que termine o cancélala.")
            job: dict = {"status": "running", "phase": "Preparando", "error": "", "run_id": run["id"], "isolation": {}}
            self._jobs[project["id"]] = job
            cancel = self._cancel[project["id"]] = threading.Event()
        thread = threading.Thread(
            target=self._guarded, args=(project, run, options, job, cancel), daemon=True, name=f"exec-{project['id']}"
        )
        thread.start()
        if wait:
            thread.join()
        return dict(job)

    def cancel(self, pid: int) -> bool:
        job = self._jobs.get(pid)
        if not job or job["status"] != "running":
            return False
        self._cancel[pid].set()
        return True

    def job(self, pid: int) -> dict | None:
        job = self._jobs.get(pid)
        return dict(job) if job else None

    def _guarded(self, project: dict, run: dict, options: dict, job: dict, cancel: threading.Event) -> None:
        try:
            public, index = self._run(project, run, options, job, cancel)
            self.store.replace_records(run["id"], {"execution": [public], "execution_map": [index]})
            job.update(phase="Terminado", status="done")
        except ExecutionError as e:
            job.update(error=str(e), status="cancelled" if cancel.is_set() else "failed")
        except Exception as e:
            log.exception("ejecución aislada")
            job.update(error=f"Fallo inesperado: {type(e).__name__}: {e}", status="failed")

    def _run(self, project: dict, run: dict, options: dict, job: dict, cancel: threading.Event) -> tuple[dict, dict]:
        g = self.graphs.get(run["id"])
        files, left_out = self._collect(project, run, g)
        executable: dict[str, list[int]] = {}
        installed: list[str] = []

        def on_event(e: dict) -> None:
            if "phase" in e:
                job["phase"] = str(e["phase"])[:200]
            if "isolation" in e:
                job["isolation"] = {str(k): v is True for k, v in e["isolation"].items()}
            executable.update(e.get("executable", {}))
            installed.extend(str(x) for x in e.get("installed", []))

        packages, folder, args = options["packages"], options["folder"], pytest_args(options["targets"], options["kept"])
        request = {
            "check_only": False,
            "packages": packages,
            "download": options["download"],
            "env_key": hashlib.sha256("\n".join(packages).encode()).hexdigest()[:24],
            "roots": import_roots(list(files)),
            "folder": folder,
            "args": args,
            "seconds": options["seconds"],
            "metadata": fake_metadata(self._folder(project, run, g)[1]),
        }
        raw = exchange(request, make_tar(files), on_event, cancel, options["seconds"] + 1500)
        job["phase"] = "Comparando con el análisis estático"
        base = {
            "command": f"python -m pytest {shlex.join(args)}",
            "folder": folder,
            "packages": packages,
            "installed": installed,
            "left_out": left_out[:50],
            "isolation": job["isolation"],
            "executed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            **{k: raw.get(k) for k in ("exit_code", "seconds", "timed_out", "killed", "python", "output", "output_bytes")},
        }
        trace = clean_trace(raw.get("trace") or "", g)
        if trace is None:
            why = ": se quedó sin memoria" if raw.get("killed") else ": superó el tiempo máximo" if raw.get("timed_out") else ""
            return {**base, "traced": False, "note": f"La ejecución terminó sin entregar la traza{why}. Mira la salida del programa."}, {}
        public, index = interpret(g, trace, executable, folder, self.store.unresolved(run["id"], "path LIKE '%.py'"))
        return {**base, "traced": True, "note": "", **public}, index

    # --- consulta ---

    def result(self, rid: int) -> dict | None:
        found = self.store.records(rid, "execution")
        return found[-1] if found else None

    def symbol(self, rid: int, node: str) -> dict:
        """Qué se vio de un símbolo al ejecutar: quién lo llamó, a quién llamó y qué pruebas pasaron por él."""
        found = self.store.records(rid, "execution_map")
        if not found or not found[-1]:
            return {"traced": False}
        data, g = found[-1], self.graphs.get(rid)
        ids = data["ids"]
        at = ids.index(node) if node in ids else -1

        def rows(items: list[tuple[int, int, int]]) -> list[dict]:
            out = [{**g.node(ids[i]), "site": line, "count": n} for i, line, n in items]
            return sorted(out, key=lambda r: -r["count"])[:100]

        used = data["by_symbol"].get(str(at), [])
        return {
            "traced": True,
            "executed": at in data["ran"],
            "from_outside": at in data["entered"],
            "callers": rows([(a, line, n) for a, line, b, n in data["edges"] if b == at]),
            "callees": rows([(b, line, n) for a, line, b, n in data["edges"] if a == at]),
            "tests": [data["tests"][t] for t in used[:50]],
            "tests_total": len(used),
        }


if __name__ == "__main__":  # lo llama scripts/sandbox.ps1 al terminar de preparar el entorno
    try:
        report = check_isolation()
    except ExecutionError as e:
        sys.exit(str(e))
    for name, ok in report["checks"].items():
        print("bien " if ok else "FALLA", name)
