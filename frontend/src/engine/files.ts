import type { Project } from "../api";
import { call, ENGINE_BASE, request } from "./client";

/** Un proyecto elegido por la persona: la lista completa de nombres y cómo leer cada archivo cuando haga falta. */
export interface Bundle {
  name: string; origin: string; listing: [string, number][]; ignores: Record<string, string>;
  read: (path: string) => Promise<ArrayBuffer>; head: (path: string) => Promise<ArrayBuffer>;
  commit?: { sha: string; subject: string; date: string; branch: string }; note?: string;
}
export type Tell = (text: string, done?: number, total?: number, what?: string) => void;
/** Cuenta cada archivo, pero no más de doce veces por segundo: dibujar también cuesta. */
const paced = (tell: Tell): Tell => { let last = 0; return (...a) => { const t = performance.now(); if (t - last > 80) { last = t; tell(...a); } }; };
const MAX_FILES = 100_000;
const MAX_ZIP = 300_000_000;

let rules: Promise<{ skip: Set<string>; unity: Set<string> }> | null = null;
const loadRules = () => (rules ??= fetch(`${ENGINE_BASE}motor.json`).then((r) => r.json()).then((d: { skip: string[]; unity: string[] }) => ({ skip: new Set(d.skip), unity: new Set(d.unity) })));

async function pool<T>(items: T[], size: number, work: (x: T) => Promise<void>) {
  let i = 0;
  await Promise.all(Array.from({ length: Math.min(size, items.length) }, async () => { while (i < items.length) await work(items[i++]!); }));
}

interface Item { name: string; dir: boolean; list?: () => Promise<Item[]>; file?: () => Promise<File> }

/** Recorre la carpeta sin entrar en dependencias ni cachés: de esas solo consta el nombre. */
async function walk(name: string, top: Item[], tell: Tell): Promise<Bundle> {
  const { skip, unity } = await loadRules();
  const listing: [string, number][] = [];
  const ignores: Record<string, string> = {};
  const files = new Map<string, File>();
  const step = paced(tell);
  const enter = async (items: Item[], prefix: string): Promise<void> => {
    const names = new Set(items.map((i) => i.name));
    const isUnity = names.has("Assets") && names.has("ProjectSettings");
    await pool(items.filter((i) => !i.dir), 48, async (i) => {
      const f = await i.file!().catch(() => null);
      if (!f) return;
      files.set(prefix + i.name, f);
      listing.push([prefix + i.name, f.size]);
      if (i.name === ".gitignore") ignores[prefix + i.name] = await f.text();
      step("Recorriendo la carpeta", listing.length, undefined, prefix + i.name);
    });
    if (listing.length > MAX_FILES) throw new Error(`La carpeta tiene más de ${MAX_FILES.toLocaleString("es")} archivos. Elige una más concreta.`);
    for (const d of items.filter((i) => i.dir)) {
      listing.push([`${prefix}${d.name}/`, 0]);
      if (!skip.has(d.name.toLowerCase()) && !(isUnity && unity.has(d.name))) await enter(await d.list!(), `${prefix}${d.name}/`);
    }
  };
  tell("Recorriendo la carpeta");
  await enter(top, "");
  if (!files.size) throw new Error("La carpeta está vacía o el navegador no deja leerla.");
  return { name, origin: "local", listing, ignores, read: (p) => files.get(p)!.arrayBuffer(), head: (p) => files.get(p)!.slice(0, 4096).arrayBuffer() };
}

type DirHandle = FileSystemDirectoryHandle & { values(): AsyncIterable<FileSystemHandle> };
const ofHandle = (h: FileSystemHandle): Item => h.kind === "directory"
  ? { name: h.name, dir: true, list: async () => { const out: Item[] = []; for await (const x of (h as DirHandle).values()) out.push(ofHandle(x)); return out; } }
  : { name: h.name, dir: false, file: () => (h as FileSystemFileHandle).getFile() };

