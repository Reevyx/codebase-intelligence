import { useEffect, useState } from "react";
import { api, type ExecutionPlan, type ExecutionResult, type ExecutionState, message, query, type SeenCall, useApi } from "../api";
import { useNav } from "../nav";
import { Empty, EvidenceLink, Failure, Load, Mark, num, plural, Tabs } from "../ui";

interface Props { base: string; run: number }
const OUTCOME: Record<string, string> = { passed: "correctas", failed: "fallidas", error: "con error", skipped: "omitidas", xfailed: "fallo previsto", xpassed: "acierto imprevisto", running: "sin terminar" };
const ONE: Record<string, string> = { passed: "correcta", failed: "fallida", skipped: "omitida" };
const BAD = new Set(["failed", "error", "running"]);

export function Execution({ base, run }: Props) {
  const state = useApi<ExecutionState>(`${base}/execution?${query({ run })}`);
  const [again, setAgain] = useState(false);
  const { reload } = state;
  const running = state.data?.job?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(reload, 800);
    return () => clearInterval(t);
  }, [running, reload]);
  return (
    <section className="block execution"><h2>Ejecución aislada</h2>
      <Load state={state}>{(d) => {
        if (running) return <Working base={base} phase={d.job!.phase} isolation={d.job!.isolation} />;
        const failed = d.job && d.job.run_id === run && d.job.status !== "done" ? d.job.error : "";
        return <>
          {!d.status.available && <p>No disponible. {d.status.reason}</p>}
          {failed && <Failure text={failed} />}
          {d.status.available && (!d.result || again) && <Consent base={base} run={run} onStarted={() => { setAgain(false); reload(); }} onClose={d.result ? () => setAgain(false) : undefined} />}
          {d.result && !again && <Result r={d.result} again={d.status.available ? () => setAgain(true) : undefined} />}
        </>;
      }}</Load>
    </section>
  );
}

const Checks = ({ items }: { items: Record<string, boolean> }) => <ul className="checks">{Object.entries(items).map(([k, ok]) => <li key={k} className={ok ? "" : "bad"}>{ok ? "✓" : "✗"} {k}</li>)}</ul>;

function Working({ base, phase, isolation }: { base: string; phase: string; isolation: Record<string, boolean> }) {
  const [stopping, setStopping] = useState(false);
  return <div><p role="status">{stopping ? "Cancelando" : phase}…</p>
    <div className="actions"><button disabled={stopping} onClick={() => { setStopping(true); void api(`${base}/execution/cancel`, { method: "POST" }).catch(() => setStopping(false)); }}>Cancelar ejecución</button></div>
    {Object.keys(isolation).length > 0 && <Checks items={isolation} />}</div>;
}

function Consent({ base, run, onStarted, onClose }: Props & { onStarted: () => void; onClose?: () => void }) {
  const plan = useApi<ExecutionPlan>(`${base}/execution/plan?${query({ run })}`);
  return <Load state={plan}>{(p) => p.supported ? <Form {...{ base, run, onStarted, onClose }} plan={p} /> : <Empty title="Nada que ejecutar">{p.reason}</Empty>}</Load>;
}

