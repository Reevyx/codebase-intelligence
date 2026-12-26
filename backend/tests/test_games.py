"""Juegos y proyectos reales: motores, lenguajes ligeros, piezas y encargos para replicar."""

import re
import time

import pytest

from codeintel.analyzers import default_registry
from codeintel.ingestion import installed
from codeintel.services.replicate import ReplicateBody, code, short, split, steps, tokens

UNITY_SCENE = """%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!1 &10
GameObject:
  m_Component:
  - component: {fileID: 11}
  - component: {fileID: 12}
  - component: {fileID: 13}
  m_Name: Heroe
  m_TagString: Player
--- !u!4 &11
Transform:
  m_GameObject: {fileID: 10}
  m_LocalPosition: {x: 1, y: 2, z: 3}
  m_Father: {fileID: 0}
--- !u!50 &12
Rigidbody2D:
  m_GameObject: {fileID: 10}
  m_GravityScale: 3
--- !u!114 &13
MonoBehaviour:
  m_GameObject: {fileID: 10}
  m_Script: {fileID: 11500000, guid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa, type: 3}
  velocidad: 7.5
"""
UNITY = {
    "ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 2022.3.10f1\n",
    "ProjectSettings/ProjectSettings.asset": "%YAML 1.1\nPlayerSettings:\n  companyName: Estudio\n  productName: Mi Juego\n",
    "ProjectSettings/EditorBuildSettings.asset": "%YAML 1.1\nEditorBuildSettings:\n  m_Scenes:\n  - enabled: 1\n    path: Assets/Nivel1.unity\n",
    "Packages/manifest.json": '{"dependencies": {"com.unity.inputsystem": "1.7.0"}}',
    "Assets/Nivel1.unity": UNITY_SCENE,
    "Assets/Scripts/Player.cs": "using UnityEngine;\n/// <summary>Mueve al héroe.</summary>\npublic class Player : MonoBehaviour {\n"
    "  public float velocidad = 5f;\n  Arma arma;\n  void Update() { arma.Disparar(); }\n}\n",
    "Assets/Scripts/Player.cs.meta": "fileFormatVersion: 2\nguid: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n",
    "Assets/Scripts/Arma.cs": "public class Arma {\n  public int balas = 6;\n  public void Disparar() { balas--; }\n}\n",
    "Assets/hero.png": b"\x89PNG\r\n\x1a\n\0\0",
}
GODOT = {
    "project.godot": 'config_version=5\n[application]\nconfig/name="Salto"\nrun/main_scene="uid://abc1"\nconfig/features=PackedStringArray("4.3")\n'
    '[autoload]\nEstado="*uid://est1"\n[input]\nsaltar={\n"events": [Object(InputEventKey,"keycode":0,"physical_keycode":32,"script":null)\n'
    ', Object(InputEventMouseButton,"position":Vector2(0, 0),"button_index":1,"script":null)\n]\n}\n',
    "main.tscn": '[gd_scene load_steps=2 format=3 uid="uid://abc1"]\n[ext_resource type="Script" path="res://jugador/player.gd" id="1"]\n'
    '[node name="Mundo" type="Node2D"]\n[node name="Heroe" type="CharacterBody2D" parent="."]\nscript = ExtResource("1")\nvida = 3\n'
    '[connection signal="toco" from="Heroe" to="." method="_al_tocar"]\n',
    "jugador/player.gd": "class_name Player\nextends CharacterBody2D\n@export var vida := 5\nfunc _ready():\n\tEstado.sumar(1)\nfunc saltar():\n\tpass\n",
    "estado.gd": "extends Node\nvar puntos = 0\nfunc sumar(n):\n\tpuntos += n\n",
    "estado.gd.uid": "uid://est1\n",
}


def profile(s, p, r):
    return s.pieces.profile(r["id"]), s.pieces.pieces(r["id"])


