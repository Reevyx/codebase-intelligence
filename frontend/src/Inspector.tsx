import { useState } from "react";
import { type CallItem, type Calls, type FileContent, type Impact, type Node, query, type Section, type Seen, type SymbolInfo, useApi } from "./api";
import { CodeView } from "./CodeView";
import { parseAt, useNav } from "./nav";
import { EvidenceLink, KIND, Load, Mark, num, plural, Sections, Tabs } from "./ui";

interface Base { base: string; run: number }

export function FilePane({ base, run, at }: Base & { at: string }) {
  const nav = useNav();
  const target = parseAt(at);
  const state = useApi<FileContent>(target ? `${base}/file?${query({ path: target.path, run })}` : null);
  if (!target) return null;
  const ready = state.data?.path === target.path;
  return (
    <div className="filepane">
      <div className="filepane-head">
        <span className="path" title={target.path}>{target.path}</span>
        {ready && state.data!.symbols.length > 0 && (
          <select aria-label="Ir a un símbolo del archivo" value="" onChange={(e) => nav.inspect(e.target.value)}>
            <option value="">{plural(state.data!.symbols.length, "símbolo", "símbolos")}</option>
            {state.data!.symbols.map((s) => <option key={s.id} value={s.id}>{s.line} · {s.qualname}</option>)}
          </select>
        )}
      </div>
      <Load state={ready ? state : { ...state, data: undefined }}>{(f) => (
        <>
          {f.stale && <p className="banner">El archivo cambió después del análisis: las líneas pueden no coincidir. Vuelve a analizar.</p>}
          {f.redactions > 0 && <p className="banner">{f.redactions === 1 ? "1 posible secreto oculto" : `${f.redactions} posibles secretos ocultos`} en esta vista.</p>}
          {f.status !== "parsed" && f.reason && f.text !== null && <p className="banner">{f.reason}</p>}
          {f.text === null ? <p className="pad muted">{f.notice}</p> : <CodeView text={f.text} language={f.language} line={target.line} end={target.end} />}
        </>
      )}</Load>
    </div>
  );
}

type Direction = "callers" | "callees";

function CallTree({ base, run, id, direction, trail }: Base & { id: string; direction: Direction; trail: string[] }) {
  const state = useApi<Calls>(`${base}/calls?${query({ id, direction, run })}`);
  return (
    <Load state={state}>{(d) => (
      <>
        {d.items.length === 0 && <p className="muted">{direction === "callers" ? "Sin usos conocidos." : "Sin llamadas resueltas."}</p>}
        <ul className="tree">{d.items.map((i) => <CallRow key={i.id} {...{ base, run, direction }} item={i} trail={[...trail, id]} />)}</ul>
        {d.unresolved_total > 0 && (
          <details className="gap">
            <summary><Mark kind="unknown" /> {direction === "callers" ? plural(d.unresolved_total, "posible uso sin confirmar", "posibles usos sin confirmar") : plural(d.unresolved_total, "llamada sin destino conocido", "llamadas sin destino conocido")}</summary>
            <ul>{d.unresolved.map((u, i) => <li key={i}><code>{u.text}</code> <EvidenceLink e={u} /> <span className="muted">{u.reason}</span></li>)}</ul>
          </details>
        )}
      </>
    )}</Load>
  );
}

function CallRow({ base, run, item, direction, trail }: Base & { item: CallItem; direction: Direction; trail: string[] }) {
  const nav = useNav();
  const [open, setOpen] = useState(false);
  const loop = trail.includes(item.id);
  const first = item.sites[0]!;
  return (
    <li>
      <div className="tree-row">
        {item.has_more && !loop
          ? <button className="twist" aria-expanded={open} aria-label={`Expandir ${item.label}`} onClick={() => setOpen(!open)}>{open ? "▾" : "▸"}</button>
          : <span className="twist" />}
        <Mark kind={first.epistemic} />
        {item.kind === "external" ? <span className="sym-ext">{first.detail || item.label}</span>
          : <button className="sym" onClick={() => nav.inspect(item.id)} title={item.path ?? ""}>{item.label}</button>}
        {loop && <span className="muted">recursivo</span>}
        <EvidenceLink e={{ path: first.path, line: first.line, note: first.origin }} />
        {item.sites.length > 1 && <span className="muted">×{item.sites.length}</span>}
      </div>
      {open && <CallTree {...{ base, run, direction, trail }} id={item.id} />}
    </li>
  );
}

export function ImpactView({ d }: { d: Impact }) {
  const nav = useNav();
  const list = (items: Impact["affected"]) => (
    <ul className="tree">{items.slice(0, 80).map((a) => (
      <li key={a.id}><div className="tree-row">
        <span className="distance" title={plural(a.distance, "paso hasta el cambio", "pasos hasta el cambio")}>{a.distance}</span>
        {a.edge && <Mark kind={a.edge.epistemic} />}
        <button className="sym" onClick={() => nav.inspect(a.id)}>{a.label}</button>
        {a.edge && <EvidenceLink e={{ path: a.edge.path, line: a.edge.line, note: a.edge.origin }} />}
      </div></li>
    ))}</ul>
  );
  return (
    <>
      <p className="lead">{plural(d.affected.length, "elemento afectado", "elementos afectados")}, {num(d.direct)} de forma directa.{(d.truncated || d.affected.length > 80) && " Lista recortada."}</p>
      {list(d.affected)}
      {d.routes.length > 0 && <><h4>Rutas HTTP</h4><ul className="tree">{d.routes.map((r) => <li key={r.method + r.path + r.line} className="tree-row"><code>{r.method} {r.path}</code><EvidenceLink e={{ path: r.file, line: r.line }} /></li>)}</ul></>}
      <h4>Pruebas relevantes</h4>
      {d.tests.length ? list(d.tests) : <p className="muted">Ninguna prueba alcanza este código según el análisis estático.</p>}
      {d.possible_total > 0 && (
        <details className="gap"><summary><Mark kind="hypothesis" /> {plural(d.possible_total, "posible uso sin confirmar", "posibles usos sin confirmar")}</summary>
          <ul>{d.possible.map((u, i) => <li key={i}><code>{u.text}</code> <EvidenceLink e={u} /></li>)}</ul></details>
      )}
      <p className="note">{d.note}</p>
    </>
  );
}

