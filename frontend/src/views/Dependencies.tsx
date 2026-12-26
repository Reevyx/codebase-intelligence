import { useState } from "react";
import { api, type Dependency, type Evidence, message, query, type Research, useApi } from "../api";
import { useNav } from "../nav";
import { Empty, EvidenceLink, Failure, Load, Loading, num, SEVERITY, Tabs } from "../ui";
import type { ViewProps } from "../App";

interface Data {
  dependencies: Dependency[]; environment: { name: string; reads: Evidence[]; declared: Evidence[] }[];
  config: { kind: string; name: string; value: string; path: string; line: number }[]; models: { name: string; detail: string; path: string; line: number }[];
}
type Tab = "deps" | "env" | "config" | "models";

export function Dependencies({ base, run, project }: ViewProps) {
  const [tab, setTab] = useState<Tab>("deps");
  const [pick, setPick] = useState<Dependency | null>(null);
  const state = useApi<Data>(`${base}/dependencies?${query({ run })}`);
  return (
    <div className="page"><h1>Dependencias y configuración</h1><Load state={state}>{(d) => <>
      <Tabs<Tab> label="Sección" value={tab} onChange={setTab} items={[["deps", `Dependencias (${num(d.dependencies.length)})`], ["env", `Entorno (${num(d.environment.length)})`], ["config", `Configuración (${num(d.config.length)})`], ["models", `Modelos (${num(d.models.length)})`]]} />
      {tab === "deps" && (d.dependencies.length === 0 ? <Empty title="No hay manifiestos con dependencias" /> : <div className={pick ? "columns" : ""}>
        <div className="table"><table>
          <thead><tr><th>Paquete</th><th>Versión</th><th>Ámbito</th><th>Archivos que la usan</th><th>Declaración</th></tr></thead>
          <tbody>{d.dependencies.map((x, i) => (
            <tr key={i} aria-selected={pick === x}>
              <td><button className="sym" onClick={() => setPick(x)}>{x.name}</button>{x.category && <small> {x.category}</small>}</td>
              <td>{x.installed || x.spec || "—"}{!x.installed && <small> sin fijar</small>}</td><td>{x.scope}</td><td>{x.used_by || "—"}</td><td><EvidenceLink e={x} /></td>
            </tr>))}</tbody></table></div>
        {pick && <ResearchPanel key={pick.ecosystem + pick.name} {...{ base, run, project }} dep={pick} />}
      </div>)}
      {tab === "env" && (d.environment.length === 0 ? <Empty title="No se detectaron variables de entorno" /> : <ul className="rows">{d.environment.map((e) => <li key={e.name}><code>{e.name}</code><span className="muted">{e.reads.length ? "" : "sin lecturas en el código"}{e.declared.length ? "" : "sin declarar en archivos de ejemplo"}</span><span className="end">{[...e.reads, ...e.declared].slice(0, 5).map((x, i) => <EvidenceLink key={i} e={x} />)}</span></li>)}</ul>)}
      {tab === "config" && <ul className="rows">{d.config.map((c, i) => <li key={i}><span className="kind">{c.kind}</span><b>{c.name}</b><code>{c.value}</code><span className="end"><EvidenceLink e={c} /></span></li>)}</ul>}
      {tab === "models" && (d.models.length === 0 ? <Empty title="No se detectaron modelos de datos" /> : <ul className="rows">{d.models.map((m, i) => <li key={i}><b>{m.name}</b><span className="muted">{m.detail}</span><span className="end"><EvidenceLink e={m} /></span></li>)}</ul>)}
    </>}</Load></div>
  );
}

function ResearchPanel({ base, run, dep }: ViewProps & { dep: Dependency }) {
  const nav = useNav();
  const [question, setQuestion] = useState("");
  const [plan, setPlan] = useState<{ public: boolean; sent: string[] } | null>(null);
  const [result, setResult] = useState<Research | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const body = { ecosystem: dep.ecosystem, package: dep.name, question };
  const call = async <T,>(path: string, done: (v: T) => void) => {
    setBusy(true); setError("");
    try { done(await api<T>(`${base}${path}?${query({ run })}`, { body })); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  };
  return (
    <section className="research" aria-label={`Investigar ${dep.name}`}>
      <h2>Investigar {dep.name}</h2>
      <p className="muted">Consulta el registro oficial, avisos de seguridad, notas de versión y documentación.</p>
      <form onSubmit={(e) => { e.preventDefault(); setResult(null); void call<{ public: boolean; sent: string[] }>("/research/plan", setPlan); }}>
        <input aria-label="Qué quieres saber" placeholder="Opcional: qué quieres saber, p. ej. tiempo de espera" value={question} onChange={(e) => { setQuestion(e.target.value); setPlan(null); }} />
        <button disabled={busy}>Preparar consulta</button>
      </form>
      {plan && !plan.public && <p className="banner">Es una dependencia interna o privada: no se consulta en servicios externos.</p>}
      {plan?.public && !result && <div className="consent"><h3>Esto es lo que saldrá de tu equipo</h3><ul>{plan.sent.map((s) => <li key={s}>{s}</li>)}</ul>
        <button className="primary" disabled={busy} onClick={() => call<Research>("/research", (r) => { setResult(r); })}>Consultar internet</button></div>}
      {busy && <Loading what="Consultando" />}
      {error && <Failure text={error} />}
      {result && <><ResearchResult r={result} /><button className="link" onClick={() => nav.go("preguntar")}>Ver en el historial</button></>}
    </section>
  );
}

const safe = (url: string) => (/^https:\/\//.test(url) ? url : undefined);

export function ResearchResult({ r }: { r: Research }) {
  const date = (s: string) => new Date(s).toLocaleString("es", { dateStyle: "medium", timeStyle: "short" });
  return (
    <div className="answer">
      <h2>{r.package}</h2>
      <h3>En tu repositorio</h3>
      <ul className="rows">{r.repository.map((c, i) => <li key={i}><span>{c.text}</span>{c.evidence.map((e, j) => <EvidenceLink key={j} e={e} />)}</li>)}</ul>
      <h3>Según fuentes externas</h3>
      {r.external.length === 0 && <p className="muted">No se obtuvo información.</p>}
      <ul className="rows">{r.external.map((c, i) => <li key={i}>{c.severity && <span className={`sev sev-${c.severity}`}>{SEVERITY[c.severity as keyof typeof SEVERITY]}</span>}<span>{c.text}</span>{c.sources.map((s) => <a key={s} className="evidence" href={safe(r.sources.find((x) => x.id === s)?.url ?? "")} target="_blank" rel="noreferrer noopener">{s}</a>)}</li>)}</ul>
      {r.unavailable.length > 0 && <><h3>No disponible</h3><ul>{r.unavailable.map((u) => <li key={u}>{u}</li>)}</ul></>}
      <h3>Fuentes</h3>
      <ol className="sources">{r.sources.map((s) => <li key={s.id}><b>{s.id}</b> <a href={safe(s.url)} target="_blank" rel="noreferrer noopener">{s.title}</a>
        <small> {s.kind} · consultado el {date(s.retrieved_at)}{s.cached && " (de la caché)"}</small>{s.excerpts.filter(Boolean).map((x, i) => <blockquote key={i}>{x}</blockquote>)}</li>)}</ol>
    </div>
  );
}