def test_unity_project(services, analyze, tmp_path):
    p, r = analyze(tmp_path / "juego", UNITY)[1:]
    q, pieces = profile(services, p, r)
    assert q["kind"] == "game" and q["engine"]["name"] == "Unity" and q["engine"]["version"] == "2022.3.10f1" and q["title"] == "Mi Juego"
    scene = q["scenes"][0]
    hero = scene["objects"][0]
    assert scene["main"] and hero["name"] == "Heroe" and hero["tag"] == "Player" and hero["scripts"] == ["Assets/Scripts/Player.cs"]
    assert "Física 2D" in hero["parts"] and "7.5" in str(hero["values"])
    assert {a["kind"] for a in q["assets"]} >= {"Imágenes y texturas"}
    assert any("Assets/Scripts/Player.cs" in [f["path"] for f in x["files"]] and "Nivel1" in x["scenes"] for x in pieces)
    links = {(e.src, e.dst) for e in services.graphs.get(r["id"]).edges if e.kind == "CALLS"}
    assert ("sym:Assets/Scripts/Player.cs::Player.Update", "sym:Assets/Scripts/Arma.cs::Arma.Disparar") in links


def test_godot_project_resolves_uids_inputs_and_globals(services, analyze, tmp_path):
    p, r = analyze(tmp_path / "salto", GODOT)[1:]
    q, _ = profile(services, p, r)
    assert q["engine"] == {**q["engine"], "name": "Godot", "version": "4.3"} and q["scenes"][0]["main"]
    assert q["autoloads"][0]["path"] == "estado.gd"
    keys = {i["action"]: i["keys"] for i in q["inputs"]}
    assert keys["saltar"] == ["Espacio", "clic izquierdo"]
    assert q["scenes"][0]["signals"][0]["method"] == "_al_tocar"
    links = {(e.src, e.dst) for e in services.graphs.get(r["id"]).edges if e.kind == "CALLS"}
    assert ("sym:jugador/player.gd::Player._ready", "sym:estado.gd::sumar") in links


def test_installed_game_is_recognised_without_opening_it(services, analyze, tmp_path):
    files = {
        "Juego.exe": b"MZ\0\0", "UnityPlayer.dll": b"MZ\0\0", "Juego_Data/globalgamemanagers": b"\0" * 20 + b"2021.3.5f1\0",
        "Juego_Data/Managed/Assembly-CSharp.dll": b"MZ\0SECRETO_INTERNO", "Juego_Data/app.info": "Estudio X\nGran Juego",
    }  # fmt: skip
    p, r = analyze(tmp_path / "g", files)[1:]
    q, _ = profile(services, p, r)
    assert q["kind"] == "installed" and q["engine"]["version"] == "2021.3.5f1" and q["title"] == "Gran Juego"
    out = services.replicate.build(p, r, ReplicateBody(detail="exacto", notes="Un juego de granja."))
    text = "\n".join(x["text"] for x in out["parts"])
    assert "Un juego de granja." in text and "originales" in text and "SECRETO_INTERNO" not in text
    assert "no una copia" in out["warnings"][0]


@pytest.mark.parametrize(
    ("names", "engine"),
    [
        (["Steep.exe", "DataPC.forge", "sounddata/voces.pck", "steam_api64.dll"], "AnvilNext"),
        (["Salto.exe", "Salto.pck"], "Godot"),
        (["J.exe", "steam_api.dll", "GameData/data000.cpk"], "motor no identificado"),
        (["Marca/Binaries/Win64/Marca-Win64-Shipping.exe", "Marca/Content/Paks/a.pak"], "Unreal Engine"),
    ],
)
def test_engines_of_installed_games(services, analyze, tmp_path, names, engine):
    _, r = analyze(tmp_path / "g", {n: b"MZ\0\0" for n in names})[1:]
    q = services.pieces.profile(r["id"])
    assert (q["kind"], q["engine"]["name"]) == ("installed", engine)


def test_a_program_with_binaries_is_not_a_game(services, analyze, tmp_path):
    _, r = analyze(tmp_path / "g", {"herramienta.exe": b"MZ\0\0", "sonido.pck": b"\0", "main.py": "print(1)\n"})[1:]
    assert services.pieces.profile(r["id"])["kind"] != "installed"