function SeenPane({ base, run, id }: Base & { id: string }) {
  const nav = useNav();
  const state = useApi<Seen>(`${base}/execution/symbol?${query({ id, run })}`);
  const list = (items: (Node & { site: number; count: number })[], own: boolean, here: string) => (
    <ul className="tree">{items.map((i) => <li key={i.id}><div className="tree-row"><Mark kind="dynamic" /><button className="sym" onClick={() => nav.inspect(i.id)}>{i.label}</button>
      <EvidenceLink e={{ path: own ? i.path ?? here : here, line: i.site || 1 }} /><span className="muted">{plural(i.count, "vez", "veces")}</span></div></li>)}</ul>);
  const here = id.replace(/^(sym|file):/, "").split("::")[0]!;
  return <Load state={state}>{(d) => !d.traced
    ? <p className="muted">Todavía no se han ejecutado las pruebas de este análisis. Se hace en la sección «Pruebas».</p>
    : <>
      <p className="lead">{d.executed ? `Se ejecutó. ${plural(d.tests_total, "prueba pasó", "pruebas pasaron")} por aquí.` : "No se ejecutó en la última ejecución de las pruebas."}</p>
      {d.callers.length > 0 && <><h4>Quién lo llamó</h4>{list(d.callers, true, here)}</>}
      {d.from_outside && <p className="muted">También se llamó desde pytest, una biblioteca o el propio intérprete.</p>}
      {d.callees.length > 0 && <><h4>A quién llamó</h4>{list(d.callees, false, here)}</>}
      {d.tests.length > 0 && <><h4>Pruebas que pasaron por aquí</h4><ul className="tree">{d.tests.map((t) => <li key={t.id} className="tree-row"><span>{t.id.split("/").pop()}</span>{t.path && <EvidenceLink e={{ path: t.path, line: t.line }} />}</li>)}</ul>
        {d.tests_total > d.tests.length && <p className="muted">Y {num(d.tests_total - d.tests.length)} más.</p>}</>}
    </>}</Load>;
}

type Tab = "ficha" | Direction | "impacto" | "ejecucion";

function SymbolPane({ base, run, id }: Base & { id: string }) {
  const nav = useNav();
  const [tab, setTab] = useState<Tab>("ficha");
  const state = useApi<{ node: Node; symbol: SymbolInfo | null; sections: Section[]; limitations: string[]; children: Node[] }>(`${base}/symbol?${query({ id, run })}`);
  const impact = useApi<Impact>(tab === "impacto" ? `${base}/impact?${query({ id, run })}` : null);
  return (
    <div className="symbolpane">
      <Load state={state}>{(d) => (
        <>
          <header>
            <span className="kind">{KIND[d.node.kind] ?? d.node.kind}</span>
            <h2>{d.node.label}</h2>
            <button className="link" onClick={() => nav.go("grafo", { focus: id, level: id.startsWith("file:") ? "file" : "symbol" })}>Ver en el grafo</button>
          </header>
          <Tabs<Tab> label="Detalle del símbolo" value={tab} onChange={setTab} items={[["ficha", "Ficha"], ["callers", "Quién lo llama"], ["callees", "A quién llama"], ["impacto", "Impacto"], ["ejecucion", "En ejecución"]]} />
          <div className="pane-body">
            {tab === "ficha" && <>
              <Sections items={d.sections.slice(0, 1)} />
              {d.children.length > 0 && <section className="block"><h3>Contiene</h3><div className="chips">{d.children.map((c) => <button key={c.id} className="chip" onClick={() => nav.inspect(c.id)}>{c.label.split(".").pop()}</button>)}</div></section>}
              <Sections items={d.sections.slice(1)} />
              {d.limitations.map((l) => <p key={l} className="note">{l}</p>)}
            </>}
            {(tab === "callers" || tab === "callees") && <CallTree key={tab} {...{ base, run, id }} direction={tab} trail={[]} />}
            {tab === "ejecucion" && <SeenPane {...{ base, run, id }} />}
            {tab === "impacto" && <Load state={impact}>{(i) => <ImpactView d={i} />}</Load>}
          </div>
        </>
      )}</Load>
    </div>
  );
}

export function Inspector({ base, run }: Base) {
  const nav = useNav();
  const { sym = "", at = "" } = nav.params;
  const info = useApi<{ node: Node }>(sym && !at ? `${base}/symbol?${query({ id: sym, run })}` : null);
  const n = info.data?.node;
  const where = at || (n && n.id === sym && n.path ? `${n.path}:${n.line ?? 1}${n.end_line ? `-${n.end_line}` : ""}` : "");
  return (
    <aside className={`inspector${sym ? " with-symbol" : ""}`} aria-label="Inspector de evidencia">
      <button className="close" aria-label="Cerrar inspector" onClick={() => nav.set({ sym: "", at: "" })}>×</button>
      {sym && <SymbolPane key={sym} {...{ base, run }} id={sym} />}
      {where && <FilePane {...{ base, run }} at={where} />}
    </aside>
  );
}
