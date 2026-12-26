import { useCallback, useEffect, useRef, useState } from "react";
import { analyze, api, type Capabilities, DEMO, message, type Project, query, REPO_URL, type Run, type SymbolInfo, useApi } from "./api";
import { Inspector } from "./Inspector";
import { useNav, type View } from "./nav";
import { Empty, Failure, KIND, Loading, num } from "./ui";
import { Ask } from "./views/Ask";
import { Dependencies } from "./views/Dependencies";
import { Explorer, Routes } from "./views/Explore";
import { Architecture, Graph } from "./views/Graphs";
import { Overview } from "./views/Overview";
import { Findings, TestsView } from "./views/Quality";
import { Report, SettingsView } from "./views/Report";
import { Versions } from "./views/Versions";

export interface ViewProps { base: string; run: number; project: number }

const MENU: [string, [View, string][]][] = [
  ["Comprender", [["resumen", "Resumen"], ["preguntar", "Preguntar"], ["arquitectura", "Arquitectura"], ["informe", "Informe"]]],
  ["Explorar", [["codigo", "Código"], ["grafo", "Grafo"], ["rutas", "API y flujos"]]],
  ["Evaluar", [["diagnosticos", "Diagnósticos"], ["dependencias", "Dependencias"], ["pruebas", "Pruebas"], ["versiones", "Versiones"]]],
];

export function App() {
  const nav = useNav();
  const projects = useApi<Project[]>("/projects");
  const caps = useApi<Capabilities>("/capabilities");
  const current = projects.data?.find((p) => p.id === nav.project);
  if (projects.error) return <main className="solo"><Failure text={projects.error} retry={projects.reload} /></main>;
  if (!projects.data) return <main className="solo"><Loading what={DEMO ? "Cargando la demostración" : "Conectando con el servidor local"} /></main>;
  if (!current) return <Home projects={projects.data} missing={nav.project !== null} onAdded={(p) => { projects.reload(); nav.select(p.id); }} />;
  return <Workspace key={current.id} project={current} caps={caps.data} reload={projects.reload} />;
}

const DemoNote = () => <p className="demo-note">Demostración con resultados grabados de un proyecto de ejemplo. Para analizar tu código, <a href={REPO_URL}>instala la aplicación</a>.</p>;

