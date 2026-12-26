import { useEffect, useRef, useState } from "react";
import { api, DOWNLOAD_URL, message, type Project, query, REPO_URL, useApi, WEB } from "./api";
import { Icon } from "./icons";
import { useNav } from "./nav";
import { type Activity, Work } from "./Work";
import { Failure, Loading, num, useTheme } from "./ui";

interface Listing { path: string; parent: string | null; entries: { name: string; path: string; repo: boolean; archive: boolean }[] }
interface Game { name: string; path: string; store: string }
type Step = { done?: number; total?: number; activity: Activity };
type Open = (work: (tell: (text: string, done?: number, total?: number, what?: string) => void) => Promise<{ id: number; note?: string } | null>) => Promise<void>;

const EXAMPLES: [string, string, string][] = [
  ["Un juego 3D", "Godot, disparos en tercera persona", "https://github.com/gdquest-demos/godot-4-3d-third-person-controller"],
  ["Una red social", "React y Redux", "https://github.com/gothinkster/react-redux-realworld-example-app"],
  ["Un servidor", "Python y FastAPI", "https://github.com/nsidnev/fastapi-realworld-example-app"],
];

export function Home({ projects, missing, onAdded }: { projects: Project[]; missing: boolean; onAdded: (id: number, note?: string) => void }) {
  const nav = useNav();
  const theme = useTheme();
  const [step, setStep] = useState<Step | null>(null);
  const [error, setError] = useState("");
  const open: Open = async (work) => {
    setError("");
    try { const r = await work((text, done, total, what) => setStep((s) => next(s, text, done, total, what))); if (r) onAdded(r.id, r.note); } catch (e) { setError(message(e)); } finally { setStep(null); }
  };
  return (
    <main className="home">
      <header className="home-head"><b>Codebase Intelligence</b><span>{WEB && <a href={REPO_URL}>Código fuente</a>}{theme}</span></header>
      <div className="home-start"><div>
      <h1>Entiende para qué sirve cada parte de un proyecto o un juego</h1>
      <p className="lead">Elige una carpeta. Te explica el código archivo por archivo y función por función, y prepara un encargo para que una IA lo recree.</p>
      {missing && !step && <p className="banner">{WEB ? "Ese proyecto ya no está abierto: la página olvida todo al recargar o cerrar la pestaña." : "Ese proyecto ya no existe. Elige otro."}</p>}
      {error && <Failure text={error} />}
      {step ? <Busy {...step} /> : WEB ? <WebOpen open={open} /> : <LocalOpen open={open} />}
      </div><Sample /></div>
      {projects.length > 0 && <section><h2>Tus proyectos</h2><ul className="cards">{projects.map((p) => <li key={p.id}><button className="card" onClick={() => nav.select(p.id)}><b>{p.name}</b>
        <span>{p.last_run?.meta.label ?? "Sin analizar"}</span><small>{p.last_run ? `${num(p.last_run.meta.files)} archivos` : p.root}</small></button></li>)}</ul></section>}
      {WEB && <WebNotes />}
    </main>
  );
}

/** Muestra real de lo que se obtiene, con código de ejemplo. */
const Sample = () => (
  <figure className="sample">
    <figcaption>Así se lee una función</figcaption>
    <pre tabIndex={0} aria-label="Código de ejemplo"><span>{"void Update() {"}</span><span className="hl">{"  if (Input.GetKeyDown(KeyCode.Space))"}</span><span className="hl">{"    Instantiate(bala, transform.position);"}</span><span>{"  if (vidas <= 0)"}</span><span>{"    SceneManager.LoadScene(\"Fin\");"}</span><span>{"}"}</span></pre>
    <div>
      <p className="when"><Icon name="reloj" size={15} /><span>Sin parar: en cada fotograma</span></p>
      <p><mark>Si pulsas espacio, hace aparecer una copia de <code>bala</code>.</mark></p>
      <p>Si <code>{"vidas <= 0"}</code>, abre la escena «Fin».</p>
    </div>
  </figure>
);

/** Añade un aviso a lo ya contado: si cambia el texto, el paso anterior queda hecho. */
export function next(s: Step | null, text: string, done?: number, total?: number, what?: string): Step {
  const old = s?.activity ?? { steps: [], lines: [] };
  const same = old.steps.at(-1)?.name === text;
  const note = done ? (total ? `${num(done)} de ${num(total)}` : `${num(done)} archivos`) : "";
  const steps = [...(same ? old.steps.slice(0, -1) : old.steps.map((x) => ({ ...x, state: "done" as const }))), { name: text, note, state: "now" as const }];
  const lines = what ? [...(same ? old.lines : []), { text: what, detail: "" }].slice(-9) : same ? old.lines : [];
  return { done, total, activity: { steps, lines } };
}

const Busy = ({ done, total, activity }: Step) => <div className="opener busy"><Work title="Abriendo el proyecto" activity={activity} done={done} total={total} /></div>;

