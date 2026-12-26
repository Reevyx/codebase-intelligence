"""Explica en español llano para qué sirve cada archivo y cada función. Todo sale del código: sin IA y sin suponer intenciones."""

from __future__ import annotations

import re
from collections import Counter, OrderedDict, defaultdict
from pathlib import PurePosixPath
from typing import Any

from ..models import node_path
from .content import ContentError, ContentService
from .graphs import USAGE, GraphService
from .insight import first_line
from .pieces import TEMPLATE, PieceService

ENGINE = {"csharp", "gdscript"}
WEB = {"javascript", "typescript", "tsx", "vue", "svelte"}
COMMENT = re.compile(r"^(?:#|//|/\*|\*|--)")
MAX_FILES, MAX_STEPS = 400, 24

# cuándo se ejecuta una función que llama el motor, no el código
MOMENTS: list[tuple[str, str]] = [
    (r"Start|Awake|_ready|_enter_tree|BeginPlay", "Una vez, cuando el objeto aparece en la partida"),
    (r"Update|_process|LateUpdate|Tick", "Sin parar: en cada fotograma"),
    (r"FixedUpdate|_physics_process", "Sin parar: en cada paso de la física"),
    (r"OnTriggerEnter(?:2D)?|OnCollisionEnter(?:2D)?", "Cuando otro objeto lo toca"),
    (r"OnTriggerExit(?:2D)?|OnCollisionExit(?:2D)?", "Cuando otro objeto deja de tocarlo"),
    (r"OnTriggerStay(?:2D)?|OnCollisionStay(?:2D)?", "Mientras otro objeto lo toca"),
    (r"_input|_unhandled_input|_unhandled_key_input", "Cada vez que se usa el teclado, el ratón o el mando"),
    (r"OnMouseDown", "Al hacer clic en el objeto"),
    (r"OnEnable", "Cada vez que el objeto se activa"),
    (r"OnDisable", "Cada vez que el objeto se desactiva"),
    (r"OnDestroy|_exit_tree", "Cuando el objeto desaparece"),
    (r"OnBecameInvisible", "Cuando sale de la vista de la cámara"),
    (r"OnGUI|_draw", "Cada vez que se dibuja la pantalla"),
    (r"OnValidate|OnDrawGizmos\w*", "Solo dentro del editor, no en la partida"),
]
BUILDERS = {"__init__", "constructor", "_init"}
SCORE = re.compile(r"score|points?|lives|life|health|hp|coins?|ammo|level|puntos|vidas?|monedas", re.I)

# cómo se resume un archivo según lo que hacen sus funciones, por orden de interés
SUMMARY: list[tuple[str, str, str]] = [
    ("ruta", "atiende {}", "atiende peticiones"),
    ("control", "lee los controles ({})", "lee los controles"),
    ("mover", "mueve {}", "mueve objetos"),
    ("crear", "hace aparecer {}", "hace aparecer objetos"),
    ("choque", "", "reacciona cuando algo lo toca"),
    ("cuenta", "lleva la cuenta de {}", "lleva una cuenta"),
    ("borrar", "", "elimina objetos"),
    ("escena", "", "cambia o reinicia la escena"),
    ("base", "", "consulta o guarda en la base de datos"),
    ("red", "", "pide datos por internet"),
    ("archivo", "", "lee o escribe archivos"),
    ("dibujar", "", "dibuja una parte de la interfaz"),
    ("texto", "", "actualiza los textos de la pantalla"),
    ("ver", "", "activa y desactiva partes"),
    ("sonido", "", "reproduce sonidos"),
    ("girar", "", "gira objetos"),
    ("animar", "", "controla animaciones"),
    ("tiempo", "", "espera o programa acciones"),
    ("error", "", "comprueba que los datos sean correctos"),
]


def tidy(expr: str, limit: int = 60) -> str:
    """Un trozo de código corto y entre comillas de código."""
    text = re.sub(r"\s+", " ", expr).strip().strip(";").strip()
    return f"`{text if len(text) <= limit else text[: limit - 1] + '…'}`".replace("``", "`…`")


def owner(expr: str) -> str:
    """De `playerTrans.gameObject.transform` interesa `playerTrans`; vacío si es el propio objeto."""
    text = re.sub(r"\.?\b(?:gameObject|transform|GetComponent\s*<[^>]*>\s*\(\s*\))", "", expr).strip(".")
    return "" if text in {"", "this", "self"} else re.sub(r"^(?:this|self)\.", "", text)


def body_of(expr: str) -> str:
    """`rb` o `player.rigidbody` son la física del objeto: interesa el objeto."""
    return re.sub(r"\.?\b(?:_?rb|_?rb2d|_?rigidbody(?:2d)?|_?myrigidbody|body)$", "", owner(expr), flags=re.I)


