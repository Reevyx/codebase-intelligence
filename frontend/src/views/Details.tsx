import { type Claim, type EdgeInfo, type Finding, type Node, query, type Run, useApi } from "../api";
import { useNav } from "../nav";
import { Bars, Claims, EvidenceLink, Legend, Load, num, plural, SEVERITY } from "../ui";
import type { ViewProps } from "../App";

interface Data {
  run: Run; summary: Claim[]; purpose: Claim[]; cycles: number; routes: number; findings: Record<string, number>; top_findings: Finding[];
  entrypoints: { path: string; line: number; name: string; detail: string }[]; hubs: (Node & { dependents: number; evidence: EdgeInfo[] })[];
  tests: { files: number; covered: number; uncovered: number };
}
const SUPPORT = { full: "", light: "relaciones por nombre", syntax: "solo sintaxis", none: "sin analizador" };

/** Las cifras y la evidencia del análisis, para quien quiera comprobarlas. */
export function Details({ base, run }: ViewProps) {
  const nav = useNav();
  const state = useApi<Data>(`${base}/overview?${query({ run })}`);
  return (
    <Load state={state}>{(d) => {
      const m = d.run.meta;
      const calls = m.calls;
      const known = (calls.resolved ?? 0) + (calls.external ?? 0);
      const total = known + (calls.unresolved ?? 0);
      const bad = (m.status.failed ?? 0) + (m.status.partial ?? 0);
      return (
        <div className="page">
          <div className="page-head"><h1>Cifras del análisis</h1><Legend /></div>
          <dl className="facts">
            <div><dt>Archivos analizados</dt><dd>{num(m.indexed)}</dd></div>
            <div><dt>Líneas de código</dt><dd>{num(m.loc)}</dd></div>
            <div><dt>Símbolos</dt><dd>{num(Object.values(m.symbols).reduce((a, b) => a + b, 0))}</dd></div>
            <div><dt>Rutas HTTP</dt><dd>{num(d.routes)}</dd></div>
            <div><dt>Llamadas con destino conocido</dt><dd>{total ? `${Math.round((known / total) * 100)} %` : "—"}</dd></div>
          </dl>
          <div className="columns">
            <div>
              <section className="block"><h3>Qué es</h3><Claims items={[...d.summary, ...d.purpose]} /></section>
              <section className="block">
                <h3>Dónde empieza</h3>
                {d.entrypoints.length ? <ul className="rows">{d.entrypoints.map((e, i) => <li key={i}><code>{e.name}</code><span>{e.detail}</span><EvidenceLink e={e} /></li>)}</ul>
                  : <p className="muted">No se identificó ningún punto de entrada. Puede ser una biblioteca.</p>}
              </section>
            </div>
            <div>
              <section className="block"><h3>Lenguajes</h3>
                {m.languages.length ? <Bars unit="líneas" rows={m.languages.slice(0, 8).map((l) => ({ label: l.language, value: l.loc, note: SUPPORT[l.support] }))} /> : <p className="muted">No hay código reconocido.</p>}
              </section>
              <section className="block"><h3>De qué dependen más archivos</h3>
                {d.hubs.length ? <ul className="rows">{d.hubs.map((h) => <li key={h.id}><button className="sym" onClick={() => nav.inspect(h.id)}>{h.label}</button><span className="end">{plural(h.dependents, "archivo", "archivos")}</span></li>)}</ul> : <p className="muted">No hay imports internos.</p>}
              </section>
              <section className="block"><h3>Requiere atención</h3>
                <ul className="rows">
                  {d.top_findings.map((f, i) => <li key={i}><span className={`sev sev-${f.severity}`}>{SEVERITY[f.severity]}</span><span>{f.title}</span>{f.evidence[0] && <EvidenceLink e={f.evidence[0]} />}</li>)}
                  {bad > 0 && <li><span>{plural(bad, "archivo no se analizó", "archivos no se analizaron")} por completo</span></li>}
                </ul>
                <button className="link" onClick={() => nav.go("diagnosticos")}>Ver todos los diagnósticos</button>
              </section>
              <section className="block"><h3>Pruebas</h3>
                <p>{plural(d.tests.files, "archivo de prueba", "archivos de prueba")}. {num(d.tests.covered)} de {num(d.tests.covered + d.tests.uncovered)} archivos con código tienen alguna prueba que los usa.</p>
              </section>
            </div>
          </div>
        </div>
      );
    }}</Load>
  );
}