function LocalOpen({ open }: { open: Open }) {
  const [source, setSource] = useState("");
  const [browse, setBrowse] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const games = useApi<Game[]>("/installed-games");
  const list = useApi<Listing>(browse === null ? null : `/fs?${query({ path: browse })}`);
  const add = (src: string) => open(async (tell) => { tell(/^https?:/.test(src) ? "Descargando el repositorio" : "Abriendo"); return api<Project>("/projects", { body: { source: src } }); });
  const pick = () => open(async (tell) => {
    tell("Elige la carpeta en la ventana que se ha abierto");
    let path = "";
    try { path = (await api<{ path: string }>("/pick-folder", { method: "POST" })).path; } catch { setBrowse(""); return null; }
    if (!path) return null;
    tell("Abriendo");
    return api<Project>("/projects", { body: { source: path } });
  });
  const shown = all ? games.data ?? [] : (games.data ?? []).slice(0, 8);
  return <>
    <div className="opener">
      <button className="primary big" onClick={pick}><Icon name="carpeta" size={22} />Elegir carpeta</button>
      <form onSubmit={(e) => { e.preventDefault(); if (source.trim()) void add(source); }}>
        <label htmlFor="src">O pega un enlace de GitHub, una ruta o un .zip</label>
        <div><input id="src" value={source} onChange={(e) => setSource(e.target.value)} placeholder="https://github.com/usuario/proyecto" spellCheck={false} /><button disabled={!source.trim()}>Abrir</button></div>
      </form>
    </div>
    {browse !== null && <section className="browser" aria-label="Elegir carpeta">
      {list.error ? <Failure text={list.error} retry={() => setBrowse("")} /> : !list.data ? <Loading /> : <>
        <div className="browser-head"><span className="path">{list.data.path || "Este equipo"}</span>{list.data.path && <button className="primary" onClick={() => add(list.data!.path)}>Abrir esta carpeta</button>}</div>
        <ul>{list.data.parent !== null && <li><button onClick={() => setBrowse(list.data!.parent!)}>Subir un nivel</button></li>}
          {list.data.entries.map((e) => <li key={e.path}><button onClick={() => (e.archive ? add(e.path) : setBrowse(e.path))}>{e.name}{e.repo && <span className="kind">Git</span>}{e.archive && <span className="kind">comprimido</span>}</button></li>)}
          {list.data.entries.length === 0 && <li className="muted pad">No hay subcarpetas.</li>}</ul></>}
    </section>}
    {shown.length > 0 && <section><h2>Juegos instalados en este equipo</h2><ul className="cards">{shown.map((g) => <li key={g.path}><button className="card" onClick={() => add(g.path)}><b>{g.name}</b><small>{g.store}</small></button></li>)}</ul>
      {(games.data?.length ?? 0) > 8 && !all && <button className="link" onClick={() => setAll(true)}>Ver los {games.data!.length}</button>}</section>}
  </>;
}

function WebOpen({ open }: { open: Open }) {
  const [url, setUrl] = useState("");
  const [over, setOver] = useState(false);
  const folder = useRef<HTMLInputElement>(null);
  const zip = useRef<HTMLInputElement>(null);
  useEffect(() => { const t = setTimeout(() => void import("./engine/client").then((e) => e.start()).catch(() => undefined), 300); return () => clearTimeout(t); }, []);  // se adelanta mientras la persona elige
  const files = () => import("./engine/files");
  const github = (link: string) => open(async (tell) => { const f = await files(); return f.load(await f.fromGitHub(link, tell), tell); });
  const pick = () => {
    if (!("showDirectoryPicker" in window)) return folder.current?.click();
    void open(async (tell) => { const f = await files(); const b = await f.pickFolder(tell); return b && f.load(b, tell); });
  };
  const openZip = (z: File) => open(async (tell) => ({ id: await (await files()).loadZip(z, tell) }));
  const drop = (e: React.DragEvent) => {
    e.preventDefault(); setOver(false);
    const entry = e.dataTransfer.items[0]?.webkitGetAsEntry?.();
    const file = e.dataTransfer.files[0];
    void open(async (tell) => {
      const f = await files();
      if (entry?.isDirectory) return f.load(await f.fromEntry(entry, tell), tell);
      if (file && /\.zip$/i.test(file.name)) return { id: await f.loadZip(file, tell) };
      throw new Error("Suelta una carpeta entera o un archivo .zip.");
    });
  };
  return <>
    <div className={`opener drop${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
      <button className="primary big" onClick={pick}><Icon name="carpeta" size={22} />Elegir carpeta</button>
      <p>o arrástrala aquí. También puedes <button className="link" onClick={() => zip.current?.click()}>abrir un .zip</button></p>
      <input ref={folder} type="file" hidden aria-label="Carpeta del proyecto" {...{ webkitdirectory: "" }} onChange={(e) => { const l = e.target.files; if (l?.length) void open(async (tell) => { const f = await files(); return f.load(await f.fromInput(l, tell), tell); }); }} />
      <input ref={zip} type="file" accept=".zip" hidden aria-label="Archivo ZIP" onChange={(e) => { const z = e.target.files?.[0]; if (z) void openZip(z); }} />
      <form onSubmit={(e) => { e.preventDefault(); if (url.trim()) void github(url); }}>
        <label htmlFor="src">O pega el enlace de un proyecto público de GitHub</label>
        <div><input id="src" type="text" inputMode="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/usuario/proyecto" spellCheck={false} /><button disabled={!url.trim()}>Abrir</button></div>
      </form>
      <small>El análisis se hace dentro de tu navegador. Tus archivos no se suben a ningún sitio.</small>
    </div>
    <section><h2>¿Solo quieres probar?</h2><ul className="cards">{EXAMPLES.map(([name, what, link]) => <li key={link}><button className="card" onClick={() => github(link)}><b>{name}</b><span>{what}</span><small>{link.replace("https://github.com/", "")}</small></button></li>)}</ul></section>
  </>;
}

const WebNotes = () => (
  <section className="get-app">
    <div><h2>Aplicación para Windows</h2><p>Reconoce tus juegos instalados con un clic, recuerda tus proyectos, compara versiones y no depende del navegador.</p></div>
    <a className="button big" href={DOWNLOAD_URL}><Icon name="bajar" size={20} />Descargar</a>
  </section>
);