function useTheme() {
  const [theme, set] = useState(() => localStorage.getItem("tema") ?? (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem("tema", theme); }, [theme]);
  return <button className="quiet" onClick={() => set(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "Tema claro" : "Tema oscuro"}</button>;
}

function Workspace({ project, caps, reload }: { project: Project; caps?: Capabilities; reload: () => void }) {
  const nav = useNav();
  const theme = useTheme();
  const [active, setActive] = useState<Run | null>(null);
  const [error, setError] = useState("");
  const started = useRef(false);
  const run = project.last_run;
  const start = useCallback(async () => {
    setError("");
    try {
      const r = await analyze(project.id, "", setActive);
      if (r.status !== "done" && r.status !== "cancelled") setError(r.error || "El análisis no terminó.");
      reload();
    } catch (e) { setError(message(e)); } finally { setActive(null); }
  }, [project.id, reload]);
  useEffect(() => {  // retoma el progreso de un análisis que ya estaba en marcha al abrir la página
    if (started.current) return;
    started.current = true;
    api<Run[]>(`/projects/${project.id}/runs`).then((r) => { if (r.some((x) => x.status === "running" && x.ref === (project.settings.head ?? ""))) void start(); }, () => undefined);
  }, [project.id, project.settings.head, start]);

  const base = `/projects/${project.id}`;
  const v = run && { base, run: run.id, project: project.id };
  const inspecting = !!v && !!(nav.params.at || nav.params.sym) && !(nav.view === "codigo" && !nav.params.sym);
  const views = (p: ViewProps): Record<View, () => React.ReactNode> => ({
    resumen: () => <Overview {...p} />, preguntar: () => <Ask {...p} caps={caps} />, arquitectura: () => <Architecture {...p} />, grafo: () => <Graph {...p} />,
    codigo: () => <Explorer {...p} />, rutas: () => <Routes {...p} />, diagnosticos: () => <Findings {...p} />, dependencias: () => <Dependencies {...p} />,
    pruebas: () => <TestsView {...p} />, versiones: () => <Versions {...p} cloned={!!project.settings.head} />, informe: () => <Report {...p} />,
    ajustes: () => <SettingsView {...p} caps={caps} info={project} onRemoved={() => { nav.select(null); reload(); }} />,
  });
  return (
    <div className={`shell${inspecting ? " inspecting" : ""}`}>
      <header className="top">
        <button className="brand" onClick={() => nav.select(null)} title="Cambiar de proyecto">Codebase Intelligence</button>
        <span className="project" title={project.root}>{project.name}{run?.meta.git && <small> {run.meta.git.branch} · {run.meta.git.commit.slice(0, 8)}</small>}</span>
        {v && <SearchBox {...v} />}
        {active ? <Progress run={active} /> : !DEMO && <button className={run ? "" : "primary"} onClick={start}>{run ? "Volver a analizar" : "Analizar"}</button>}
        {theme}
        {DEMO && <DemoNote />}
      </header>
      <nav className="menu" aria-label="Secciones">
        {MENU.map(([group, items]) => <div key={group}><h2>{group}</h2>{items.map(([id, name]) => <button key={id} disabled={!run} aria-current={nav.view === id ? "page" : undefined} onClick={() => nav.go(id)}>{name}</button>)}</div>)}
        <button className="menu-end" disabled={!run} aria-current={nav.view === "ajustes" ? "page" : undefined} onClick={() => nav.go("ajustes")}>Ajustes</button>
      </nav>
      <main id="principal">
        {error && <Failure text={error} retry={start} />}
        {v ? <div className="view" key={`${nav.view}-${v.run}`}>{views(v)[nav.view]()}</div>
          : active ? <Loading what={active.phase} />
          : <Empty title={`${project.name} está listo para analizar`}><p>El análisis lee los archivos sin ejecutar nada y sin enviar datos fuera de tu equipo.</p><p className="muted">{project.root}</p><button className="primary" onClick={start}>Analizar repositorio</button></Empty>}
      </main>
      {inspecting && v && <Inspector {...v} />}
    </div>
  );
}

function Progress({ run }: { run: Run }) {
  const [stopping, setStopping] = useState(false);
  return (
    <div className="progress" role="status">
      <span>{run.phase}{run.total > 0 && run.phase.startsWith("Analizando") && ` ${num(run.done)} de ${num(run.total)}`}</span>
      {run.total > 0 && <progress value={run.done} max={run.total} aria-label="Progreso del análisis" />}
      <button disabled={stopping} onClick={() => { setStopping(true); void api(`/runs/${run.id}/cancel`, { method: "POST" }).catch(() => setStopping(false)); }}>{stopping ? "Cancelando" : "Cancelar"}</button>
    </div>
  );
}

function SearchBox({ base, run }: ViewProps) {
  const nav = useNav();
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [mode, setMode] = useState<"symbol" | "text">("symbol");
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = setTimeout(() => setTerm(q.trim()), 200); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); input.current?.focus(); } };
    const out = (e: MouseEvent) => { if (!box.current?.contains(e.target as globalThis.Node)) setOpen(false); };
    window.addEventListener("keydown", key); window.addEventListener("mousedown", out);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("mousedown", out); };
  }, []);
  const typing = q.trim() !== term;  // aún se muestran resultados del texto anterior: no deben poder pulsarse
  const active = open && term.length > 1;
  const sym = useApi<{ hits: SymbolInfo[]; total: number; files: string[] }>(active && mode === "symbol" ? `${base}/search?${query({ q: term, run, limit: 30 })}` : null);
  const text = useApi<{ hits: { path: string; line: number; text: string }[]; scanned: number; truncated: string }>(active && mode === "text" ? `${base}/search?${query({ q: term, run, mode: "text", limit: 60 })}` : null);
  const pick = (f: () => void) => { f(); setOpen(false); };
  return (
    <div className="search" ref={box} role="search" onKeyDown={(e) => {
      if (e.key === "Escape") setOpen(false);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        const all = [...box.current!.querySelectorAll<HTMLElement>("input, .results li button")];
        const i = all.indexOf(document.activeElement as HTMLElement) + (e.key === "ArrowDown" ? 1 : -1);
        if (all[i]) { e.preventDefault(); all[i].focus(); }
      }
    }}>
      <input ref={input} type="search" aria-label="Buscar en el repositorio" placeholder="Buscar símbolos, archivos o texto (Ctrl+K)" value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} />
      {active && (
        <div className="results">
          <div className="tabs" role="group" aria-label="Dónde buscar"><button aria-pressed={mode === "symbol"} onClick={() => setMode("symbol")}>Símbolos y archivos</button><button aria-pressed={mode === "text"} onClick={() => setMode("text")}>Texto exacto</button></div>
          {(sym.error || text.error) && <Failure text={(sym.error ?? text.error)!} />}
          {(typing || (mode === "symbol" ? sym : text).loading) && <Loading what="Buscando" />}
          {mode === "symbol" && sym.data && !typing && !sym.loading && <ul>
            {sym.data.hits.map((h) => <li key={h.id}><button onClick={() => pick(() => nav.inspect(h.id))}><b>{h.qualname}</b> <span className="kind">{KIND[h.kind]}</span><small>{h.path}:{h.line}</small></button></li>)}
            {sym.data.files.map((p) => <li key={p}><button onClick={() => pick(() => nav.inspect(`file:${p}`))}><b>{p.split("/").pop()}</b> <span className="kind">archivo</span><small>{p}</small></button></li>)}
            {sym.data.hits.length + sym.data.files.length === 0 && <li className="muted pad">Sin coincidencias. Prueba en «Texto exacto».</li>}
            {sym.data.total > sym.data.hits.length && <li className="muted pad">{num(sym.data.total)} símbolos en total: afina la búsqueda.</li>}
          </ul>}
          {mode === "text" && text.data && !typing && !text.loading && <ul>
            {text.data.hits.map((h, i) => <li key={i}><button onClick={() => pick(() => nav.open(h.path, h.line))}><code>{h.text}</code><small>{h.path}:{h.line}</small></button></li>)}
            {text.data.hits.length === 0 && <li className="muted pad">Sin coincidencias en {num(text.data.scanned)} archivos.</li>}
            {text.data.truncated && <li className="muted pad">{text.data.truncated}</li>}
          </ul>}
        </div>
      )}
    </div>
  );
}

