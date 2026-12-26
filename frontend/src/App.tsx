import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { analyze, api, type Capabilities, message, type Notes, type Profile, type Project, query, type Run, type SymbolInfo, useApi, WEB } from "./api";
import { Home } from "./Home";
import { Icon, type IconName } from "./icons";
import { Inspector } from "./Inspector";
import { forget, keep } from "./memory";
import { toHash, useNav, type View } from "./nav";
import { PicksProvider, usePicks } from "./picks";
import { Empty, Failure, KIND, Loading, num, useTheme } from "./ui";
import { Ask } from "./views/Ask";
import { Dependencies } from "./views/Dependencies";
import { Details } from "./views/Details";
import { Explorer, Routes } from "./views/Explore";
import { Game } from "./views/Game";
import { Architecture, Graph } from "./views/Graphs";
import { PieceMap } from "./views/PieceMap";
import { Overview } from "./views/Overview";
import { Pieces } from "./views/Pieces";
import { Findings, TestsView } from "./views/Quality";
import { Replicate } from "./views/Replicate";
import { Report, SettingsView } from "./views/Report";
import { Work } from "./Work";
import { Versions } from "./views/Versions";

export interface ViewProps { base: string; run: number; project: number }
export interface ProfileProps extends ViewProps { profile: Profile; notes?: Notes }

const MAIN: [View, string, IconName][] = [["resumen", "Resumen", "vista"], ["piezas", "Código explicado", "libro"], ["juego", "Escenas y objetos", "juego"], ["mapa", "Mapa", "mapa"], ["preguntar", "Preguntar", "preguntar"]];
const MORE: [View, string][] = [["codigo", "Código"], ["detalles", "Cifras"], ["arquitectura", "Carpetas"], ["grafo", "Grafo"], ["rutas", "API y flujos"], ["diagnosticos", "Diagnósticos"], ["dependencias", "Dependencias"],
  ["pruebas", "Pruebas"], ["versiones", "Versiones"], ["informe", "Informe"], ["ajustes", "Ajustes"]];

const Keep = import.meta.env.MODE === "web" ? lazy(() => import("./engine/Keep")) : null;
/** Lista de la última visita: se enseña mientras el motor de la página despierta. */
const before = (): Project[] | undefined => { try { return WEB ? JSON.parse(localStorage.getItem("proyectos") ?? "[]") as Project[] : undefined; } catch { return []; } };

export function App() {
  const nav = useNav();
  const projects = useApi<Project[]>("/projects");
  const caps = useApi<Capabilities>("/capabilities");
  const [note, setNote] = useState<{ id: number; text: string } | null>(null);
  const [old] = useState(before);
  const list = projects.data ?? old;
  useEffect(() => { if (WEB && projects.data) try { localStorage.setItem("proyectos", JSON.stringify(projects.data.filter((p) => p.last_run))); } catch { /* sin espacio: solo tarda más en aparecer */ } }, [projects.data]);
  const current = list?.find((p) => p.id === nav.project);
  if (projects.error && !WEB) return <main className="solo"><Failure text={projects.error} retry={projects.reload} /></main>;
  if (!projects.data && !WEB) return <main className="solo"><Loading what="Conectando con el servidor local" /></main>;
  if (!current) return <Home projects={list ?? []} reload={projects.reload} missing={nav.project !== null && !!projects.data && !projects.loading} onAdded={(id, known, text) => { if (!known) forget(id); setNote(text ? { id, text } : null); projects.reload(); nav.select(id); }} />;
  return <PicksProvider key={current.id} project={current.id}><Workspace project={current} caps={caps.data} reload={projects.reload} waking={!projects.data} note={note?.id === current.id ? note.text : ""} /></PicksProvider>;
}

