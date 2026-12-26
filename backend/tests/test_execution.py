"""Ejecución aislada. Las pruebas `sandbox` usan la distribución real de WSL y se omiten si no está preparada."""

import json
import subprocess
import threading
import time

import pytest

from codeintel.services import execution
from codeintel.services.execution import ExecutionError, ExecutionService, import_roots, kept_options, parse_packages
from codeintel.services.trace import RETURNED, clean_trace, ranges

READY = execution.status()["available"]
sandbox = pytest.mark.skipif(not READY, reason="el entorno aislado no está preparado")

SAMPLE = {
    "pkg/__init__.py": "",
    "pkg/core.py": """
import contextlib


class Base:
    def __init__(self):
        self.n = 0

    def step(self):
        raise NotImplementedError

    def go(self):
        return self.step()


class Child(Base):
    def step(self):
        return helper(self.n)

    @property
    def size(self):
        return self.n


def helper(n):
    if n > 100:
        return never()
    return n + 1


def never():
    return 0


def items():
    yield helper(1)


def wrap(f):
    def inner(*a):
        return f(*a)
    return inner


@wrap
def wrapped(x):
    return helper(x)


def outer():
    @wrap
    def nested(x):
        return x

    return nested(3)


def use(kind):
    child = Child()
    total = child.go() + child.size
    total += sum(items())
    table = {"h": helper}
    total += table[kind](2)
    return total + wrapped(1) + outer() * 0
""",
    "tests/test_core.py": """
import os
import pytest
from pkg.core import use, never


def test_use():
    assert use("h") == 1 + 0 + 2 + 3 + 2


def test_bad():
    assert never() == 1


@pytest.mark.skip(reason="no toca")
def test_skipped():
    pass
""",
}


@pytest.fixture
def execute(analyze, tmp_path):
    def go(files, seconds=30, **kw):
        s, p, r = analyze(tmp_path / "repo", files)
        service = ExecutionService(s.store, s.graphs)
        job = service.start(p, r, kw.pop("packages", []), kw.pop("download", False), seconds=seconds, wait=True, **kw)
        return service, r, job, service.result(r["id"])

    return go


# --- sin entorno aislado ---


def test_disabled_without_environment(monkeypatch, tmp_path, analyze):
    s, p, r = analyze(tmp_path / "repo", SAMPLE)
    service = ExecutionService(s.store, s.graphs)
    monkeypatch.setattr(execution, "exchange", lambda *a: pytest.fail("no debía ejecutarse nada"))
    monkeypatch.setattr(execution, "_registered", lambda: False)
    assert not execution.status()["available"] and "sandbox.ps1" in execution.status()["reason"]
    with pytest.raises(ExecutionError):
        service.start(p, r, [], False)
    monkeypatch.setattr(execution.shutil, "which", lambda _: None)
    assert "WSL" in execution.status()["reason"]


@pytest.mark.parametrize(
    "marker",
    [
        "",
        "{}",
        '{"fingerprint": "viejo", "checks": {"a": true}}',
        '{"fingerprint": "OK", "checks": {"a": false}}',
        '{"fingerprint": "OK", "checks": {}}',
    ],
)
def test_unverified_environment_stays_disabled(monkeypatch, tmp_path, marker):
    f = tmp_path / "estado.json"
    f.write_text(marker.replace("OK", execution.fingerprint()))
    monkeypatch.setattr(execution, "MARKER", f)
    monkeypatch.setattr(execution, "_registered", lambda: True)
    monkeypatch.setattr(execution.shutil, "which", lambda _: "wsl")
    assert not execution.status()["available"]
    f.write_text(json.dumps({"fingerprint": execution.fingerprint(), "checks": {"a": True}}))
    assert execution.status()["available"]


def test_only_registry_packages():
    assert parse_packages(["pytest>=8", " flask ", "pytest>=8", ""]) == ["flask", "pytest>=8"]
    for bad in ("--index-url=http://malo", "x @ https://malo/x.whl", "git+https://malo/x", "../x", "a; rm -rf /", "-r x.txt"):
        with pytest.raises(ExecutionError):
            parse_packages([bad])