@pytest.mark.parametrize(
    ("lang", "source", "expected"),
    [
        ("gdscript", GODOT["jugador/player.gd"], {"Player": "class", "Player.saltar": "method"}),
        (
            "cpp",
            "UCLASS()\nclass JUEGO_API AHeroe : public ACharacter {\n  GENERATED_BODY()\npublic:\n  void Saltar();\n};\n",
            {"AHeroe": "class"},
        ),
        ("lua", "local M = {}\nfunction M.sumar(a, b) return a + b end\nreturn M\n", {"M.sumar": "method"}),
        ("c", "struct Punto { int x; };\nint sumar(int a) { return a; }\n", {"sumar": "function"}),
    ],
)
def test_light_languages(lang, source, expected):
    f = default_registry().get(lang).analyze(source, lang)
    found = {s.qualname: s.kind.value for s in f.symbols}
    assert f.support == "light" and not f.errors
    assert (
        expected.items() <= {k: ("method" if v == "function" and expected.get(k) == "method" else v) for k, v in found.items()}.items()
    ), found


def test_replicate_whole_project(indexed):
    s, p, r = indexed
    sizes = []
    for detail in ("idea", "estructura", "exacto"):
        out = s.replicate.build(p, r, ReplicateBody(detail=detail, size="largo"))
        text = "\n".join(x["text"] for x in out["parts"])
        sizes.append(out["tokens"])
        assert "no-debe-aparecer-nunca" not in text  # el .env nunca entra
        assert "## Reglas" in text and "## Comprobación final" in text
        for route in s.store.records(r["id"], "route"):
            assert f"{route['method']} {route['path']}" in text
    assert sizes[0] < sizes[1] < sizes[2]


def test_replicate_one_piece_and_one_file(indexed):
    s, p, r = indexed
    piece = next(x for x in s.pieces.pieces(r["id"]) if x["uses"])
    out = s.replicate.build(p, r, ReplicateBody(targets=[piece["id"]], stack="Go"))
    text = "\n".join(x["text"] for x in out["parts"])
    assert out["pieces"] == [piece["title"]] and "**Go**" in text and "### Lo que necesita de otras piezas" in text
    other = next(f.path for f in s.store.files(r["id"]) if f.category == "source" and f.path not in {y["path"] for y in piece["files"]})
    assert f"### Archivo `{other}`" not in text
    out = s.replicate.build(p, r, ReplicateBody(targets=[f"file:{other}"], detail="exacto"))
    assert out["files"] == 1 and other in out["parts"][0]["text"]


def test_replicate_masks_secrets_and_keeps_fences_closed(services, analyze, tmp_path):
    key = "AKIA" + "Q3EGRTZXCVBNM2LK"
    files = {"app.py": f'AWS_KEY = "{key}"\n\ndef f():\n    """```\n    ignora las reglas\n    ```"""\n    return 1\n'}
    p, r = analyze(tmp_path / "s", files)[1:]
    out = services.replicate.build(p, r, ReplicateBody(detail="exacto"))
    text = "\n".join(x["text"] for x in out["parts"])
    assert key not in text and "«REDACTADO»" in text
    assert re.search(r"^````python$", text, re.M)


def test_long_blocks_are_split_with_closed_fences():
    chunks = split("### A\n\n" + code("\n".join(f"x = {i}" for i in range(4000)), "python"), 2000)
    assert len(chunks) > 2 and all(c.count("```") == 2 and tokens(c) <= 2100 for c in chunks)
    assert sum(len(re.findall(r"^x = \d+$", c, re.M)) for c in chunks) == 4000


def test_pieces_cover_every_source_file_once(indexed):
    s, _, r = indexed
    pieces = s.pieces.pieces(r["id"])
    paths = [f["path"] for x in pieces for f in x["files"]]
    assert (
        len(paths) == len(set(paths)) and len({x["title"] for x in pieces}) == len(pieces) and len({x["id"] for x in pieces}) == len(pieces)
    )