def who(expr: str) -> str:
    name = body_of(expr)
    return f"`{name}`" if name else "este objeto"


def moment(word: str) -> str:
    return next((text for names, text in MOMENTS if re.fullmatch(names, word)), "")


def listed(items: list[str], last: str = " y ") -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])}{last}{items[-1]}" if items else ""


KEYS = {
    "UpArrow": "flecha arriba", "DownArrow": "flecha abajo", "LeftArrow": "flecha izquierda", "RightArrow": "flecha derecha", "Space": "espacio", "Return": "Intro",
    "Escape": "Esc", "LeftShift": "Mayús izquierda", "RightShift": "Mayús derecha", "LeftControl": "Ctrl izquierda", "RightControl": "Ctrl derecha",
    "upArrow": "flecha arriba", "downArrow": "flecha abajo", "leftArrow": "flecha izquierda", "rightArrow": "flecha derecha", "space": "espacio", "enter": "Intro", "escape": "Esc",
}  # fmt: skip


def keys(line: str) -> list[tuple[str, str]]:
    """(verbo, control) de cada lectura de teclado, ratón o mando que hay en una línea."""
    out: list[tuple[str, str]] = []
    m: Any
    for m in re.finditer(r"Input\.GetKey(Down|Up)?\s*\(\s*(?:KeyCode\.(\w+)|\"([^\"]+)\"|([\w.]+))", line):
        out.append(
            ({"Down": "pulsas", "Up": "sueltas"}.get(m[1] or "", "mantienes pulsado"), KEYS.get(m[2] or "", m[2]) or m[3] or f"`{m[4]}`")
        )
    for m in re.finditer(r"Input\.GetButton(Down|Up)?\s*\(\s*\"([^\"]+)\"", line):
        out.append(({"Down": "pulsas", "Up": "sueltas"}.get(m[1] or "", "mantienes pulsado"), f"«{m[2]}»"))
    for m in re.finditer(r"Input\.GetMouseButton(Down|Up)?\s*\(\s*(\d)", line):
        side = {"0": "el botón izquierdo del ratón", "1": "el botón derecho del ratón"}.get(m[2], "el botón central del ratón")
        out.append(({"Down": "pulsas", "Up": "sueltas"}.get(m[1] or "", "mantienes pulsado"), side))
    for m in re.finditer(r"(?:Input|event)\.is_action_(just_pressed|just_released|pressed|released)\(\s*&?[\"']([^\"']+)", line):
        out.append(
            ({"just_pressed": "pulsas", "just_released": "sueltas", "released": "sueltas"}.get(m[1], "mantienes pulsado"), f"«{m[2]}»")
        )
    for m in re.finditer(r"Keyboard\.current\.(\w+)Key\.(\w+)", line):
        out.append(
            (
                {"wasPressedThisFrame": "pulsas", "wasReleasedThisFrame": "sueltas"}.get(m[2], "mantienes pulsado"),
                KEYS.get(m[1], m[1].upper() if len(m[1]) == 1 else m[1]),
            )
        )
    return out


def condition(text: str) -> str:
    """La condición de un `if`, dicha con palabras cuando se reconoce y como código cuando no."""
    text = re.sub(r"(Input\.[\w.]+)\s+\(", r"\1(", text)
    text = re.sub(r"(Input\.\w+\([^()]*\))\s*==\s*true\b", r"\1", text)
    parts = re.split(r"\s*(\|\||&&|\bor\b|\band\b)\s*", text)
    if len(parts) > 1 and any(p.count("(") != p.count(")") for p in parts[::2]):
        parts = [text]
    out, verb = [], ""
    for i, p in enumerate(parts):
        if i % 2:
            out.append(" o " if p in {"||", "or"} else " y ")
            continue
        read = keys(p)
        if len(read) == 1 and re.fullmatch(r"\(?\s*[\w.]+\([^()]*\)\s*\)?|[\w.]+", p.strip()):
            out.append(read[0][1] if read[0][0] == verb else f"{read[0][0]} {read[0][1]}")
            verb = read[0][0]
        elif m := re.fullmatch(r"!?\s*[\w.()]*?(?:CompareTag\(\s*|\.tag\s*==\s*|is_in_group\(\s*&?)[\"']([^\"']+)[\"']\s*\)?", p.strip()):
            out.append(f"{'no ' if p.strip().startswith('!') else ''}es «{m[1]}»")
        else:
            out.append(tidy(p))
    return "".join(out)


