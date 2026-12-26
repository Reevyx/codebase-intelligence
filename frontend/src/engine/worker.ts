/// <reference lib="webworker" />
/** Ejecuta el programa de análisis (Python compilado a WebAssembly) en un hilo aparte. No tiene acceso a la página ni al disco. */
interface Py {
  unpackArchive(b: ArrayBuffer, f: string, o?: { extractDir: string }): void;
  runPython(c: string): unknown;
  runPythonAsync(c: string): Promise<Engine>;
  toPy(x: unknown): unknown;
  globals: { set(k: string, v: unknown): void };
  FS: { writeFile(p: string, d: Uint8Array): void; mkdirTree(p: string): void };
}
interface Engine {
  plan(name: string, listing: string, ignores: string, tracked: boolean): string;
  head(root: string, path: string, data: unknown): void;
  add(root: string, name: string, origin: string, commit: string, subject: string, date: string, branch: string): number;
  request(m: string, p: string, q: string, b: string): Promise<{ toJs(): [number, string, string]; destroy(): void }>;
}
let py: Py;
let engine: Engine;
const say = (progress: object) => postMessage({ progress });

const ops = {
  async init(base: string) {
    const info = await (await fetch(`${base}motor.json`)).json() as { wheels: string[]; code: string };
    const total = info.wheels.length + 2;
    let done = 0;
    const get = async (name: string) => {
      const r = await fetch(base + name);
      if (!r.ok) throw new Error(`No se pudo descargar ${name} (${r.status}).`);
      const b = await r.arrayBuffer();
      say({ phase: "Preparando el motor", done: ++done, total });
      return b;
    };
    say({ phase: "Preparando el motor", done, total });
    const files = Promise.all([...info.wheels, info.code].map(get));
    files.catch(() => undefined);
    const { loadPyodide } = await import(/* @vite-ignore */ `${base}pyodide.mjs`) as { loadPyodide(o: object): Promise<Py> };
    py = await loadPyodide({ indexURL: base });
    const got = await files;
    got.slice(0, -1).forEach((b) => py.unpackArchive(b, "wheel"));
    py.unpackArchive(got.at(-1)!, "zip", { extractDir: "/ci/src" });
    py.runPython("import sys; sys.path.insert(0, '/ci/src')");
    py.globals.set("progress", (json: string) => say(JSON.parse(json)));
    engine = await py.runPythonAsync("from codeintel.web import Engine; Engine(progress=progress)");
    say({ phase: "", done: total, total });
  },
  plan: (name: string, listing: string, ignores: string, tracked: boolean) => JSON.parse(engine.plan(name, listing, ignores, tracked)) as unknown,
  write(root: string, files: [string, ArrayBuffer][]) { for (const [p, b] of files) py.FS.writeFile(`${root}/${p}`, new Uint8Array(b)); },
  head(root: string, path: string, b: ArrayBuffer) { engine.head(root, path, py.toPy(new Uint8Array(b))); },
  add: (root: string, name: string, origin: string, commit: string, subject: string, date: string, branch: string) => engine.add(root, name, origin, commit, subject, date, branch),
  zip(name: string, b: ArrayBuffer) { py.FS.mkdirTree("/ci/zip"); const p = `/ci/zip/${name.replace(/[^\w.-]/g, "_")}`; py.FS.writeFile(p, new Uint8Array(b)); return p; },
  async request(m: string, p: string, q: string, b: string) { const r = await engine.request(m, p, q, b); const out = r.toJs(); r.destroy(); return out; },
} as Record<string, (...a: never[]) => unknown>;

/** Las órdenes van en fila: el programa atiende una cada vez. */
let queue: Promise<unknown> = Promise.resolve();
onmessage = (e: MessageEvent<{ id: number; op: string; args: never[] }>) => {
  const { id, op, args } = e.data;
  queue = queue.then(async () => {
    try { postMessage({ id, value: await ops[op]!(...args) }); } catch (err) {
      const text = err instanceof Error ? err.message : String(err);
      postMessage({ id, error: text.trim().split("\n").at(-1) ?? text });
    }
  });
};