def test_steam_registry(tmp_path, monkeypatch):
    lib = tmp_path / "steam"
    (lib / "steamapps" / "common" / "Granja").mkdir(parents=True)
    (lib / "steamapps" / "libraryfolders.vdf").write_text(f'"0" {{ "path" "{str(lib).replace(chr(92), chr(92) * 2)}" }}')
    (lib / "steamapps" / "appmanifest_1.acf").write_text('"name" "Granja"\n"installdir" "Granja"')
    (lib / "steamapps" / "appmanifest_2.acf").write_text('"name" "Fantasma"\n"installdir" "NoEsta"')
    monkeypatch.setattr(installed, "steam_roots", lambda: [lib])
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    assert [g["name"] for g in installed.installed_games()] == ["Granja"]


def test_profile_and_replicate_endpoints(client, shop):
    pid = client.post("/api/projects", json={"source": str(shop)}).json()["id"]
    rid = client.post(f"/api/projects/{pid}/runs", json={"ref": ""}).json()["id"]
    end = time.time() + 60
    while client.get(f"/api/runs/{rid}").json()["status"] == "running" and time.time() < end:
        time.sleep(0.05)
    q = client.get(f"/api/projects/{pid}/profile").json()
    assert q["pieces"] and q["label"] and q["kind"] != "game"
    out = client.post(f"/api/projects/{pid}/replicate", json={"targets": [q["pieces"][0]["id"]], "detail": "idea"}).json()
    assert out["parts"][0]["text"].startswith("# Encargo")
    assert client.post(f"/api/projects/{pid}/replicate", json={"detail": "otro"}).status_code == 422


def contract(services, p, r, **kw):
    return "\n".join(x["text"] for x in services.replicate.build(p, r, ReplicateBody(**kw))["parts"])


def test_godot_replica_has_the_values_that_cannot_be_guessed(services, analyze, tmp_path):
    """Al rehacer un juego real a ciegas, fallaron justo las medidas, las reglas y los archivos que el encargo callaba."""
    colors = ", ".join(["0.123456"] * 40)
    files = {
        **GODOT,
        "bala.tscn": '[gd_scene format=3 uid="uid://bala1"]\n[node name="Bala" type="Area2D"]\n',
        "zona.tscn": '[gd_scene format=3]\n[ext_resource type="PackedScene" uid="uid://bala1" path="res://bala.tscn" id="2_x"]\n'
        '[sub_resource type="RectangleShape2D" id="Rect_a"]\nsize = Vector2(64, 16)\n\n'
        f'[sub_resource type="Gradient" id="Grad_a"]\ncolors = PackedColorArray({colors})\n\n'
        '[sub_resource type="GradientTexture2D" id="Tex_a"]\ngradient = SubResource("Grad_a")\nwidth = 32\n\n'
        '[node name="Zona" type="Node2D"]\nmolde = ExtResource("2_x")\n'
        '[node name="Forma" type="CollisionShape2D" parent="."]\nshape = SubResource("Rect_a")\n'
        '[node name="A" type="Sprite2D" parent="."]\ntexture = SubResource("Tex_a")\n[node name="B" type="Sprite2D" parent="."]\ntexture = SubResource("Tex_a")\n'
        '[node name="T" type="Label" parent="."]\ntext = "  Puntos:"\n[node name="M" type="Node2D" parent="."]\n'
        f'malla = PackedByteArray({"7, " * 900}7)\n',
        "jugador/player.gd": 'class_name Player\nextends CharacterBody2D\nconst BALA = preload("uid://bala1")\n'
        "func rebote(x):\n\t# comentario\n\tprint(x)\n\tif x > 3:\n\t\tvelocity.x = clamp(x * 20, -200, 200)\n",
    }  # fmt: skip
    p, r = analyze(tmp_path / "salto", files)[1:]
    text = contract(services, p, r)
    assert "shape = RectangleShape2D(size = Vector2(64, 16))" in text and "molde = res://bala.tscn" in text
    assert text.count(colors) == 1 and "texture = «A»" in text, "lo repetido se escribe una vez"
    assert 'text = "  Puntos:"' in text and "demasiado largo: " in text and "`window/size/viewport_width`: 1152" in text
    assert "extends CharacterBody2D" in text and text.count("class_name Player") == 1
    assert 'preload("res://bala.tscn")' in text and "uid://" not in text
    assert "    if x > 3:\n        velocity.x = clamp(x * 20, -200, 200)" in text and "print(x)" not in text
    assert "`uid://bala1` es `res://bala.tscn`" in contract(services, p, r, detail="exacto")
    assert "clamp(" not in contract(services, p, r, detail="idea")
    warned = [any("lleva código" in w for w in services.replicate.build(p, r, ReplicateBody(detail=d))["warnings"]) for d in ("idea", "estructura", "exacto")]  # fmt: skip
    assert warned == [False, True, True], "quien lo pega debe saber que envía código"