function Form({ base, run, plan, onStarted, onClose }: Props & { plan: ExecutionPlan; onStarted: () => void; onClose?: () => void }) {
  const [packages, setPackages] = useState(plan.packages.join("\n"));
  const [download, setDownload] = useState(false);
  const [target, setTarget] = useState("");
  const [seconds, setSeconds] = useState(300);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const list = packages.split("\n").map((x) => x.trim()).filter(Boolean);
  const go = async () => {
    setBusy(true); setError("");
    try { await api(`${base}/execution?${query({ run })}`, { body: { consent: true, download, packages: list, target, seconds } }); onStarted(); } catch (e) { setError(message(e)); setBusy(false); }
  };
  return (
    <form className="consent" onSubmit={(e) => { e.preventDefault(); void go(); }}>
      <p>Se ejecutará código de este repositorio: {plural(plan.tests, "archivo de prueba", "archivos de prueba")} y todo lo que usen. Corre en un Linux separado, sin red y sin acceso a tus discos, sobre una copia que se borra al terminar.</p>
      <p><code>{plan.command}{target && ` ${target}`}</code>{plan.folder && <> en <code>{plan.folder}</code></>}</p>
      <ul><li>Límites: {num(plan.memory_mb)} MB de memoria y {plural(Math.round(seconds / 60), "minuto", "minutos")}.</li>
        <li>Los archivos sensibles, como <code>.env</code>, no se copian.</li>
        <li>De las opciones que el repositorio añade a pytest (<code>addopts</code>) solo se conservan las que eligen pruebas.</li>
        {plan.requires_python && <li>El proyecto pide Python {plan.requires_python}. El entorno tiene Python 3.12.</li>}</ul>
      <div className="fields">
        <label>Solo estas pruebas (opcional)<input value={target} placeholder="tests/test_pedidos.py" onChange={(e) => setTarget(e.target.value)} spellCheck={false} /></label>
        <label>Tiempo máximo<select value={seconds} onChange={(e) => setSeconds(Number(e.target.value))}>{[60, 300, plan.max_seconds].map((s) => <option key={s} value={s}>{plural(s / 60, "minuto", "minutos")}</option>)}</select></label>
      </div>
      <label>Paquetes de PyPI que necesitan las pruebas, uno por línea<textarea rows={Math.min(Math.max(list.length, 2), 8)} value={packages} onChange={(e) => setPackages(e.target.value)} spellCheck={false} /></label>
      {plan.omitted_packages.length > 0 && <p className="muted">Declarados pero no incluidos: {plan.omitted_packages.slice(0, 20).join(", ")}.</p>}
      {list.length > 0 && <label className="check"><input type="checkbox" checked={download} onChange={(e) => setDownload(e.target.checked)} /> Permitir descargarlos de PyPI si faltan. A PyPI solo le llegan esos nombres, y el código del repositorio no corre mientras hay red.</label>}
      {error && <Failure text={error} />}
      <div className="actions"><button className="primary" disabled={busy}>{busy ? "Iniciando" : "Autorizar y ejecutar"}</button>{onClose && <button type="button" onClick={onClose}>Volver al resultado</button>}</div>
    </form>
  );
}

type Tab = "pruebas" | "cobertura" | "contraste" | "salida";

function Result({ r, again }: { r: ExecutionResult; again?: () => void }) {
  const [tab, setTab] = useState<Tab>(r.traced ? "pruebas" : "salida");
  const lines = r.coverage?.reduce((a, c) => [a[0]! + c.hit, a[1]! + c.lines], [0, 0]) ?? [0, 0];
  const tabs: [Tab, string][] = r.traced ? [["pruebas", `Pruebas (${num(r.tests_total)})`], ["cobertura", "Cobertura"], ["contraste", "Contraste con el análisis"], ["salida", "Salida y entorno"]] : [["salida", "Salida y entorno"]];
  return <>
    <p className="lead"><Mark kind="dynamic" /> {r.traced ? Object.entries(r.outcomes!).map(([k, n]) => `${num(n)} ${(n === 1 && ONE[k]) || OUTCOME[k]}`).join(", ") || "No se ejecutó ninguna prueba" : r.note}
      {r.traced && lines[1]! > 0 && `. Pasaron por el ${Math.round((lines[0]! / lines[1]!) * 100)} % de las líneas y por ${num(r.functions!.executed)} de ${num(r.functions!.total)} funciones`}.</p>
    <p className="muted">{r.executed_at}, {num(r.seconds)} s, Python {r.python}{r.folder && <>, en <code>{r.folder}</code></>}.</p>
    {r.timed_out && <p className="banner">Se alcanzó el tiempo máximo: el resultado es parcial.</p>}
    {r.killed > 0 && <p className="banner">Un proceso superó el límite de memoria y se detuvo.</p>}
    {!!r.lost?.length && <p className="banner">La traza se recortó por tamaño: {r.lost.join(", ")}.</p>}
    {r.left_out.length > 0 && r.exit_code !== 0 && <p className="banner">Por seguridad no se copiaron {plural(r.left_out.length, "archivo", "archivos")} ({r.left_out.slice(0, 3).join(", ")}). Una prueba que los necesite fallará aquí aunque el código esté bien.</p>}
    {!!r.errors?.length && <details className="group" open><summary>{plural(r.errors.length, "archivo no se pudo cargar", "archivos no se pudieron cargar")}</summary>{r.errors.map((e) => <div key={e.path}><b>{e.path}</b><pre>{e.detail}</pre></div>)}</details>}
    <div className="filters"><Tabs<Tab> label="Resultado de la ejecución" value={tab} onChange={setTab} items={tabs} />{again && <button onClick={again}>Ejecutar de nuevo</button>}</div>
    {tab === "pruebas" && <TestList r={r} />}
    {tab === "cobertura" && <Coverage r={r} />}
    {tab === "contraste" && <Contrast c={r.comparison!} />}
    {tab === "salida" && <><Checks items={r.isolation} />
      <p><code>{r.command}</code></p>
      {r.installed.length > 0 && <details><summary>{plural(r.installed.length, "paquete instalado", "paquetes instalados")}</summary><p className="muted">{r.installed.join(", ")}</p></details>}
      {r.left_out.length > 0 && <p className="muted">No se copiaron: {r.left_out.join(", ")}.</p>}
      <pre className="output">{r.output || "El programa no escribió nada."}</pre></>}
  </>;
}

