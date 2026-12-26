import { useEffect, useState } from "react";
import { api, download, message, query, type Replica } from "../api";
import type { ProfileProps } from "../App";
import { Icon } from "../icons";
import { usePicks } from "../picks";
import { Failure, Loading, num, plural, Tabs } from "../ui";

type Detail = "idea" | "estructura" | "exacto";
type Size = "corto" | "normal" | "largo";
const LEVELS: [Detail, string, string][] = [
  ["idea", "La idea", "Hace lo mismo, con el código que la IA prefiera"],
  ["estructura", "La estructura", "Mismos archivos y nombres, con los pasos de cada función"],
  ["exacto", "Exacto", "Incluye los archivos de código completos"],
];
const STACKS = ["Godot 4 con GDScript", "Unity con C#", "Unreal Engine con C++", "Python con Pygame", "Página web con TypeScript", "React y Node", "Python con FastAPI"];

export function Replicate({ base, run, profile: q, project }: ProfileProps) {
  const picks = usePicks();
  const key = `encargo-${project}`;
  const [form, setForm] = useState<{ detail: Detail; stack: string; notes: string; size: Size }>(() => {
    const first = { detail: "estructura" as Detail, stack: "", notes: "", size: "normal" as Size };
    try { return { ...first, ...JSON.parse(sessionStorage.getItem(key) ?? "{}") }; } catch { return first; }
  });
  const set = (x: Partial<typeof form>) => setForm((f) => { const next = { ...f, ...x }; sessionStorage.setItem(key, JSON.stringify(next)); return next; });
  const [choosing, setChoosing] = useState(picks.ids.length > 0);
  const [out, setOut] = useState<Replica>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const installed = q.kind === "installed";
  const targets = choosing ? picks.ids : [];
  const empty = choosing && targets.length === 0;
  const wanted = JSON.stringify({ ...form, targets });
  useEffect(() => {
    if (empty) { setBusy(false); return; }
    const c = new AbortController();
    setBusy(true);
    const t = setTimeout(() => {
      api<Replica>(`${base}/replicate?${query({ run })}`, { body: JSON.parse(wanted), signal: c.signal }).then((r) => { if (!c.signal.aborted) { setOut(r); setError(""); setBusy(false); } }, (e) => { if (!c.signal.aborted) { setError(message(e)); setBusy(false); } });
    }, 350);
    return () => { clearTimeout(t); c.abort(); };
  }, [base, run, wanted, empty]);
  const main = q.scenes.filter((s) => !s.prefab);
  return (
    <div className="page replicate-page">
      <h1>{installed ? "Crear un juego parecido con una IA" : "Replicar con una IA"}</h1>
      <div className="split wide">
        <div className="options">
          {!installed && <fieldset><legend>Qué</legend>
            <Tabs label="Qué replicar" value={choosing ? "piezas" : "todo"} onChange={(v) => setChoosing(v === "piezas")} items={[["todo", "Todo el proyecto"], ["piezas", "Solo algunas partes"]]} />
            {choosing && <div className="choose">{q.pieces.map((p) => <label key={p.id}><input type="checkbox" checked={picks.has(p.id)} onChange={() => picks.toggle(p.id)} />{p.title}<small>{plural(p.files.length, "archivo", "archivos")}</small></label>)}
              {main.length > 0 && <><h3>Escenas</h3>{main.slice(0, 60).map((s) => <label key={s.path}><input type="checkbox" checked={picks.has(`scene:${s.path}`)} onChange={() => picks.toggle(`scene:${s.path}`)} />{s.name}</label>)}</>}</div>}
          </fieldset>}
          {!installed && <fieldset><legend>Cuánto debe parecerse</legend>
            <div className="levels">{LEVELS.map(([id, name, what]) => <label key={id} className={form.detail === id ? "on" : ""}><input type="radio" name="detalle" checked={form.detail === id} onChange={() => set({ detail: id })} /><span><b>{name}</b><small>{what}</small></span></label>)}</div>
          </fieldset>}
          <fieldset><legend><label htmlFor="notas">{installed ? "Cómo es el juego que quieres" : "Qué quieres cambiar"}</label></legend>
            <textarea id="notas" rows={installed ? 7 : 3} maxLength={6000} value={form.notes} onChange={(e) => set({ notes: e.target.value })} placeholder={installed ? "Ej.: vista desde arriba, capturo criaturas y las cuido en una granja, sin violencia, para PC" : "Opcional. Ej.: ambientado en el espacio y con dos jugadores"} /></fieldset>
          <fieldset><legend><label htmlFor="tec">Con qué tecnología</label></legend>
            <input id="tec" list="tecnologias" maxLength={300} value={form.stack} onChange={(e) => set({ stack: e.target.value })} placeholder={installed ? "Ej.: Godot 4 con GDScript" : "La misma del original"} />
            <datalist id="tecnologias">{STACKS.map((s) => <option key={s} value={s} />)}</datalist></fieldset>
          <fieldset><legend>Longitud de cada mensaje</legend>
            <Tabs<Size> label="Longitud de cada mensaje" value={form.size} onChange={(size) => set({ size })} items={[["corto", "Corta"], ["normal", "Normal"], ["largo", "Larga"]]} />
            <p className="note">Si la IA dice que el mensaje es demasiado largo, elige «Corta».</p></fieldset>
        </div>
        <section className={`result${busy && out ? " stale" : ""}`} aria-label="Encargo" aria-busy={busy}>
          {error ? <Failure text={error} /> : empty ? <p className="muted pad">Marca al menos una parte o una escena.</p> : !out ? <Loading what="Preparando el encargo" /> : <Result key={JSON.stringify(out.parts.map((p) => p.tokens))} out={out} name={q.name} />}
        </section>
      </div>
    </div>
  );
}