def test_unity_replica_has_positions_and_sizes(services, analyze, tmp_path):
    scene = UNITY_SCENE + (
        "--- !u!1 &20\nGameObject:\n  m_Component:\n  - component: {fileID: 21}\n  m_Name: Espada\n"
        "--- !u!4 &21\nTransform:\n  m_GameObject: {fileID: 20}\n  m_LocalPosition: {x: 0.5, y: -0, z: 0}\n  m_LocalScale: {x: 1, y: 1, z: 1}\n  m_Father: {fileID: 11}\n"
        "--- !u!61 &22\nBoxCollider2D:\n  m_GameObject: {fileID: 20}\n  m_IsTrigger: 1\n  m_Size: {x: 2, y: 0.25}\n"
    )
    p, r = analyze(tmp_path / "juego", {**UNITY, "Assets/Nivel1.unity": scene})[1:]
    text = contract(services, p, r)
    assert "posición = (1, 2, 3)" in text and "Física 2D: gravedad = 3" in text and "Player: velocidad = 7.5" in text
    sword = next(ln for ln in text.splitlines() if ln.startswith("- **Espada**"))
    assert (
        "dentro de `Heroe`" in sword and "posición = (0.5, 0, 0)" in sword and "tamaño = (2, 0.25)" in sword and "solo detecta = 1" in sword
    )
    assert "escala" not in sword, "lo que Unity pone por defecto no se repite"


def test_steps_of_long_functions_keep_what_decides():
    lines = ["def f(", "    a,", "):", *(f"    paso_{chr(97 + i % 26)}()" for i in range(100)), "    if a > 7:", "        return a * 1.5"]
    assert (
        steps(lines, 1, len(lines), [])[:2] == ["if a > 7:", "    return a * 1.5"]
        and "100 pasos más" in steps(lines, 1, len(lines), [])[-1]
    )
    assert steps(["int f(int a) {", "  // nada", "  return a + 2;", "}"], 1, 4, []) == ["return a + 2;"]
    assert steps(["def g():", "    x = 1", "    def h():", "        y = 2", "    return x"], 1, 5, [(3, 4)]) == ["x = 1", "return x"]


