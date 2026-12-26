"""Acceso a Git endurecido.

Un repositorio ajeno puede traer una configuración que ejecuta programas (fsmonitor, hooks, filtros, difftools). Por eso
solo se usan órdenes que leen objetos, nunca las que recorren el árbol de trabajo, y se anula esa configuración.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

HARDENING = [
    "-c",
    "core.fsmonitor=false",
    "-c",
    f"core.hooksPath={os.devnull}",
    "-c",
    "log.showSignature=false",
    "-c",
    "protocol.ext.allow=never",
    "-c",
    "safe.directory=*",
    "-c",
    "core.quotePath=false",
]


class GitError(RuntimeError):
    pass


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_LFS_SKIP_SMUDGE="1", GCM_INTERACTIVE="never", LC_ALL="C"
    )
    return env


def run_git(cwd: Path, *args: str, timeout: float = 60, data: bytes | None = None) -> bytes:
    try:
        # stdin siempre explícito: heredar el de un servidor puede bloquear el proceso
        p = subprocess.run(
            ["git", *HARDENING, *args],
            cwd=cwd,
            capture_output=True,
            timeout=timeout,
            env=_env(),
            input=data if data is not None else b"",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # la aplicación de escritorio no tiene consola: sin esto parpadea una
        )
    except FileNotFoundError as e:
        raise GitError("git no está instalado") from e
    except subprocess.TimeoutExpired as e:
        raise GitError(f"git {args[0]} superó {timeout:.0f} s") from e
    if p.returncode:
        raise GitError(p.stderr.decode("utf-8", "replace").strip()[:500] or f"git {args[0]} falló")
    return p.stdout


@dataclass
class GitInfo:
    commit: str
    branch: str
    subject: str
    author_date: str


def info(root: Path, ref: str = "HEAD") -> GitInfo | None:
    try:
        commit = resolve(root, ref)
        out = run_git(root, "log", "-1", "--format=%s%x00%aI", commit).decode("utf-8", "replace").strip()
        branch = run_git(root, "rev-parse", "--abbrev-ref", "HEAD").decode().strip() if ref == "HEAD" else ref
    except GitError:
        return None
    subject, _, date = out.partition("\x00")
    return GitInfo(commit, branch, subject, date)


def resolve(root: Path, ref: str) -> str:
    if not ref or ref.startswith("-") or "\x00" in ref or "\n" in ref:
        raise GitError("referencia de Git no válida")
    return run_git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def refs(root: Path, commits: int = 40) -> dict:
    try:
        raw = run_git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/tags", "refs/remotes")
        log = run_git(root, "log", f"-{commits}", "--format=%H%x00%s%x00%aI")
    except GitError:
        return {"available": False, "refs": [], "commits": []}
    out = []
    for row in log.decode("utf-8", "replace").splitlines():
        sha, _, rest = row.partition("\x00")
        subject, _, date = rest.partition("\x00")
        out.append({"sha": sha, "subject": subject, "date": date})
    return {"available": True, "refs": raw.decode("utf-8", "replace").split(), "commits": out}


@dataclass
class TreeEntry:
    path: str
    mode: str
    sha: str
    size: int


def ls_tree(root: Path, commit: str) -> list[TreeEntry]:
    out = []
    for row in run_git(root, "ls-tree", "-r", "-l", "-z", commit).split(b"\x00"):
        if not row:
            continue
        meta, _, path = row.partition(b"\t")
        mode, _kind, sha, size = meta.split()
        out.append(TreeEntry(path.decode("utf-8", "replace"), mode.decode(), sha.decode(), int(size) if size != b"-" else 0))
    return out


def read_blobs(root: Path, shas: list[str]) -> dict[str, bytes]:
    if not shas:
        return {}
    raw = run_git(root, "cat-file", "--batch", data="\n".join(shas).encode() + b"\n", timeout=120)
    out: dict[str, bytes] = {}
    pos = 0
    while pos < len(raw):
        eol = raw.index(b"\n", pos)
        head = raw[pos:eol].split()
        pos = eol + 1
        if len(head) < 3:
            continue
        size = int(head[2])
        out[head[0].decode()] = raw[pos : pos + size]
        pos += size + 1
    return out


URL_RE = re.compile(r"^https://[A-Za-z0-9.\-]+(:\d+)?/[A-Za-z0-9._~/\-]+$")


def clone(url: str, dest: Path, timeout: float = 600) -> None:
    """Clona por HTTPS sin submódulos ni hooks, y sin directorio de trabajo: los archivos se leen de los objetos de Git.

    Así no se ejecuta nada del repositorio ni se escriben miles de archivos pequeños, muy lento en discos externos."""
    if not URL_RE.match(url):
        raise GitError("solo se admiten URL https:// sin credenciales incrustadas")
    dest.parent.mkdir(parents=True, exist_ok=True)
    run_git(
        dest.parent,
        "clone",
        "--no-checkout",
        "--no-recurse-submodules",
        "--depth",
        "200",
        "--",
        url,
        str(dest),
        timeout=timeout,
    )
