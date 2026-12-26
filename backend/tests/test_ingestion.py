import io
import os
import subprocess
import tarfile
import threading
import zipfile

import pytest
from conftest import git

from codeintel.ingestion import archive
from codeintel.ingestion.sources import LocalSource
from codeintel.models import FileFacts


def by_path(s, run):
    return {f.path: f for f in s.store.files(run["id"])}


def test_classification_and_skips(indexed):
    s, _, run = indexed
    f = by_path(s, run)
    assert f["node_modules/"].status == "skipped" and "ignored/" in f and f["ignored/"].status == "skipped"
    assert f["web/src/schema.js"].category == "generated" and f["web/src/schema.js"].status == "listed"
    assert f["backend/app/broken.py"].status == "failed" and "línea 1" in f["backend/app/broken.py"].reason
    assert f["web/src/broken.ts"].status == "partial"
    assert f[".env"].category == "sensitive" and f[".env"].sha == ""
    assert f["backend/tests/test_orders.py"].category == f["web/src/App.test.tsx"].category == "test"
    assert not any(p.startswith(("node_modules/r", "ignored/x")) for p in f)


def test_dependencies_and_locks(indexed):
    s, _, run = indexed
    d = {x.name: x for x in s.store.dependencies(run["id"])}
    assert (d["react"].installed, d["react"].lock_path) == ("18.2.0", "web/package-lock.json")
    assert d["fastapi"].installed == "0.110.0" and d["sqlalchemy"].installed == ""
    assert not d["@shop/private"].public and not d["internal-lib"].public


def test_incremental_reuses_unchanged_files(analyze, tmp_path):
    root = tmp_path / "r"
    _, _, first = analyze(root, {"a.py": "def a(): pass\n", "b.py": "from a import a\na()\n"})
    s, _, second = analyze(root, {"b.py": "from a import a\ndef b(): a()\n"})
    assert (first["meta"]["cached"], second["meta"]["cached"]) == (0, 1)
    assert s.store.symbol(second["id"], "sym:b.py::b")


def test_line_endings_do_not_change_the_hash(analyze, tmp_path):
    s, _, run = analyze(tmp_path / "r", {"a.py": b"x = 1\r\ny = 2\r\n", "b.py": b"x = 1\ny = 2\n"})
    f = by_path(s, run)
    assert f["a.py"].sha == f["b.py"].sha


def test_nested_gitignore_and_custom_exclusions(analyze, tmp_path):
    s, _, run = analyze(
        tmp_path / "r",
        {".gitignore": "*.py\n", "sub/.gitignore": "!keep.py\n", "sub/keep.py": "x=1\n", "a.py": "x=1\n", "legacy/b.js": "1\n"},
        exclude=["legacy/"],
    )
    f = by_path(s, run)
    assert f["sub/keep.py"].status == "parsed" and f["a.py"].status == "skipped" and f["legacy/"].status == "skipped"


def test_encodings_binaries_and_odd_names(analyze, tmp_path):
    s, _, run = analyze(
        tmp_path / "r",
        {
            "latin.py": "# añ\nx = 1\n".encode("cp1252"),
            "bom.py": b"\xef\xbb\xbfdef f(): pass\n",
            "bin.py": b"\x00\x01\x02",
            "ñandú [x] 'q' & $(calc).py": "def raro(): pass\n",
            "vacio.py": "",
        },
    )
    f = by_path(s, run)
    assert {p: x.status for p, x in f.items()} == {
        "latin.py": "parsed",
        "bom.py": "parsed",
        "bin.py": "listed",
        "ñandú [x] 'q' & $(calc).py": "parsed",
        "vacio.py": "parsed",
    }


def test_size_limit(analyze, services, tmp_path):
    services.settings.max_file_bytes = 100
    s, _, run = analyze(tmp_path / "r", {"big.py": "x = 1\n" * 50, "ok.py": "x = 1\n"})
    assert by_path(s, run)["big.py"].status == "skipped"


def test_links_are_not_followed(tmp_path):
    outside = tmp_path / "secreto"
    outside.mkdir()
    (outside / "clave.py").write_text("x = 1")
    root = tmp_path / "r"
    root.mkdir()
    if os.name == "nt":
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "enlace"), str(outside)], capture_output=True)
        if made.returncode:
            pytest.skip("el sistema de archivos no admite enlaces (exFAT); lo cubre test_link_entries_are_skipped")
    else:
        (root / "enlace").symlink_to(outside)
    assert [(e.path, e.skip) for e in LocalSource(root).entries()] == [("enlace", "enlace simbólico no seguido")]


