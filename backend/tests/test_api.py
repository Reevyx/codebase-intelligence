import contextlib
import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from conftest import FIXTURE, git
from test_security import wait

from codeintel.services import execution


@pytest.fixture
def project(client, tmp_path):
    root = tmp_path / "shop"
    shutil.copytree(FIXTURE, root)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    p = client.post("/api/projects", json={"source": str(root)}).json()
    run = client.post(f"/api/projects/{p['id']}/runs", json={}).json()
    wait(client, run["id"])
    return p["id"], root


def test_full_workflow(client, project):
    pid, _ = project
    base = f"/api/projects/{pid}"
    hit = client.get(f"{base}/search", params={"q": "OrderService"}).json()["hits"][0]
    assert hit["qualname"] == "OrderService"
    ex = client.get(f"{base}/symbol", params={"id": hit["id"]}).json()
    ev = ex["sections"][0]["claims"][0]["evidence"][0]
    src = client.get(f"{base}/file", params={"path": ev["path"]}).json()
    assert src["text"].split("\n")[ev["line"] - 1].startswith("class OrderService") and not src["stale"]
    assert client.get(f"{base}/graph", params={"focus": hit["id"], "level": "symbol"}).json()["nodes"]
    a = client.post(f"{base}/ask", json={"question": "¿Quién usa `OrderService`?"}).json()
    assert client.get(f"{base}/history/{a['id']}").json()["question"] == "¿Quién usa `OrderService`?"
    md = client.get(f"{base}/report", params={"format": "md"})
    assert "```mermaid" in md.text and "attachment" in md.headers["content-disposition"]
    for u in (
        "overview",
        "files",
        "modules",
        "routes",
        "findings",
        "dependencies",
        "tests",
        "refs",
        "runs",
        "graph?external=true",
        "search?q=orders&mode=text",
    ):
        r = client.get(f"{base}/{u}")
        assert r.status_code == 200 and r.json(), u


def test_stale_file_is_flagged(client, project):
    pid, root = project
    (root / "tools" / "slug.py").write_text("x = 1\n")
    assert client.get(f"/api/projects/{pid}/file", params={"path": "tools/slug.py"}).json()["stale"]


def test_compare_versions(client, project):
    pid, root = project
    svc = root / "backend/app/db.py"
    svc.write_text(
        svc.read_text()
        .replace("def query(self, sql, *args):", "def query(self, sql, args, limit):")
        .replace("def get_db():", "def get_database():")
    )
    (root / "backend/requirements.txt").write_text("fastapi==0.111.0\n")
    (root / "backend/app/nuevo.py").write_text("from app.db import Database\ndef nuevo(): return Database('x')\n")
    head = wait(client, client.post(f"/api/projects/{pid}/runs", json={}).json()["id"])
    ref = client.post(f"/api/projects/{pid}/runs", json={"ref": "main"}).json()
    wait(client, ref["id"])
    c = client.post(f"/api/projects/{pid}/compare", json={"base": ref["id"], "head": head["id"]}).json()
    assert {(f["path"], f["change"]) for f in c["files"]} == {
        ("backend/app/db.py", "modificado"),
        ("backend/requirements.txt", "modificado"),
        ("backend/app/nuevo.py", "añadido"),
    }
    assert {(s["label"], s["change"]) for s in c["symbols"]} == {
        ("Database.query", "firma modificada"),
        ("get_db", "eliminado"),
        ("get_database", "añadido"),
        ("nuevo", "añadido"),
    }
    assert any(a["label"] == "OrderService.find" for a in c["impact"]["affected"])
    assert any(a["label"] == "read_order" for a in c["removed_impact"]["affected"])
    assert [t["label"] for t in c["impact"]["tests"]] == ["test_find"]
    assert ("fastapi", "modificado") in {(d["name"], d["change"]) for d in c["dependencies"]}
    assert {"src": "backend/app/nuevo.py", "dst": "backend/app/db.py", "path": "backend/app/nuevo.py", "line": 1} in c["relations"]["added"]
    again = client.post(f"/api/projects/{pid}/runs", json={"ref": "main"}).json()
    assert again["id"] == ref["id"], "un commit ya analizado se reutiliza"
    assert (
        client.get(f"/api/projects/{pid}/file", params={"path": "backend/app/db.py", "run": ref["id"]}).json()["text"].count("def get_db()")
        == 1
    )