function Workspace({ project, caps, reload, note, waking }: { project: Project; caps?: Capabilities; reload: () => void; note: string; waking: boolean }) {
  const nav = useNav();
  const theme = useTheme();
  const picks = usePicks();
  const [active, setActive] = useState<Run | null>(null);
  const [idle, setIdle] = useState(false);  // se sabe que no hay ni habrá análisis si no se pide
  const [error, setError] = useState("");
  const started = useRef(false);
  const run = project.last_run;
  const start = useCallback(async () => {
    setError("");
    setActive({ phase: "Empezando", done: 0, total: 0 } as Run);
    try {
      const r = await analyze(project.id, "", setActive);
      if (r.status !== "done") setIdle(true);
      if (r.status !== "done" && r.status !== "cancelled") setError(r.error || "El análisis no terminó.");
      reload();
    } catch (e) { setIdle(true); setError(message(e)); } finally { setActive(null); }
  }, [project.id, reload]);
  useEffect(() => {  // un proyecto nuevo se analiza solo; si ya había un análisis en marcha, se retoma su progreso
    if (started.current) return;
    started.current = true;
    api<Run[]>(`/projects/${project.id}/runs`).then((r) => { if (r.length === 0 || r.some((x) => x.status === "running" && x.ref === (project.settings.head ?? ""))) void start(); else setIdle(true); }, () => setIdle(true));
  }, [project.id, project.settings.head, start]);

  const { view: section, params } = nav;
  useEffect(() => {
    const name = section === "piezas" && params.archivo ? params.archivo.split("/").pop()! : [...MAIN, ...MORE].find(([id]) => id === section)?.[1] ?? "Replicar con IA";
    keep("sitio", project.id, { hash: toHash({ project: project.id, view: section, params }), when: Date.now(), label: name.includes(".") ? name : `«${name}»` });
  }, [project.id, section, params]);
  const base = `/projects/${project.id}`;
  const v = run && { base, run: run.id, project: project.id };
  const profile = useApi<Profile>(v ? `${base}/profile?${query({ run: v.run })}` : null);
  const q = profile.data;
  const notes = useApi<Notes>(v && q?.pieces.length ? `${base}/explain?${query({ run: v.run })}` : null);
  const isGame = q?.kind === "game" || q?.kind === "installed" || !!q?.scenes.length;
  const technical = MORE.some(([id]) => id === nav.view);
  const [more, setMore] = useState(() => technical || localStorage.getItem("tecnico") === "1");
  useEffect(() => { if (technical) setMore(true); }, [technical]);
  const inspecting = !!v && !!(nav.params.at || nav.params.sym) && !(nav.view === "codigo" && !nav.params.sym);
  const view = (p: ViewProps): React.ReactNode => {
    if (MAIN.some(([id]) => id === nav.view && id !== "preguntar") || nav.view === "replicar") {
      if (profile.error) return <Failure text={profile.error} retry={profile.reload} />;
      if (!q) return <Loading what={waking ? "Recuperando lo que examinaste" : "Ordenando las partes"} />;
      const all = { ...p, profile: q, notes: notes.data };
      if (nav.view === "piezas") return <Pieces {...all} />;
      if (nav.view === "juego") return <Game {...all} />;
      if (nav.view === "mapa") return <PieceMap {...all} />;
      if (nav.view === "replicar") return <Replicate {...all} />;
      return <Overview {...all} loc={run!.meta.loc} files={run!.meta.files} languages={run!.meta.languages} />;
    }
    return ({
      preguntar: () => <Ask {...p} caps={caps} />, arquitectura: () => <Architecture {...p} />, grafo: () => <Graph {...p} />, detalles: () => <Details {...p} />,
      codigo: () => <Explorer {...p} />, rutas: () => <Routes {...p} />, diagnosticos: () => <Findings {...p} />, dependencias: () => <Dependencies {...p} />,
      pruebas: () => <TestsView {...p} />, versiones: () => <Versions {...p} cloned={!!project.settings.head} />, informe: () => <Report {...p} name={project.name} />,
      ajustes: () => <SettingsView {...p} caps={caps} info={project} onRemoved={() => { nav.select(null); reload(); forget(project.id); }} />,
    } as Partial<Record<View, () => React.ReactNode>>)[nav.view]?.();
  };
  const tab = (id: View, name: string, icon?: IconName) => <button key={id} disabled={!run} aria-current={nav.view === id ? "page" : undefined} onClick={() => nav.go(id)}>{icon && <Icon name={icon} />}{name}</button>;
  return (
    <div className={`shell${inspecting ? " inspecting" : ""}`}>
      <header className="top">
        <span className="project" title={project.root}><b>{q?.name ?? project.name}</b>{run?.meta.git && <small>{run.meta.git.branch} {run.meta.git.commit.slice(0, 8)}</small>}</span>
        {v && <SearchBox {...v} />}
        <span className="top-end">{active ? <Progress run={active} bare={!run} /> : !WEB && run && <button onClick={start}>Volver a analizar</button>}{theme}</span>
      </header>
      <nav className="menu" aria-label="Secciones">
        <button className="brand" onClick={() => nav.select(null)} title="Abrir otro proyecto"><Icon name="atras" />Proyectos</button>
        <div>{MAIN.filter(([id]) => id !== "juego" || isGame).map(([id, name, icon]) => tab(id, name, icon))}</div>
        <button className="replicate" disabled={!run} aria-current={nav.view === "replicar" ? "page" : undefined} onClick={() => nav.go("replicar")}><Icon name="replicar" />Replicar con IA{picks.ids.length > 0 && <span className="count" aria-label={`${picks.ids.length} elegidas`}>{picks.ids.length}</span>}</button>
        <div className="more"><button className="more-head" aria-expanded={more} onClick={() => { localStorage.setItem("tecnico", more ? "0" : "1"); setMore(!more); }}><Icon name="tecnico" />Detalle técnico</button>
          {more && MORE.filter(([id]) => !WEB || id !== "versiones").map(([id, name]) => tab(id, name))}</div>
      </nav>
      <main id="principal">
        {error && <Failure text={error} retry={start} />}
        {note && <p className="banner">{note}</p>}
        {Keep && !waking && <Suspense><Keep alert /></Suspense>}
        {v ? <div className="view" key={`${nav.view}-${v.run}`}>{view(v)}</div>
          : active ? <First run={active} name={project.name} />
          : !idle ? <Loading what="Abriendo el proyecto" />
          : <Empty title={`${project.name} está sin analizar`}><p className="muted">{project.root}</p><button className="primary" onClick={start}>Analizar</button></Empty>}
      </main>
      {inspecting && v && <Inspector {...v} />}
    </div>
  );
}

const First = ({ run, name }: { run: Run; name: string }) => (
  <div className="first"><Work title={`Leyendo ${name}`} activity={run.activity} done={run.done} total={run.total}><p className="muted">Solo se leen archivos. No se ejecuta nada ni sale nada de tu equipo.</p></Work></div>
);

/** Con `bare` solo queda el botón: la pantalla de espera ya cuenta el progreso. */
function Progress({ run, bare }: { run: Run; bare: boolean }) {
  const [stopping, setStopping] = useState(false);
  return (
    <div className="progress" role={bare ? undefined : "status"}>
      {!bare && <span>{run.phase}{run.total > 0 && run.phase.startsWith("Leyendo") && ` ${num(run.done)} de ${num(run.total)}`}</span>}
      {!bare && run.total > 0 && <progress value={run.done} max={run.total} aria-label="Progreso del análisis" />}
      <button disabled={stopping} onClick={() => { setStopping(true); if (WEB) return window.location.replace(window.location.pathname); void api(`/runs/${run.id}/cancel`, { method: "POST" }).catch(() => setStopping(false)); }}>{stopping ? "Cancelando" : "Cancelar"}</button>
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
