import { Fragment, useEffect, useState } from "react";
import type { Claim, Epistemic, Evidence, Section } from "./api";
import { useNav } from "./nav";

export const EPISTEMIC: Record<Epistemic, [string, string]> = {
  observed: ["Observado", "Leído directamente en el código o en un manifiesto"],
  inferred: ["Inferido", "Deducido por análisis estático"],
  dynamic: ["En ejecución", "Visto al ejecutar el programa"],
  hypothesis: ["Hipótesis", "Sin verificar"],
  unknown: ["Desconocido", "No se puede establecer con la evidencia disponible"],
};
export const CONFIDENCE = { high: "alta", medium: "media", low: "baja" } as const;
export const SEVERITY = { high: "Alta", medium: "Media", low: "Baja", info: "Info" } as const;
export const KIND: Record<string, string> = {
  class: "clase", interface: "interfaz", type: "tipo", enum: "enum", function: "función", method: "método", variable: "variable",
  file: "archivo", external: "externo", env: "entorno",
};
export const num = (n: number | undefined) => (n ?? 0).toLocaleString("es");
export const plural = (n: number, one: string, many: string) => `${num(n)} ${n === 1 ? one : many}`;

/** Marca de procedencia: el trazo distingue cómo se sabe algo sin depender del color. */
export function Mark({ kind, label = false }: { kind: Epistemic; label?: boolean }) {
  const [name, help] = EPISTEMIC[kind];
  return (
    <span className={`mark mark-${kind}`} title={`${name}: ${help}`}>
      <i aria-hidden="true" />
      <span className={label ? "" : "sr-only"}>{name}</span>
    </span>
  );
}

/** Texto con `código` entre comillas invertidas. */
export function Rich({ text }: { text: string }) {
  return <>{text.split(/(`[^`]+`)/).map((p, i) => (/^`[^`]+`$/.test(p) ? <code key={i}>{p.slice(1, -1)}</code> : <Fragment key={i}>{p}</Fragment>))}</>;
}

export function EvidenceLink({ e }: { e: Evidence }) {
  const nav = useNav();
  return (
    <button className="evidence" title={`${e.path}:${e.line}${e.note ? ` · ${e.note}` : ""}`} onClick={() => nav.open(e.path, e.line, e.end_line)}>
      {e.path.split("/").pop()}:{e.line}
    </button>
  );
}

export function Claims({ items }: { items: Claim[] }) {
  const nav = useNav();
  return (
    <ul className="claims">
      {items.map((c, i) => (
        <li key={i} className="claim">
          <Mark kind={c.epistemic} />
          <div>
            <p><Rich text={c.text} /></p>
            {(c.evidence.length > 0 || c.symbol) && (
              <div className="evidence-row">
                {c.evidence.map((e, j) => <EvidenceLink key={j} e={e} />)}
                {c.symbol && !c.symbol.startsWith("ext:") && <button className="link" onClick={() => nav.inspect(c.symbol!)}>Inspeccionar</button>}
              </div>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

export function Sections({ items }: { items: Section[] }) {
  return <>{items.map((s, i) => (
    <section key={i} className="block">
      <h3>{s.title}</h3>
      <Claims items={s.claims} />
      {typeof s.data?.omitted === "number" && <p className="muted">Y {s.data.omitted} más que no se muestran aquí.</p>}
    </section>
  ))}</>;
}

export const Legend = () => (
  <div className="legend" role="group" aria-label="Cómo se sabe cada afirmación">
    {(["observed", "inferred", "dynamic", "hypothesis", "unknown"] as const).map((k) => <Mark key={k} kind={k} label />)}
  </div>
);

export const Loading = ({ what = "Cargando" }: { what?: string }) => <p className="loading" role="status">{what}…</p>;
export const Failure = ({ text, retry }: { text: string; retry?: () => void }) => (
  <div className="failure" role="alert"><p>{text}</p>{retry && <button onClick={retry}>Reintentar</button>}</div>
);
export const Empty = ({ title, children }: { title: string; children?: React.ReactNode }) => <div className="empty"><h3>{title}</h3>{children}</div>;

/** Resuelve los tres estados de una carga para que ninguna vista los olvide. */
export function Load<T>({ state, children }: { state: { data?: T; error?: string; loading: boolean; reload: () => void }; children: (d: T) => React.ReactNode }) {
  if (state.error) return <Failure text={state.error} retry={state.reload} />;
  if (!state.data) return <Loading />;
  return <>{children(state.data)}</>;
}

export function Bars({ rows, unit }: { rows: { label: string; value: number; note?: string }[]; unit: string }) {
  const max = Math.max(...rows.map((r) => r.value), 1);
  return (
    <ul className="bars">
      {rows.map((r) => (
        <li key={r.label}>
          <span className="bar-label">{r.label}{r.note && <small> {r.note}</small>}</span>
          <span className="bar-track" aria-hidden="true"><i style={{ width: `${Math.max((r.value / max) * 100, 1)}%` }} /></span>
          <span className="bar-value">{num(r.value)} <span className="sr-only">{unit}</span></span>
        </li>
      ))}
    </ul>
  );
}

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: [T, string][]; label: string }) {
  return (
    <div className="tabs" role="group" aria-label={label}>
      {items.map(([v, name]) => <button key={v} aria-pressed={v === value} onClick={() => onChange(v)}>{name}</button>)}
    </div>
  );
}

export function useTheme() {
  const [theme, set] = useState(() => localStorage.getItem("tema") ?? (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  useEffect(() => { document.documentElement.dataset.theme = theme; localStorage.setItem("tema", theme); }, [theme]);
  return <button className="quiet" onClick={() => set(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? "Tema claro" : "Tema oscuro"}</button>;
}
