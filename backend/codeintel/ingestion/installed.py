"""Juegos instalados en este equipo, según los registros de Steam y Epic. Solo lee sus archivos de texto."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

NOT_GAMES = re.compile(r"redistribut|steamworks|proton|steam linux|directx|launcher|controller config", re.I)


def steam_roots() -> list[Path]:
    out = [Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam"]
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            out.insert(0, Path(winreg.QueryValueEx(k, "SteamPath")[0]))
    except (ImportError, OSError):
        pass
    return out


def libraries(steam: Path) -> list[Path]:
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace")
    except OSError:
        return []
    return [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]


def installed_games() -> list[dict[str, str]]:
    found: dict[str, dict[str, str]] = {}

    def add(name: str, path: Path, store: str) -> None:
        if name and not NOT_GAMES.search(name) and path.is_dir():
            found.setdefault(str(path).lower(), {"name": name, "path": str(path), "store": store})

    for lib in dict.fromkeys(lib for root in steam_roots() for lib in libraries(root)):
        for m in _glob(lib / "steamapps", "appmanifest_*.acf"):
            f = dict(re.findall(r'"(name|installdir)"\s+"([^"]*)"', _text(m)))
            if f.get("installdir"):
                add(f.get("name", ""), lib / "steamapps" / "common" / f["installdir"], "Steam")
    for m in _glob(Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests", "*.item"):
        try:
            d = json.loads(_text(m))
            add(d.get("DisplayName", ""), Path(d.get("InstallLocation", "")), "Epic")
        except (ValueError, AttributeError):
            continue
    return sorted(found.values(), key=lambda g: g["name"].lower())


def _glob(folder: Path, pattern: str) -> list[Path]:
    try:
        return sorted(folder.glob(pattern))
    except OSError:
        return []


def _text(path: Path) -> str:
    try:
        return path.read_text("utf-8", "replace")
    except OSError:
        return ""