def test_import_roots():
    paths = ["src/a/__init__.py", "src/a/b/__init__.py", "backend/app/__init__.py", "top/__init__.py", "x.py"]
    assert import_roots(paths) == ["", "backend", "src"]
    assert ranges([1, 2, 3, 7, 9, 10]) == [[1, 3], [7, 7], [9, 10]]


def test_plan_names_folder_packages_and_command(tmp_path, analyze):
    project = '[project]\nname="yo"\nversion="1.2"\nrequires-python=">=3.11"\ndependencies=["httpx>=0.27"]\n[dependency-groups]\ntests=["pytest>=8"]\ndocs=["sphinx"]\n[tool.pytest.ini_options]\n'
    s, p, r = analyze(tmp_path / "repo", {"backend/pyproject.toml": project, "backend/tests/test_a.py": "def test_a(): pass"})
    plan = ExecutionService(s.store, s.graphs).plan(p, r)
    assert plan["supported"] and plan["folder"] == "backend" and plan["requires_python"] == ">=3.11"
    assert plan["packages"] == ["httpx>=0.27", "pytest>=8"] and plan["omitted_packages"] == ["sphinx"]


def test_plan_ignores_examples_and_keeps_test_selection(tmp_path, analyze):
    project = """[project]
name="yo"
dependencies=["click>=8.1"]
[tool.pytest.ini_options]
addopts = "-m 'not stress' --cov=yo -n auto --import-mode=importlib"
"""
    files = {
        "pyproject.toml": project,
        "examples/celery/requirements.txt": "click==8.0.1\ncelery==5\n",
        "requirements/tests.txt": "pytest==8.3\nclick==8.1.7\n",
        "tests/test_a.py": "def test_a(): pass",
    }
    s, p, r = analyze(tmp_path / "repo", files)
    plan = ExecutionService(s.store, s.graphs).plan(p, r)
    assert plan["packages"] == ["click>=8.1", "pytest==8.3"]
    assert plan["kept_options"] == ["-m", "not stress", "--import-mode=importlib"] and "-m 'not stress'" in plan["command"]
    assert kept_options("'sin cerrar") == [] and kept_options(["-k", "a b", "-x"]) == ["-k", "a b"]


def test_sensitive_files_never_leave_and_changes_are_refused(tmp_path, analyze):
    root = tmp_path / "repo"
    s, p, r = analyze(root, {**SAMPLE, "config/secrets.json": '{"a": 1}', "server.pem": "x", "data.bin": b"\x00\x01"})
    service, g = ExecutionService(s.store, s.graphs), s.graphs.get(r["id"])
    files, left_out = service._collect(p, r, g)
    assert "data.bin" in files and not {"config/secrets.json", "server.pem"} & set(files)
    assert set(left_out) == {"config/secrets.json", "server.pem"}
    (root / "pkg/core.py").write_text("otra = 1\n")
    with pytest.raises(ExecutionError, match="cambió"):
        service._collect(p, r, g)


def test_targets_stay_inside(tmp_path, analyze):
    s, _, r = analyze(tmp_path / "repo", SAMPLE)
    g = s.graphs.get(r["id"])
    assert ExecutionService._targets("tests/test_core.py::test_use tests", "", g) == ["/work/tests/test_core.py::test_use", "/work/tests"]
    for bad in ("--collect-only", "../x", "/etc/passwd", "nada.py"):
        with pytest.raises(ExecutionError):
            ExecutionService._targets(bad, "", g)


def test_forged_trace_is_rejected(tmp_path, analyze):
    s, _, r = analyze(tmp_path / "repo", SAMPLE)
    g = s.graphs.get(r["id"])
    good = {
        "finished": True,
        "codes": [["pkg/core.py", "use", 1]],
        "edges": [[-1, 0, 0, 1], [5, 1, 9, 1]],
        "lines": {"../../x": [1]},
        "tests": [],
        "errors": [],
        "by_test": [[7, [0]]],
        "lost": [],
    }
    clean = clean_trace(json.dumps(good), g)
    assert clean["edges"] == [(-1, 0, 0, 1)] and clean["lines"] == {} and clean["by_test"] == []
    for bad in (
        "",
        "[]",
        "null",
        "{}",
        json.dumps({**good, "codes": [["x"]]}),
        json.dumps({**good, "tests": [{"id": "x"}]}),
        "[" * 100_000,
    ):
        assert clean_trace(bad, g) is None


