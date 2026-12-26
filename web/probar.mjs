// Analiza carpetas con el motor del navegador dentro de Node: node web/probar.mjs <carpeta> [salida.json]
import { readdirSync, readFileSync, writeFileSync, openSync, readSync, closeSync, statSync } from "node:fs";
import { basename, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const dir = resolve(import.meta.dirname, "../frontend/engine");
const t0 = performance.now();
const { loadPyodide } = await import(pathToFileURL(join(dir, "pyodide.mjs")).href);
const motor = JSON.parse(readFileSync(join(dir, "motor.json"), "utf8"));
const py = await loadPyodide({ indexURL: dir + "/" });
for (const w of motor.wheels) py.unpackArchive(new Uint8Array(readFileSync(join(dir, w))), "wheel");
py.unpackArchive(new Uint8Array(readFileSync(join(dir, motor.code))), "zip", { extractDir: "/ci/src" });
py.runPython("import sys; sys.path.insert(0, '/ci/src')");
let steps = 0;
py.globals.set("progress", () => { steps++; });
const engine = await py.runPythonAsync("from codeintel.web import Engine; Engine(progress=progress)");
console.log("motor listo", Math.round(performance.now() - t0), "ms");

const root = resolve(process.argv[2]);
const skip = new Set([".git", "node_modules"]);
const listing = [], ignores = {};
(function walk(d, prefix) {
  for (const e of readdirSync(d, { withFileTypes: true })) {
    const rel = prefix + e.name;
    if (e.isDirectory()) { listing.push([rel + "/", 0]); if (!skip.has(e.name)) walk(join(d, e.name), rel + "/"); }
    else if (e.isFile()) { listing.push([rel, statSync(join(d, e.name)).size]); if (e.name === ".gitignore") ignores[rel] = readFileSync(join(d, e.name), "utf8"); }
  }
})(root, "");
let t = performance.now();
const plan = JSON.parse(engine.plan(basename(root), JSON.stringify(listing), JSON.stringify(ignores)));
for (const p of plan.read) py.FS.writeFile(`${plan.root}/${p}`, readFileSync(join(root, p)));
for (const p of plan.heads) { const fd = openSync(join(root, p)); const b = Buffer.alloc(4096); readSync(fd, b); closeSync(fd); engine.head(plan.root, p, py.toPy(new Uint8Array(b))); }
console.log("archivos", listing.length, "leídos", plan.read.length, Math.round(performance.now() - t), "ms");
const ask = async (m, path, body) => { const r = (await engine.request(m, path.split("?")[0], path.split("?")[1] ?? "", body ? JSON.stringify(body) : "")).toJs(); if (r[0] >= 400) throw new Error(`${path} ${r[0]} ${r[2]}`); return JSON.parse(r[2]); };
const pid = engine.add(plan.root, basename(root));
t = performance.now();
const run = await ask("POST", `/api/projects/${pid}/runs`, { ref: "" });
console.log(run.status, run.error, Math.round(performance.now() - t), "ms,", steps, "avisos de progreso");
const out = { meta: run.meta, profile: await ask("GET", `/api/projects/${pid}/profile`), exacto: await ask("POST", `/api/projects/${pid}/replicate`, { detail: "exacto" }), explain: await ask("GET", `/api/projects/${pid}/explain`), functions: [] };
for (const f of Object.keys(out.explain.files).slice(0, 5)) out.functions.push(await ask("GET", `/api/projects/${pid}/explain?path=${encodeURIComponent(f)}`));
for (const p of ["overview", "modules", "findings", "dependencies", "tests", "report", "execution"]) await ask("GET", `/api/projects/${pid}/${p}`);
console.log(out.profile.label, "| escenas", out.profile.scenes.length, "| piezas", out.profile.pieces.length, "| tokens", out.exacto.tokens, JSON.stringify(run.meta.edges));
if (process.argv[3]) writeFileSync(process.argv[3], JSON.stringify(out));