function Result({ out, name }: { out: Replica; name: string }) {
  const [copied, setCopied] = useState<number[]>([]);
  const [failed, setFailed] = useState(false);
  const n = out.parts.length;
  const next = out.parts.findIndex((_, i) => !copied.includes(i));
  const copy = async (i: number) => { try { await navigator.clipboard.writeText(out.parts[i]!.text); setCopied((c) => [...new Set([...c, i])]); setFailed(false); } catch { setFailed(true); } };
  const all = out.parts.map((p) => p.text).join("\n\n---\n\n");
  return <>
    <h2>{n === 1 ? "Tu encargo está listo" : `Tu encargo está listo en ${n} mensajes`}</h2>
    <p>{n === 1 ? "Cópialo y pégalo en ChatGPT, Claude, Gemini o la IA que uses." : "Pégalos en orden y en la misma conversación. Solo el último le pide que empiece."}</p>
    <div className="actions">
      <button className="primary big" onClick={() => copy(next === -1 ? 0 : next)}><Icon name={next === -1 ? "hecho" : "copiar"} size={20} />{next === -1 ? (n === 1 ? "Copiado" : "Todos copiados") : n === 1 ? "Copiar" : `Copiar el mensaje ${next + 1}`}</button>
      <button className="big" onClick={() => download(`replicar-${name.replace(/[^\p{L}\d.-]+/gu, "_")}.md`, all)}><Icon name="bajar" size={20} />Descargar</button>
    </div>
    {failed && <Failure text="El navegador no dejó copiar. Usa «Descargar» o abre el mensaje y cópialo a mano." />}
    {out.warnings.map((w) => <p key={w} className="banner">{w}</p>)}
    <ol className="messages">{out.parts.map((p, i) => <li key={i} className={copied.includes(i) ? "done" : ""}>
      <details open={n === 1}><summary><span className="n" aria-hidden="true">{copied.includes(i) ? <Icon name="hecho" size={14} /> : i + 1}</span><b>{p.title}</b><small>unas {num(Math.max(100, Math.round((p.tokens * 0.6) / 100) * 100))} palabras</small></summary><pre tabIndex={0}>{p.text}</pre></details>
      {n > 1 && <button onClick={() => copy(i)} aria-label={`Copiar el mensaje ${i + 1}`}>{copied.includes(i) ? "Copiado" : "Copiar"}</button>}</li>)}</ol>
    {out.omitted.length > 0 && <details className="why"><summary>Archivos sin su código ({out.omitted.length})</summary><ul className="rows">{out.omitted.map((o) => <li key={o.path}><code>{o.path}</code><span className="muted">{o.why}</span></li>)}</ul></details>}
  </>;
}
