"""¿Qué parte de un proyecto de Unity cuenta su encargo?

    python unity.py ORIGINAL ENCARGO.md DESTINO [-v]

Escribe en DESTINO el código C# reconstruido solo con el texto y compara dos cosas con el original:

- El código, línea a línea.
- Las escenas, los prefabricados y los recursos: lee cada propiedad del archivo original con un lector propio, distinto del de la
  aplicación, y busca su valor en la línea que el encargo dedica a ese objeto. Lo que no aparece se separa en «valor de fábrica»,
  «no afecta al juego» y «perdido». Con -v se listan las tres, para poder discutir cada una.
"""

import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from codeintel.ingestion.unity import (
    BUILTIN,
    ENVIRONMENT,
    KNOWN,
    KNOWN_OLD,
    OLD_UI,
    NOISE,
    TMP_ONLY,
    USUAL,
    shown,
)  # solo las listas, no el lector  # noqa: E402

root, brief, out = (
    Path(sys.argv[1]),
    Path(sys.argv[2]).read_text("utf-8"),
    Path(sys.argv[3]),
)
verbose = "-v" in sys.argv


def rebuild(text: str) -> str:
    """Pone las llaves que el sangrado da a entender."""
    lines, res, stack = text.split("\n"), [], []
    dent = [len(x) - len(x.lstrip()) for x in lines]
    for i, ln in enumerate(lines):
        while stack and ln.strip() and dent[i] <= stack[-1]:
            res.append(" " * stack.pop() + "}")
            owner.pop()
        res.append(ln)
        s = re.sub(r"\s*//.*$", "", ln.strip())
        inside = len(stack) and any(
            re.search(r"\)\s*(where .*)?$", re.sub(r"\s*//.*$", "", lines[j])) for j in range(i) if dent[j] == stack[-1] and j == owner[-1]
        )
        head = (
            s
            and not inside
            and not s.startswith(("using ", "//", "[assembly"))
            and s[-1] not in ";{},]"
            and (re.search(r"\b(class|struct|interface|enum|namespace)\b", s) or s.endswith(")") or " where " in s)
        )
        after = next((x.strip() for x in lines[i + 1 :] if x.strip()), "")
        if head and not after.startswith(("{", "=>")):
            res.append(" " * dent[i] + "{")
            stack.append(dent[i])
            owner.append(i)
    while stack:
        res.append(" " * stack.pop() + "}")
    return "\n".join(res) + "\n"


owner: list[int] = []


def code_lines(text: str) -> Counter:
    text = re.sub(r"/\*.*?\*/", "", text.lstrip("\ufeff"), flags=re.S)
    text = re.sub(r"(?m)(?<![:\"])//.*$", "", text)
    rows = []
    for x in text.split("\n"):
        x = re.sub(r"\s+", "", x)
        for a in re.findall(r"^((?:\[[^\]]+\])+)(.+)$", x) or [("", x)]:  # atributo y declaración pueden ir juntos o en dos líneas
            rows += [p for p in ("".join(a[:1]), a[1]) if p]
    rows = [re.sub(r"\{\}?$", "", r) for y in rows for r in re.split(r"(?<=\])(?=\[)", y)]
    return Counter(r for r in rows if r.strip("{}();,") and not re.match(r"Debug\.Log|print\(", r))


total = same = 0
for m in re.finditer(r"### Archivo `([^`]+\.cs)`\n\n```csharp\n(.*?)\n```", brief, re.S):
    owner.clear()
    p = out / m[1]
    p.parent.mkdir(parents=True, exist_ok=True)
    body = rebuild(m[2])
    if space := re.search(r"// Todo va dentro de: namespace ([\w.]+)", body):
        head = [x for x in body.split("\n") if x.startswith("using ")]
        rest = [x for x in body.split("\n") if not x.startswith("using ")]
        body = "\n".join([*head, f"namespace {space[1]}", "{", *rest, "}", ""])
    p.write_text(body, "utf-8", newline="\n")
missing_files = []
for p in sorted(root.rglob("*.cs")):
    rel = p.relative_to(root)
    if "TextMesh Pro" in rel.parts or "Editor" in rel.parts or not (out / rel).is_file():
        missing_files.append(str(rel))
        continue
    a, b = (
        code_lines(p.read_text("utf-8", "replace")),
        code_lines((out / rel).read_text("utf-8")),
    )
    total += a.total()
    same += (a & b).total()
    if verbose:
        for sign, d in (("-", a - b), ("+", b - a)):
            for x in d.elements():
                print(f"   {sign} {rel.name}: {x[:150]}")
print(
    f"C#: {same} de {total} líneas iguales"
    + (f"; {len(missing_files)} archivos sin comparar: {', '.join(missing_files)}" if missing_files else "")
)

guids = {}
for p in root.rglob("*.meta"):
    if m := re.search(r"^guid: (\w{32})", p.read_text("utf-8", "replace"), re.M):
        guids[m[1]] = p.relative_to(root).as_posix()[:-5]