def test_errors_are_actionable(client, tmp_path):
    assert client.post("/api/projects", json={"source": str(tmp_path / "nada")}).status_code == 400
    assert client.post("/api/projects", json={"source": "relativa/x"}).status_code == 400
    assert client.post("/api/projects", json={"source": Path(tmp_path.anchor).as_posix()}).status_code == 400
    assert client.get("/api/projects/99/overview").status_code == 404
    (tmp_path / "v").mkdir()
    subprocess.run(
        ["git", "init", "-q", str(tmp_path / "v")], check=True
    )  # repositorio propio: la carpeta temporal puede estar dentro de otro
    pid = client.post("/api/projects", json={"source": str(tmp_path / "v")}).json()["id"]
    assert client.get(f"/api/projects/{pid}/overview").status_code == 404
    assert client.post(f"/api/projects/{pid}/runs", json={"ref": "main"}).status_code == 400
    wait(client, client.post(f"/api/projects/{pid}/runs", json={}).json()["id"])
    assert client.get(f"/api/projects/{pid}/overview").status_code == 200, "un repositorio vacío no es un error"
    assert client.get(f"/api/projects/{pid}/report").status_code == 200


def test_delete_keeps_local_repository(client, project):
    pid, root = project
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert (root / "backend/app/db.py").exists() and client.get("/api/projects").json() == []


def test_archive_project_and_cleanup(client, tmp_path):
    archive = shutil.make_archive(str(tmp_path / "tienda"), "zip", FIXTURE.parent, "shop")
    p = client.post("/api/projects", json={"source": archive}).json()
    assert p["root"].endswith("shop")
    wait(client, client.post(f"/api/projects/{p['id']}/runs", json={}).json()["id"])
    client.delete(f"/api/projects/{p['id']}")
    assert not Path(p["root"]).exists() and Path(archive).exists()


def test_capabilities_are_honest(client, monkeypatch):
    monkeypatch.delenv("CODEINTEL_AI_PROVIDER", raising=False)
    monkeypatch.setattr(execution, "_registered", lambda: False)
    c = client.get("/api/capabilities").json()
    assert not c["execution"]["available"] and not c["binary"]["available"] and not c["ai"]["configured"]
    assert {a["support"] for a in c["analyzers"]} == {"full", "light", "syntax"}


def test_ai_requires_configuration_and_consent(client, project, monkeypatch):
    pid, _ = project
    ask = {"question": "¿Quién usa `render`?", "use_ai": True}
    monkeypatch.delenv("CODEINTEL_AI_PROVIDER", raising=False)
    assert client.post(f"/api/projects/{pid}/ask", json=ask).status_code == 409
    monkeypatch.setenv("CODEINTEL_AI_PROVIDER", "anthropic")
    r = client.post(f"/api/projects/{pid}/ask", json=ask)
    assert r.status_code == 403 and "autorización" in r.json()["detail"]


def test_url_project_is_read_from_git_objects(client, tmp_path, monkeypatch):
    import re

    from codeintel.ingestion import git as g

    origin = tmp_path / "origen"
    origin.mkdir()
    (origin / "a.py").write_text("def f():\n    return 1\n")
    git(origin, "init", "-q", "-b", "main")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "x")
    monkeypatch.setattr(g, "URL_RE", re.compile("."))  # solo aquí: un origen local en lugar de internet
    p = client.post("/api/projects", json={"source": origin.as_uri()}).json()
    base = f"/api/projects/{p['id']}"
    client.put(f"{base}/settings", json={"exclude": ["nada/"]})
    rid = client.post(f"{base}/runs", json={}).json()["id"]
    while (r := client.get(f"/api/runs/{rid}").json())["status"] == "running":
        time.sleep(0.05)
    assert r["status"] == "done" and r["meta"]["git"]["branch"] == "main"
    p = client.get(base).json()
    assert p["last_run"]["id"] == rid and p["settings"]["exclude"] == ["nada/"]
    assert "return 1" in client.get(f"{base}/file", params={"path": "a.py"}).json()["text"]
    assert [f.name for f in Path(p["root"]).iterdir()] == [".git"]
    assert client.delete(base).status_code == 204 and not Path(p["root"]).exists()


