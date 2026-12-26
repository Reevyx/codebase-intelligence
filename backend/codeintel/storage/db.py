"""Persistencia. `Store` es la única puerta a SQL; otra base de datos implementaría la misma interfaz."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..models import Dependency, Edge, FileFacts, FileRecord, Finding, SymbolFact, Unresolved, sym_id

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE projects(id INTEGER PRIMARY KEY, name TEXT NOT NULL, root TEXT NOT NULL UNIQUE, origin TEXT NOT NULL DEFAULT 'local',
  settings TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE runs(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  ref TEXT NOT NULL DEFAULT '', commit_sha TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, phase TEXT NOT NULL DEFAULT '',
  done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
  meta TEXT NOT NULL DEFAULT '{}', started_at TEXT NOT NULL DEFAULT (datetime('now')), finished_at TEXT);
CREATE INDEX runs_project ON runs(project_id, id);
CREATE TABLE facts(sha TEXT, language TEXT, analyzer TEXT, data TEXT NOT NULL, PRIMARY KEY(sha, language, analyzer)) WITHOUT ROWID;
CREATE TABLE files(run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, path TEXT NOT NULL, language TEXT, category TEXT,
  size INTEGER, sha TEXT, loc INTEGER, status TEXT, reason TEXT, PRIMARY KEY(run_id, path)) WITHOUT ROWID;
CREATE TABLE symbols(run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, id TEXT NOT NULL, path TEXT NOT NULL,
  name TEXT NOT NULL, kind TEXT NOT NULL, line INTEGER, end_line INTEGER, exported INTEGER, complexity INTEGER, body_hash TEXT,
  data TEXT NOT NULL, PRIMARY KEY(run_id, id)) WITHOUT ROWID;
CREATE INDEX symbols_name ON symbols(run_id, name COLLATE NOCASE);
CREATE INDEX symbols_path ON symbols(run_id, path);
CREATE TABLE edges(run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, src TEXT, dst TEXT, kind TEXT, path TEXT,
  line INTEGER, origin TEXT, epistemic TEXT, confidence TEXT, detail TEXT);
CREATE INDEX edges_src ON edges(run_id, src);
CREATE INDEX edges_dst ON edges(run_id, dst);
CREATE TABLE unresolved(run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, path TEXT, line INTEGER, kind TEXT,
  text TEXT, reason TEXT, scope TEXT);
CREATE INDEX unresolved_path ON unresolved(run_id, path);
CREATE TABLE records(run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE, kind TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX records_kind ON records(run_id, kind);
CREATE TABLE investigations(id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  run_id INTEGER, kind TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE web_cache(url TEXT PRIMARY KEY, status INTEGER, title TEXT, body TEXT, content_type TEXT, retrieved_at REAL,
  expires_at REAL) WITHOUT ROWID;
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._local = threading.local()
        self._write = threading.RLock()
        with self.tx() as c:
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for stmt in SCHEMA.split(";\n"):
                    if stmt.strip():
                        c.execute(stmt)
                c.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            elif version != SCHEMA_VERSION:
                raise RuntimeError(f"la base de datos es de la versión {version}; se esperaba {SCHEMA_VERSION}")
            c.execute("CREATE TABLE IF NOT EXISTS last_ids(kind TEXT PRIMARY KEY, n INTEGER NOT NULL) WITHOUT ROWID")

    @staticmethod
    def _next_id(c: sqlite3.Connection, table: str) -> int:
        """SQLite reutiliza el número de lo borrado, y con él quedaría a la vista lo que se recordaba del anterior."""
        used = c.execute(
            f"SELECT max(coalesce((SELECT max(id) FROM {table}),0), coalesce((SELECT n FROM last_ids WHERE kind=?),0))", (table,)
        ).fetchone()[0]  # noqa: S608
        c.execute("INSERT OR REPLACE INTO last_ids VALUES(?,?)", (table, used + 1))
        return int(used + 1)

    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA wal_autocheckpoint=8000")  # volcados menos frecuentes: en un disco USB cada uno cuesta unos 100 ms
            c.execute("PRAGMA foreign_keys=ON")
            self._local.conn = c
        return c

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._write:
            c = self.conn
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")

    def rows(self, sql: str, *args: Any) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, args)]

    def row(self, sql: str, *args: Any) -> dict | None:
        r = self.conn.execute(sql, args).fetchone()
        return dict(r) if r else None

    # --- proyectos ---

    def add_project(self, name: str, root: str, origin: str) -> int:
        if existing := self.row("SELECT id FROM projects WHERE root=?", root):
            return existing["id"]
        with self.tx() as c:
            pid = self._next_id(c, "projects")
            c.execute("INSERT INTO projects(id,name,root,origin) VALUES(?,?,?,?)", (pid, name, root, origin))
            return pid

    def projects(self) -> list[dict]:
        return [self._project(r) for r in self.rows("SELECT * FROM projects ORDER BY id DESC")]

    def project(self, pid: int) -> dict | None:
        r = self.row("SELECT * FROM projects WHERE id=?", pid)
        return self._project(r) if r else None

    def _project(self, r: dict) -> dict:
        r["settings"] = json.loads(r["settings"])
        r["last_run"] = self.latest_run(r["id"], r["settings"].get("head", ""))
        return r

    def save_settings(self, pid: int, settings: dict) -> None:
        with self.tx() as c:
            c.execute("UPDATE projects SET settings=? WHERE id=?", (json.dumps(settings), pid))

    def delete_project(self, pid: int) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM projects WHERE id=?", (pid,))

    # --- ejecuciones ---

    def create_run(self, pid: int, ref: str) -> int:
        with self.tx() as c:
            rid = self._next_id(c, "runs")
            c.execute("INSERT INTO runs(id,project_id,ref,status,phase) VALUES(?,?,?,'running','En cola')", (rid, pid, ref))
            return rid

    def update_run(self, rid: int, **fields: Any) -> None:
        if "meta" in fields:
            fields["meta"] = json.dumps(fields["meta"], ensure_ascii=False)
        cols = ",".join(f"{k}=?" for k in fields)
        with self.tx() as c:
            c.execute(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), rid))

    def finish_run(self, rid: int, status: str, error: str = "") -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET status=?, error=?, finished_at=datetime('now') WHERE id=?", (status, error, rid))

    def run(self, rid: int) -> dict | None:
        r = self.row("SELECT * FROM runs WHERE id=?", rid)
        if r:
            r["meta"] = json.loads(r["meta"])
        return r

    def runs(self, pid: int) -> list[dict]:
        rows = self.rows("SELECT * FROM runs WHERE project_id=? ORDER BY id DESC", pid)
        return [{**r, "meta": json.loads(r["meta"])} for r in rows]

    def latest_run(self, pid: int, ref: str = "") -> dict | None:
        r = self.row("SELECT id FROM runs WHERE project_id=? AND status='done' AND ref=? ORDER BY id DESC LIMIT 1", pid, ref)
        return self.run(r["id"]) if r else None

    def recover(self) -> int:
        """Marca como interrumpidas las ejecuciones que un cierre dejó a medias. Los hechos ya cacheados se reutilizan."""
        with self.tx() as c:
            return c.execute(
                "UPDATE runs SET status='interrupted', finished_at=datetime('now'), "
                "error='El servidor se cerró durante el análisis' WHERE status='running'"
            ).rowcount

    def prune(self, pid: int, keep: int) -> None:
        """Conserva las últimas ejecuciones y siempre el análisis principal, que comparar muchos commits no debe borrar."""
        main = ((self.project(pid) or {}).get("last_run") or {}).get("id", 0)
        with self.tx() as c:
            c.execute(
                "DELETE FROM runs WHERE project_id=? AND status!='running' AND id!=? AND id NOT IN "
                "(SELECT id FROM runs WHERE project_id=? ORDER BY id DESC LIMIT ?)",
                (pid, main, pid, keep),
            )
            c.execute("DELETE FROM facts WHERE sha NOT IN (SELECT DISTINCT sha FROM files)")

    # --- hechos y resultados ---

    def get_facts(self, sha: str, language: str, analyzer: str) -> FileFacts | None:
        r = self.conn.execute("SELECT data FROM facts WHERE sha=? AND language=? AND analyzer=?", (sha, language, analyzer)).fetchone()
        return FileFacts.model_validate_json(r[0]) if r else None

    def put_facts(self, items: Iterable[tuple[str, str, str, FileFacts]]) -> None:
        with self.tx() as c:
            c.executemany(
                "INSERT OR REPLACE INTO facts VALUES(?,?,?,?)",
                [(s, lang, a, f.model_dump_json(exclude_defaults=True)) for s, lang, a, f in items],
            )

    def save_results(
        self,
        rid: int,
        files: list[FileRecord],
        facts: dict[str, FileFacts],
        edges: list[Edge],
        unresolved: list[Unresolved],
        records: dict[str, list[dict]],
    ) -> None:
        with self.tx() as c:
            c.executemany(
                "INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?,?,?)",
                [(rid, f.path, f.language, f.category, f.size, f.sha, f.loc, f.status, f.reason) for f in files],
            )
            c.executemany(
                "INSERT INTO symbols VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        rid,
                        sym_id(p, s.qualname),
                        p,
                        s.name,
                        s.kind.value,
                        s.line,
                        s.end_line,
                        int(s.exported),
                        s.complexity,
                        s.body_hash,
                        s.model_dump_json(exclude_defaults=True),
                    )
                    for p, f in facts.items()
                    for s in f.symbols
                ],
            )
            c.executemany(
                "INSERT INTO edges VALUES(?,?,?,?,?,?,?,?,?,?)",
                [
                    (rid, e.src, e.dst, e.kind.value, e.path, e.line, e.origin, e.epistemic.value, e.confidence.value, e.detail)
                    for e in edges
                ],
            )
            c.executemany(
                "INSERT INTO unresolved VALUES(?,?,?,?,?,?,?)",
                [(rid, u.path, u.line, u.kind, u.text, u.reason, u.scope) for u in unresolved],
            )
            c.executemany(
                "INSERT INTO records VALUES(?,?,?)",
                [(rid, k, json.dumps(d, ensure_ascii=False)) for k, items in records.items() for d in items],
            )

    def files(self, rid: int) -> list[FileRecord]:
        return [
            FileRecord(**{k: v for k, v in r.items() if k != "run_id"})
            for r in self.rows("SELECT * FROM files WHERE run_id=? ORDER BY path", rid)
        ]

    def file(self, rid: int, path: str) -> dict | None:
        return self.row("SELECT * FROM files WHERE run_id=? AND path=?", rid, path)

    @staticmethod
    def _symbol(r: dict) -> dict:
        return {"id": r["id"], "path": r["path"], **SymbolFact.model_validate_json(r["data"]).model_dump()}

    def symbol(self, rid: int, sid: str) -> dict | None:
        r = self.row("SELECT * FROM symbols WHERE run_id=? AND id=?", rid, sid)
        return self._symbol(r) if r else None

    def symbols(self, rid: int, where: str = "", *args: Any) -> list[dict]:
        sql = "SELECT * FROM symbols WHERE run_id=?" + (f" AND {where}" if where else "") + " ORDER BY path, line"
        return [self._symbol(r) for r in self.rows(sql, rid, *args)]

    def edges(self, rid: int, where: str = "", *args: Any) -> list[Edge]:
        sql = "SELECT * FROM edges WHERE run_id=?" + (f" AND {where}" if where else "")
        return [Edge(**{k: v for k, v in r.items() if k != "run_id"}) for r in self.rows(sql, rid, *args)]

    def unresolved(self, rid: int, where: str = "", *args: Any) -> list[dict]:
        sql = "SELECT path,line,kind,text,reason,scope FROM unresolved WHERE run_id=?" + (f" AND {where}" if where else "")
        return self.rows(sql, rid, *args)

    def records(self, rid: int, kind: str) -> list[dict]:
        return [json.loads(r["data"]) for r in self.rows("SELECT data FROM records WHERE run_id=? AND kind=?", rid, kind)]

    def replace_records(self, rid: int, records: dict[str, list[dict]]) -> None:
        with self.tx() as c:
            for kind, items in records.items():
                c.execute("DELETE FROM records WHERE run_id=? AND kind=?", (rid, kind))
                c.executemany("INSERT INTO records VALUES(?,?,?)", [(rid, kind, json.dumps(d, ensure_ascii=False)) for d in items])

    def dependencies(self, rid: int) -> list[Dependency]:
        return [Dependency(**d) for d in self.records(rid, "dependency")]

    def findings(self, rid: int) -> list[Finding]:
        return [Finding(**d) for d in self.records(rid, "finding")]

    # --- historial ---

    def add_investigation(self, pid: int, rid: int | None, kind: str, question: str, answer: dict) -> int:
        with self.tx() as c:
            return int(
                c.execute(
                    "INSERT INTO investigations(project_id,run_id,kind,question,answer) VALUES(?,?,?,?,?)",
                    (pid, rid, kind, question, json.dumps(answer, ensure_ascii=False)),
                ).lastrowid
                or 0
            )

    def investigations(self, pid: int) -> list[dict]:
        return self.rows("SELECT id,kind,question,created_at,run_id FROM investigations WHERE project_id=? ORDER BY id DESC LIMIT 100", pid)

    def investigation(self, pid: int, iid: int) -> dict | None:
        r = self.row("SELECT * FROM investigations WHERE id=? AND project_id=?", iid, pid)
        return {**r, "answer": json.loads(r["answer"])} if r else None
