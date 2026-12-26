"""Compila el C# original y el reconstruido con las bibliotecas de referencia de Unity y compara los errores. No ejecuta nada.

    python compilar.py ORIGINAL REPLICA HERRAMIENTAS TRABAJO

HERRAMIENTAS contiene `sdk` (SDK portátil de .NET) y los paquetes de NuGet `unityengine.modules` y `unity3d.unityengine.ui` abiertos.
Los errores que ya da el original (paquetes que faltan aquí) no son culpa de la réplica: solo cuentan los que añade.
"""

import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

original, replica, tools, work = (Path(x).resolve() for x in sys.argv[1:5])
framework = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319")
refs = [framework / x for x in ("mscorlib.dll", "System.dll", "System.Core.dll")] + sorted(
    (tools / "unityengine.modules/lib/net35").glob("*.dll")
)
refs += sorted((tools / "unity3d.unityengine.ui").rglob("UnityEngine.UI.dll"))[:1]
csc = next((tools / "sdk/sdk").glob("*/Roslyn/bincore/csc.dll"))
files = [p.relative_to(replica) for p in sorted(replica.rglob("*.cs")) if "tools" not in p.parts and "Tests" not in p.parts]
work.mkdir(parents=True, exist_ok=True)


def errors(root: Path, name: str) -> Counter:
    rsp = work / f"{name}.rsp"
    rsp.write_text("\n".join([*(f'/r:"{r}"' for r in refs), *(f'"{root / f}"' for f in files)]), "utf-8")
    cmd = [
        tools / "sdk/dotnet.exe",
        "exec",
        csc,
        "/noconfig",
        "/nostdlib",
        "/nologo",
        "/target:library",
        "/langversion:9",
        "/warn:0",
        f"/out:{work / name}.dll",
        f"@{rsp}",
    ]
    text = subprocess.run([str(x) for x in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=work).stdout
    return Counter(f"{m[1]} {m[2]}" for m in re.finditer(r"(\w+\.cs)\(\d+,\d+\): error (CS\d+: .*)", text))


a, b = errors(original, f"{original.name}-original"), errors(replica, f"{original.name}-replica")
print(f"{original.name}: {len(files)} archivos; errores del original {a.total()}, de la réplica {b.total()}, añadidos {(b - a).total()}")
for x in list((b - a).elements())[:8]:
    print("   +", x[:200])
for x in list(a)[:3]:
    print("   (original)", x[:160])