const ofEntry = (e: FileSystemEntry): Item => e.isDirectory
  ? { name: e.name, dir: true, list: async () => {
    const reader = (e as FileSystemDirectoryEntry).createReader();
    const out: Item[] = [];
    for (;;) {  // entrega los nombres por tandas
      const part = await new Promise<FileSystemEntry[]>((ok, no) => reader.readEntries(ok, no));
      if (!part.length) return out;
      out.push(...part.map(ofEntry));
    }
  } }
  : { name: e.name, dir: false, file: () => new Promise<File>((ok, no) => (e as FileSystemFileEntry).file(ok, no)) };

export async function pickFolder(tell: Tell): Promise<Bundle | null> {
  let h: FileSystemHandle;
  try { h = await (window as unknown as { showDirectoryPicker(o: object): Promise<FileSystemHandle> }).showDirectoryPicker({ mode: "read" }); } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") return null;
    throw e;
  }
  return walk(h.name, await ofHandle(h).list!(), tell);
}

/** Selector clásico: sirve en todos los navegadores y también en carpetas de Archivos de programa. */
export async function fromInput(list: FileList, tell: Tell): Promise<Bundle> {
  interface Dir { dirs: Map<string, Dir>; files: File[] }
  const make = (): Dir => ({ dirs: new Map(), files: [] });
  const root = make();
  for (const f of list) {
    const parts = f.webkitRelativePath.split("/").slice(1, -1);
    let at = root;
    for (const p of parts) { if (!at.dirs.has(p)) at.dirs.set(p, make()); at = at.dirs.get(p)!; }
    at.files.push(f);
  }
  const items = (d: Dir): Item[] => [...d.files.map((f) => ({ name: f.name, dir: false, file: async () => f })), ...[...d.dirs].map(([name, x]) => ({ name, dir: true, list: async () => items(x) }))];
  return walk(list[0]?.webkitRelativePath.split("/")[0] ?? "proyecto", items(root), tell);
}

/** Carpeta soltada sobre la página. La entrada se pide durante el propio suceso: después el navegador la retira. */
export const fromEntry = async (e: FileSystemEntry, tell: Tell) => walk(e.name, await ofEntry(e).list!(), tell);

