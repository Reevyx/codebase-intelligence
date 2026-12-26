import { useMemo, useState } from "react";
import { type FileInfo, type Flow, query, type Route, useApi } from "../api";
import { FilePane } from "../Inspector";
import { parseAt, useNav } from "../nav";
import { Empty, EvidenceLink, Load, Mark, plural } from "../ui";
import type { ViewProps } from "../App";

interface Dir { dirs: Map<string, Dir>; files: FileInfo[] }

export function buildTree(files: FileInfo[]): Dir {
  const root: Dir = { dirs: new Map(), files: [] };
  for (const f of files) {
    const parts = f.path.replace(/\/$/, "").split("/");
    let d = root;
    for (const p of parts.slice(0, -1)) {
      if (!d.dirs.has(p)) d.dirs.set(p, { dirs: new Map(), files: [] });
      d = d.dirs.get(p)!;
    }
    d.files.push(f);
  }
  return root;
}

const NOTE: Record<string, string> = { failed: "no analizado", partial: "parcial", skipped: "omitido" };

function Folder({ dir, path, current }: { dir: Dir; path: string; current: string }) {
  const nav = useNav();
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  return (
    <ul>
      {[...dir.dirs].sort(([a], [b]) => a.localeCompare(b)).map(([name, d]) => {
        const full = `${path}${name}/`;
        const open = toggled[name] ?? (current.startsWith(full) || (path === "" && dir.dirs.size <= 3));
        return (
          <li key={name}>
            <button className="folder" aria-expanded={open} onClick={() => setToggled({ ...toggled, [name]: !open })}><span aria-hidden="true">{open ? "▾" : "▸"}</span> {name}</button>
            {open && <Folder dir={d} path={full} current={current} />}
          </li>
        );
      })}
      {dir.files.map((f) => {
        const name = f.path.slice(path.length);
        return f.path.endsWith("/")
          ? <li key={f.path} className="skipped" title={f.reason}>{name} <small>{f.reason}</small></li>
          : <li key={f.path}><button className={`file st-${f.status}`} aria-current={f.path === current} title={f.reason || f.path} onClick={() => nav.open(f.path)}>{name}{NOTE[f.status] && <small>{NOTE[f.status]}</small>}</button></li>;
      })}
    </ul>
  );
}

export function Explorer({ base, run }: ViewProps) {
  const nav = useNav();
  const state = useApi<FileInfo[]>(`${base}/files?${query({ run })}`);
  const [filter, setFilter] = useState("");
  const at = nav.params.at || (nav.params.sym?.startsWith("sym:") ? `${nav.params.sym.slice(4).split("::")[0]}:1` : "");
  const shown = useMemo(() => (state.data ?? []).filter((f) => f.path.toLowerCase().includes(filter.toLowerCase())), [state.data, filter]);
  const tree = useMemo(() => buildTree(shown), [shown]);
  return (
    <div className="explorer">
      <h1 className="sr-only">Código</h1>
      <nav className="files" aria-label="Archivos del repositorio">
        <input aria-label="Filtrar archivos" placeholder="Filtrar archivos" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <Load state={state}>{() => filter ? <ul>{shown.slice(0, 200).map((f) => <li key={f.path}><button className="file" onClick={() => nav.open(f.path)}>{f.path}</button></li>)}</ul>
          : <Folder dir={tree} path="" current={parseAt(at)?.path ?? ""} />}</Load>
      </nav>
      {at ? <FilePane {...{ base, run }} at={at} /> : <Empty title="Elige un archivo"><p className="muted">También puedes abrirlo desde cualquier cita de evidencia.</p></Empty>}
    </div>
  );
}

export function Routes({ base, run }: ViewProps) {
  const nav = useNav();
  const state = useApi<Route[]>(`${base}/routes?${query({ run })}`);
  const id = nav.params.route ?? "";
  const flow = useApi<Flow>(id ? `${base}/flow?${query({ id, run })}` : null);
  return (
    <div className="page">
      <h1>API y flujo de datos</h1>
      <p className="muted">Sigue las llamadas desde el manejador de cada ruta hasta la base de datos, la red o los archivos.</p>
      <Load state={state}>{(routes) => routes.length === 0
        ? <Empty title="No se detectaron rutas HTTP"><p className="muted">Se reconocen FastAPI, Flask, Django, Express, Fastify, Koa, Hono, NestJS y Next.js.</p></Empty>
        : <div className="columns wide-right">
          <ul className="routes">{routes.map((r, i) => (
            <li key={i}><button disabled={!r.handler_id} aria-current={!!id && r.handler_id === id} onClick={() => nav.set({ route: r.handler_id })} title={r.handler_id ? r.file : "No se pudo resolver el manejador"}>
              <b className="verb">{r.method}</b><span>{r.path}</span></button><EvidenceLink e={{ path: r.file, line: r.line }} /></li>))}</ul>
          <div>{!id ? <Empty title="Elige una ruta para ver su recorrido" /> : <Load state={flow}>{(f) => <>
            <h2>{f.start.label}</h2>
            <p className="muted">Alcanza {plural(f.reached, "elemento", "elementos")} mediante llamadas resueltas.</p>
            {f.sinks.length === 0 && <p>No llega a ninguna operación externa reconocida.</p>}
            {f.sinks.map((s, i) => (
              <section className="flow" key={i}>
                <h3>{s.category}</h3>
                <ol>
                  <li><button className="sym" onClick={() => nav.inspect(s.hops[0]!.from.id)}>{s.hops[0]!.from.label}</button></li>
                  {s.hops.map((h, j) => <li key={j}>{h.edge && <Mark kind={h.edge.epistemic} />}{h.to.kind === "external" ? <span className="sym-ext">{h.to.label}</span> : <button className="sym" onClick={() => nav.inspect(h.to.id)}>{h.to.label}</button>}{h.edge && <EvidenceLink e={{ path: h.edge.path, line: h.edge.line, note: h.edge.origin }} />}</li>)}
                </ol>
              </section>))}
            {f.env.length > 0 && <section className="block"><h3>Variables de entorno que lee</h3><ul className="rows">{f.env.map((e, i) => <li key={i}><code>{e.name}</code><EvidenceLink e={{ path: e.path, line: e.line }} /></li>)}</ul></section>}
            {f.unresolved_total > 0 && <details className="gap"><summary><Mark kind="unknown" /> {plural(f.unresolved_total, "llamada del recorrido no tiene", "llamadas del recorrido no tienen")} destino conocido</summary><ul>{f.unresolved.map((u, i) => <li key={i}><code>{u.text}</code> <EvidenceLink e={u} /> <span className="muted">{u.reason}</span></li>)}</ul></details>}
            <p className="note">Los prefijos que se añaden al montar un router en otro archivo no se combinan con la ruta.</p>
          </>}</Load>}</div>
        </div>}</Load>
    </div>
  );
}