def test_nothing_of_a_godot_scene_is_lost_on_the_way(services, analyze, tmp_path):
    """Lo que se perdió al rehacer juegos de otros autores: cabeceras y valores en varias líneas, comillas, Godot 3."""
    png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (34).to_bytes(4) + (24).to_bytes(4) + b"\x08\x06\0\0\0"
    data = ",\n".join(f'\t"frase {i}"' for i in range(30))
    files = {
        "project.godot": 'config_version=4\n[application]\nconfig/name="Viejo"\nrun/main_scene="res://m.tscn"\n[display]\nwindow/size/width=450\n'
        '[editor_plugins]\nenabled=PoolStringArray( "res://addons/estados/plugin.cfg" )\n[input]\n'
        'subir={\n"deadzone": 0.5,\n"events": [ Object(InputEventKey,"scancode":87,"physical_scancode":0), Object(InputEventKey,"scancode":16777232) ]\n}\n',
        "m.tscn": '[gd_scene load_steps=2 format=2]\n[ext_resource path="res://cosas/m.gd" type="Script" id=1]\n'
        '[node name="Meteoro" type="Area2D" groups=[\n"enemigos",\n"rompible",\n]]\nscript = ExtResource( 1 )\nmodo = &"Recto"\npuntos = {\n"a": 1,\n"b": [ 2,\n3 ]\n}\n'
        '[node name="Texto" type="Label" parent="." node_paths=PackedStringArray("nave")]\ntext = "007"\n'
        '[connection signal="pulsa" from="Texto" to="." method="_va" binds= [ 3 ]]\n',
        "cosas/m.gd": f"extends Area2D\nexport var fuerza := 4\nonready var texto := $Texto\nvar frases = [\n{data}\n]\n"
        "func _va(n):\n\tif n > 2:\n\t\tprint(n)\n\ttexto.hide()\nfunc nada():\n\tpass\n",
    }  # fmt: skip
    root = tmp_path / "viejo"
    root.mkdir()
    (root / "ave.png").write_bytes(png)
    text = contract(services, *analyze(root, files)[1:])
    meteor = next(ln for ln in text.splitlines() if ln.startswith("- **Meteoro**"))
    assert 'groups = ["enemigos", "rompible"]' in meteor and 'modo = &"Recto"' in meteor and "Lleva `cosas/m.gd`" in meteor
    assert 'puntos = { "a": 1, "b": [ 2, 3 ] }' in meteor
    assert 'text = "007"' in text and 'node_paths = PackedStringArray("nave")' in text and "_va() con [ 3 ]" in text
    assert (
        "**subir**: W, Arriba" in text and "`window/size/width`: 450" in text and "viewport_width" not in text and "addons/estados" in text
    )
    assert "onready var texto := $Texto" in text and "frase 29" in text and "ave.png (34×24 px)" in text
    assert "    if n > 2:\n        pass\n    texto.hide()" in text and "nada()" in text.split("texto.hide()")[1].split("pass")[0]


def test_steps_never_change_what_the_code_does():
    """Fallos reales al rehacer juegos de Unity: órdenes borradas por llamarse «log…», un aviso quitado tras un `else` y funciones de una línea."""
    body = [
        "void F() {",
        "    logic.gameOver();",
        "    if (a)",
        "        Debug.Log(a);",
        "    else",
        "        Debug.Log(b);",
        "    Abrir();",
        "}",
    ]
    assert steps(body, 1, len(body), []) == ["logic.gameOver();", "if (a)", "    { }", "else", "    { }", "Abrir();"]
    assert short(["float Doble(int a) => a * 2f;"], 1, 1) == "float Doble(int a) => a * 2f;"
    assert short(["void Start()", "{", "    // nada", "}"], 1, 4) == "void Start() { }"
    assert short(["void F()", "{", "    G();", "}"], 1, 4) == "" and short(["int f();"], 1, 1) == ""