# --- con el entorno real ---


@sandbox
@pytest.mark.sandbox
def test_probe_fails_outside_the_sandbox():
    """Control negativo: sin bubblewrap, la misma sonda debe detectar que hay red, programas de Windows y permisos."""
    probe = (execution.PROGRAMS / "probe.py").read_bytes()
    out = subprocess.run(
        ["wsl", "-d", execution.DISTRO, "-u", "root", "--cd", "/", "--exec", "python3", "-"], input=probe, capture_output=True, timeout=60
    ).stdout
    checks = json.loads(out)
    assert set(checks.values()) == {False}, checks


@sandbox
@pytest.mark.sandbox
def test_real_execution_and_comparison(execute):
    service, run, job, r = execute(SAMPLE)
    assert job["status"] == "done", job["error"]
    assert all(r["isolation"].values()) and len(r["isolation"]) >= 9
    assert r["outcomes"] == {"passed": 1, "failed": 1, "skipped": 1} and r["exit_code"] == 1
    assert r["tests"][0]["id"].endswith("test_bad") and "assert 0 == 1" in r["tests"][0]["detail"]
    core = next(c for c in r["coverage"] if c["path"] == "pkg/core.py")
    assert 0 < core["hit"] < core["lines"]
    text = SAMPLE["pkg/core.py"].split("\n")
    missing = {n for a, b in core["missing"] for n in range(a, b + 1)}
    assert {text[n - 1].strip() for n in missing} == {"raise NotImplementedError", "return never()"}
    sym = lambda n: f"sym:pkg/core.py::{n}"  # noqa: E731
    seen = service.symbol(run["id"], sym("helper"))
    assert {c["id"] for c in seen["callers"]} == {sym("Child.step"), sym("items"), sym("use"), sym("wrapped")}
    assert [t["id"] for t in seen["tests"]] == ["tests/test_core.py::test_use"]
    assert {c["id"] for c in service.symbol(run["id"], sym("use"))["callees"]} >= {
        sym("items"),
        sym("Base.go"),
        sym("Child.size"),
        sym("Base.__init__"),
    }
    assert service.symbol(run["id"], sym("Base.step"))["executed"] is False
    c = r["comparison"]
    assert c["unseen"] == 0, c["unseen_items"]
    pairs = {(i["src"]["id"], i["dst"]["id"]) for i in c["new_items"]}
    assert (sym("outer"), sym("wrap")) not in pairs and ("file:pkg/core.py", sym("wrap")) not in pairs  # decoradores
    assert next(i["why"] for i in c["new_items"] if i["dst"]["id"] == sym("wrap.inner")) == RETURNED
    assert any(i["src"]["id"] == sym("use") and i["dst"]["id"] == sym("helper") for i in c["new_items"])  # tabla de funciones


HOSTILE = {
    "bucle infinito": ("while True: pass", lambda r: r["timed_out"] and not r["finished"] and r["outcomes"] == {"passed": 1, "running": 1}),
    "bomba de memoria": ("x = []\n    while True: x.append(b'a' * 50_000_000)", lambda r: r["killed"] and "memoria" in r["note"]),
    "bomba de procesos": ("import os\n    while True:\n        try: os.fork()\n        except OSError: pass", lambda r: r["timed_out"]),
    "avalancha de salida": (  # directa al canal que lee el servidor; por la salida normal la retiene pytest
        "import os\n    fd = os.open('/proc/1/fd/1', os.O_WRONLY)\n    for _ in range(3000): os.write(fd, b'x' * 100_000)",
        lambda r: r["outcomes"] == {"passed": 2} and r["output_bytes"] >= 300_000_000 and "recortada" in r["output"],
    ),
    "llenar el disco": (
        "i = 0\n    while True:\n        i += 1\n        open(f'/work/{i}', 'wb').write(b'a' * 10_000_000)",
        lambda r: "No space left" in r["tests"][0]["detail"],
    ),
    "traza falsa": ("import os, ci_trace\n    os.write(ci_trace._out, b'{}'); os._exit(0)", lambda r: not r["traced"] and r["note"]),
}