export const GITHUB = /^(?:https?:\/\/)?(?:www\.)?github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?(?:\/tree\/([^?#]+?))?\/?(?:[?#].*)?$/i;

export async function fromGitHub(url: string, tell: Tell): Promise<Bundle> {
  const m = GITHUB.exec(url.trim());
  if (!m) throw new Error("Pega la dirección de un repositorio público, por ejemplo https://github.com/usuario/proyecto");
  const [, owner, repo, branch] = m;
  const get = async (path: string) => {
    const r = await fetch(`https://api.github.com/repos/${owner}/${repo}/${path}`);
    if (r.status === 404 || r.status === 422) throw new Error("Ese repositorio no existe, está vacío o es privado. Si es tuyo, descárgalo y elige su carpeta.");
    if (r.status === 403 || r.status === 429) throw new Error("GitHub ha limitado las consultas desde tu conexión. Espera unos minutos o descarga el proyecto en ZIP y suéltalo aquí.");
    if (!r.ok) throw new Error(`GitHub respondió con el estado ${r.status}.`);
    return r.json();
  };
  tell("Consultando GitHub");
  const c = await get(`commits/${branch ? branch.split("/").map(encodeURIComponent).join("/") : "HEAD"}`) as { sha: string; commit: { message: string; author: { date: string } } };
  const t = await get(`git/trees/${c.sha}?recursive=1`) as { truncated: boolean; tree: { path: string; mode: string; type: string; size?: number }[] };
  const listing = t.tree.filter((x) => x.type === "blob" && x.mode !== "120000").map((x): [string, number] => [x.path, x.size ?? 0]);
  const raw = async (path: string, headers?: Record<string, string>) => {
    const at = `https://raw.githubusercontent.com/${owner}/${repo}/${c.sha}/${path.split("/").map(encodeURIComponent).join("/")}`;
    for (let n = 0; ; n++) {
      const r = await fetch(at, { headers }).catch(() => null);
      if (r?.ok) return r.arrayBuffer();
      if (n === 2) throw new Error(`No se pudo descargar ${path}.`);
      await new Promise((ok) => setTimeout(ok, 600 * (n + 1)));
    }
  };
  return { name: repo!, origin: `https://github.com/${owner}/${repo}`, listing, ignores: {}, read: (p) => raw(p), head: (p) => raw(p, { Range: "bytes=0-4095" }),
    commit: { sha: c.sha, subject: c.commit.message.split("\n")[0]!, date: c.commit.author.date, branch: branch ?? "" },
    note: t.truncated ? "GitHub entregó solo una parte de la lista de archivos porque el proyecto es enorme. Para verlo entero, usa la aplicación." : undefined };
}

/** Entrega al motor los archivos que pide y crea el proyecto. Devuelve su número. */
export async function load(b: Bundle, tell: Tell): Promise<{ id: number; note: string; known?: boolean }> {
  if (b.commit) {  // la misma versión ya examinada se vuelve a abrir tal cual
    const list = JSON.parse((await request("GET", "/projects"))[2]) as Project[];
    const same = list.find((p) => p.origin === b.origin && p.last_run?.meta.git?.commit === b.commit!.sha);
    if (same) return { id: same.id, note: "", known: true };
  }
  tell("Preparando el motor");
  const plan = await call<{ root: string; read: string[]; heads: string[]; dropped: number }>("plan", [b.name, JSON.stringify(b.listing), JSON.stringify(b.ignores), b.origin !== "local"]);
  const step = paced(tell);
  let done = 0;
  let batch: [string, ArrayBuffer][] = [];
  let lost = 0;
  const flush = async () => { const now = batch; batch = []; if (now.length) await call("write", [plan.root, now], now.map(([, d]) => d)); };
  await pool(plan.read, 24, async (p) => {
    try {
      const data = await b.read(p);  // fuera de push: `batch` puede haber cambiado durante la espera
      batch.push([p, data]);
    } catch (e) { if (++lost > 20) throw e; }
    step(b.origin === "local" ? "Copiando los archivos a la memoria" : "Descargando los archivos", ++done, plan.read.length, p);
    if (batch.length >= 100) await flush();
  });
  await flush();
  if (plan.heads.length) tell("Midiendo las imágenes", 0, plan.heads.length);
  await pool(plan.heads, 8, async (p) => {
    const d = await b.head(p).catch(() => null);  // sin la cabecera solo falta un detalle: el proyecto se abre igual
    if (d) await call("head", [plan.root, p, d], [d]);
  });
  const c = b.commit;
  const id = await call<number>("add", [plan.root, b.name, b.origin, c?.sha ?? "", c?.subject ?? "", c?.date ?? "", c?.branch ?? ""]);
  return { id, note: [b.note, lost && `${lost} archivos no se pudieron leer y constan vacíos.`, plan.dropped && `${plan.dropped} archivos no caben en la memoria del navegador y solo constan por su nombre.`].filter(Boolean).join(" ") };
}

export async function loadZip(f: File, tell: Tell): Promise<number> {
  if (f.size > MAX_ZIP) throw new Error("El ZIP pesa más de 300 MB. Descomprímelo y elige la carpeta, o usa la aplicación.");
  tell("Abriendo el ZIP");
  const data = await f.arrayBuffer();
  const path = await call<string>("zip", [f.name, data], [data]);
  const [status, , body] = await request("POST", "/projects", { source: path });
  const d = JSON.parse(body) as { id: number; detail?: string };
  if (status >= 400) throw new Error(d.detail ?? "No se pudo abrir el ZIP.");
  return d.id;
}
