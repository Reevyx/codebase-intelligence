"""Motor del navegador: lo examinado sigue ahí en la siguiente visita."""

import io
import json
import shutil
import zipfile

import anyio
import anyio.to_thread
import pytest

from codeintel.ingestion import git
from codeintel.services import execution


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """El motor sustituye funciones globales: se restauran al terminar."""
    from codeintel import web

    for owner, name in ((anyio.to_thread, "run_sync"), (git, "info"), (execution, "status")):
        monkeypatch.setattr(owner, name, getattr(owner, name))
    for name in ("sizes", "heads"):
        monkeypatch.setattr(web.BrowserSource, name, {})
    monkeypatch.setattr(web.BrowserSource, "tracked", set())
    return lambda saved=None: web.Engine(str(tmp_path / "ci"), saved=saved)


def ask(e, method, path, query="", body=None):
    status, _, text = anyio.run(e.request, method, path, query, json.dumps(body) if body is not None else "")
    assert status < 400, text
    return json.loads(text) if text else None


FILES = {"app.py": '"""Suma dos números."""\ndef suma(a, b):\n    return a + b\n', ".env": "CLAVE=no-guardar\n", "img/foto.png": ""}


def load(e, name="tienda"):
    listing = [["img/", 0], *([p, len(t) or 900] for p, t in FILES.items())]
    plan = json.loads(e.plan(name, json.dumps(listing)))
    for p in plan["read"]:
        (e.base / plan["root"] / p).write_text(FILES[p], "utf-8", newline="\n")
    pid = e.add(plan["root"], name)
    ask(e, "POST", f"/api/projects/{pid}/runs", body={"ref": ""})
    return pid, plan["root"]


def test_a_project_survives_closing_the_tab(engine, tmp_path):
    first = engine()
    pid, root = load(first)
    ask(first, "POST", f"/api/projects/{pid}/ask", body={"question": "¿Qué hace `suma`?"})
    before = ask(first, "GET", f"/api/projects/{pid}/explain", "path=app.py")
    db, files = first.snapshot(), first.pack(pid)
    first.services.store.conn.close()
    shutil.rmtree(tmp_path / "ci")

    again = engine(db)
    assert again.kept() == [pid] and not (tmp_path / "ci" / "proyectos").exists()
    assert json.loads(again.plan("tienda", "[]"))["root"] != root  # otra carpeta con el mismo nombre no pisa la guardada
    again.unpack(pid, files)
    assert ask(again, "GET", f"/api/projects/{pid}/explain", "path=app.py") == before
    assert "return a + b" in ask(again, "GET", f"/api/projects/{pid}/file", "path=app.py")["text"]
    assert len(ask(again, "GET", f"/api/projects/{pid}/history")) == 1


def test_secrets_and_unfinished_projects_are_not_saved(engine, tmp_path):
    e = engine()
    pid, root = load(e)
    (tmp_path / "ci" / root / ".env").write_text(FILES[".env"])
    with zipfile.ZipFile(io.BytesIO(e.pack(pid))) as z:
        assert "a/app.py" in z.namelist() and "a/.env" not in z.namelist() and ".env" in json.loads(z.read("info.json"))["names"]
    e.add(str(tmp_path / "a-medias"), "a-medias")
    saved = e.snapshot()
    e.services.store.conn.close()
    shutil.rmtree(tmp_path / "ci")
    other = engine(saved)
    assert [p["name"] for p in ask(other, "GET", "/api/projects")] == ["tienda"]


def test_unusable_saved_data_starts_clean(engine):
    e = engine(b"esto no es una base de datos" * 40)
    assert ask(e, "GET", "/api/projects") == []


def test_a_saved_project_can_be_removed_without_opening_it(engine, tmp_path):
    e = engine()
    root = e.services.settings.workspaces_dir / "tienda-1"
    root.mkdir(parents=True)
    (root / "app.py").write_text(FILES["app.py"], "utf-8")
    pid = e.services.store.add_project("tienda.zip", str(root.resolve()), "zip")
    ask(e, "POST", f"/api/projects/{pid}/runs", body={"ref": ""})
    saved = e.snapshot()
    e.services.store.conn.close()
    shutil.rmtree(tmp_path / "ci")
    again = engine(saved)
    ask(again, "DELETE", f"/api/projects/{pid}")
    assert ask(again, "GET", "/api/projects") == []