function TestList({ r }: { r: ExecutionResult }) {
  const [shown, setShown] = useState(100);
  return <><ul className="rows">{r.tests!.slice(0, shown).map((t) => <li key={t.id} className={BAD.has(t.outcome) ? "bad" : ""}>
    <span>{t.detail ? <details open={BAD.has(t.outcome) && r.tests!.length < 20}><summary>{t.id}</summary><pre>{t.detail}</pre></details> : t.id}</span>
    <span className="end"><span className="kind">{ONE[t.outcome] ?? OUTCOME[t.outcome]}</span><span className="muted">{t.seconds.toFixed(2)} s</span>{t.path && <EvidenceLink e={{ path: t.path, line: t.line }} />}</span></li>)}</ul>
    {r.tests!.length > shown && <button onClick={() => setShown(shown + 200)}>Mostrar más</button>}
    {r.tests_total! > r.tests!.length && <p className="muted">Se guardan las primeras {num(r.tests!.length)}: antes las fallidas, después las más lentas.</p>}</>;
}

function Coverage({ r }: { r: ExecutionResult }) {
  const nav = useNav();
  return <><p className="muted">Líneas que se ejecutaron al menos una vez, incluidas las que corren al importar. Los subprocesos no se miden.</p>
    <div className="table"><table><thead><tr><th>Archivo</th><th>Líneas</th><th>Ejecutado</th><th>Sin ejecutar</th></tr></thead><tbody>
      {r.coverage!.map((c) => <tr key={c.path}><td><button className="sym" onClick={() => nav.inspect(`file:${c.path}`)}>{c.path}</button></td><td>{num(c.lines)}</td><td>{Math.floor((c.hit / c.lines) * 100)} %</td>
        <td className="spans">{c.missing.slice(0, 8).map(([a, b]) => <button key={a} className="evidence" onClick={() => nav.open(c.path, a, b)}>{a === b ? a : `${a}-${b}`}</button>)}{c.missing.length > 8 && <span className="muted"> y {num(c.missing.length - 8)} tramos más</span>}</td></tr>)}
    </tbody></table></div></>;
}

function Contrast({ c }: { c: NonNullable<ExecutionResult["comparison"]> }) {
  const nav = useNav();
  const list = (items: (Omit<SeenCall, "count" | "why"> & Partial<SeenCall>)[]) => <ul className="rows">{items.map((i) => <li key={i.src.id + i.dst.id}>
    <span><button className="sym" onClick={() => nav.inspect(i.src.id)}>{i.src.label}</button> → <button className="sym" onClick={() => nav.inspect(i.dst.id)}>{i.dst.label}</button></span>
    <span className="end">{i.why && <span className="muted">{i.why}{i.count! > 1 && `, ${num(i.count)} veces`}</span>}<EvidenceLink e={{ path: i.path, line: i.line || 1 }} /></span></li>)}</ul>;
  return <>
    <ul className="claims">
      <li className="claim"><Mark kind="dynamic" /><p>{num(c.confirmed)} de las {num(c.static)} llamadas que dedujo el análisis ocurrieron tal cual{c.override > 0 && `, y ${num(c.override)} acabaron en la versión de una subclase`}.</p></li>
      {c.indirect > 0 && <li className="claim"><Mark kind="dynamic" /><p>{num(c.indirect)} llegaron a su destino a través de otro código, como un decorador.</p></li>}
      <li className="claim"><Mark kind="unknown" /><p>{num(c.not_executed)} están en líneas que las pruebas no ejecutaron{c.opaque > 0 && `, y ${num(c.opaque)} crean clases sin constructor propio que observar`}.</p></li>
      <li className="claim"><Mark kind="hypothesis" /><p>{num(c.unseen)} están en líneas ejecutadas, pero su destino no llegó a correr. Puede ser una condición que se cortó antes o un error del análisis.</p></li>
      <li className="claim"><Mark kind="dynamic" /><p>{num(c.new)} relaciones solo se vieron al ejecutar.</p></li>
    </ul>
    {c.unseen > 0 && <details className="group"><summary>Deducidas y no vistas <span className="muted">{num(c.unseen)}</span></summary>{list(c.unseen_items)}</details>}
    {c.new > 0 && <details className="group" open><summary>Vistas solo al ejecutar <span className="muted">{num(c.new)}</span></summary>
      <p className="muted">{Object.entries(c.new_reasons).map(([k, n]) => `${k}: ${num(n)}`).join(" · ")}</p>{list(c.new_items)}</details>}
  </>;
}