def properties(body: str):
    """Ruta y valor de cada línea, siguiendo solo el sangrado."""
    text = re.sub(r",\n\s+(?=\w+:)", ", ", body)  # una referencia puede ocupar dos líneas
    stack: list[tuple[int, str]] = []
    for ln in text.split("\n"):
        m = re.match(r"( *)(- )?([^:'\"{]+):(?: (.*))?$", ln)
        if not m:
            m2 = re.match(r"( *)- (.+)$", ln)
            if m2 and stack:
                yield [k for _, k in stack if _ <= len(m2[1])], m2[2]
            continue
        d = len(m[1]) + (2 if m[2] else 0)
        while stack and stack[-1][0] >= d:
            stack.pop()
        stack.append((d, m[3]))
        if m[4]:
            yield [k for _, k in stack], m[4].strip()


result: Counter = Counter()
detail: dict[str, Counter] = {k: Counter() for k in ("perdido", "de fábrica", "no afecta")}
for p in sorted([*root.rglob("*.unity"), *root.rglob("*.prefab")]):
    rel = p.relative_to(root).as_posix()
    raw = p.read_text("utf-8", "replace")
    if not raw.startswith("%YAML") or "TextMesh Pro" in rel:
        continue
    section = brief.split(f"Archivo original: `{rel}`")
    if len(section) < 2:
        print("   sin escena:", rel)
        continue
    section = section[1].split("\n## ")[0]
    blocks = [
        (m[1], m[2], b)
        for b in re.split(r"(?m)^(?=--- )", raw)
        if (m := re.match(r"--- !u!(\d+) &(-?\d+)(?! stripped)", b)) and "stripped" not in b[:60]
    ]
    name = {}
    for c, f, b in blocks:
        if c == "1":
            name[f] = (re.search(r"^  m_Name: ?(.*)$", b, re.M) or ["", ""])[1].strip("'")
    whose = {f: g[1] for c, f, b in blocks if (g := re.search(r"m_GameObject: \{fileID: (-?\d+)\}", b))}
    rows: dict[str, list[str]] = {}
    for ln in section.split("\n"):
        if m := re.match(r"- \*\*(.*?)\*\*", ln):
            rows.setdefault(m[1], []).append(ln)
    for c, f, b in blocks:
        me = name.get(whose.get(f, f), "")
        if c not in {"1", "104", "1001"} and whose.get(f) not in name:
            continue
        script = re.search(r"m_Script: \{[^}]*guid: (\w{32})", b)
        kind = KNOWN.get(script[1], "") if script else c
        if script and script[1] == OLD_UI:
            kind = KNOWN_OLD.get(re.search(r"m_Script: \{fileID: (-?\d+)", b)[1], "")
        own = c == "114" and not kind
        text = (
            section
            if c in {"104", "1001"}
            else "\n".join(
                [
                    *rows.get(me, []),
                    *(x for x in section.split("\n") if x.startswith("- `") and me in x),
                ]
            )
        )
        text = re.sub(r"= `(?:[^`]*/)?([^`]*)`", r"= \1", text)
        off: list[str] = []  # módulos apagados y curvas que no se usan
        fit = "m_BestFit: 1" in b
        canvas = c == "224" and "m_Father: {fileID: 0}" in b and any(k == "223" and whose.get(g) == whose.get(f) for k, g, _ in blocks)
        for path, value in properties("\n".join(b.split("\n")[2:])):
            key, whole = path[-1], ".".join(path)
            if key == "enabled" and value == "0" and len(path) > 1:
                off.append(whole.rpartition(".")[0] + ".")
            if key == "minMaxState":
                base = whole.rpartition(".")[0]
                unused = {
                    "0": (
                        "minScalar",
                        "minCurve",
                        "maxCurve",
                        "minColor",
                        "minGradient",
                        "maxGradient",
                    ),
                    "1": (
                        "minScalar",
                        "minCurve",
                        "minColor",
                        "maxColor",
                        "minGradient",
                    ),
                    "2": ("minGradient", "maxGradient"),
                    "3": ("minCurve", "maxCurve", "minColor", "maxColor"),
                }
                off += [f"{base}.{x}" for x in ("minMaxState", *unused.get(value, ()))]
            useless = (
                any(whole.startswith(x) for x in off)
                or canvas
                or (key in {"m_MinSize", "m_MaxSize"} and not fit)
                or (c == "104" and "Fog" in key and "m_Fog: 0" in b)
            )
            useless |= (key == "m_Size" and "m_DrawMode: 0" in b) or key in {
                "m_SpotCookie",
                "m_IndirectSpecularColor",
                "m_CallState",
                "propertyPath",
                "m_TypeName",
                "inSlope",
                "outSlope",
                "tangentMode",
                "weightedMode",
                "inWeight",
                "outWeight",
                "m_PreInfinity",
                "m_PostInfinity",
                "m_RotationOrder",
            }
            useless |= "m_Arguments" in path and value in {"0", ""} or key.endswith("AssemblyTypeName")
            whole = re.sub(r"\.(?:scalar|maxColor)$", "", whole)
            if (
                useless
                or any(NOISE.match(k) for k in path if not (own and not k.startswith("m_")))
                or c in {"222"}
                or (kind.startswith("TextMeshPro") and not TMP_ONLY.match(path[0]))
            ):
                result["no afecta"] += 1
                detail["no afecta"][f"{kind or 'script'}.{whole}"] += 1
                continue
            v = value.strip("'\"")
            if g := re.search(r"guid: (\w{32})", value):
                fid = re.search(r"fileID: (-?\d+)", value)[1]
                v = guids.get(g[1]) or (BUILTIN.get(fid, "?") + " de Unity" if g[1].startswith("0" * 16) else "recurso de un paquete")
            elif g := re.match(r"\{fileID: (-?\d+)\}$", value):
                target = name.get(g[1]) or name.get(whose.get(g[1], ""), "")
                v = target if g[1] != "0" else "vacío"
            elif value.startswith("{"):
                v = "(" + ", ".join(re.sub(r"^-0$", "0", x) for x in re.findall(r": ?([^,}]+)", value)) + ")"
            v = re.sub(r"^-0$", "0", v)
            label = whole if own else shown(whole)
            usual = (ENVIRONMENT if c == "104" else USUAL.get(kind, {})).get(whole)
            if whole.startswith("m_NormalizedViewPortRect."):
                usual = {"x": "0", "y": "0", "width": "1", "height": "1"}[key]
            if "m_Curve" in path and (curve := USUAL.get(kind, {}).get(path[0])) and re.search(rf"\b{re.escape(v)}\b", curve):
                usual = v
            if key == "m_SortingLayerID" and v != "0" and "capa de dibujo = " in text and not re.search(r"capa de dibujo = -?\d", text):
                usual = None
                text += f"; capa de dibujo = {v}"
            if "m_Points" in path:
                v = "(" + ", ".join(re.findall(r": ?([^,}]+)", value)) + ")"
                text += f"; {label} = {v}" * (v in text)
            if whole == "m_Materials" and usual == f"[{v}]":
                usual = v
            aliases = {
                "m_Layer": "capa",
                "m_TagString": f"etiqueta {v}",
                "m_IsActive": "empieza desactivado",
            }
            grad = re.match(r"(key|ctime|atime)(\d)$", key)
            if grad:
                n = (
                    re.search(r"m_NumColorKeys: (\d)", b),
                    re.search(r"m_NumAlphaKeys: (\d)", b),
                )
                if int(grad[2]) >= int(n[grad[1] == "atime"][1] if grad[1] != "key" else max(n[0][1], n[1][1])):
                    result["no afecta"] += 1
                    continue
                v = (
                    v.rpartition(", ")[0] + ")"
                    if grad[1] == "key" and int(grad[2]) < int(n[0][1])
                    else v
                    if grad[1] == "key"
                    else f"{int(v) / 65535:.3g}:"
                )
            listed = (
                value.startswith("{fileID")
                or grad
                or "m_Bursts" in path
                or key in {"m_NumColorKeys", "m_NumAlphaKeys", "m_Mode"}
                and "Gradient" in whole
            )
            said = (
                f"{label} = {v}" in text
                or f"`{label}`: {v}" in text
                or (listed and (v in text or key.startswith("m_Num") or v == "0"))
                or (c in {"1001"} and v in text)
                or (len(path) > 1 and "PersistentCalls" in whole and (v in text or key == "m_Mode"))
                or (key in aliases and aliases[key] in text)
                or (len(path) > 1 and f"{shown('.'.join(path[:-1]))}" in text and v in text)
            )
            fixed = (
                usual == v
                or value in {"{fileID: 0}", "[]"}
                or (whole, v)
                in {
                    ("m_Enabled", "1"),
                    ("m_Layer", "0"),
                    ("m_TagString", "Untagged"),
                    ("m_IsActive", "1"),
                }
                or key in {"component", "m_Icon", "m_NavMeshLayer", "m_StaticEditorFlags"}
            )
            state = "dicho" if said else "de fábrica" if fixed else "perdido"
            result[state] += 1
            if state != "dicho":
                detail[state][f"{kind or 'script'}.{whole} = {v[:60]}"] += 1
print(
    f"Escenas: {sum(result.values())} propiedades; {result['dicho']} en el encargo, {result['de fábrica']} de fábrica, {result['no afecta']} que no afectan, {result['perdido']} perdidas"
)
if verbose:
    for k in ("perdido", "de fábrica") if "-vv" not in sys.argv else detail:
        print(f"== {k}")
        for x, n in detail[k].most_common(70):
            print(f"   {n} × {x}")
