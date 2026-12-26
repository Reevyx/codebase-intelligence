import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from codeintel.api.app import Services, create_app
from codeintel.config import Settings

FIXTURE = Path(__file__).parent / "fixtures" / "shop"


@pytest.fixture(scope="session")
def shop(tmp_path_factory):
    """Copia del repositorio de prueba con los casos que Git o el entorno no dejarían guardar."""
    root = tmp_path_factory.mktemp("repo") / "shop"
    shutil.copytree(FIXTURE, root)
    (root / "ignored").mkdir()
    (root / "ignored" / "x.py").write_text("def ignored(): pass\n")
    (root / "node_modules" / "react").mkdir(parents=True)
    (root / "node_modules" / "react" / "index.js").write_text("module.exports = 1")
    (root / ".env").write_text("API_KEY=no-debe-aparecer-nunca\n")
    return root


@pytest.fixture(scope="session")
def session_services(tmp_path_factory):
    return Services(Settings(data_dir=tmp_path_factory.mktemp("data")))


@pytest.fixture(scope="session")
def indexed(session_services, shop):
    """(servicios, proyecto, ejecución) del repositorio de prueba ya analizado. Solo lectura."""
    s = session_services
    p = s.store.project(s.store.add_project("shop", str(shop), "local"))
    r = s.store.run(s.indexer.start(p, wait=True))
    assert r["status"] == "done", r["error"]
    return s, s.store.project(p["id"]), r


@pytest.fixture
def services(tmp_path):
    return Services(Settings(data_dir=tmp_path / "data"))


@pytest.fixture
def analyze(services):
    """Analiza un repositorio descrito como {ruta: contenido}."""

    def go(root: Path, files: dict[str, str | bytes] | None = None, **settings):
        for name, body in (files or {}).items():
            f = root / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(body if isinstance(body, bytes) else body.encode())
        p = services.store.project(services.store.add_project(root.name, str(root), "local"))
        if settings:
            services.store.save_settings(p["id"], settings)
            p = services.store.project(p["id"])
        r = services.store.run(services.indexer.start(p, wait=True))
        assert r["status"] == "done", r["error"]
        return services, p, r

    return go


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(data_dir=tmp_path / "data"))) as c:
        yield c


def git(root: Path, *args: str) -> str:
    base = ["git", "-c", "safe.directory=*", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run([*base, *args], cwd=root, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()


def edges(services, run, kind):
    return {(e.src, e.dst) for e in services.store.edges(run["id"], "kind=?", kind)}
