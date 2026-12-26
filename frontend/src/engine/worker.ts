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
interface Bytes { toJs(): Uint8Array; destroy(): void }
interface Engine {
  snapshot(): Bytes; pack(id: number): Bytes; unpack(id: number, data: unknown): void; forget(id: number): void;
  kept(): { toJs(): number[]; destroy(): void };
  plan(name: string, listing: string, ignores: string, tracked: boolean): string;
  head(root: string, path: string, data: unknown): void;
  add(root: string, name: string, origin: string, commit: string, subject: string, date: string, branch: string): number;
  request(m: string, p: string, q: string, b: string): Promise<{ toJs(): [number, string, string]; destroy(): void }>;
}
let py: Py;
let engine: Engine;
const say = (progress: object) => postMessage({ progress });

/** Almacén privado de este navegador: el índice en `db` y los archivos de cada proyecto en `p` y su número. */
let store: IDBDatabase | null = null;
let owner = false;  // solo una pestaña escribe: dos a la vez se pisarían
let stale = false;  // otra pestaña guardó cambios que esta no conoce
let turn = "";  // cambia con cada guardado; dice si lo leído sigue siendo lo último
let ready = false;
let unsaved = false;
const stored = new Set<number>();
const trash = new Set<number>();  // archivos de proyectos que ya no están en el índice
const asleep = new Set<number>();  // guardados cuyos archivos aún no se han traído a la memoria
const done = <T>(r: IDBRequest<T>) => new Promise<T>((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error!); });
const read = <T>(key: string) => done(store!.transaction("cosas").objectStore("cosas").get(key) as IDBRequest<T | undefined>);
async function openStore() {
  try {
    const r = indexedDB.open("codebase-intelligence", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("cosas");
    store = await done(r);
    // al recargar, la pestaña anterior tarda en soltar el turno: se espera un poco y, si no llega, se sigue esperando detrás
    await new Promise<void>((ok) => {
      setTimeout(ok, 2500);
      navigator.locks.request("codebase-intelligence", async () => {
        if (ready && (await read<string>("turno") ?? "") !== turn) { stale = true; say({ keep: "stale" }); return; }
        owner = true;
        ok();
        if (ready) { say({ keep: "yes" }); if (unsaved) saveSoon(); }
        await new Promise(() => undefined);
      }).catch(() => ok());
    });
  } catch { store = null; }
}
/** El índice, su turno y la lista de archivos se leen de una vez para que sean del mismo guardado. */
async function load() {
  if (!store) return undefined;
  const t = store.transaction("cosas").objectStore("cosas");
  const [db, at, keys] = await Promise.all([done(t.get("db") as IDBRequest<Uint8Array | undefined>), done(t.get("turno") as IDBRequest<string | undefined>), done(t.getAllKeys())]);
  turn = at ?? "";
  for (const k of keys) if (/^p\d+$/.test(String(k))) stored.add(Number(String(k).slice(1)));
  return db;
}
const keeping = () => !store ? "off" : stale ? "stale" : owner ? "yes" : "other";
const take = (b: Bytes) => { const out = b.toJs(); b.destroy(); return out; };
const kept = () => { const k = engine.kept(); const out = k.toJs(); k.destroy(); return out; };

async function save() {
  unsaved = true;
  if (!store || !owner) return say({ keep: keeping() });
  say({ keep: "saving" });
  try {
    const ids = kept();
    const fresh = ids.filter((id) => !stored.has(id)).map((id) => [id, take(engine.pack(id))] as const);
    const gone = [...stored].filter((id) => !ids.includes(id));
    const db = take(engine.snapshot());
    const t = store.transaction("cosas", "readwrite");
    const all = new Promise<void>((ok, no) => { t.oncomplete = () => ok(); t.onabort = t.onerror = () => no(t.error!); });
    const next = crypto.randomUUID();
    t.objectStore("cosas").put(db, "db");
    t.objectStore("cosas").put(next, "turno");
    for (const [id, data] of fresh) t.objectStore("cosas").put(data, `p${id}`);
    for (const id of [...gone, ...trash]) if (!ids.includes(id)) t.objectStore("cosas").delete(`p${id}`);
    await all;  // o entra todo o no cambia nada
    turn = next;
    trash.clear();
    unsaved = false;
    fresh.forEach(([id]) => stored.add(id));
    gone.forEach((id) => { stored.delete(id); asleep.delete(id); });
    say({ keep: "yes" });
  } catch { say({ keep: "full" }); }
}
let timer = 0;
const saveSoon = () => { clearTimeout(timer); timer = self.setTimeout(() => { queue = queue.then(save); }, 700); };

const ops = {
  async init(base: string) {
    const info = await (await fetch(`${base}motor.json`)).json() as { wheels: string[]; code: string };
    const opening = openStore();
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
    await opening;
    const saved = await load().catch(() => { store = null; return undefined; });
    py.globals.set("saved", saved ? py.toPy(saved) : undefined);
    engine = await py.runPythonAsync("from codeintel.web import Engine; Engine(progress=progress, saved=saved)");
    py.globals.set("saved", undefined);
    const ids = kept();
    for (const id of stored) if (!ids.includes(id)) { stored.delete(id); trash.add(id); }
    for (const id of ids) if (stored.has(id)) asleep.add(id); else engine.forget(id);
    ready = true;
    say({ keep: keeping() });
    say({ phase: "", done: total, total });
  },
  plan: (name: string, listing: string, ignores: string, tracked: boolean) => JSON.parse(engine.plan(name, listing, ignores, tracked)) as unknown,
  write(root: string, files: [string, ArrayBuffer][]) { for (const [p, b] of files) py.FS.writeFile(`${root}/${p}`, new Uint8Array(b)); },
  head(root: string, path: string, b: ArrayBuffer) { engine.head(root, path, py.toPy(new Uint8Array(b))); },
  add: (root: string, name: string, origin: string, commit: string, subject: string, date: string, branch: string) => engine.add(root, name, origin, commit, subject, date, branch),
  zip(name: string, b: ArrayBuffer) { py.FS.mkdirTree("/ci/zip"); const p = `/ci/zip/${name.replace(/[^\w.-]/g, "_")}`; py.FS.writeFile(p, new Uint8Array(b)); return p; },
  async request(m: string, p: string, q: string, b: string) {
    const id = Number(/^\/api\/projects\/(\d+)/.exec(p)?.[1]);
    if (asleep.has(id) && m !== "DELETE") {
      const data = await read<Uint8Array>(`p${id}`);
      if (data) engine.unpack(id, py.toPy(data));
      asleep.delete(id);
    }
    if (m !== "GET" && !/\/(replicate|preview|plan)$/.test(p)) saveSoon();
    const r = await engine.request(m, p, q, b); const out = r.toJs(); r.destroy();
    return out;
  },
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
