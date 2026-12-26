import { useState } from "react";
import { type Evidence, type Finding, type Node, query, useApi } from "../api";
import { useNav } from "../nav";
import { Empty, EvidenceLink, Load, Mark, num, plural, SEVERITY, Tabs } from "../ui";
import type { ViewProps } from "../App";
import { Execution } from "./Execution";

interface Data { findings: Finding[]; cycles: { members: string[]; path: string[]; evidence: Evidence[] }[]; orphans: (Node & { exported: boolean; lines: number })[] }
type Tab = "hallazgos" | "ciclos" | "huerfanos";

export function Findings({ base, run }: ViewProps) {
  const nav = useNav();
  const state = useApi<Data>(`${base}/findings?${query({ run })}`);
  const [tab, setTab] = useState<Tab>("hallazgos");
  const [sev, setSev] = useState("");
  return (
    <div className="page"><h1>Diagnósticos</h1><Load state={state}>{(d) => {
      const groups = Map.groupBy(d.findings.filter((f) => !sev || f.severity === sev), (f) => f.rule);
      return <>
        <div className="filters">
          <Tabs<Tab> label="Tipo de diagnóstico" value={tab} onChange={setTab} items={[["hallazgos", `Hallazgos (${num(d.findings.length)})`], ["ciclos", `Ciclos (${num(d.cycles.length)})`], ["huerfanos", `Sin usos conocidos (${num(d.orphans.length)})`]]} />
          {tab === "hallazgos" && <label>Severidad <select value={sev} onChange={(e) => setSev(e.target.value)}><option value="">Todas</option>{Object.entries(SEVERITY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>}
        </div>
        {tab === "hallazgos" && (groups.size === 0 ? <Empty title="Ningún hallazgo con estos filtros" /> : [...groups].map(([rule, items]) => (
          <details className="group" key={rule} open={items.length <= 5}>
            <summary><span className={`sev sev-${items[0]!.severity}`}>{SEVERITY[items[0]!.severity]}</span> {rule === "import-cycle" || items.length === 1 ? items[0]!.title : items[0]!.title.replace(/«.*?»/, "…")} <span className="muted">{num(items.length)}</span></summary>
            <ul className="rows">{items.slice(0, 100).map((f, i) => <li key={i}><Mark kind={f.epistemic} /><span>{/«/.test(f.title) && <b>{f.title}. </b>}{f.detail}</span><span className="end">{f.evidence.slice(0, 3).map((e, j) => <EvidenceLink key={j} e={e} />)}</span></li>)}</ul>
          </details>)))}
        {tab === "ciclos" && (d.cycles.length === 0 ? <Empty title="No hay ciclos entre los imports resueltos" /> : d.cycles.map((c, i) => (
          <section className="flow" key={i}><h3>{plural(c.members.length, "archivo implicado", "archivos implicados")}</h3>
            <ol>{c.path.map((p, j) => <li key={p}><button className="sym" onClick={() => nav.inspect(`file:${p}`)}>{p}</button>{c.evidence[j] && <EvidenceLink e={c.evidence[j]} />}</li>)}<li className="muted">vuelve a {c.path[0]}</li></ol></section>)))}
        {tab === "huerfanos" && <>
          <p className="note">Son candidatos, no código muerto demostrado: un framework, la reflexión o un consumidor externo pueden usarlos.</p>
          <ul className="rows">{d.orphans.map((o) => <li key={o.id}><Mark kind="hypothesis" /><button className="sym" onClick={() => nav.inspect(o.id)}>{o.label}</button><span className="muted">{o.path}{o.exported && " · público"}</span><span className="end">{plural(o.lines, "línea", "líneas")}</span></li>)}</ul></>}
      </>;
    }}</Load></div>
  );
}

interface Tests { files: string[]; frameworks: string[]; covered: { path: string; tests: string[] }[]; uncovered: string[]; note: string }

export function TestsView({ base, run }: ViewProps) {
  const nav = useNav();
  const state = useApi<Tests>(`${base}/tests?${query({ run })}`);
  const file = (p: string) => <button className="sym" onClick={() => nav.inspect(`file:${p}`)}>{p}</button>;
  return (
    <div className="page"><h1>Pruebas</h1><Load state={state}>{(d) => <>
      <p>{plural(d.files.length, "archivo de prueba", "archivos de prueba")}{d.frameworks.length > 0 && ` con ${d.frameworks.join(", ")}`}. {d.note}</p>
      <div className="columns">
        <section className="block"><h3>Con pruebas relacionadas ({num(d.covered.length)})</h3><ul className="rows">{d.covered.map((c) => <li key={c.path}>{file(c.path)}<span className="end">{c.tests.map((t) => <EvidenceLink key={t} e={{ path: t, line: 1 }} />)}</span></li>)}</ul></section>
        <section className="block"><h3>Sin pruebas relacionadas ({num(d.uncovered.length)})</h3><ul className="rows">{d.uncovered.map((p) => <li key={p}>{file(p)}</li>)}</ul></section>
      </div>
    </>}</Load>
    <Execution base={base} run={run} /></div>
  );
}
