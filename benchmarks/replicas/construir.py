"""Construye el proyecto leyendo solo el texto del encargo."""

import re
import sys
from pathlib import Path

t = Path(sys.argv[1]).read_text("utf-8")
out = Path(sys.argv[2])
out.mkdir(exist_ok=True)


def put(p, x):
    q = out / p
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text(x, "utf-8", newline="\n")


for m in re.finditer(r"### Archivo `([^`]+)`\n\n```gdscript\n(.*?)\n```", t, re.S):
    put(m[1], m[2] + "\n")


def cut(s, sep="; "):
    parts, d, cur, i, quoted = [], 0, "", 0, False
    while i < len(s):
        if s[i] == '"' and s[i - 1] != "\\":
            quoted = not quoted
        if not quoted:
            d += (s[i] in "([{") - (s[i] in ")]}")
        if d == 0 and not quoted and s.startswith(sep, i):
            parts.append(cur)
            cur = ""
            i += len(sep)
            continue
        cur += s[i]
        i += 1
    return [*parts, cur]


main = ""
for m in re.finditer(
    r"\n## (?:Escena|Prefabricado) `([^`]+)`( \(la primera[^\n]*)?\n\nArchivo original: `([^`]+)`\.[^\n]*\n(.*?)(?=\n## )", t, re.S
):
    name, first, path, body = m.groups()
    main = path if first else main
    shared = dict(re.findall(r"^- («\w»)(?: =) (.+)$", body, re.M))
    subs, exts, nodes = [], [], []

    def ext(p, kind):
        if (p, kind) not in exts:
            exts.append((p, kind))
        return f'ExtResource("e{exts.index((p, kind))}")'

    def val(k, v):
        v = shared.get(v, v)
        if v.startswith("res://"):
            return ext(v, "PackedScene" if v.endswith(".tscn") else "Texture2D")
        r = re.match(r"^([A-Z]\w+)\((.*)\)$", v, re.S)
        if r and (not r[2] or re.match(r"[\w/]+ = ", r[2])):
            props = [x.split(" = ", 1) for x in cut(r[2]) if x]
            lines = [f"{a} = {val(a, b)}" for a, b in props]
            key = (r[1], tuple(lines))
            if key not in subs:
                subs.append(key)
            return f'SubResource("s{subs.index(key)}")'
        while v[:1] in "[{" and (r := re.search(r"\b[A-Z]\w+\((?=[\w/]+ = )", v)):  # recursos dentro de una lista
            end, d = r.end(), 1
            while d:
                d += (v[end] == "(") - (v[end] == ")")
                end += 1
            v = v[: r.start()] + val("", v[r.start() : end]) + v[end:]
        v = re.sub(r"res://[^\s\"},\])]+", lambda m: ext(m[0], "Texture2D"), v) if v[:1] in "[{" else v
        return v

    for o in re.finditer(
        r"^- \*\*(.+?)\*\*(?: \((\w+)\))?(?:, dentro de `([^`]+)`)?(?:, copia de `([^`]+)`)?(?:\. Lleva `([^`]+)`)?(?:\. Valores: (.*))?$",
        body,
        re.M,
    ):
        n, kind, parent, prefab, script, values = o.groups()
        pairs = [x.split(" = ", 1) for x in cut(values or "") if " = " in x]
        head = "".join(f" {k}={v}" for k, v in pairs if k in ("groups", "node_paths"))
        at = "" if not nodes else f' parent="{parent or "."}"'
        ls = [
            f'[node name="{n}"'
            + (f' type="{kind}"' if kind else "")
            + at
            + head
            + (f" instance={ext('res://' + prefab, 'PackedScene')}" if prefab else "")
            + "]"
        ]
        if script:
            ls.append("script = " + ext("res://" + script, "Script"))
        ls += [f"{k} = {val(k, v)}" for k, v in pairs if k not in ("groups", "node_paths")]
        nodes.append("\n".join(ls))
    sig = [
        f'[connection signal="{s}" from="{a}" to="{b}" method="{f}"' + (f" binds= {w}" if w else "") + "]"
        for a, s, b, f, w in re.findall(r"- `([^`]+)`\.(\w+) → `([^`]+)`\.(\w+)\(\)(?: con (\[.*\]))?", body)
    ]
    put(
        path,
        "\n\n".join(
            [
                "[gd_scene format=3]",
                *(f'[ext_resource type="{k}" path="{p}" id="e{i}"]' for i, (p, k) in enumerate(exts)),
                *(f'[sub_resource type="{k}" id="s{i}"]\n' + "\n".join(l) for i, (k, l) in enumerate(subs)),
                *nodes,
                *sig,
            ]
        )
        + "\n",
    )
KEYS = {"Izquierda": 4194319, "Arriba": 4194320, "Derecha": 4194321, "Abajo": 4194322, "Espacio": 32, "Escape": 4194305}
inp = ""
for a, ks in re.findall(r"^- \*\*(\w+)\*\*: (.+)$", t.split("### Controles")[1].split("\n## ")[0], re.M):
    ev = [
        'Object(InputEventMouseButton,"device":-1,"button_index":1)'
        if k == "clic izquierdo"
        else ""
        if len(k) > 1 and k not in KEYS
        else f'Object(InputEventKey,"device":-1,"physical_keycode":{KEYS.get(k) or ord(k)})'
        for k in ks.split(", ")
    ]
    inp += f'{a}={{\n"deadzone": 0.2,\n"events": [{", ".join(e for e in ev if e)}]\n}}\n'
auto = "".join(f'{n}="*res://{p}"\n' for n, p in re.findall(r"^- Script global `(\w+)`: `([^`]+)`", t, re.M))
size = dict(re.findall(r"`window/size/(?:viewport_)?(\w+)`: (\d+)", t))
v = re.search(r"Godot (\d+(?:\.\d+)?)", t)[1]
title = re.search(r"reconstruir (.+)", t)[1]
put(
    "project.godot",
    f'config_version=5\n[application]\nconfig/name="{title}"\nrun/main_scene="res://{main}"\nconfig/features=PackedStringArray("{v}")\n[autoload]\n{auto}[display]\nwindow/size/viewport_width={size["width"]}\nwindow/size/viewport_height={size["height"]}\n[input]\n{inp}',
)