def test_comparing_many_commits_keeps_the_main_analysis(services, tmp_path):
    st = services.store
    pid = st.add_project("x", str(tmp_path), "local")
    main = st.create_run(pid, "")
    st.finish_run(main, "done")
    for i in range(5):
        st.finish_run(st.create_run(pid, f"{i:040x}"), "done")
    st.prune(pid, 2)
    assert st.project(pid)["last_run"]["id"] == main and len(st.runs(pid)) == 3


def test_execution_needs_environment_and_consent(client, project, monkeypatch):
    pid, _ = project
    url = f"/api/projects/{pid}/execution"
    monkeypatch.setattr(execution, "_registered", lambda: False)
    monkeypatch.setattr(execution, "exchange", lambda *a: pytest.fail("no debía ejecutarse nada"))
    state = client.get(url).json()
    assert not state["status"]["available"] and state["job"] is None and state["result"] is None
    assert "pytest" in client.get(f"{url}/plan").json()["command"]
    assert client.post(url, json={}).status_code == 403
    r = client.post(url, json={"consent": True})
    assert r.status_code == 400 and "sandbox.ps1" in r.json()["detail"]
    assert client.post(f"{url}/cancel").json() == {"cancelled": False}
    assert client.get(f"{url}/symbol", params={"id": "file:backend/app/db.py"}).json() == {"traced": False}


@pytest.mark.parametrize(("status", "expected"), [(200, 201), (404, 400)])
def test_github_without_git_installed(client, monkeypatch, tmp_path, status, expected):
    """La aplicación para Windows funciona sin Git: descarga el ZIP público y no deja restos si falla."""
    packed = Path(shutil.make_archive(str(tmp_path / "shop-HEAD"), "zip", FIXTURE.parent, "shop")).read_bytes()
    asked = []

    def stream(method, url, **kw):
        asked.append(url)
        return contextlib.nullcontext(httpx.Response(status, content=packed))

    monkeypatch.setattr("codeintel.api.app.shutil.which", lambda name: None)
    monkeypatch.setattr("codeintel.api.app.httpx.stream", stream)
    r = client.post("/api/projects", json={"source": "https://github.com/alguien/shop.git"})
    assert r.status_code == expected, r.text
    assert asked == ["https://codeload.github.com/alguien/shop/zip/HEAD"]
    folder = client.app.state.services.settings.workspaces_dir
    if status == 200:
        assert (Path(r.json()["root"]) / "backend/app/db.py").is_file()
        client.delete(f"/api/projects/{r.json()['id']}")
    assert list(folder.iterdir()) == []


def test_a_new_project_never_shows_what_the_removed_one_had(client, tmp_path):
    seen = []
    for name in ("uno", "dos"):
        root = tmp_path / name
        root.mkdir()
        (root / f"{name}.py").write_text(f"def {name}():\n    return 1\n", "utf-8")
        pid = client.post("/api/projects", json={"source": str(root)}).json()["id"]
        rid = client.post(f"/api/projects/{pid}/runs", json={}).json()["id"]
        wait(client, rid)
        assert list(client.get(f"/api/projects/{pid}/explain").json()["files"]) == [f"{name}.py"]
        client.delete(f"/api/projects/{pid}")
        seen.append((pid, rid))
    assert seen[0][0] != seen[1][0] and seen[0][1] != seen[1][1]