def test_link_entries_are_skipped(tmp_path, monkeypatch):
    """Igual que la anterior, con el enlace simulado: así también se comprueba en discos exFAT."""
    from codeintel.ingestion import sources

    for name in ("union", "simbolico", "normal"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.py").write_text("x = 1")

    class Link:
        def __init__(self, e):
            self.e, self.name, self.path = e, e.name, e.path

        def is_symlink(self):
            return self.name == "simbolico"

        def is_junction(self):
            return self.name == "union"

        def __getattr__(self, k):
            return getattr(self.e, k)

    real = os.scandir
    monkeypatch.setattr(sources.os, "scandir", lambda d: [Link(e) for e in real(d)])
    found = {e.path: e.skip for e in LocalSource(tmp_path).entries()}
    assert found == {"normal/a.py": "", "union": "enlace simbólico no seguido", "simbolico": "enlace simbólico no seguido"}


def test_git_ref_matches_worktree_and_ignores_hostile_config(services, tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "a.py").write_bytes(b"def a():\r\n    pass\r\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "uno")
    marker = tmp_path / "ejecutado"
    git(root, "config", "core.fsmonitor", f"echo x > '{marker.as_posix()}'")
    git(root, "config", "core.sshCommand", f"echo x > '{marker.as_posix()}'")
    p = services.store.project(services.store.add_project("r", str(root), "local"))
    work = services.store.run(services.indexer.start(p, wait=True))
    ref = services.store.run(services.indexer.start(p, "main", wait=True))
    assert (work["status"], ref["status"]) == ("done", "done"), ref["error"]
    assert by_path(services, work)["a.py"].sha == by_path(services, ref)["a.py"].sha
    assert ref["meta"]["cached"] == 1 and ref["commit_sha"] == git(root, "rev-parse", "HEAD")
    assert not marker.exists()


def test_cancel_and_recover(services, tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    for i in range(5):
        (root / f"f{i}.py").write_text(f"x{i} = 1\n")
    p = services.store.project(services.store.add_project("r", str(root), "local"))
    analyzer = services.registry.get("python")
    entered, release = threading.Event(), threading.Event()

    def slow(text, lang):
        entered.set()
        release.wait(10)
        return FileFacts(language=lang, analyzer="x")

    monkeypatch.setattr(analyzer, "analyze", slow)
    rid = services.indexer.start(p)
    assert entered.wait(10)
    assert services.indexer.start(p) == rid, "un segundo análisis idéntico reutiliza el que está en curso"
    assert services.indexer.cancel(rid)
    release.set()
    for t in threading.enumerate():
        if t.name == f"run-{rid}":
            t.join(10)
    assert services.store.run(rid)["status"] == "cancelled"
    dead = services.store.create_run(p["id"], "")
    assert services.store.recover() == 1 and services.store.run(dead)["status"] == "interrupted"


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)


@pytest.mark.parametrize("name", ["../fuera.py", "/abs.py", "C:/x.py", "a/../../b.py", "x.py:oculto"])
def test_archive_traversal_rejected(tmp_path, name):
    make_zip(tmp_path / "m.zip", {"ok.py": "1", name: "malo"})
    dest = tmp_path / "salida" / "d"
    with pytest.raises(archive.ArchiveError):
        archive.extract(tmp_path / "m.zip", dest, 10_000)
    assert not dest.exists() and not (tmp_path / "salida" / "fuera.py").exists()


def test_archive_bomb_and_links(tmp_path):
    make_zip(tmp_path / "b.zip", {"a": "0" * 100_000})
    with pytest.raises(archive.ArchiveError, match="límite"):
        archive.extract(tmp_path / "b.zip", tmp_path / "d", 1000)
    with tarfile.open(tmp_path / "l.tar.gz", "w:gz") as t:
        link = tarfile.TarInfo("enlace")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
        info = tarfile.TarInfo("./src/ok.py")
        info.size = 2
        t.addfile(info, io.BytesIO(b"1\n"))
    assert archive.extract(tmp_path / "l.tar.gz", tmp_path / "t", 1000) == 1
    assert (tmp_path / "t" / "src" / "ok.py").exists() and not (tmp_path / "t" / "enlace").exists()
