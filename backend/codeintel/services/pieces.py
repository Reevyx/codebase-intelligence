"""Divide un proyecto en piezas que una persona reconoce: carpetas, familias de archivos y escenas."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath
from typing import Any

from ..models import EdgeKind, node_path
from .graphs import USAGE, GraphService
from .insight import InsightService, first_line

# palabra de carpeta o de archivo -> (título, para qué suele servir)
NAMES: dict[str, tuple[str, str]] = {
    "api": ("API", "Recibe peticiones y responde"), "routes": ("Rutas", "Recibe peticiones y responde"), "routers": ("Rutas", "Recibe peticiones y responde"),
    "controllers": ("Controladores", "Recibe peticiones y coordina la respuesta"), "services": ("Servicios", "Reglas y operaciones principales"),
    "models": ("Datos", "Define qué información se guarda"), "entities": ("Datos", "Define qué información se guarda"), "schemas": ("Formas de los datos", "Define y valida la información"),
    "db": ("Base de datos", "Guarda y recupera información"), "database": ("Base de datos", "Guarda y recupera información"), "storage": ("Almacenamiento", "Guarda y recupera información"),
    "components": ("Componentes", "Partes visibles de la interfaz"), "pages": ("Páginas", "Pantallas completas"), "views": ("Vistas", "Pantallas completas"), "screens": ("Pantallas", "Pantallas completas"),
    "ui": ("Interfaz", "Lo que se ve y se toca"), "hud": ("Marcador en pantalla", "Información durante la partida"), "menu": ("Menús", "Navegación y opciones"), "hooks": ("Hooks", "Lógica reutilizable de la interfaz"),
    "utils": ("Utilidades", "Funciones de apoyo"), "helpers": ("Utilidades", "Funciones de apoyo"), "lib": ("Biblioteca interna", "Lo que usan varias partes"), "common": ("Código común", "Lo que usan varias partes"),
    "shared": ("Código compartido", "Lo que usan varias partes"), "core": ("Núcleo", "La lógica central"), "config": ("Configuración", "Opciones del programa"), "auth": ("Cuentas y acceso", "Inicio de sesión y permisos"),
    "scripts": ("Scripts", "Lógica del juego o tareas"), "player": ("Jugador", "Movimiento y acciones del jugador"), "character": ("Personaje", "Movimiento y acciones del personaje"),
    "enemy": ("Enemigos", "Comportamiento de los enemigos"), "enemies": ("Enemigos", "Comportamiento de los enemigos"), "boss": ("Jefes", "Combates especiales"), "ai": ("Inteligencia de personajes", "Decide qué hacen los personajes"),
    "weapon": ("Armas", "Disparo y ataque"), "weapons": ("Armas", "Disparo y ataque"), "combat": ("Combate", "Daño y ataques"), "bullet": ("Proyectiles", "Lo que se dispara"), "projectile": ("Proyectiles", "Lo que se dispara"),
    "inventory": ("Inventario", "Objetos que se llevan"), "item": ("Objetos", "Cosas que se recogen o usan"), "items": ("Objetos", "Cosas que se recogen o usan"), "camera": ("Cámara", "Qué se ve y cómo se sigue"),
    "level": ("Niveles", "Mapa y progreso"), "levels": ("Niveles", "Mapa y progreso"), "world": ("Mundo", "Mapa y entorno"), "map": ("Mapa", "Mapa y entorno"), "audio": ("Sonido", "Música y efectos"), "sound": ("Sonido", "Música y efectos"),
    "save": ("Guardado", "Partidas guardadas"), "score": ("Puntuación", "Puntos y récords"), "physics": ("Física", "Choques y movimiento"), "game": ("Partida", "Reglas y estado de la partida"), "network": ("Red", "Comunicación en línea"),
    "quest": ("Misiones", "Objetivos del jugador"), "dialogue": ("Diálogos", "Conversaciones"), "shader": ("Efectos visuales", "Aspecto de los materiales"), "spawn": ("Aparición", "Cuándo y dónde aparecen cosas"),
    "analyzers": ("Analizadores", "Leen y entienden código"), "graph": ("Grafo", "Relaciones entre elementos"), "security": ("Seguridad", "Protecciones"), "ingestion": ("Entrada de datos", "Lee lo que llega de fuera"),
    "middleware": ("Intermediarios", "Pasos comunes de cada petición"), "worker": ("Tareas en segundo plano", "Trabajo que no bloquea"), "tasks": ("Tareas", "Trabajo programado"), "cli": ("Línea de comandos", "Órdenes de la terminal"),
    "grenade": ("Granadas", "Lanzamiento y explosión"), "coin": ("Monedas", "Lo que se recoge"), "health": ("Vida", "Daño y curación"), "action": ("Acciones", "Lo que puede hacer un personaje"),
    "effect": ("Efectos", "Partículas y efectos"), "effects": ("Efectos", "Partículas y efectos"), "animation": ("Animación", "Movimiento de personajes y objetos"), "input": ("Controles", "Teclado, ratón y mando"),
    "i18n": ("Traducciones", "Textos por idioma"), "styles": ("Estilos", "Aspecto visual"), "store": ("Estado", "Información que comparte la interfaz"), "types": ("Tipos", "Formas de los datos"),
}  # fmt: skip
TEMPLATE = re.compile(
    r"called when the node|called every frame|(start|awake|update) is called|^<summary>$", re.I
)  # plantillas de los motores
# lo mismo fuera de los juegos
SOFTWARE = {
    "ai": ("Inteligencia artificial", "Trabaja con modelos de IA"), "item": ("Elementos", ""), "items": ("Elementos", ""), "player": ("Reproductor", "Reproduce contenido"),
    "character": ("Caracteres", ""), "action": ("Acciones", "Cambios y órdenes que se pueden dar"), "actions": ("Acciones", "Cambios y órdenes que se pueden dar"),
    "level": ("Niveles", ""), "levels": ("Niveles", ""), "world": ("Mundo", ""), "map": ("Mapa", ""), "game": ("Partida", ""), "scripts": ("Scripts", "Tareas y utilidades"), "effects": ("Efectos", ""), "effect": ("Efectos", ""),
}  # fmt: skip
# papel que cumple una pieza: da color y orden a la interfaz
ROLES = {
    "jugador": "player character input action actions camera", "mundo": "enemy enemies boss ai level levels world map spawn physics grenade weapon weapons combat bullet projectile item items coin health inventory",
    "interfaz": "components pages views screens ui hud menu hooks styles i18n shader effect effects animation store", "sonido": "audio sound",
    "datos": "models entities schemas db database storage save types", "api": "api routes routers controllers middleware network auth",
    "logica": "services core game score quest dialogue tasks worker analyzers graph ingestion", "apoyo": "utils helpers lib common shared config cli security",
}  # fmt: skip
ROLE = {w: role for role, ws in ROLES.items() for w in ws.split()}
ROLE_OF_LAYER = {"API": "api", "Datos": "datos", "Presentación": "interfaz", "Dominio y servicios": "logica", "Infraestructura": "apoyo"}
LIFECYCLE = re.compile(
    r"(^|\.)(_ready|_init|_process|_physics_process|_input|_unhandled_input|_enter_tree|_exit_tree|_on_\w+|Start|Awake|Update|FixedUpdate|LateUpdate|OnEnable|OnDisable|BeginPlay|Tick|__init__|constructor|main)(#\d+)?$"
)
GENERIC = {
    "src",
    "app",
    "source",
    "sources",
    "code",
    "main",
    "assets",
    "internal",
    "pkg",
    "packages",
    "backend",
    "frontend",
    "web",
    "server",
    "client",
    "project",
}
OF_LAYER = {
    "API": "Recibe peticiones y responde", "Datos": "Guarda y recupera información", "Presentación": "Lo que se ve y se toca",
    "Dominio y servicios": "Reglas y operaciones principales", "Infraestructura": "Apoyo y configuración",
}  # fmt: skip


def words(name: str) -> list[str]:
    stem = PurePosixPath(name).name.split(".")[0]
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", re.sub(r"^(AH?|U|F|BP_|obj_|scr_)(?=[A-Z])", "", stem))]


class PieceService:
    def __init__(self, graphs: GraphService, insight: InsightService):
        self.graphs, self.insight, self.store = graphs, insight, graphs.store

    def profile(self, rid: int) -> dict[str, Any]:
        rows = self.store.records(rid, "profile")
        return rows[0] if rows else {"kind": "project", "label": "Proyecto de código", "scenes": [], "assets": [], "inputs": [], "middleware": [], "packages": [], "resources": [], "why": [], "autoloads": [], "tags": [], "layers": [], "settings": [], "old": True}  # fmt: skip

    def pieces(self, rid: int) -> list[dict[str, Any]]:
        g = self.graphs.get(rid)
        groups = self._groups(rid)
        of_file = {p: i for i, (_, _, paths) in enumerate(groups) for p in paths}
        uses: dict[int, Counter[int]] = defaultdict(Counter)
        for e in g.links:
            a, b = of_file.get(node_path(e.src) or ""), of_file.get(node_path(e.dst) or "")
            if a is not None and b is not None and a != b:
                uses[a][b] += 1
        fan: Counter[str] = Counter()
        for e in g.edges:
            if e.kind in USAGE and e.dst.startswith("sym:") and node_path(e.src) != node_path(e.dst):
                fan[e.dst] += 1
        layers = {n["id"]: n for n in self.graphs.modules(rid)["nodes"]}
        docs = {d["path"]: d["doc"] for d in self.store.records(rid, "module_doc")}
        routes = self.store.records(rid, "route")
        game = self.profile(rid)["kind"] in {"game", "installed"}
        attached: dict[str, set[str]] = defaultdict(set)
        for s in self.profile(rid).get("scenes", []):
            for o in s["objects"]:
                for p in o["scripts"]:
                    attached[p].add(s["name"])
        out: list[dict[str, Any]] = []
        for i, (key, folder, paths) in enumerate(groups):
            word = key.split("#")[1] if "#" in key else PurePosixPath(folder).name.lower()
            title, hint = self._title(
                word or folder.split("/")[-1].lower(), folder, layers.get(folder, {}).get("layer", "") if "#" not in key else ""
            )
            if not game and (word or PurePosixPath(folder).name.lower()) in SOFTWARE:
                title, hint = SOFTWARE[word or PurePosixPath(folder).name.lower()]
            if game and hint in OF_LAYER.values():
                hint = ""  # las capas de una aplicación no describen un juego
            if key.endswith("#"):  # lo que no encajó en ninguna familia de su carpeta
                title, hint = f"{title}: otros", ""
            if len(paths) == 1 and (
                key.endswith("#") or word in {"scripts", "src", "source"} or folder.split("/")[-1].lower() in {"scripts", "source"}
            ):
                title, hint = PurePosixPath(paths[0]).stem, ""  # «Scripts» no dice nada de un archivo suelto
            layer = layers.get(folder, {}).get("layer", "")
            named = (word or folder.split("/")[-1].lower()) if not key.endswith("#") else PurePosixPath(folder).name.lower()
            if not game and named in SOFTWARE:
                named = ""
            role = ROLE.get(named) or ("logica" if game else ROLE_OF_LAYER.get(layer, "logica"))
            symbols = [s for p in paths for c in g.children.get(f"file:{p}", []) if (s := g.symbols[c])["kind"] != "variable"]
            symbols.sort(key=lambda s: (-fan[s["id"]], s["kind"] not in {"class", "interface"}, -(s["end_line"] - s["line"])))
            about, source = self._about(sorted(paths, key=lambda p: -g.files[p].loc), docs, symbols)
            telling = [s for s in symbols if not LIFECYCLE.search(s["qualname"])]
            out.append(
                {
                    "id": f"piece:{key}",
                    "title": title,
                    "folder": folder,
                    "hint": hint,
                    "about": about,
                    "about_from": source,
                    "role": role,
                    "layer": layer or "Sin clasificar",
                    "files": [
                        {"path": p, "loc": g.files[p].loc, "language": g.files[p].language}
                        for p in sorted(paths, key=lambda p: -g.files[p].loc)
                    ],
                    "loc": sum(g.files[p].loc for p in paths),
                    "main": [
                        {
                            "id": s["id"],
                            "name": s["qualname"],
                            "kind": s["kind"],
                            "path": s["path"],
                            "used": fan[s["id"]],
                            "doc": first_line(s["doc"]),
                        }
                        for s in telling[:8]
                    ],
                    "symbols": len(symbols),
                    "routes": [{"method": r["method"], "path": r["path"]} for r in routes if r["file"] in paths][:30],
                    "scenes": sorted({s for p in paths for s in attached.get(p, ())})[:12],
                    "uses": [f"piece:{groups[j][0]}" for j, _ in uses[i].most_common()],
                    "used_by": [f"piece:{groups[j][0]}" for j in range(len(groups)) if i in uses[j]],
                }
            )
        repeated = Counter(p["title"] for p in out)
        for p in out:
            if repeated[p["title"]] > 1:
                p["title"] += (
                    f" ({self._where(p['folder'], [x['folder'] for x in out if x is not p and x['title'].split(' (')[0] == p['title']])})"
                )
        return sorted(out, key=lambda p: (-len(p["used_by"]) - len(p["routes"]) - len(p["scenes"]), -p["loc"]))

    def _groups(self, rid: int) -> list[tuple[str, str, list[str]]]:
        """(clave, carpeta, archivos). Una carpeta con muchos archivos sueltos se separa por la primera palabra de sus nombres."""
        g = self.graphs.get(rid)
        depth = self.graphs.modules(rid)["depth"]
        folders: dict[str, list[str]] = defaultdict(list)
        for p, f in g.files.items():
            if f.category == "source" and f.loc and f.language not in {"json", "xml"}:
                folders["/".join(p.split("/")[:-1][:depth]) or "(raíz)"].append(p)
        first: dict[str, set[str]] = defaultdict(set)
        for folder, paths in folders.items():
            for p in paths:
                first[(words(p) or [""])[0]].add(folder)
        prefix = {
            w for w, at in first.items() if w not in NAMES and len(at) >= max(3, 0.3 * len(folders))
        }  # «Rogue» en RogueItem, RogueSave…
        out: list[tuple[str, str, list[str]]] = []
        for folder, paths in sorted(folders.items()):
            if len(paths) >= 6:
                family: dict[str, list[str]] = defaultdict(list)
                for p in paths:
                    family[self._family(p, prefix)].append(p)
                good = {w: ps for w, ps in family.items() if w and (len(ps) >= 2 or w in NAMES)}
                if len(good) >= 2 and sum(map(len, good.values())) >= 0.4 * len(paths):
                    out += [(f"{folder}#{w}", folder, ps) for w, ps in sorted(good.items())]
                    if rest := [p for p in paths if self._family(p, prefix) not in good]:
                        out.append((f"{folder}#", folder, rest))
                    continue
            out.append((folder, folder, paths))
        return out

    @staticmethod
    def _where(folder: str, others: list[str]) -> str:
        """La parte de la carpeta que la distingue de las demás: `_fdz` y no `Assets/_fdz/Scripts`."""
        parts = folder.split("/")
        alone = [p for p in parts if not any(p in o.split("/") for o in others)]
        return alone[-1] if alone else folder

    @staticmethod
    def _family(path: str, prefix: set[str]) -> str:
        w = [x for x in words(path) if x not in prefix]
        known = next((x for x in w if x in NAMES), None)
        return (
            {"enemies": "enemy", "weapons": "weapon", "levels": "level", "items": "item", "character": "player"}.get(known, known)
            if known
            else w[0]
            if w and len(w[0]) > 2
            else ""
        )

    @staticmethod
    def _title(word: str, folder: str, layer: str) -> tuple[str, str]:
        if word in NAMES:
            return NAMES[word]
        if folder == "(raíz)" and word == "(raíz)":
            return "Archivos principales", OF_LAYER.get(layer, "Lo que hay en la carpeta principal")
        parts = [p for p in folder.split("/") if p.lower() not in GENERIC]
        if not parts and word in GENERIC:
            return "Código principal", OF_LAYER.get(layer, "")
        parts = parts or folder.split("/")[:1]
        last = word if word not in GENERIC and word != parts[-1].lower() else parts[-1]
        last = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", last)
        return last.replace("_", " ").replace("-", " ").strip().capitalize(), OF_LAYER.get(layer, "")

    @staticmethod
    def _about(paths: list[str], docs: dict[str, str], symbols: list[dict]) -> tuple[str, dict[str, Any] | None]:
        """Lo que su autor escribió de la parte. Si solo describe un archivo, la frase dice de cuál habla."""
        package = re.compile(r"(^|/)(__init__|index|mod)\.\w+$")
        for p in sorted(paths, key=lambda p: not package.search(p)):  # `paths` llega de más a menos código
            if p in docs and len(line := first_line(docs[p])) > 15:
                return line if len(paths) == 1 or package.search(p) else f"`{PurePosixPath(p).name}`: {line}", {"path": p, "line": 1}
        for s in symbols[:6]:
            if len(line := first_line(s["doc"])) > 20 and not TEMPLATE.search(line):
                return f"{s['name']}: {line}", {"path": s["path"], "line": s["line"]}
        return "", None

    def tests_of(self, rid: int, paths: set[str]) -> list[str]:
        g = self.graphs.get(rid)
        return sorted({node_path(e.src) or "" for e in g.edges if e.kind == EdgeKind.TESTS and node_path(e.dst) in paths})
