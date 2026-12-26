"""Complemento de pytest que anota qué ocurre al ejecutar las pruebas. Corre DENTRO del aislamiento, junto al código ajeno.

Por eso su salida es un dato no fiable: el servidor la valida antes de guardarla. Usa sys.monitoring (Python 3.12+).
"""

import json
import os
import sys
import threading
import time

ROOT = "/work/"
GENERATOR = 0x20 | 0x80 | 0x200  # generador, corrutina, generador asíncrono: su cuerpo arranca después de la llamada
MAX_EDGES, MAX_TESTS, MAX_PAIRS = 60_000, 20_000, 300_000

_out = int(os.environ.pop("CI_TRACE_FD"))
_deadline = float(os.environ.pop("CI_TRACE_SECONDS"))
os.set_inheritable(_out, False)  # los procesos que lancen las pruebas no lo heredan
_started = time.monotonic()
_mon = sys.monitoring
_TOOL = 4
_codes = {}  # código -> índice
_edges = {}  # (llamador, línea, destino) -> veces
_lines = set()
_tests, _errors, _pairs = [], [], set()
_current = None
_lost = set()
_lock = threading.Lock()
_sent = False


def _own(code):
    return code.co_filename.startswith(ROOT)


def _index(code):
    key = (code.co_filename, code.co_qualname, code.co_firstlineno)
    i = _codes.get(key)
    if i is None:
        i = _codes[key] = len(_codes)
    return i


def _edge(caller, line, callee):
    key = (_index(caller) if caller is not None else -1, line, _index(callee))
    if key in _edges:
        _edges[key] += 1
    elif len(_edges) < MAX_EDGES:
        _edges[key] = 1
    else:
        _lost.add("relaciones")


def _start(code, _offset):
    if not _own(code):
        return _mon.DISABLE
    if _current is not None:
        if len(_pairs) < MAX_PAIRS:
            _pairs.add((_current, _index(code)))
        else:
            _lost.add("relación entre pruebas y funciones")
    if not code.co_flags & GENERATOR:
        frame = sys._getframe(1).f_back
        if frame is not None and _own(frame.f_code):
            _edge(frame.f_code, frame.f_lineno or 0, code)
        else:
            _edge(None, 0, code)
    return None


def _call(code, offset, target, _arg):
    """Solo para generadores y corrutinas: PY_START vería a quien los recorre, no a quien los llama."""
    if not _own(code):
        return _mon.DISABLE
    callee = getattr(getattr(target, "__func__", target), "__code__", None)
    if type(callee) is type(code) and callee.co_flags & GENERATOR and _own(callee):
        line = 0
        for start, end, ln in code.co_lines():
            if start <= offset < end:
                line = ln or 0
                break
        _edge(code, line, callee)
    return None


def _line(code, line):
    if _own(code):
        _lines.add((code.co_filename, line))
    return _mon.DISABLE  # basta con verla una vez


def _dump(finished):
    global _sent
    with _lock:
        if _sent:
            return
        _sent = True
    cut = len(ROOT)
    by_file = {}
    for name, line in list(_lines):
        by_file.setdefault(name[cut:], []).append(line)
    by_test = {}
    for t, c in list(_pairs):
        by_test.setdefault(t, []).append(c)
    data = {
        "finished": finished,
        "seconds": round(time.monotonic() - _started, 2),
        "edges": [[*k, n] for k, n in list(_edges.items())],
        "codes": [[f[cut:], q, ln] for f, q, ln in list(_codes)],
        "lines": by_file,
        "tests": list(_tests),
        "errors": list(_errors),
        "by_test": [[t, cs] for t, cs in by_test.items()],
        "lost": sorted(_lost),
    }
    with os.fdopen(_out, "w", encoding="utf-8", errors="backslashreplace") as f:
        json.dump(data, f, separators=(",", ":"))


def _watch():
    """Un poco antes del límite entrega lo reunido: si no, un bucle infinito dejaría la ejecución sin resultados."""
    time.sleep(max(_deadline - (time.monotonic() - _started), 0.1))
    _dump(False)
    os._exit(124)


def _text(value, limit=3000):
    s = str(value or "")
    return s if len(s) <= limit else "…" + s[-limit:]


def pytest_runtest_logstart(nodeid, location):
    global _current
    if len(_tests) >= MAX_TESTS:
        _lost.add("pruebas")
        _current = None
        return
    _current = len(_tests)
    _tests.append(
        {"id": nodeid, "path": str(location[0]), "line": (location[1] or 0) + 1, "outcome": "running", "seconds": 0.0, "detail": ""}
    )


def pytest_runtest_logreport(report):
    if _current is None:
        return
    t = _tests[_current]
    t["seconds"] = round(t["seconds"] + report.duration, 4)
    if report.failed:
        t["outcome"] = "failed" if report.when == "call" else "error"
        t["detail"] = _text(report.longreprtext)
    elif report.skipped:
        t["outcome"] = "xfailed" if hasattr(report, "wasxfail") else "skipped"
        t["detail"] = _text(report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr, 300)
    elif report.when == "call":
        t["outcome"] = "xpassed" if hasattr(report, "wasxfail") else "passed"


def pytest_runtest_logfinish(nodeid, location):
    global _current
    _current = None


def pytest_collectreport(report):
    if report.failed and len(_errors) < 200:
        _errors.append({"path": report.nodeid, "detail": _text(report.longreprtext)})


def pytest_unconfigure(config):
    _dump(True)


_mon.use_tool_id(_TOOL, "codeintel")
_mon.register_callback(_TOOL, _mon.events.PY_START, _start)
_mon.register_callback(_TOOL, _mon.events.CALL, _call)
_mon.register_callback(_TOOL, _mon.events.LINE, _line)
_mon.set_events(_TOOL, _mon.events.PY_START | _mon.events.CALL | _mon.events.LINE)
threading.Thread(target=_watch, daemon=True).start()