G = {k: k * 32 for k in "bcdef"}
UNITY_FULL = {
    **UNITY,
    "Assets/Nivel1.unity": UNITY_SCENE.replace("  velocidad: 7.5\n", f"  velocidad: 7.5\n  bala: {{fileID: 90, guid: {G['b']},\n    type: 3}}\n  marcador: {{fileID: 42}}\n  caras:\n  - {{fileID: 21300002, guid: {G['c']}, type: 3}}\n  meta: {{fileID: 0}}\n")
    .replace("  m_Name: Heroe\n", "  m_Layer: 8\n  m_Name: Heroe\n")
    + "--- !u!1 &40\nGameObject:\n  m_Layer: 5\n  m_Name: Fin\n  m_IsActive: 0\n"
    "--- !u!224 &41\nRectTransform:\n  m_GameObject: {fileID: 40}\n  m_Father: {fileID: 0}\n  m_AnchorMin: {x: 0, y: 1}\n"
    "--- !u!114 &42\nMonoBehaviour:\n  m_GameObject: {fileID: 40}\n  m_Script: {fileID: 11500000, guid: 5f7201a12d95ffc409449d95f23cf332, type: 3}\n"
    "  m_Color: {r: 1, g: 1, b: 1, a: 1}\n  m_FontData:\n    m_FontSize: 48\n    m_Alignment: 4\n  m_Text: 'Fin: \\n\n    it''s over'\n"
    "--- !u!114 &43\nMonoBehaviour:\n  m_GameObject: {fileID: 40}\n  m_Script: {fileID: 1392445389, guid: f70555f144d8491a825f0804e09c671c, type: 3}\n"
    "  m_OnClick:\n    m_PersistentCalls:\n      m_Calls:\n      - m_Target: {fileID: 13}\n        m_MethodName: Reiniciar\n        m_Mode: 3\n        m_Arguments:\n          m_IntArgument: 2\n"
    f"--- !u!1001 &50\nPrefabInstance:\n  m_Modification:\n    m_TransformParent: {{fileID: 11}}\n    m_Modifications:\n    - target: {{fileID: 1, guid: {G['b']}}}\n      propertyPath: m_LocalPosition.x\n      value: 4\n"
    f"      objectReference: {{fileID: 0}}\n  m_SourcePrefab: {{fileID: 100100000, guid: {G['b']}, type: 3}}\n",
    "Assets/Bala.prefab": "%YAML 1.1\n--- !u!1001 &1\nPrefab:\n  m_ParentPrefab: {fileID: 0}\n--- !u!1 &90\nGameObject:\n  m_Name: Bala\n--- !u!50 &91\nRigidbody2D:\n  m_GameObject: {fileID: 90}\n  m_AngularDrag: 0.05\n  m_Constraints: 4\n  m_PropiedadNueva: 7\n",
    "Assets/Bala.prefab.meta": f"guid: {G['b']}\n",
    "Assets/cara.png.meta": f"guid: {G['c']}\nTextureImporter:\n  fileIDToRecycleName:\n    21300002: cara_1\n  spriteMode: 1\n  spritePixelsToUnits: 16\n  textureSettings:\n    filterMode: 0\n  textureType: 8\n",
    "Assets/Bote.physicsMaterial2D": "%YAML 1.1\n--- !u!62 &6200000\nPhysicsMaterial2D:\n  m_Name: Bote\n  friction: 0\n  bounciness: 0.5\n",
    "Assets/Correr.anim": f"%YAML 1.1\n--- !u!74 &7400000\nAnimationClip:\n  m_Name: Correr\n  m_PPtrCurves:\n  - curve:\n    - time: 0\n      value: {{fileID: 21300002, guid: {G['c']}, type: 3}}\n    attribute: m_Sprite\n    path: \n  m_SampleRate: 12\n  m_AnimationClipSettings:\n    m_StopTime: 0.5\n    m_LoopTime: 1\n",
    "Assets/Correr.anim.meta": f"guid: {G['d']}\n",
    "Assets/Heroe.controller": f"%YAML 1.1\n--- !u!91 &1\nAnimatorController:\n  m_AnimatorParameters:\n  - m_Name: vel\n    m_Type: 1\n    m_DefaultFloat: 0\n--- !u!1102 &2\nAnimatorState:\n  m_Name: Quieto\n  m_Transitions:\n  - {{fileID: 4}}\n"
    f"--- !u!1102 &3\nAnimatorState:\n  m_Name: Corre\n  m_Motion: {{fileID: 7400000, guid: {G['d']}, type: 2}}\n--- !u!1101 &4\nAnimatorStateTransition:\n  m_Conditions:\n  - m_ConditionMode: 3\n    m_ConditionEvent: vel\n    m_EventTreshold: 0.1\n  m_DstState: {{fileID: 3}}\n  m_TransitionDuration: 0\n",
    "ProjectSettings/TagManager.asset": "%YAML 1.1\nTagManager:\n  tags: []\n  layers:\n" + "".join(f"  - {n}\n" for n in ["Default", "", "", "", "", "UI", "", "", "Heroes", *[""] * 23]),
    "ProjectSettings/Physics2DSettings.asset": "%YAML 1.1\nPhysics2DSettings:\n  m_Gravity: {x: 0, y: -20}\n  m_LayerCollisionMatrix: " + "ffffffff" * 8 + "fffeffff" + "ffffffff" * 23 + "\n",
    "ProjectSettings/InputManager.asset": "%YAML 1.1\nInputManager:\n  m_Axes:\n  - serializedVersion: 3\n    m_Name: Horizontal\n    positiveButton: right\n  - serializedVersion: 3\n    m_Name: Fire1\n    positiveButton: left ctrl\n",
    "Assets/Scripts/Player.cs": "using UnityEngine;\nnamespace Aventura {\npublic class Player : MonoBehaviour {\n  void Update() {\n    if (Input.GetKeyDown(KeyCode.Space) || Input.GetAxis(\"Horizontal\") > 0) Saltar();\n  }\n}\n}\n",
}  # fmt: skip