def actions(line: str, language: str, fields: set[str]) -> list[tuple[str, str, str]]:
    """(clase, frase, con qué) de lo que hace una línea. Solo lo que la propia línea dice."""
    out: list[tuple[str, str, str]] = []
    m: Any

    def add(kind: str, text: str, item: str = "") -> None:
        out.append((kind, text, item))

    if language in ENGINE:
        for _, key in keys(line):
            add("control", f"mira si se usa {key}", key.strip("«»`") if "botón" not in key else "ratón")
        for m in re.finditer(r"Input\.(?:GetAxis(?:Raw)?|get_axis|get_vector|get_action_strength)\(([^)]*)\)", line):
            names = re.findall(r"[\"']([^\"']+)", m[1])
            add("control", f"lee el control {listed([f'«{n}»' for n in names])}" if names else "lee un control", names[0] if names else "")
        if re.search(r"Input\.mousePosition|get_global_mouse_position|get_local_mouse_position|mouse_position", line):
            add("control", "mira dónde está el ratón", "ratón")
        if m := re.search(r"\b(?:Instantiate)\s*(?:<[^>]*>)?\(\s*([\w.\[\]]+)", line) or re.search(r"([\w.\[\]$/%]+)\.instantiate\(", line):
            add("crear", f"hace aparecer una copia de `{owner(m[1]) or m[1]}`", owner(m[1]))
        elif m := re.search(r"\badd_child\(\s*([\w.]+)", line):
            add("crear", f"coloca `{m[1]}` en la escena", "")
        if m := re.search(r"\bDestroy(?:Immediate)?\(\s*([\w.]+(?:\([^)]*\))?[\w.]*)\s*(?:,\s*([^)]+))?\)", line):
            add("borrar", f"elimina {who(m[1])}" + (f" pasados {tidy(m[2])} segundos" if m[2] else ""))
        elif m := re.search(r"([\w.$/%]*?)\.?\bqueue_free\(", line):
            add("borrar", f"elimina {who(m[1])}")
        if m := re.search(r"([\w.]+)\.SetActive\(\s*(\w+)\s*\)", line):
            add("ver", f"{ {'true': 'muestra', 'false': 'oculta'}.get(m[2], 'muestra u oculta') } {who(m[1])}")
        elif language == "gdscript" and (m := re.search(r"([\w.$/%]*?)\.?\b(show|hide)\(\)", line)):
            add("ver", f"{'muestra' if m[2] == 'show' else 'oculta'} {who(m[1])}")
        elif m := re.search(r"([\w.$/%]+)\.(enabled|visible|disabled)\s*=\s*(true|false)\b", line):
            on = (m[3] == "true") != (m[2] == "disabled")
            add("ver", f"{'activa' if on else 'desactiva'} {who(m[1])}")
        if re.search(r"LoadScene(?:Async)?\(|change_scene_to\w*\(|reload_current_scene\(", line):
            again = re.search(r"GetActiveScene|reload_current", line)
            name = re.search(r"[\"']([^\"']+)", line)
            add(
                "escena",
                "reinicia la escena" if again else f"abre la escena «{PurePosixPath(name[1]).stem}»" if name else "abre otra escena",
            )
        if m := re.search(r"([\w.$/%]*)\.(PlayOneShot|Play|play)\(\s*([^)]*)\)", line):
            text = f"{m[1]} {m[3]}"
            if m[2] == "PlayOneShot" or re.search(r"audio|sound|sfx|music|sonido", text, re.I):
                add("sonido", f"reproduce el sonido `{owner(m[3] if m[2] == 'PlayOneShot' else m[1]) or m[1]}`")
            else:
                add("animar", f"pone en marcha `{owner(m[1]) or m[1]}`" + (f" con {tidy(m[3])}" if m[3] else ""))
        if m := re.search(r"\.Set(?:Bool|Trigger|Float|Integer)\(\s*\"([^\"]+)", line):
            add("animar", f"cambia la animación «{m[1]}»")
        if m := re.search(r"PlayerPrefs\.(Set|Get)\w+\(\s*\"?([^\",)]+)", line):
            add("archivo", f"{'guarda' if m[1] == 'Set' else 'recupera'} «{m[2]}» entre partidas")
        elif re.search(r"FileAccess\.open|File\.(?:Write|Read)", line):
            add("archivo", "lee o escribe un archivo")
        if m := re.search(r"([\w.$/%]+)\.text\s*=(?!=)\s*(.+)", line):
            add("texto", f"escribe {tidy(m[2])} en `{owner(m[1]) or m[1]}`")
        if re.search(r"Random\.|\brand[fi]?(?:_range)?\(|\bpick_random\(", line):
            add("azar", "elige un valor al azar")
        if m := re.search(r"WaitForSeconds(?:Realtime)?\(\s*([^)]+)\)|create_timer\(\s*([^),]+)", line):
            add("tiempo", f"espera {tidy(m[1] or m[2])} segundos")
        elif m := re.search(r"\b(Invoke(?:Repeating)?)\(\s*(?:nameof\()?\"?(\w+)\"?\)?\s*,\s*([^,)]+)", line):
            add("tiempo", f"programa `{m[2]}` para dentro de {tidy(m[3])} segundos" + (" y la repite" if "Repeating" in m[1] else ""))
        elif m := re.search(r"StartCoroutine\(\s*\"?(\w+)", line):
            add("tiempo", f"pone en marcha `{m[1]}` en paralelo")
        if m := re.search(r"Time\.timeScale\s*=\s*([\w.]+)|get_tree\(\)\.paused\s*=\s*(\w+)", line):
            stop = m[1] in {"0", "0f"} or m[2] == "true"
            add(
                "tiempo",
                "pausa el juego" if stop else "cambia la velocidad del juego" if m[1] not in {"1", "1f"} and m[1] else "reanuda el juego",
            )
        if re.search(r"Application\.Quit\(|get_tree\(\)\.quit\(", line):
            add("escena", "cierra el juego")
        if m := re.search(r"emit_signal\(\s*&?[\"'](\w+)|\b(\w+)\.emit\(", line):
            add("aviso", f"avisa con la señal `{m[1] or m[2]}`")
        if m := re.search(
            r"^([\w.()<>$/%]*?)\.?(?:Translate|MovePosition|AddForce|AddRelativeForce|apply_(?:central_)?(?:force|impulse))\(", line
        ):
            add("mover", ("empuja " if "orce" in line or "impulse" in line else "mueve ") + who(m[1]), body_of(m[1]))
        elif re.search(r"\bmove_and_(?:slide|collide)\(", line):
            add("mover", "mueve este objeto teniendo en cuenta los choques")
        elif m := re.search(
            r"^([\w.()<>$/%]*?)\.?\b(?:position|localPosition|global_position|velocity|linearVelocity|linear_velocity)(?:\.[xyz])?\s*[-+*/]?=(?!=)",
            line,
        ):
            verb = "mueve" if "osition" in line.split("=")[0] else "cambia la velocidad de"
            add("mover", f"{verb} {who(m[1])}", body_of(m[1]))
        if m := re.search(
            r"^([\w.()<>$/%]*?)\.?\b(?:Rotate\(|rotate\(|look_at\(|LookAt\(|(?:rotation|rotation_degrees|eulerAngles|localRotation|angularVelocity)(?:\.[xyz])?\s*[-+*/]?=(?!=))",
            line,
        ):
            add("girar", f"gira {who(m[1])}")
    if language not in ENGINE:
        if re.search(r"\b(?:fetch|axios(?:\.\w+)?|requests\.\w+|httpx\.\w+|urlopen|http\.(?:Get|Post|NewRequest))\(", line):
            add("red", "pide datos por internet")
        if m := re.search(r"[\"'`]\s*(SELECT|INSERT INTO|UPDATE|DELETE FROM|CREATE TABLE)\b(?:.*?\bFROM)?\s*[\"`\[]?(\w+)?", line):
            verb = {
                "SELECT": "busca datos",
                "INSERT INTO": "guarda datos nuevos",
                "UPDATE": "cambia datos",
                "DELETE FROM": "borra datos",
                "CREATE TABLE": "crea una tabla",
            }[m[1]]
            add("base", f"{verb} en la base de datos" + (f" (`{m[2]}`)" if m[2] else ""))
        elif re.search(r"\.commit\(\)|\bsession\.(?:add|delete|merge)\(", line):
            add("base", "guarda los cambios en la base de datos")
        elif re.search(r"\b(?:session|cursor|conn|connection|db)\.(?:query|execute|fetch\w*|scalars?)\(", line):
            add("base", "consulta la base de datos")
        if re.search(
            r"(?<![\w.])open\(|\.(?:write_text|read_text|write_bytes|read_bytes)\(|\b(?:fs|fsp)\.\w*(?:read|write)\w*\(|os\.(?:ReadFile|WriteFile|Open)\(",
            line,
            re.I,
        ):
            add("archivo", "lee o escribe un archivo")
        if m := re.search(r"\blocalStorage\.(set|get|remove)Item\(\s*([^,)]+)", line):
            add("archivo", f"{ {'set': 'guarda', 'get': 'recupera', 'remove': 'borra'}[m[1]] } {tidy(m[2])} en el navegador")
        if language in WEB:
            if m := re.search(r"\[\s*(\w+)\s*,\s*\w+\s*\]\s*=\s*(?:React\.)?useState", line):
                add("estado", f"recuerda `{m[1]}` mientras está en pantalla")
            if re.search(r"\buseEffect\(", line):
                add("estado", "hace algo cuando aparece o cambian sus datos")
            if re.search(
                r"\breturn\s*\(?\s*<[A-Za-z>]|^<[A-Z][\w.]*[\s>/]|^<(?:div|main|section|form|ul|header|footer|nav|article)\b", line
            ):
                add("dibujar", "dibuja en la pantalla")
            if m := re.search(r"\.addEventListener\(\s*[\"'](\w+)", line):
                add("estado", f"se prepara para cuando ocurra «{m[1]}»")
    if m := re.search(r"^(?:raise|throw)\s+(?:new\s+)?([\w.]+)(?:\((.*))?", line):
        said = re.search(r"[\"'`]([^\"'`]{4,80})", m[2] or "")
        add("error", f"se detiene con un error: «{said[1]}»" if said else f"se detiene con el error `{m[1]}`")
    if out:
        return out
    # cambios en los valores que el objeto recuerda
    if m := re.match(r"((?:this\.|self\.)?[\w.]+)\s*(\+=|-=)\s*([^;]+)", line) or re.match(r"((?:this\.|self\.)?[\w.]+)(\+\+|--)", line):
        field = re.sub(r"^(?:this|self)\.", "", m[1])
        if field.split(".")[0] in fields or m[1] != field:
            amount = tidy(m[3]) if m[2][1] == "=" else "1"
            add(
                "cuenta" if SCORE.search(field) else "cambiar",
                f"suma {amount} a `{field}`" if m[2][0] == "+" else f"resta {amount} a `{field}`",
                field,
            )
    elif (m := re.match(r"((?:this\.|self\.)?[\w.]+)\s*=(?![=>])\s*([^;]+)", line)) and not line.endswith("("):
        field = re.sub(r"^(?:this|self)\.", "", m[1])
        if field.split(".")[0] in fields or m[1] != field:
            if g := re.search(r"(?:GetComponent\w*|FindObjectOfType|FindAnyObjectByType)\s*<(\w+)>", m[2]):
                add("buscar", f"busca `{g[1]}` y lo guarda en `{field}`")
            else:
                text = f"guarda `{field}`" if m[2].strip() == field else f"pone `{field}` a {tidy(m[2])}"
                add("cuenta" if SCORE.search(field) else "cambiar", text, field)
    return out