interface Listing { path: string; parent: string | null; entries: { name: string; path: string; repo: boolean; archive: boolean }[] }

function Home({ projects, missing, onAdded }: { projects: Project[]; missing: boolean; onAdded: (p: Project) => void }) {
  const nav = useNav();
  const theme = useTheme();
  const [source, setSource] = useState("");
  const [browse, setBrowse] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const list = useApi<Listing>(browse === null ? null : `/fs?${query({ path: browse })}`);
  const add = async (value: string) => {
    setBusy(true); setError("");
    try { onAdded(await api<Project>("/projects", { body: { source: value } })); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  };
  return (
    <main className="home">
      <div className="home-head"><h1>Codebase Intelligence</h1>{theme}</div>
      <p className="lead">Abre un repositorio y entiéndelo con respuestas que enlazan a la línea de código que las respalda.</p>
      {DEMO && <DemoNote />}
      {missing && <p className="banner">Ese proyecto ya no existe. Elige otro o abre uno nuevo.</p>}
      {!DEMO && <form className="open" onSubmit={(e) => { e.preventDefault(); void add(source); }}>
        <label htmlFor="src">Carpeta, archivo comprimido o URL de Git</label>
        <div><input id="src" value={source} placeholder="D:\proyectos\mi-app o https://github.com/usuario/repo" onChange={(e) => setSource(e.target.value)} autoComplete="off" spellCheck={false} />
          <button type="button" onClick={() => setBrowse(browse === null ? "" : null)}>Examinar</button><button className="primary" disabled={busy || !source.trim()}>{busy ? "Abriendo" : "Abrir"}</button></div>
        <p className="muted">Abrir y analizar no ejecuta el código. Con una URL se descarga una copia por HTTPS.</p>
      </form>}
      {error && <Failure text={error} />}
      {browse !== null && <section className="browser" aria-label="Elegir carpeta">
        {list.error ? <Failure text={list.error} retry={() => setBrowse("")} /> : !list.data ? <Loading /> : <>
          <div className="browser-head"><span className="path">{list.data.path || "Este equipo"}</span>{list.data.path && <button className="primary" disabled={busy} onClick={() => add(list.data!.path)}>Abrir esta carpeta</button>}</div>
          <ul>{list.data.parent !== null && <li><button onClick={() => setBrowse(list.data!.parent!)}>Subir un nivel</button></li>}
            {list.data.entries.map((e) => <li key={e.path}><button disabled={busy} onClick={() => (e.archive ? add(e.path) : setBrowse(e.path))}>{e.name}{e.repo && <span className="kind">Git</span>}{e.archive && <span className="kind">comprimido</span>}</button></li>)}
            {list.data.entries.length === 0 && <li className="muted pad">No hay subcarpetas.</li>}</ul></>}
      </section>}
      {projects.length > 0 && <section><h2>Proyectos</h2><ul className="projects">{projects.map((p) => <li key={p.id}><button onClick={() => nav.select(p.id)}><b>{p.name}</b><small>{p.root}</small>
        <span>{p.last_run ? `${num(p.last_run.meta.indexed)} archivos, ${num(p.last_run.meta.loc)} líneas` : "sin analizar"}</span></button></li>)}</ul></section>}
    </main>
  );
}