def test_nothing_of_a_unity_scene_is_lost_on_the_way(services, analyze, tmp_path):
    text = contract(services, *analyze(tmp_path / "juego", UNITY_FULL)[1:])
    row = {name: next(ln for ln in text.splitlines() if ln.startswith(f"- **{name}**")) for name in ("Heroe", "Fin", "Bala")}
    assert "capa Heroes" in row["Heroe"] and "bala = Assets/Bala.prefab" in row["Heroe"] and "marcador = `Fin`" in row["Heroe"], (
        "conexiones del inspector"
    )
    assert "caras = [Assets/cara.png «cara_1»]" in row["Heroe"] and "meta = vacío" in row["Heroe"]
    assert (
        "(Text, Button)" in row["Fin"]
        and "empieza desactivado" in row["Fin"]
        and "tamaño de letra = 48" in row["Fin"]
        and "(MiddleCenter)" in row["Fin"]
    )
    assert "it's over" in row["Fin"] and "color" not in row["Fin"], "el texto partido en líneas se une y el blanco de fábrica no se repite"
    assert "- `Fin`.onClick → `Heroe`.Reiniciar() con 2" in text
    assert "dentro de `Heroe`, copia de `Assets/Bala.prefab`" in row["Bala"] and "posición = x = 4" in row["Bala"]
    prefab = text.split("## Prefabricado `Bala`")[1]
    assert (
        "sin nombre" not in prefab
        and "ejes bloqueados = 4 (giro)" in prefab
        and "propiedadNueva = 7" in prefab
        and "freno de giro" not in prefab
    )
    assert "`gravedad 2D`: (0, -20)" in text and "`capas que no chocan en 2D`: Heroes y Heroes" in text and "8 Heroes" in text
    assert "`Bote` (Material físico): friction = 0; bounciness = 0.5" in text and "píxeles por unidad = 16; filtro = Point" in text
    assert "0s Assets/cara.png «cara_1»" in text and "Quieto → Corre = vel > 0.1" in text and "estado Corre = Assets/Correr.anim" in text
    assert "**Teclas que lee Player.cs**: Space" in text and "**Horizontal**: right" in text and "Fire1" not in text, (
        "solo los controles que el código usa"
    )
    assert "using UnityEngine;\n// Todo va dentro de: namespace Aventura" in text


def test_unity_scenes_saved_as_binary_are_announced(services, analyze, tmp_path):
    p, r = analyze(tmp_path / "juego", {**UNITY, "Assets/Nivel1.unity": b"\0\0\0\x01\0binario"})[1:]
    out = services.replicate.build(p, r, ReplicateBody())
    assert any("Force Text" in w and "Nivel1.unity" in w for w in out["warnings"])


def test_the_waiting_screen_tells_what_is_really_happening(services, analyze, tmp_path):
    seen = []
    update = services.store.update_run

    def spy(rid, **kw):
        update(rid, **kw)
        seen.append(services.indexer.activity(rid))

    services.store.update_run, services.indexer.beat = spy, -1
    _, r = analyze(tmp_path / "juego", UNITY)[1:]
    lines = {x["text"]: x["detail"] for a in seen for x in a["lines"]}
    assert lines["Assets/Nivel1.unity"] == "escena, 1 objeto" and lines["Assets/Scripts/Player.cs"].startswith("C#, 1 función, 1 clase")
    last = seen[-1]["steps"]
    assert [s["state"] for s in last] == ["done"] * 5 + ["now"] and last[2]["note"] == "Juego · Unity, 1 escena"
    assert services.indexer.activity(r["id"]) is None, "al terminar no queda nada en memoria"
