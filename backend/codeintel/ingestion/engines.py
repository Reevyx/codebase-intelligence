"""Qué clase de proyecto es y, si es un juego, sus escenas, objetos, controles y recursos.

Lee formatos de texto de los motores (Unity, Godot, Unreal, Roblox, GameMaker, RPG Maker, Ren'Py) y reconoce juegos ya
compilados por los archivos que los acompañan. De un juego compilado solo se usan nombres, tamaños y archivos de texto
legibles: no se desempaqueta, descifra ni descompila nada.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from ..models import FileFacts, FileRecord
from ..security.secrets import redact
from . import unity
from .manifests import ManifestData

MAX_SCENE_BYTES = 25_000_000
MAX_OBJECTS = 400  # por escena; el total siempre se cuenta
LONG_VALUE = 1200  # un degradado o un contorno caben; una malla escrita dentro de la escena, no
SCENE_EXT = (".unity", ".prefab", ".tscn", ".rbxlx", ".rbxmx")

ASSETS: dict[str, tuple[str, ...]] = {
    "Imágenes y texturas": (
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".tga",
        ".psd",
        ".dds",
        ".ktx",
        ".svg",
        ".aseprite",
        ".ase",
        ".exr",
        ".hdr",
    ),
    "Modelos 3D": (".fbx", ".obj", ".glb", ".gltf", ".blend", ".dae", ".stl", ".max", ".ma", ".mb", ".3ds"),
    "Sonido y música": (".wav", ".mp3", ".ogg", ".flac", ".aif", ".aiff", ".wem", ".bnk", ".bank", ".xwb", ".m4a", ".mid", ".opus"),
    "Vídeo": (".mp4", ".webm", ".mov", ".avi", ".bk2", ".usm", ".ogv"),
    "Animaciones": (".anim", ".controller", ".overridecontroller", ".spine", ".atlas"),
    "Materiales y shaders": (
        ".mat",
        ".shader",
        ".shadergraph",
        ".hlsl",
        ".glsl",
        ".cginc",
        ".gdshader",
        ".compute",
        ".vert",
        ".frag",
        ".wgsl",
    ),
    "Tipografías": (".ttf", ".otf", ".woff", ".woff2", ".fnt", ".fontsettings"),
    "Escenas y prefabricados": (".unity", ".prefab", ".tscn", ".scn", ".umap", ".rbxl", ".rbxlx", ".rbxm", ".rbxmx"),
    "Recursos del motor": (".uasset", ".tres", ".res", ".asset", ".xnb", ".import"),
    "Paquetes cerrados": (
        ".pak",
        ".ucas",
        ".utoc",
        ".rpf",
        ".rsdk",
        ".pck",
        ".vpk",
        ".assets",
        ".ress",
        ".resource",
        ".unity3d",
        ".bundle",
        ".forge",
        ".bsa",
        ".ba2",
        ".wad",
        ".xp3",
        ".rgssad",
    ),
}
ASSET_OF = {ext: kind for kind, exts in ASSETS.items() for ext in exts}

MIDDLEWARE: list[tuple[str, str, str]] = [
    (r"(^|/)steam_api(64)?\.dll$|steamworks", "Steamworks", "logros, amigos y tienda de Steam"),
    (r"(^|/)galaxy(64)?\.dll$|galaxycsharp", "GOG Galaxy", "servicios de GOG"),
    (r"eossdk", "Epic Online Services", "cuentas y partidas en línea de Epic"),
    (r"discord.*\.dll$", "Discord SDK", "presencia en Discord"),
    (r"aksoundengine|\.wem$|\.bnk$", "Wwise", "motor de audio"),
    (r"(^|/)fmod[^/]*\.(dll|so)$|\.bank$", "FMOD", "motor de audio"),
    (r"physx", "PhysX", "física"),
    (r"havok|hknp", "Havok", "física"),
    (r"(^|/)bink2?w[^/]*\.dll$|\.bk2$", "Bink Video", "vídeo"),
    (r"nvngx_dlss|streamline|sl\.dlss", "NVIDIA DLSS", "reescalado de imagen"),
    (r"amd_fidelityfx|ffx_fsr", "AMD FidelityFX", "reescalado y efectos"),
    (r"libxess", "Intel XeSS", "reescalado de imagen"),
    (r"easyanticheat|eac_", "Easy Anti-Cheat", "antitrampas"),
    (r"battleye|beclient", "BattlEye", "antitrampas"),
    (r"rewired", "Rewired", "mandos y controles"),
    (r"(^|/)incontrol\.dll$", "InControl", "mandos y controles"),
    (r"dotween", "DOTween", "animaciones por código"),
    (r"photon", "Photon", "multijugador"),
    (r"(^|/)mirror\.dll$", "Mirror", "multijugador"),
    (r"playfab", "PlayFab", "servidor de juego"),
    (r"newtonsoft\.json", "Json.NET", "lectura de JSON"),
    (r"(^|/)sdl2[^/]*\.dll$", "SDL2", "ventana, entrada y sonido"),
    (r"openal32|soft_oal", "OpenAL", "sonido"),
    (r"lidgren", "Lidgren", "multijugador"),
    (r"spine-", "Spine", "animación 2D por huesos"),
    (r"\.(usm|cpk)$", "CRIWARE", "vídeo y sonido"),
    (r"textmeshpro", "TextMesh Pro", "texto"),
]

# motor -> (patrón de archivo, qué demuestra). El primero que coincide manda.
INSTALLED: list[tuple[str, str, str]] = [
    ("Unity", r"[^/]+_data/(globalgamemanagers|mainData|data\.unity3d)$", "carpeta _Data de un juego de Unity"),
    ("Unity", r"(^|/)unityplayer\.dll$", "biblioteca UnityPlayer"),
    ("Unreal Engine", r"-win(64|gdk)-shipping\.exe$", "ejecutable Shipping de Unreal"),
    ("Unreal Engine", r"/content/paks/[^/]+\.(pak|utoc)$", "paquetes en Content/Paks"),
    ("RPG Maker MV/MZ", r"(^|/)js/(rpg|rmmz)_core\.js$", "núcleo de RPG Maker"),
    ("RPG Maker", r"\.(rgss[ad23]+|rgssad)$", "paquete de RPG Maker"),
    ("GameMaker", r"(^|/)data\.win$", "archivo data.win"),
    ("Godot", r"\.pck$", "paquete .pck de Godot"),
    ("MonoGame / XNA", r"(^|/)(monogame\.framework|microsoft\.xna\.framework)[^/]*\.dll$", "biblioteca del framework"),
    ("RE Engine", r"(^|/)re_chunk_000\.pak$", "paquete re_chunk de Capcom"),
    ("RAGE", r"(^|/)(common|x64[a-z])\.rpf$", "paquetes RPF de Rockstar"),
    ("Retro Engine", r"(^|/)data\.rsdk$", "archivo Data.rsdk"),
    ("Source", r"(^|/)gameinfo\.(txt|gi)$|_dir\.vpk$", "paquetes VPK de Valve"),
    ("AnvilNext", r"\.forge$", "archivos .forge de Ubisoft"),
    ("CryEngine", r"(^|/)crysystem[^/]*\.dll$", "biblioteca CrySystem"),
    ("Ren'Py", r"\.rpa$", "archivo .rpa de Ren'Py"),
    ("LÖVE", r"(^|/)love\.dll$", "biblioteca de LÖVE"),
    ("Creation Engine", r"\.(bsa|ba2)$", "archivos de Bethesda"),
    ("Java", r"(^|/)minecraft[^/]*\.jar$", "archivo de Minecraft"),
]

CODE_ENGINES: list[tuple[str, str, str, str]] = [  # ecosistema, paquete, motor, tipo
    ("npm", "phaser", "Phaser", "2D"), ("npm", "three", "Three.js", "3D"), ("npm", "@babylonjs/core", "Babylon.js", "3D"), ("npm", "babylonjs", "Babylon.js", "3D"),
    ("npm", "pixi.js", "PixiJS", "2D"), ("npm", "kaboom", "Kaboom", "2D"), ("npm", "kaplay", "KAPLAY", "2D"), ("npm", "excalibur", "Excalibur", "2D"),
    ("npm", "playcanvas", "PlayCanvas", "3D"), ("npm", "melonjs", "melonJS", "2D"), ("npm", "matter-js", "Matter.js", "2D"),
    ("pypi", "pygame", "Pygame", "2D"), ("pypi", "pygame-ce", "Pygame", "2D"), ("pypi", "arcade", "Arcade", "2D"), ("pypi", "ursina", "Ursina", "3D"),
    ("pypi", "panda3d", "Panda3D", "3D"), ("pypi", "pyxel", "Pyxel", "2D"), ("cargo", "bevy", "Bevy", "2D/3D"), ("cargo", "macroquad", "Macroquad", "2D"),
    ("cargo", "ggez", "ggez", "2D"), ("nuget", "MonoGame.Framework.DesktopGL", "MonoGame", "2D/3D"), ("nuget", "MonoGame.Framework.WindowsDX", "MonoGame", "2D/3D"),
    ("go", "github.com/hajimehoshi/ebiten/v2", "Ebitengine", "2D"), ("maven", "com.badlogicgames.gdx:gdx", "libGDX", "2D/3D"),
]  # fmt: skip
ALMOST_GAME = {"Three.js", "Babylon.js", "PixiJS", "PlayCanvas", "Matter.js"}  # también se usan fuera de los juegos


IMAGES = (".png", ".gif")  # las que llevan sus medidas en los primeros bytes


def asset_kind(path: str) -> str:
    return ASSET_OF.get(PurePosixPath(path).suffix.lower(), "")


def wants_scene(path: str) -> bool:
    return path.lower().endswith(SCENE_EXT)


def _name(path: str) -> str:
    return PurePosixPath(path).name


def _clean(value: str) -> str:
    return redact(value.strip().strip('"'))[0][:120]


def _godot_props(block: str) -> dict[str, str]:
    """Pares `clave = valor`. Un valor puede ocupar varias líneas: animaciones, curvas, textos."""
    out: dict[str, str] = {}
    key, value = "", ""
    for ln in block.splitlines():
        if not key:
            if not (m := re.match(r"([^\s=\[\]{}\"]+) = (.*)$", ln)):
                continue
            key, value = m[1], m[2]
        else:
            value += "\n" + ln
        bare = re.sub(r'"(?:[^"\\]|\\.)*"', "", value, flags=re.S)
        if '"' in bare or sum(bare.count(c) for c in "([{") > sum(bare.count(c) for c in ")]}"):
            continue
        out[key] = re.sub(r"\n\s*", " ", value) if value[:1] != '"' else value.replace("\n", "\\n")
        key = ""
    return out


class EngineReader:
    """Recibe cada archivo de texto durante el análisis y al final reúne el perfil del proyecto."""

    def __init__(self) -> None:
        self.scenes: list[dict[str, Any]] = []
        self.guids: dict[str, str] = {}  # guid de Unity -> ruta
        self.engine: dict[str, Any] = {}
        self.title: tuple[str, str, int] | None = None
        self.inputs: list[dict[str, Any]] = []
        self.autoloads: list[dict[str, Any]] = []
        self.tags: list[str] = []
        self.layers: list[str] = []
        self.build_scenes: list[str] = []
        self.main_scene = ""
        self.packages: list[dict[str, Any]] = []
        self.resources: list[dict[str, Any]] = []
        self.license: dict[str, Any] | None = None
        self.readme: dict[str, Any] | None = None
        self.company = ""
        self.settings: list[dict[str, str]] = []  # ventana, gravedad y otros ajustes que cambian cómo se ve o se mueve
        self.errors: list[tuple[str, str]] = []
        self.notices: list[str] = []  # lo que la persona debe saber para que el resultado esté completo
        self.sprites: dict[str, dict[str, str]] = {}  # imagen → nombre de cada recorte
        self.textures: list[dict[str, Any]] = []
        self.sorting: dict[str, str] = {"0": "Default"}
        self.matrix: dict[str, str] = {}
        self.slots: list[str] = []  # capas por número, con sus huecos
        self.keys: dict[str, tuple[list[str], set[str]]] = {}  # código C# → teclas y controles que lee

    # --- lectura ---

    def read(self, path: str, text: str) -> None:
        name, low = _name(path), path.lower()
        handler: Callable[[str, str], None] | None = None
        if low.endswith((".unity", ".prefab")):
            handler = self._unity_scene
        elif low.endswith(".tscn"):
            handler = self._godot_scene
        elif low.endswith((".rbxlx", ".rbxmx")):
            handler = self._roblox_place
        elif low.endswith(".meta"):
            handler = self._unity_meta
        elif low.endswith(".uid") and text.startswith("uid://"):
            self.guids[text.strip()] = path[:-4]
        elif low.endswith(".uproject"):
            handler = self._uproject
        elif low.endswith(".yyp"):
            handler = self._gamemaker
        elif (
            low.endswith((".asset", ".anim", ".controller", ".mat", ".physicsmaterial2d", ".physicmaterial"))
            and "projectsettings/" not in low
            and text.startswith("%YAML")
        ):
            handler = self._unity_asset
        else:
            handler = {
                "projectversion.txt": self._unity_version,
                "projectsettings.asset": self._unity_settings,
                "tagmanager.asset": self._unity_tags,
                "editorbuildsettings.asset": self._unity_build,
                "inputmanager.asset": self._unity_input,
                "physics2dsettings.asset": self._unity_physics,
                "dynamicsmanager.asset": self._unity_physics,
                "timemanager.asset": self._unity_time,
                "project.godot": self._godot_project,
                "defaultengine.ini": self._unreal_engine,
                "defaultinput.ini": self._unreal_input,
                "default.project.json": self._rojo,
                "app.info": self._app_info,
                "system.json": self._rpgmaker,
            }.get(name.lower())
            if name.lower() == "manifest.json" and low.endswith("packages/manifest.json"):
                handler = self._unity_packages
            elif low.endswith(".inputactions"):
                handler = self._unity_actions
        if low.endswith(".cs") and "Input" in text or low.endswith(".cs") and "Keyboard.current" in text:
            keys = re.findall(r"\bKeyCode\.(\w+)", text) + re.findall(r"\b(?:Keyboard|Mouse|Gamepad)\.current\.(\w+)", text)
            keys += [
                {"0": "clic izquierdo", "1": "clic derecho", "2": "clic central"}[b]
                for b in re.findall(r"\bInput\.GetMouseButton(?:Down|Up)?\(([012])\)", text)
            ]
            self.keys[path] = (
                list(dict.fromkeys(keys)),
                set(re.findall(r"\bInput\.Get(?:Axis|AxisRaw|Button|ButtonDown|ButtonUp)\(\s*\"([^\"]+)\"", text)),
            )
        if re.fullmatch(r"(licen[sc]e|copying|unlicense)(\.\w+)?", name, re.I) and "/" not in path:
            self.license = {"name": license_name(text), "path": path}
        if re.fullmatch(r"readme(\.\w+)?", name, re.I) and "/" not in path and self.readme is None:
            self.readme = {"path": path, **readme_intro(text)}
        if handler:
            try:
                handler(path, text)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as e:
                self.errors.append((path, f"formato no reconocido: {type(e).__name__}"))

    # --- Unity ---

    def _unity_version(self, path: str, text: str) -> None:
        if m := re.search(r"m_EditorVersion:\s*(\S+)", text):
            self.engine = {"name": "Unity", "version": m[1], "path": path, "line": 1}

    def _unity_settings(self, path: str, text: str) -> None:
        self.engine.setdefault("name", "Unity")
        self.engine.setdefault("path", path)
        if m := re.search(r"^\s*productName:\s*(.+)$", text, re.M):
            self.title = (_clean(m[1]), path, text.count("\n", 0, m.start(1)) + 1)
        if m := re.search(r"^\s*companyName:\s*(.+)$", text, re.M):
            self.company = _clean(m[1])
        size = [m[1] for k in ("Width", "Height") if (m := re.search(rf"^\s*defaultScreen{k}: (\d+)", text, re.M))]
        if len(size) == 2:
            self.settings.append({"name": "ventana", "value": " × ".join(size)})

    def _unity_tags(self, path: str, text: str) -> None:
        tags = re.search(r"^\s*tags:\s*\n((?:\s*- .*\n)+)", text, re.M)
        layers = re.search(r"^\s*layers:\s*\n((?:\s*-.*\n)+)", text, re.M)
        self.tags += [_clean(t) for t in re.findall(r"- (\S.*)", tags[1])] if tags else []
        self.slots = [_clean(t) for t in re.findall(r"-[ \t]*(.*)", layers[1])] if layers else []
        self.layers += [f"{i} {t}" for i, t in enumerate(self.slots) if t]
        sorting = re.findall(r"- name: (.*)\n\s*uniqueID: (\d+)", text)
        self.sorting |= {str(int(i) - (1 << 32) * (int(i) >= 1 << 31)): _clean(n) for n, i in sorting}  # las escenas lo guardan con signo
        if len(sorting) > 1:
            self.settings.append({"name": "capas de dibujo, de atrás a delante", "value": ", ".join(_clean(n) for n, _ in sorting)})

    def _unity_build(self, path: str, text: str) -> None:
        self.build_scenes = re.findall(r"enabled: 1\s*\n\s*path: (.+)", text)

    def _unity_input(self, path: str, text: str) -> None:
        for block in re.split(r"\n\s*- serializedVersion", text)[1:]:
            f = dict(
                re.findall(
                    r"^\s*(m_Name|negativeButton|positiveButton|altNegativeButton|altPositiveButton|axis|type):[ \t]*(.*)$", block, re.M
                )
            )
            keys = [
                f[k].strip() for k in ("negativeButton", "positiveButton", "altNegativeButton", "altPositiveButton") if f.get(k, "").strip()
            ]
            if f.get("type", "").strip() == "1":
                keys.append(f"movimiento del ratón ({'X' if f.get('axis', '0').strip() == '0' else 'Y'})")
            if name := f.get("m_Name", "").strip():
                self._input(name, keys, path)

    def _unity_actions(self, path: str, text: str) -> None:
        for m in json.loads(text).get("maps", []):
            binds: dict[str, list[str]] = defaultdict(list)
            for b in m.get("bindings", []):
                if b.get("path") and not b.get("isComposite"):
                    binds[b.get("action", "")].append(b["path"].replace("<", "").replace(">", ""))
            for a in m.get("actions", []):
                self._input(f"{m.get('name', '')}/{a.get('name', '')}", binds.get(a.get("name", ""), []), path)

    def _input(self, action: str, keys: list[str], path: str) -> None:
        hit = next((i for i in self.inputs if i["action"] == action), None)
        if hit is None:
            self.inputs.append({"action": action, "keys": list(dict.fromkeys(keys)), "path": path})
        else:
            hit["keys"] = list(dict.fromkeys([*hit["keys"], *keys]))

    def _unity_packages(self, path: str, text: str) -> None:
        for name, version in json.loads(text).get("dependencies", {}).items():
            if not name.startswith("com.unity.modules."):
                ln = text.count("\n", 0, max(text.find(f'"{name}"'), 0)) + 1
                self.packages.append({"name": name, "version": redact(str(version))[0], "path": path, "line": ln})

    def _unity_scene(self, path: str, text: str) -> None:
        self.scenes.append(unity.scene(path, text, lambda bits: f"layers:{bits}"))

    def _unity_asset(self, path: str, text: str) -> None:
        if (found := unity.resource(path, text)) and found[1]:
            self.resources.append({"name": PurePosixPath(path).stem, "path": path, "script": found[0], "values": found[1]})

    def _unity_meta(self, path: str, text: str) -> None:
        if m := re.search(r"^guid: ([0-9a-f]{32})", text, re.M):
            self.guids[m[1]] = path[:-5]
            if "TextureImporter:" in text:
                self.sprites[m[1]] = unity.pieces_of(text)
                if values := unity.texture(text):
                    self.textures.append(
                        {"name": PurePosixPath(path[:-5]).name, "path": path[:-5], "script": "Imagen del juego", "values": values}
                    )

    def _unity_physics(self, path: str, text: str) -> None:
        two = "Physics2DSettings:" in text
        if (g := re.search(r"^  m_Gravity: \{x: (\S+), y: (\S+?)(?:, z: (\S+))?\}", text, re.M)) and (g[1], g[2], g[3] or "0") != (
            "0",
            "-9.81",
            "0",
        ):
            self.settings.append({"name": f"gravedad {'2D' if two else '3D'}", "value": f"({', '.join(x for x in g.groups() if x)})"})
        if m := re.search(r"^  m_LayerCollisionMatrix: ([0-9a-f]+)", text, re.M):
            self.matrix["2D" if two else "3D"] = m[1]

    def _unity_time(self, path: str, text: str) -> None:
        for key, usual, name in (("Fixed Timestep", "0.02", "paso de la física (segundos)"), ("m_TimeScale", "1", "velocidad del tiempo")):
            if (m := re.search(rf"^  {key}: (\S+)", text, re.M)) and m[1] != usual:
                self.settings.append({"name": name, "value": m[1]})

    # --- Godot ---

    def _godot_project(self, path: str, text: str) -> None:
        section = ""
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            ln = lines[i]
            i += 1
            if m := re.match(r"\[(\w[\w/]*)\]", ln):
                section = m[1]
                continue
            m = re.match(r'"?([\w/.\- ]+?)"?=(.*)$', ln)
            if not m:
                continue
            key, value, start = m[1], m[2], i
            while value.count("{") > value.count("}") and i < len(lines):
                value += "\n" + lines[i]
                i += 1
            if section == "application" and key == "config/name":
                self.title = (_clean(value), path, start)
            elif section == "application" and key == "run/main_scene":
                self.main_scene = value.strip('" ').removeprefix("res://")
            elif section == "application" and key == "config/features":
                if v := re.search(r'"(\d+\.\d+)"', value):
                    self.engine = {"name": "Godot", "version": v[1], "path": path, "line": start}
            elif section == "editor_plugins":
                self.packages += [
                    {"name": n, "version": "", "path": path, "line": start} for n in re.findall(r"res://(addons/[^/\"]+)", value)
                ]
            elif section == "autoload":
                self.autoloads.append({"name": key, "path": value.strip('"* ').removeprefix("res://"), "line": start})
            elif section == "input":
                codes = re.findall(r'"(physical_)?(?:key|scan)code":(\d+)', value)
                keys = [godot_key(int(c)) for _, c in codes if int(c)]
                keys += [
                    {"1": "clic izquierdo", "2": "clic derecho", "3": "clic central"}.get(b, f"botón {b} del ratón")
                    for b in re.findall(r'InputEventMouseButton.*?"button_index":(\d+)', value)
                ]
                keys += [f"botón {b} del mando" for b in re.findall(r'InputEventJoypadButton.*?"button_index":(\d+)', value)]
                axes = {"0": "palanca izquierda", "1": "palanca izquierda", "2": "palanca derecha", "3": "palanca derecha", "4": "gatillo izquierdo", "5": "gatillo derecho"}  # fmt: skip
                keys += [axes.get(a, f"eje {a} del mando") for a in re.findall(r'InputEventJoypadMotion.*?"axis":(\d+)', value)]
                self._input(key, keys, path)
            elif section in {"display", "physics", "rendering"} and re.search(r"viewport_|window/size/(?:width|height)$|stretch|gravity|clear_color|default_texture_filter|ticks_per|snap", key):  # fmt: skip
                self.settings.append({"name": key, "value": _clean(value)})
            elif section == "layer_names" and value.strip('" '):
                self.layers.append(_clean(value))
        if not self.engine:
            self.engine = {"name": "Godot", "version": "3" if "config_version=4" in text else "", "path": path, "line": 1}
        named = {s["name"] for s in self.settings}
        for side, usual in (
            ("width", "1024" if "config_version=4" in text else "1152"),
            ("height", "600" if "config_version=4" in text else "648"),
        ):
            if not any(n.endswith(f"size/{side}") or n.endswith(f"viewport_{side}") for n in named):
                self.settings.append({"name": f"window/size/viewport_{side}", "value": f"{usual} (el del motor: el proyecto no lo cambia)"})

    def _godot_scene(self, path: str, text: str) -> None:
        if uid := re.search(r'^\[gd_scene[^\]\n]*uid="(uid://\w+)"', text):
            self.guids[uid[1]] = path
        refs = {}
        for m in re.finditer(r"^\[ext_resource ([^\]]*)\]", text, re.M):
            a = dict(re.findall(r'(\w+)=(?:"([^"]*)"|\S+)', m[1]))
            num = re.search(r'\bid="?([\w]+)"?', m[1])
            if num:
                refs[num[1]] = (a.get("type", ""), a.get("path", "").removeprefix("res://"))
        inner: dict[str, tuple[str, dict[str, str]]] = {}  # recursos escritos dentro de la escena: formas, degradados, estilos
        for m in re.finditer(r"^\[sub_resource ([^\]]*)\]\n?((?:(?!\[)[^\n]*\n?)*)", text, re.M):
            kind, num = re.search(r'type="(\w+)"', m[1]), re.search(r'\bid="?(\w+)"?', m[1])
            if kind and num:
                inner[num[1]] = (kind[1], _godot_props(m[2]))

        def show(value: str, depth: int = 0) -> str:
            """Cambia las referencias internas por lo que contienen: de nada sirve un identificador."""

            def swap(m: re.Match[str]) -> str:
                if m[1] == "Ext":
                    return f"res://{refs[m[2]][1]}" if m[2] in refs else ""
                if m[2] not in inner:
                    return ""
                kind, props = inner[m[2]]
                shown = [f"{k} = {x}" for k, v in props.items() if depth < 3 and (x := show(v, depth + 1))]
                return f"{kind}({'; '.join(shown)})"

            out = re.sub(r'(Ext|Sub)Resource\(\s*"?(\w+)"?\s*\)', swap, value)
            out = redact(out.strip())[0]  # con sus comillas: sin ellas no se distingue un texto de un número o de un nombre
            return out if len(out) <= LONG_VALUE else f"(demasiado largo: {len(out)} caracteres, mira el original)"

        objects: list[dict[str, Any]] = []
        signals: list[dict[str, str]] = []
        for m in re.finditer(
            r"^\[(node|connection) ([^\n]*(?:=\[\n[^\]]*\][^\n]*)?)\]\n?((?:(?!\[)[^\n]*\n?)*)", text, re.M
        ):  # Godot 3 parte en líneas los grupos
            a = dict(re.findall(r'(\w+)="([^"]*)"', m[2]))
            if m[1] == "connection":
                bound = re.search(r"\bbinds= ?(\[.*?\])", m[2])
                extra = {"binds": bound[1]} if bound else {}
                signals.append(
                    {
                        "from": a.get("from", ""),
                        "signal": a.get("signal", ""),
                        "to": a.get("to", ""),
                        "method": a.get("method", ""),
                        **extra,
                    }
                )
                continue
            props = _godot_props(m[3])
            if linked := re.search(r"\bnode_paths=(PackedStringArray\([^)]*\))", m[2]):
                props = {"node_paths": linked[1], **props}
            if groups := re.search(r"\bgroups=\[([^\]]*)\]", m[2]):
                props = {"groups": f"[{re.sub(r'\s+', ' ', groups[1]).strip(' ,')}]", **props}
            inst = re.search(r'instance=ExtResource\(\s*"?(\w+)"?\s*\)', m[2])
            script = re.search(r'ExtResource\(\s*"?(\w+)"?\s*\)', props.pop("script", ""))
            objects.append(
                {
                    "name": a.get("name", ""), "type": a.get("type", ""), "parent": a.get("parent", ""), "line": text.count("\n", 0, m.start()) + 1,
                    "parts": [], "scripts": [refs[script[1]][1]] if script and script[1] in refs else [],
                    "prefab": refs.get(inst[1], ("", ""))[1] if inst else "",
                    "values": {"": {k: x for k, v in list(props.items())[:60] if (x := show(v))}},
                }
            )  # fmt: skip
        self.scenes.append(
            {
                "name": PurePosixPath(path).stem,
                "path": path,
                "prefab": False,
                "total": len(objects),
                "objects": objects[:MAX_OBJECTS],
                "signals": signals[:200],
            }
        )

    # --- Unreal, Roblox, GameMaker, RPG Maker ---

    def _uproject(self, path: str, text: str) -> None:
        d = json.loads(text)
        self.engine = {"name": "Unreal Engine", "version": str(d.get("EngineAssociation", "")), "path": path, "line": 1}
        self.title = self.title or (PurePosixPath(path).stem, path, 1)
        self.packages += [{"name": p["Name"], "version": "", "path": path, "line": 1} for p in d.get("Plugins", []) if p.get("Enabled")]

    def _unreal_engine(self, path: str, text: str) -> None:
        for key in ("GameDefaultMap", "EditorStartupMap"):
            if m := re.search(rf"^{key}=(\S+)", text, re.M):
                self.main_scene = self.main_scene or m[1].split(".")[0]

    def _unreal_input(self, path: str, text: str) -> None:
        for m in re.finditer(r'^\+(?:Action|Axis)Mappings=\((?:ActionName|AxisName)="([^"]+)"([^\n]*)', text, re.M):
            key = re.search(r"\bKey=(\w+)", m[2])
            self._input(m[1], [key[1]] if key else [], path)

    def _rojo(self, path: str, text: str) -> None:
        d = json.loads(text)
        if "tree" in d:
            self.engine = {"name": "Roblox", "version": "", "path": path, "line": 1}
            self.title = self.title or (_clean(str(d.get("name", ""))), path, 1)

    def _roblox_place(self, path: str, text: str) -> None:
        self.engine = self.engine or {"name": "Roblox", "version": "", "path": path, "line": 1}
        objects: list[dict[str, Any]] = []
        for m in re.finditer(r'<Item class="(\w+)"[^>]*>\s*<Properties>([\s\S]*?)</Properties>', text):
            n = re.search(r'<string name="Name">([^<]*)<', m[2])
            objects.append(
                {
                    "name": _clean(n[1]) if n else m[1],
                    "type": m[1],
                    "line": text.count("\n", 0, m.start()) + 1 if len(objects) < MAX_OBJECTS else 1,
                    "parts": [],
                    "scripts": [],
                    "values": {},
                }
            )
        scripts = [o for o in objects if "Script" in o["type"]]
        rest = [o for o in objects if "Script" not in o["type"]]
        self.scenes.append(
            {
                "name": PurePosixPath(path).stem,
                "path": path,
                "prefab": False,
                "total": len(objects),
                "objects": (scripts + rest)[:MAX_OBJECTS],
            }
        )

    def _gamemaker(self, path: str, text: str) -> None:
        v = re.search(r'"IDEVersion":\s*"([^"]+)"', text)
        self.engine = {"name": "GameMaker", "version": v[1] if v else "", "path": path, "line": 1}
        self.title = self.title or (PurePosixPath(path).stem, path, 1)
        for kind, name in re.findall(r'"path":\s*"(rooms)/([^/"]+)/', text):
            self.scenes.append({"name": name, "path": path, "prefab": False, "total": 0, "objects": [], "kind": kind})

    def _rpgmaker(self, path: str, text: str) -> None:
        d = json.loads(text)
        if "gameTitle" in d:
            self.engine = {"name": "RPG Maker MV/MZ", "version": "", "path": path, "line": 1}
            self.title = (_clean(d["gameTitle"]), path, 1)

    def _app_info(self, path: str, text: str) -> None:
        lines = text.splitlines()
        if len(lines) >= 2:
            self.company, self.title = _clean(lines[0]), (_clean(lines[1]), path, 2)

    # --- perfil ---

    def finish(
        self, files: list[FileRecord], facts: dict[str, FileFacts], manifests: ManifestData, header: Callable[[str], bytes]
    ) -> dict[str, Any]:
        """`header` lee los primeros bytes de un archivo: la versión que Unity deja escrita en claro y las medidas de las imágenes."""
        paths = [f.path for f in files]
        size = {f.path: f.size for f in files}
        installed = self._installed(paths, header) if not self.engine or self.engine["name"] == "RPG Maker MV/MZ" else None
        why: list[dict[str, Any]] = []
        engine: dict[str, Any] | None = dict(self.engine) or None
        if installed:
            engine = installed
        dimension = ""
        if engine is None:
            for eco, package, name, dim in CODE_ENGINES:
                dep = next((d for d in manifests.dependencies if d.ecosystem == eco and d.name.lower() == package.lower()), None)
                if dep:
                    engine, dimension = (
                        {
                            "name": name,
                            "version": dep.installed or dep.spec,
                            "path": dep.path,
                            "line": dep.line,
                            "soft": name in ALMOST_GAME,
                        },
                        dim,
                    )
                    break
            else:
                engine = self._engine_by_import(facts)
        assets: dict[str, dict[str, Any]] = {}
        for p in paths:
            if kind := asset_kind(p):
                a = assets.setdefault(kind, {"kind": kind, "files": 0, "bytes": 0, "names": []})
                a["files"] += 1
                a["bytes"] += size[p]
                if len(a["names"]) < 60:
                    a["names"].append(p)
                    if not installed and (wh := image_size(p, header)):
                        a.setdefault("sizes", {})[p] = wh
        middleware = []
        for pattern, name, purpose in MIDDLEWARE:
            if hit := next((p for p in paths if re.search(pattern, p.lower())), None):
                middleware.append({"name": name, "purpose": purpose, "path": hit})
        if engine:
            what = "Se reconoce por" if installed else "Lo declara"
            why.append(
                {
                    "text": f"{what} `{_name(engine['path'])}`" + (f": {engine['reason']}" if engine.get("reason") else ""),
                    "path": engine["path"],
                    "line": engine.get("line", 1),
                }
            )
        game = engine is not None and (not engine.get("soft") or _looks_like_game(paths, facts))
        kind, label = ("installed", f"Juego instalado · {engine['name']}") if installed and engine else ("game", f"Juego · {engine['name']}") if game and engine else _software(files, facts, manifests, why)  # fmt: skip
        self._resolve_guids()
        if self.engine.get("name") == "Unity":
            self._unity_controls()
            closed = [f.path for f in files if f.category == "binary" and f.path.lower().endswith((".unity", ".prefab"))]
            if closed:
                self.notices.append(
                    f"{len(closed)} escenas o prefabricados están guardados en binario y no se pueden leer: {', '.join(_name(p) for p in closed[:6])}. "
                    "Para incluirlos, abre el proyecto en Unity, elige Edit > Project Settings > Editor > Asset Serialization > Force Text, guarda y vuelve a analizar."
                )
        for a in self.autoloads:
            a["path"] = self.guids.get(a["path"], a["path"])
        scripts = {p for s in self.scenes for o in s["objects"] for p in o["scripts"]}
        return {
            "kind": kind, "label": label, "why": why, "engine": engine, "dimension": dimension or self._dimension(),
            "title": self.title[0] if self.title and self.title[0] else "", "company": self.company,
            "license": self.license, "readme": self.readme,
            "scenes": self._ordered_scenes(), "inputs": [i for i in self.inputs if i["action"]][:200], "autoloads": self.autoloads, "tags": self.tags, "layers": self.layers, "settings": self.settings[:40],
            "uids": {k: v for k, v in self.guids.items() if k.startswith("uid://")},
            "packages": self.packages[:200], "resources": self.resources[:300], "assets": sorted(assets.values(), key=lambda a: -a["files"]),
            "middleware": middleware, "attached_scripts": sorted(scripts), "bytes": sum(size.values()), "errors": self.errors[:50], "notices": self.notices,
        }  # fmt: skip

    def _installed(self, paths: list[str], header: Callable[[str], bytes]) -> dict[str, Any] | None:
        low = [(p, p.lower()) for p in paths]
        binary = any(q.endswith((".exe", ".dll", ".x86_64", ".app", ".jar", ".so")) for _, q in low)
        for name, pattern, reason in INSTALLED if binary else ():
            rx = re.compile(pattern, re.I)
            hits = [p for p, q in low if rx.search(q)]
            if name == "Godot":  # los .pck de Wwise son de sonido: el de Godot se llama como el ejecutable
                programs = {q[:-4] for _, q in low if q.endswith(".exe")}
                hits = [p for p in hits if p.lower()[:-4] in programs]
            if hit := next(iter(hits), None):
                out: dict[str, Any] = {"name": name, "version": "", "path": hit, "line": 1, "reason": reason, "installed": True}
                if name == "Unity":
                    if m := re.search(rb"(\d{1,4}\.\d+\.\d+[abfp]\d+)", header(hit)):
                        out["version"] = m[1].decode()
                    il2cpp = any(q.endswith("gameassembly.dll") for _, q in low)
                    out["backend"] = "IL2CPP (código compilado a nativo)" if il2cpp else "Mono (código en ensamblados .NET)"
                return out
        store = next((p for p, q in low if re.search(r"(^|/)(steam_api(64)?|eossdk-win64-shipping|galaxy(64)?)\.dll$", q)), None)
        program = next((p for p, q in low if q.endswith(".exe")), None)
        if (
            binary
            and store
            and program
            and sum(q.endswith((".py", ".cs", ".cpp", ".js", ".ts", ".gd", ".rs", ".go", ".java")) for _, q in low) < 10
        ):
            return {
                "name": "motor no identificado",
                "version": "",
                "path": store,
                "line": 1,
                "reason": "trae la biblioteca de una tienda de juegos",
                "installed": True,
            }
        return None

    @staticmethod
    def _engine_by_import(facts: dict[str, FileFacts]) -> dict[str, Any] | None:
        known = {
            "pygame": "Pygame",
            "arcade": "Arcade",
            "ursina": "Ursina",
            "pyxel": "Pyxel",
            "phaser": "Phaser",
            "raylib.h": "raylib",
            "SDL.h": "SDL",
            "SDL2/SDL.h": "SDL2",
        }
        for p, f in facts.items():
            for i in f.imports:
                root = i.module.split(".")[0] if f.language == "python" else i.module
                if root in known:
                    return {"name": known[root], "version": "", "path": p, "line": i.line}
            if f.language == "lua" and any(s.qualname.startswith("love.") for s in f.symbols):
                return {"name": "LÖVE", "version": "", "path": p, "line": 1}
            if f.language == "renpy":
                return {"name": "Ren'Py", "version": "", "path": p, "line": 1}
        return None

    def _resolve_guids(self) -> None:
        """Cambia identificadores por nombres: hasta que no se han leído todos los archivos no se sabe a cuál apuntan."""

        def path(g: str) -> str:
            return self.guids.get(g, "") if re.fullmatch(r"[0-9a-f]{32}", g) else g

        def named(m: re.Match[str]) -> str:
            part = self.sprites.get(m[1], {}).get(m[2] or "", "")
            where = self.guids.get(m[1], "")
            return where + (f" «{part}»" if part and part != PurePosixPath(where).stem else "") if where else "recurso de un paquete"

        def layers(m: re.Match[str]) -> str:
            bits = int(m[1])
            if bits in {0, 4294967295}:
                return "todas las capas" if bits else "ninguna capa"
            on = [str(self.slots[i] if i < len(self.slots) and self.slots[i] else i) for i in range(32) if bits >> i & 1]
            off = [str(self.slots[i] if i < len(self.slots) and self.slots[i] else i) for i in range(32) if not bits >> i & 1]
            return "todas menos " + ", ".join(off) if len(off) < len(on) else ", ".join(on)

        def text(v: str) -> str:
            v = re.sub(r"guid:([0-9a-f]{32})(?::(-?\d+))?", named, v)
            return re.sub(r"^layers:(\d+)$|(?<== )layers:(\d+)", lambda m: layers(m) if m[1] else layers(re.match(r"(\d+)", m[2])), v)  # type: ignore[arg-type]

        for s in self.scenes:
            for o in s["objects"]:
                o["external_scripts"] = sum(1 for g in o["scripts"] if not path(g))  # de paquetes que no están en la carpeta
                if o.get("prefab"):
                    o["prefab"] = path(o["prefab"])
                    o["name"] = o["name"] or PurePosixPath(o["prefab"]).stem
                if "inside" in o:
                    o["inside"] = PurePosixPath(text(o["inside"])).stem if "guid:" in o["inside"] else o["inside"]
                if "layer" in o:
                    n = int(o["layer"])
                    o["layer"] = self.slots[n] if n < len(self.slots) and self.slots[n] else str(n)
                values: dict[str, dict[str, str]] = {}
                for who, vs in o["values"].items():
                    if vs:
                        who = text(who)
                        name, n = who, 2
                        while name in values:
                            name, n = f"{who} ({n})", n + 1
                        values[name] = {k: self.sorting.get(v[8:], v[8:]) if v.startswith("sorting:") else text(v) for k, v in vs.items()}
                o["values"] = values
                o["scripts"] = [p for g in o["scripts"] if (p := path(g))]
            for x in s.get("signals", []):
                x.update({k: text(v) for k, v in x.items() if "guid:" in v})
            for x in s.get("settings", []):
                x["value"] = text(x["value"])
        self.resources = [
            {**r, "script": path(r["script"].removeprefix("guid:")), "values": {k: text(v) for k, v in r["values"].items()}}
            for r in self.resources
        ]
        self.resources = [r for r in self.resources if r["script"]] + self.textures

    def _unity_controls(self) -> None:
        """De los controles que Unity trae de serie, deja los que el código usa, y añade las teclas que lee directamente."""
        used = {a for _, names in self.keys.values() for a in names}
        if any(i["path"].lower().endswith("inputmanager.asset") for i in self.inputs):
            self.inputs = [i for i in self.inputs if not i["path"].lower().endswith("inputmanager.asset") or i["action"] in used]
        self.inputs += [
            {"action": f"Teclas que lee {_name(p)}", "keys": keys, "path": p} for p, (keys, _) in sorted(self.keys.items()) if keys
        ]
        for kind, hexa in self.matrix.items():
            if pairs := unity.matrix(hexa, self.slots):
                self.settings.append({"name": f"capas que no chocan en {kind}", "value": pairs[:LONG_VALUE]})

    def _ordered_scenes(self) -> list[dict[str, Any]]:
        order = {p.strip(): i for i, p in enumerate(self.build_scenes)}
        self.main_scene = self.guids.get(self.main_scene, self.main_scene)
        if not self.main_scene and self.build_scenes:
            self.main_scene = self.build_scenes[0].strip()
        for s in self.scenes:
            s["main"] = bool(self.main_scene) and (s["path"] == self.main_scene or self.main_scene.endswith("/" + s["name"]))
        return sorted(self.scenes, key=lambda s: (not s["main"], s["prefab"], order.get(s["path"], 999), -s["total"], s["path"]))[:400]

    def _dimension(self) -> str:
        found: Counter[str] = Counter()
        for s in self.scenes:
            for o in s["objects"]:
                text = " ".join([o.get("type", ""), *o["parts"]])
                found["2D"] += "2D" in text
                found["3D"] += "3D" in text or "Malla" in text
        return found.most_common(1)[0][0] if found and found.most_common(1)[0][1] else ""


def _looks_like_game(paths: list[str], facts: dict[str, FileFacts]) -> bool:
    words = Counter(
        w for p in paths for w in re.findall(r"player|enemy|enemies|level|score|sprite|game|weapon|jugador|enemigo|nivel", p.lower())
    )
    return len(words) >= 2 or sum(words.values()) >= 4


WEB_UI = ("react", "vue", "svelte", "next", "nuxt", "@angular/core", "solid-js", "astro", "preact")  # en orden de preferencia
API = ("fastapi", "flask", "django", "express", "hono", "koa", "fastify", "@nestjs/core", "starlette", "aiohttp", "tornado")
MOBILE = {"react-native": "React Native", "expo": "Expo", "@ionic/core": "Ionic", "@capacitor/core": "Capacitor"}
DESKTOP = {
    "electron": "Electron",
    "@tauri-apps/api": "Tauri",
    "pyqt6": "Qt",
    "pyqt5": "Qt",
    "pyside6": "Qt",
    "customtkinter": "Tkinter",
    "kivy": "Kivy",
    "flet": "Flet",
}
ML = ("torch", "tensorflow", "keras", "scikit-learn", "transformers", "jax")


def _software(files: list[FileRecord], facts: dict[str, FileFacts], m: ManifestData, why: list[dict[str, Any]]) -> tuple[str, str]:
    runtime = [d for d in m.dependencies if d.scope != "dev" and not re.search(r"(^|/)(examples?|docs?|tests?|demos?|fixtures)/", d.path)]
    names = {d.name.lower(): d for d in runtime}
    paths = {f.path for f in files}

    def because(d: Any) -> None:
        why.append({"text": f"Depende de `{d.name}`", "path": d.path, "line": d.line})

    for table, kind, label in ((MOBILE, "mobile", "App móvil"), (DESKTOP, "desktop", "App de escritorio")):
        if hit := next((n for n in table if n in names), None):
            because(names[hit])
            return kind, f"{label} · {table[hit]}"
    if "pubspec.yaml" in paths:
        why.append({"text": "Tiene un proyecto de Flutter", "path": "pubspec.yaml", "line": 1})
        return "mobile", "App móvil · Flutter"
    ui, api = next((n for n in WEB_UI if n in names), None), next((n for n in API if n in names), None)
    if ui:
        because(names[ui])
    if api:
        because(names[api])
    if ui or api:
        return ("web", "Aplicación web con servidor") if ui and api else ("web", "Aplicación web") if ui else ("api", "Servidor o API")
    if routed := next((p for p, f in facts.items() if f.routes and files_category(files, p) == "source"), None):
        why.append({"text": "Declara rutas HTTP", "path": routed, "line": facts[routed].routes[0].line})
        return "api", "Servidor o API"
    if hit := next((n for n in ML if n in names), None):
        because(names[hit])
        return "ml", "Proyecto de inteligencia artificial"
    commands = [(p, e) for p, e in m.entrypoints if e.detail.startswith(("comando", "ejecutable"))]
    if commands:
        why.append({"text": f"Instala el comando `{commands[0][1].name}`", "path": commands[0][0], "line": commands[0][1].line})
        return "cli", "Herramienta de línea de comandos"
    html = next((f.path for f in files if f.path.lower().endswith("index.html") and f.category != "test"), None)
    if html and not any(f.language in {"python", "go", "java", "rust", "csharp", "cpp"} for f in files if f.category == "source"):
        why.append({"text": "Tiene una página de inicio", "path": html, "line": 1})
        return "web", "Página web"
    manifest = next((p for p in ("pyproject.toml", "package.json", "Cargo.toml", "go.mod", "pom.xml") if p in paths), None)
    if manifest:
        why.append({"text": "Se publica como paquete y no declara un programa que se abra", "path": manifest, "line": 1})
        return "library", "Biblioteca"
    return "project", "Proyecto de código"


def files_category(files: list[FileRecord], path: str) -> str:
    return next((f.category for f in files if f.path == path), "")


LICENSES = [
    (r"GNU AFFERO GENERAL PUBLIC", "AGPL"), (r"GNU LESSER GENERAL PUBLIC", "LGPL"), (r"GNU GENERAL PUBLIC LICENSE\s+Version 2", "GPL-2.0"),
    (r"GNU GENERAL PUBLIC", "GPL-3.0"), (r"Apache License\s+Version 2", "Apache-2.0"), (r"Mozilla Public License", "MPL-2.0"),
    (r"Permission is hereby granted, free of charge", "MIT"), (r"Redistribution and use in source and binary forms", "BSD"),
    (r"This is free and unencumbered software", "Unlicense"), (r"CC0 1\.0", "CC0"), (r"Permission to use, copy, modify, and/or distribute", "ISC"),
]  # fmt: skip


def license_name(text: str) -> str:
    return next((name for rx, name in LICENSES if re.search(rx, text, re.I)), "personalizada")


def readme_intro(text: str) -> dict[str, Any]:
    """Primer párrafo de prosa del README: es la descripción que da el propio proyecto."""
    lines = re.sub(r"<!--[\s\S]*?-->", lambda m: "\n" * m[0].count("\n"), text).splitlines()
    title, fence = "", False
    for i, raw in enumerate(lines, 1):
        ln = re.sub(r"<[^>]+>", "", raw).strip()
        if ln.startswith("```"):
            fence = not fence
        elif fence or not ln:
            continue
        elif m := re.match(r"#\s+(.+)", ln):
            title = title or _plain(m[1])
        elif re.match(r"[A-Za-zÁÉÍÓÚÑ¿¡\"*_`\[]", ln) and len(plain := _plain(ln)) > 25 and not re.match(r"\[!\[|!\[", ln):
            j = i
            while j < len(lines) and lines[j].strip() and not re.match(r"\s*([#>\-*|]|```|\d+\.)", lines[j]) and len(plain) < 320:
                plain += " " + _plain(re.sub(r"<[^>]+>", "", lines[j]))
                j += 1
            return {"title": title, "intro": plain[:400], "line": i}
    return {"title": title, "intro": "", "line": 1}


def _plain(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]*)\](\([^)]*\)|\[[^\]]*\])", r"\1", text)
    return redact(re.sub(r"(\*\*|__|`)", "", text).strip())[0]


KEYS = {32: "Espacio", 4194305: "Escape", 4194306: "Tab", 4194309: "Intro", 4194319: "Izquierda", 4194320: "Arriba", 4194321: "Derecha", 4194322: "Abajo", 4194325: "Mayús", 4194326: "Ctrl", 4194328: "Alt",
        16777217: "Escape", 16777221: "Intro", 16777231: "Izquierda", 16777232: "Arriba", 16777233: "Derecha", 16777234: "Abajo", 16777237: "Mayús", 16777238: "Ctrl"}  # fmt: skip


def image_size(path: str, header: Callable[[str], bytes]) -> str:
    """Ancho y alto en píxeles, escritos en claro al principio de los PNG y GIF."""
    if not path.lower().endswith(IMAGES):
        return ""
    try:
        b = header(path)
    except (OSError, KeyError):
        return ""
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24:
        return f"{int.from_bytes(b[16:20])}×{int.from_bytes(b[20:24])}"
    if b[:4] == b"GIF8" and len(b) >= 10:
        return f"{int.from_bytes(b[6:8], 'little')}×{int.from_bytes(b[8:10], 'little')}"
    return ""


def godot_key(code: int) -> str:
    if code >= 1 << 24:  # Godot 3 numera las teclas especiales desde otro punto, en el mismo orden
        code += (1 << 22) - (1 << 24)
    return KEYS.get(code) or (chr(code) if 33 <= code < 127 else f"tecla {code}")