class ExplainService:
    def __init__(self, graphs: GraphService, pieces: PieceService, content: ContentService):
        self.graphs, self.pieces, self.content = graphs, pieces, content
        self._cache: OrderedDict[tuple[int, str], dict[str, Any]] = OrderedDict()

    def summary(self, project: dict, run: dict) -> dict[str, Any]:
        """Una frase por archivo de código. En proyectos enormes, solo de los mayores."""
        paths = [f for p in self.pieces.pieces(run["id"]) for f in p["files"]]
        chosen = sorted(paths, key=lambda f: -f["loc"])[:MAX_FILES]
        files = {}
        for f in chosen:
            d = self.file(project, run, f["path"])
            files[f["path"]] = {k: d[k] for k in ("what", "written", "functions_total")}
        return {"files": files, "omitted": len(paths) - len(chosen)}

    def file(self, project: dict, run: dict, path: str) -> dict[str, Any]:
        key = (run["id"], path)
        if key not in self._cache:
            self._cache[key] = self._file(project, run, path)
            while len(self._cache) > 2 * MAX_FILES:
                self._cache.popitem(last=False)
        return self._cache[key]

    def _file(self, project: dict, run: dict, path: str) -> dict[str, Any]:
        rid = run["id"]
        g = self.graphs.get(rid)
        profile = self.pieces.profile(rid)
        try:
            text = self.content.read(project, run, path)["text"] or ""
        except ContentError:
            text = ""
        lines = text.split("\n")
        language = g.files[path].language if path in g.files else ""
        symbols = sorted((s for s in g.symbols.values() if s["path"] == path), key=lambda s: (s["line"], -s["end_line"]))
        functions = [s for s in symbols if s["kind"] in {"function", "method"}]
        fields = {s["name"] for s in symbols if s["kind"] == "variable"}
        placed, signals = self._placed(profile, path)
        routes = {
            r["handler_id"] or f"{r['line']}": f"{r['method']} {r['path']}"
            for r in self.graphs.store.records(rid, "route")
            if r["file"] == path
        }
        inside = self._inside(lines, functions)
        out = [self._function(g, s, functions, lines, language, fields, signals, routes, inside) for s in functions]
        doc = next((d["doc"] for d in self.graphs.store.records(rid, "module_doc") if d["path"] == path), "")
        said = [first_line(doc)] + [first_line(s["doc"]) for s in symbols if s["kind"] in {"class", "interface"} and not s["parent"]]
        written = next((x for x in said if len(x) > 11 and " " in x and not TEMPLATE.search(x)), "")
        return {
            "path": path,
            "language": language,
            "what": written or self._compose(out, symbols, list(routes.values()), fields, "shader" in language),
            "written": bool(written),
            "placed": placed,
            "values": self._values(symbols, lines, language, profile, path),
            "functions": out,
            "functions_total": len(out),
        }

    @staticmethod
    def _placed(profile: dict, path: str) -> tuple[list[dict[str, str]], dict[str, list[str]]]:
        """Objetos que llevan este código y métodos que se disparan desde el editor."""
        placed: list[dict[str, str]] = []
        signals: dict[str, list[str]] = defaultdict(list)
        for s in profile.get("scenes", []):
            here = [o["name"] for o in s["objects"] if path in o["scripts"]]
            placed += [{"scene": s["name"], "object": n, "prefab": "1" if s["prefab"] else ""} for n in here]
            for x in s.get("signals") or []:
                if x["to"].split("/")[-1] in here or (x["to"] == "." and here):
                    signals[x["method"].split("(")[0]].append(f"`{x['from']}` avisa con `{x['signal']}`")
        return placed[:24], signals

    @staticmethod
    def _inside(lines: list[str], functions: list[dict]) -> dict[str, list[tuple[dict, int]]]:
        """Llamadas entre funciones del mismo archivo: (quién llama, línea), por nombre."""
        repeated = Counter(s["name"] for s in functions)
        names = {s["name"] for s in functions if repeated[s["name"]] == 1 and len(s["name"]) > 2}
        out: dict[str, list[tuple[dict, int]]] = defaultdict(list)
        if not names:
            return out
        call = re.compile(
            rf"(?<![\w.])(?:(?:this|self|ins|instance|Instance)\.)?({'|'.join(map(re.escape, sorted(names, key=len, reverse=True)))})\s*\("
        )
        for s in functions:
            for i in range(s["line"], min(s["end_line"], len(lines)) + 1):
                ln = lines[i - 1].strip()
                if COMMENT.match(ln):
                    continue
                for m in call.finditer(ln):
                    if not (i == s["line"] or m[1] == s["name"]):
                        out[m[1]].append((s, i))
        return out

    def _function(self, g: Any, s: dict, functions: list[dict], lines: list[str], language: str, fields: set[str], signals: dict[str, list[str]], routes: dict[str, str], inside: dict[str, list[tuple[dict, int]]]) -> dict[str, Any]:  # fmt: skip
        by_line: dict[int, list[dict[str, str]]] = defaultdict(list)
        for name, calls in inside.items():
            target = next(x for x in functions if x["name"] == name)
            for f, i in calls:
                if f["id"] == s["id"]:
                    by_line[i].append({"id": target["id"], "name": name})
        for e in g.out.get(s["id"], []):
            to = g.symbols.get(e.dst)
            if e.kind in USAGE and to and to["kind"] in {"function", "method", "class"} and all(x["id"] != e.dst for x in by_line[e.line]):
                by_line[e.line].append(
                    {
                        "id": e.dst,
                        "name": to["qualname"] if to["path"] != s["path"] else to["name"],
                        "class": "1" if to["kind"] == "class" else "",
                    }
                )
        for i, found in by_line.items():
            made = {x["name"].rsplit(".", 1)[0] for x in found if x["name"].split(".")[-1] in BUILDERS}
            kept = [x for x in found if x["name"].split(".")[-1] not in BUILDERS]
            # `Clase` sobra si en la misma línea ya consta `Clase.metodo`
            by_line[i] = [
                {**x, "made": "1" if x["name"] in made else ""}
                for x in kept
                if x["name"] in made or not any(y["name"].startswith(f"{x['name']}.") for y in kept)
            ]
        callers: dict[str, str] = {f["id"]: f["name"] for f, _ in inside.get(s["name"], [])}
        tests = {p for p, f in g.files.items() if f.category == "test"}
        for e in sorted(g.inc.get(s["id"], []), key=lambda e: (node_path(e.src) in tests, e.path, e.line)):
            src = g.symbols.get(e.src)
            if e.kind in USAGE and e.src != s["id"]:
                callers.setdefault(e.src, src["qualname"] if src else PurePosixPath(node_path(e.src) or "").name)
        inner = [(x["line"], x["end_line"]) for x in functions if s["line"] < x["line"] and x["end_line"] <= s["end_line"]]
        does, more = self._does(lines, s, inner, language, fields, by_line)
        doc = first_line(s["doc"])
        body = [ln.strip() for ln in lines[s["line"] : s["end_line"]] if ln.strip() and not COMMENT.match(ln.strip())]
        read = list(
            dict.fromkeys(
                x
                for ln in lines[s["line"] - 1 : s["end_line"]]
                if not COMMENT.match(ln.strip())
                for k, _, x in actions(ln.strip(), language, set())
                if k == "control"
            )
        )
        return {
            "id": s["id"], "name": s["name"], "owner": s["parent"] or "", "line": s["line"], "end_line": s["end_line"], "signature": s["signature"],
            "doc": "" if TEMPLATE.search(doc) else doc, "when": self._when(s, language, signals, routes, len(callers)),
            "callers": [{"id": i, "name": n} for i, n in list(callers.items())[:8]], "does": does, "more": more, "reads": [x for x in read if x],
            "empty": not does and (all(ln in {"{", "}", "pass"} for ln in body) if s["end_line"] > s["line"] else bool(re.search(r"\{\s*\}\s*$", lines[s["line"] - 1]))),
        }  # fmt: skip

    @staticmethod
    def _when(s: dict, language: str, signals: dict[str, list[str]], routes: dict[str, str], callers: int) -> str:
        name = s["name"]
        if route := routes.get(s["id"]) or routes.get(str(s["line"])):
            return f"Cuando llega la petición `{route}`"
        if name in signals:
            return f"Cuando {listed(list(dict.fromkeys(signals[name]))[:3], ' o ')}"
        if language in {"csharp", "gdscript", "cpp"} and (text := moment(name)):
            return text
        if language == "gdscript" and name.startswith("_on_"):
            return f"Cuando ocurre `{name.removeprefix('_on_')}`"
        parent = (s["parent"] or "").split(".")[-1]
        if name in BUILDERS or (parent and name == parent):
            return f"Al crear `{parent or name}`"
        if name == "main":
            return "Al arrancar el programa"
        return "" if callers else "No consta quién la llama"

    def _does(self, lines: list[str], s: dict, inner: list[tuple[int, int]], language: str, fields: set[str], calls: dict[int, list[dict[str, str]]]) -> tuple[list[dict[str, Any]], int]:  # fmt: skip
        """Pasos reconocidos, en orden. Cada uno recuerda su línea y la condición que lo encierra."""
        out: list[dict[str, Any]] = []
        seen: set[tuple[str, str | None]] = set()
        nest: list[tuple[int, str]] = []
        until = 0  # última línea de una condición repartida en varias
        for i in range(s["line"], min(s["end_line"], len(lines)) + 1):
            raw = lines[i - 1].expandtabs(4)
            ln = raw.strip()
            if not ln or COMMENT.match(ln) or i <= until or any(a <= i <= b for a, b in inner):
                continue
            if i == s["line"]:  # de la firma solo interesa lo que venga detrás, si la función cabe en una línea
                ln = re.split(r"=>|\{", ln, maxsplit=1)[-1].strip() if re.search(r"=>\s*\S|\{\s*\S", ln) else ""
                if not ln:
                    continue
            dent = len(raw) - len(raw.lstrip())
            if ln not in {"{", "}"}:
                while nest and dent <= nest[-1][0]:
                    nest.pop()
            when, rest = "", ln
            outer = next((w for _, w in reversed(nest)), "")
            asked = list(calls.get(i, []))
            if m := re.match(r"(?:\}\s*)?(?:else\s+if|elif|if)\b\s*(.*)$", ln):
                head = m[1]
                if head.startswith("("):
                    while head.count("(") > head.count(")") and max(until, i) < min(s["end_line"], len(lines), i + 8):
                        until = max(until, i) + 1
                        head += " " + lines[until - 1].strip()
                        asked += calls.get(until, [])
                when, rest = self._head(head)
            elif m := re.match(r"(?:\}\s*)?else\b\s*:?\s*\{?\s*(.*)$", ln):
                when, rest = "si no", m[1]
            if when:
                when = when if when == "si no" else f"si {condition(when)}"
                nest.append((dent, when))
                if not rest and not asked:
                    continue
            si = next((w for _, w in reversed(nest)), "")
            found = [] if when and not rest else actions(rest, language, fields)
            steps: list[dict[str, Any]] = [{"kind": k, "text": t, "item": x, "to": None} for k, t, x in found]
            quoted = " ".join(t for _, t, _ in found)
            for c in asked:
                name = c["name"].split(".")[-1]
                if f"`{c['name']}`" in quoted:
                    continue
                # lo que se llama dentro de la condición ocurre antes de saber si se cumple
                before = bool(when) and not re.search(rf"\b{re.escape(name)}\b", rest)
                made = c.get("made") or re.search(rf"\bnew\s+(?:\w+\.)*{re.escape(name)}\s*[({{]", ln)
                verb = "crea un" if made else "usa" if c.get("class") else "consulta" if before else "pone en marcha"
                steps.append({"kind": "llamar", "text": f"{verb} `{c['name']}`", "item": "", "to": c["id"], "before": before})
            if (
                not steps
                and (m := re.match(r"return\s+([^;{(<\[][^;{<}]*?)\s*;?\s*\}?$", rest))
                and m[1] not in {"null", "None", "self", "this"}
            ):
                steps = [{"kind": "devolver", "text": f"devuelve {tidy(m[1])}", "item": "", "to": None}]
            for x in sorted(steps, key=lambda x: not x.get("before")):
                where = outer if x.pop("before", False) else si
                if (where, x["text"]) not in seen:
                    seen.add((where, x["text"]))
                    out.append({**x, "line": i, "if": where})
        return out[:MAX_STEPS], max(0, len(out) - MAX_STEPS)

    @staticmethod
    def _head(text: str) -> tuple[str, str]:
        """Separa la condición de lo que va detrás en la misma línea."""
        if not text.startswith("("):
            text = re.sub(r"\s+#[^\"']*$", "", text).strip()
            if text.endswith((":", "{")):
                return text[:-1].strip(), ""
            cond, _, rest = text.rpartition(": ") if ": " in text else (text, "", "")
            return cond.strip(), rest.strip()
        depth = 0
        for i, c in enumerate(text):
            depth += (c == "(") - (c == ")")
            if depth == 0:
                return text[1:i].strip(), text[i + 1 :].strip().strip("{:").strip()
        return text[1:].strip(), ""

    @staticmethod
    def _compose(functions: list[dict], symbols: list[dict], routes: list[str], fields: set[str], shader: bool = False) -> str:
        """Frase de un archivo sin descripción propia: lo más llamativo que hacen sus funciones."""
        items: dict[str, list[str]] = defaultdict(list)
        for f in functions:
            if "lo toca" in f["when"]:
                items["choque"].append("")
            if f["reads"]:
                items["control"] += f["reads"]
            for d in f["does"]:
                items[d["kind"]].append(d["item"])
        items |= {"ruta": [f"`{r}`" for r in routes]} if routes else {}
        said = []
        for kind, full, plain in SUMMARY:
            if kind not in items:
                continue
            names = [n for n in dict.fromkeys(items[kind]) if n]
            if kind in {"crear", "cuenta", "mover"}:  # el nombre de una variable de paso no dice nada fuera de su función
                own = kind == "mover" and not names
                names = [f"`{n}`" for n in names if n in fields]
                if own:
                    said.append("mueve el objeto que lo lleva")
                    continue
            said.append(full.format(", ".join(names[:3]) + "…" if len(names) > 3 else listed(names)) if full and names else plain)
        if said:
            text = listed(said[:3])
        elif classes := [s["name"] for s in symbols if s["kind"] in {"class", "interface", "type", "enum"} and not s["parent"]]:
            text = f"define {listed([f'`{c}`' for c in classes[:3]])}" + (f" y {len(classes) - 3} más" if len(classes) > 3 else "")
        elif functions:
            text = (
                f"reúne {len(functions)} funciones{', entre ellas' if len(functions) > 3 else ':'} {listed([f'`{f["name"]}`' for f in functions[:3]])}"
                if len(functions) > 1
                else f"contiene la función `{functions[0]['name']}`"
            )
        elif shader:
            return "Programa gráfico: decide el aspecto de un material o un efecto."
        else:
            return ""
        return f"{text[0].upper()}{text[1:]}."

    @staticmethod
    def _values(symbols: list[dict], lines: list[str], language: str, profile: dict, path: str) -> list[dict[str, Any]]:
        """Valores que se ajustan sin tocar la lógica: los que el motor enseña en su editor."""
        if language not in ENGINE:
            return []
        edited: dict[str, dict[str, str]] = {}
        for s in profile.get("scenes", []):
            for o in s["objects"]:
                if path in o["scripts"]:
                    # Unity guarda los valores por ruta del código (y «ruta (2)» si se repite); Godot, junto al objeto
                    for who, vs in o["values"].items():
                        if who in {"", path} or who.startswith(f"{path} ("):
                            for k, v in vs.items():
                                edited.setdefault(k, {"object": o["name"], "value": str(v)})
        out = []
        for s in symbols:
            if s["kind"] != "variable" or s["line"] > len(lines):
                continue
            ln = lines[s["line"] - 1].strip()
            above = lines[s["line"] - 2].strip() if s["line"] > 1 else ""
            shown = re.search(r"@export", ln + above if above.startswith("@") else ln) if language == "gdscript" else (
                re.search(r"\bpublic\b|SerializeField", ln + (above if above.startswith("[") else "")) and not re.search(r"\b(?:static|const|readonly)\b|=>|\{\s*get", ln)
            )  # fmt: skip
            if not shown:
                continue
            m = re.search(rf"\b{re.escape(s['name'])}\b\s*(?::\s*[\w.\[\]]+\s*)?:?=\s*([^;]+)", ln)
            out.append(
                {
                    "name": s["name"],
                    "line": s["line"],
                    "value": re.sub(r"\s*(?://|#).*$", "", m[1]).strip() if m else "",
                    "edited": edited.get(s["name"]),
                }
            )
        return out[:40]