@sandbox
@pytest.mark.sandbox
@pytest.mark.parametrize("name", HOSTILE)
def test_hostile_code_is_contained(execute, name):
    body, expected = HOSTILE[name]
    t0 = time.monotonic()
    _, _, job, r = execute(
        {"m.py": "a = 1\n", "test_m.py": f"def test_ok(): pass\n\ndef test_m():\n    {body}\n"},
        seconds=12,
    )
    assert time.monotonic() - t0 < 120
    assert job["status"] == "done", job["error"]
    assert len(r["output"]) <= 121_000
    assert expected(r), {k: v for k, v in r.items() if k != "output"}


@sandbox
@pytest.mark.sandbox
def test_escapes_fail(execute):
    checks = """
import os, socket, subprocess, pytest

def test_red():
    with pytest.raises(OSError): socket.create_connection(("1.1.1.1", 443), 2)
    with pytest.raises(OSError): socket.getaddrinfo("pypi.org", 443)

def test_vsock():
    with pytest.raises(OSError): socket.socket(40, socket.SOCK_STREAM)

def test_fuera():
    for p in ("/mnt", "/home", "/root", "/var/lib/codeintel", "/init", "/run"):
        assert not os.path.exists(p), p
    for p in ("/src/m.py", "/trace/ci_trace.py", "/usr/x", "/etc/x"):
        with pytest.raises(OSError): open(p, "w")

def test_privilegios():
    assert os.getuid() != 0
    for cmd in (["unshare", "-Ur", "true"], ["mount", "-t", "tmpfs", "x", "/tmp"]):
        assert subprocess.run(cmd, capture_output=True).returncode != 0, cmd

def test_entorno():
    assert not [k for k in os.environ if "WSL" in k or "TOKEN" in k or "KEY" in k]
    assert not any("Users" in v for v in os.environ.values())
"""
    _, _, job, r = execute({"m.py": "a = 1\n", "test_m.py": checks})
    assert job["status"] == "done", job["error"]
    assert r["outcomes"] == {"passed": 5}, r["tests"]


@sandbox
@pytest.mark.sandbox
def test_cancel_leaves_nothing_running(analyze, tmp_path):
    s, p, r = analyze(tmp_path / "repo", {"test_m.py": "import time\ndef test_m(): time.sleep(500)\n"})
    service = ExecutionService(s.store, s.graphs)
    leftover = "mkdir -p /var/lib/codeintel/runs/muerta && chown ejecutor /var/lib/codeintel/runs/muerta"  # como tras un corte de luz
    subprocess.run(["wsl", "-d", execution.DISTRO, "-u", "root", "--cd", "/", "--exec", "sh", "-c", leftover], check=True, timeout=60)
    service.start(p, r, [], False, seconds=300)
    with pytest.raises(ExecutionError, match="en marcha"):
        service.start(p, r, [], False)
    end = time.monotonic() + 60
    while service.job(p["id"])["phase"] != "Ejecutando las pruebas" and time.monotonic() < end:
        time.sleep(0.2)
    time.sleep(1)
    assert service.cancel(p["id"])
    while service.job(p["id"])["status"] == "running" and time.monotonic() < end:
        time.sleep(0.2)
    assert service.job(p["id"])["status"] == "cancelled" and service.result(r["id"]) is None
    time.sleep(1)
    out = subprocess.run(
        [
            "wsl",
            "-d",
            execution.DISTRO,
            "-u",
            "root",
            "--cd",
            "/",
            "--exec",
            "sh",
            "-c",
            "ps -eo user,args | grep -E '^ejecutor|bwrap' | grep -v grep; ls /var/lib/codeintel/runs",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout
    assert out.strip() == ""


@sandbox
@pytest.mark.sandbox
def test_missing_packages_without_permission(execute):
    _, _, job, r = execute({"test_m.py": "def test_m(): pass\n"}, packages=["paquete-que-no-existe-xyz"])
    assert job["status"] == "failed" and "no se autorizó" in job["error"] and r is None


def test_cancel_unknown_is_harmless(services):
    assert ExecutionService(services.store, services.graphs).cancel(99) is False
    assert threading.active_count() > 0
