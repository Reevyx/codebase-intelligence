import { useState } from "react";
import { analyze, api, type Impact, message, type Run, useApi } from "../api";
import { ImpactView } from "../Inspector";
import { useNav } from "../nav";
import { Empty, Failure, Load, Loading, num, plural } from "../ui";
import type { ViewProps } from "../App";

interface Refs { available: boolean; refs: string[]; commits: { sha: string; subject: string; date: string }[] }
interface Change { path: string; change: string }
interface Diff {
  files: (Change & { category: string })[]; symbols: (Change & { id: string; label: string; kind: string; line: number; before: string; after: string; exported: boolean })[];
  public: Diff["symbols"]; config: Change[]; dependencies: (Change & { name: string; before: string; after: string })[]; models: (Change & { name: string })[];
  routes: { method: string; path: string; change: string; file: string }[]; relations: Record<"added" | "removed", { src: string; dst: string; path: string; line: number }[]>;
  impact: Impact | null; removed_impact: Impact | null; note: string;
}
const TONE: Record<string, string> = { añadido: "add", eliminado: "del" };
const Badge = ({ c }: { c: string }) => <span className={`change ${TONE[c] ?? "mod"}`}>{c}</span>;

export function Versions({ base, project, cloned }: ViewProps & { cloned: boolean }) {
  const nav = useNav();
  const refs = useApi<Refs>(`${base}/refs`);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const [diff, setDiff] = useState<Diff | null>(null);
  const compare = async () => {
    setError(""); setDiff(null);
    try {
      const ids: number[] = [];
      for (const [name, ref] of [["la versión base", from], ["la versión nueva", to]] as const) {
        setProgress(`Analizando ${name}`);
        const r: Run = await analyze(project, ref, (x) => setProgress(`Analizando ${name}: ${x.phase.toLowerCase()}`));
        if (r.status !== "done") throw new Error(r.error || "El análisis no terminó.");
        ids.push(r.id);
      }
      setProgress("Comparando");
      setDiff(await api<Diff>(`${base}/compare`, { body: { base: ids[0], head: ids[1] } }));
    } catch (e) { setError(message(e)); } finally { setProgress(""); }
  };
  return (
    <div className="page"><h1>Comparar versiones</h1><Load state={refs}>{(r) => {
      if (!r.available) return <Empty title="Este proyecto no tiene historial de Git"><p className="muted">Hace falta un repositorio Git con al menos un commit para comparar versiones.</p></Empty>;
      const options = <><optgroup label="Ramas y etiquetas">{r.refs.map((x) => <option key={x} value={x}>{x}</option>)}</optgroup><optgroup label="Commits recientes">{r.commits.map((c) => <option key={c.sha} value={c.sha}>{c.sha.slice(0, 8)} · {c.subject.slice(0, 60)}</option>)}</optgroup></>;
      return <>
        <form className="filters" onSubmit={(e) => { e.preventDefault(); void compare(); }}>
          <label>Base <select value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Elige una versión</option>{options}</select></label>
          <label>Nueva <select value={to} onChange={(e) => setTo(e.target.value)}><option value="">{cloned ? "Versión descargada" : "Directorio de trabajo actual"}</option>{options}</select></label>
          <button className="primary" disabled={!from || !!progress}>Comparar</button>
        </form>
        {progress && <Loading what={progress} />}{error && <Failure text={error} />}
        {diff && (diff.files.length === 0 ? <Empty title="No hay diferencias en el contenido de los archivos" /> : <>
          <p className="lead">{plural(diff.files.length, "archivo cambia", "archivos cambian")}, {plural(diff.symbols.length, "símbolo afectado", "símbolos afectados")}, {plural(diff.public.length, "cambio", "cambios")} en la interfaz pública.</p>
          <div className="columns">
            <div>
              <section className="block"><h3>Símbolos</h3><ul className="rows">{diff.symbols.slice(0, 200).map((s) => <li key={s.id + s.change}><Badge c={s.change} />{s.change === "eliminado" ? <span>{s.label}</span> : <button className="sym" onClick={() => nav.inspect(s.id)}>{s.label}</button>}{s.before && <span className="sig"><del>{s.before}</del><ins>{s.after}</ins></span>}<span className="end muted">{s.path}</span></li>)}</ul></section>
              <section className="block"><h3>Archivos</h3><ul className="rows">{diff.files.map((f) => <li key={f.path}><Badge c={f.change} /><span>{f.path}</span></li>)}</ul></section>
              {diff.dependencies.length > 0 && <section className="block"><h3>Dependencias</h3><ul className="rows">{diff.dependencies.map((d, i) => <li key={i}><Badge c={d.change} /><b>{d.name}</b><span>{d.before} → {d.after || "—"}</span></li>)}</ul></section>}
              {diff.routes.length + diff.models.length > 0 && <section className="block"><h3>Rutas y modelos</h3><ul className="rows">{diff.routes.map((d, i) => <li key={i}><Badge c={d.change} /><code>{d.method} {d.path}</code></li>)}{diff.models.map((d, i) => <li key={`m${i}`}><Badge c={d.change} /><b>{d.name}</b></li>)}</ul></section>}
              <section className="block"><h3>Relaciones entre archivos</h3><ul className="rows">{diff.relations.added.map((x, i) => <li key={i}><Badge c="añadido" /><span>{x.src} → {x.dst}</span></li>)}{diff.relations.removed.map((x, i) => <li key={`r${i}`}><Badge c="eliminado" /><span>{x.src} → {x.dst}</span></li>)}</ul>{diff.relations.added.length + diff.relations.removed.length === 0 && <p className="muted">Sin cambios.</p>}</section>
            </div>
            <div>
              <section className="block"><h3>Impacto de lo añadido o modificado</h3>{diff.impact ? <ImpactView d={diff.impact} /> : <p className="muted">No hay símbolos modificados.</p>}</section>
              {diff.removed_impact && <section className="block"><h3>Qué usaba lo eliminado ({num(diff.removed_impact.affected.length)})</h3><ImpactView d={diff.removed_impact} /></section>}
              <p className="note">{diff.note}</p>
            </div>
          </div></>)}
      </>;
    }}</Load></div>
  );
}
