import { useMemo, useState } from "react";
import type { GameObject, Notes, Scene } from "../api";
import type { ProfileProps } from "../App";
import { useNav } from "../nav";
import { usePicks } from "../picks";
import { Empty, EvidenceLink, num, plural, Rich, Tabs } from "../ui";
import { Keys } from "./Overview";

type Tab = "escenas" | "controles" | "recursos" | "ajustes";
const COLORS = ["--g0", "--g1", "--g2", "--g3", "--g4", "--g5", "--g6"];

export function Game({ profile: q, notes }: ProfileProps) {
  const nav = useNav();
  const settings = q.tags.length + q.layers.length + q.autoloads.length + q.packages.length + q.resources.length + q.middleware.length;
  const items = ([["escenas", `Escenas (${q.scenes.length})`, q.scenes.length], ["controles", `Controles (${q.inputs.length})`, q.inputs.length], ["recursos", "Recursos", q.assets.length], ["ajustes", "Ajustes y datos", settings]] as [Tab, string, number][]).filter(([, , n]) => n > 0);
  const [chosen, setTab] = useState<Tab | null>(null);
  const tab = chosen ?? items[0]?.[0];
  return (
    <div className="page">
      <div className="page-head"><h1>Escenas y objetos</h1><p className="muted">{q.engine ? `${q.engine.name} ${q.engine.version}`.trim() : q.label}{q.dimension && `, ${q.dimension}`}</p></div>
      {items.length === 0 ? <Empty title="No hay escenas, controles ni recursos legibles" /> : <Tabs<Tab> label="Parte del juego" value={tab!} onChange={setTab} items={items.map(([id, name]) => [id, name])} />}
      {tab === "escenas" && <Scenes scenes={q.scenes} wanted={nav.params.escena} notes={notes} />}
      {tab === "controles" && <div className="narrow"><Keys inputs={q.inputs} /></div>}
      {tab === "recursos" && <Assets assets={q.assets} />}
      {tab === "ajustes" && <div className="columns">
        {q.middleware.length > 0 && <section className="block"><h2>Tecnología incluida</h2><ul className="rows">{q.middleware.map((m) => <li key={m.name}><b>{m.name}</b><span className="muted">{m.purpose}</span></li>)}</ul></section>}
        {q.autoloads.length > 0 && <section className="block"><h2>Siempre activos</h2><ul className="rows">{q.autoloads.map((a) => <li key={a.name}><b>{a.name}</b><button className="sym" onClick={() => nav.open(a.path)}>{a.path}</button></li>)}</ul></section>}
        {q.layers.length > 0 && <section className="block"><h2>Capas</h2><div className="chips">{q.layers.map((l, i) => <span key={i} className="chip">{l}</span>)}</div></section>}
        {q.tags.length > 0 && <section className="block"><h2>Etiquetas</h2><div className="chips">{q.tags.map((l) => <span key={l} className="chip">{l}</span>)}</div></section>}
        {q.packages.length > 0 && <section className="block"><h2>Paquetes del motor</h2><ul className="rows">{q.packages.map((p) => <li key={p.name}><code>{p.name}</code><span className="end muted">{p.version}</span></li>)}</ul></section>}
        {q.resources.length > 0 && <section className="block"><h2>Datos configurados</h2>{q.resources.slice(0, 60).map((r) => <details key={r.path} className="object"><summary>{r.name} <small>{r.script.split("/").pop()}</small></summary><Values values={r.values} /></details>)}</section>}
      </div>}
    </div>
  );
}

const Values = ({ values }: { values: Record<string, string> }) => <dl className="values">{Object.entries(values).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}</dl>;

function Scenes({ scenes, wanted, notes }: { scenes: Scene[]; wanted?: string; notes?: Notes }) {
  const nav = useNav();
  const picks = usePicks();
  const [path, setPath] = useState(() => scenes.find((s) => s.name === wanted)?.path ?? scenes[0]?.path);
  const s = scenes.find((x) => x.path === path);
  return (
    <div className="split">
      <ul className="pieces" aria-label="Lista de escenas">{scenes.map((x) => <li key={x.path}>
        <input type="checkbox" aria-label={`Elegir ${x.name} para replicar`} checked={picks.has(`scene:${x.path}`)} onChange={() => picks.toggle(`scene:${x.path}`)} />
        <button aria-current={x.path === path ? "true" : undefined} onClick={() => setPath(x.path)}><b>{x.name}</b><small>{x.main ? "la primera que se abre, " : x.prefab ? "prefabricado, " : ""}{plural(x.total, "objeto", "objetos")}</small></button></li>)}</ul>
      {s && <article className="detail" key={s.path}><h2>{s.name}</h2><p className="muted"><EvidenceLink e={{ path: s.path, line: 1 }} /></p>
        <Objects scene={s} notes={notes} />
        {!!s.signals?.length && <><h3>Qué provoca qué</h3><ul className="rows">{s.signals.map((x, i) => <li key={i}><span>Cuando <b>{x.from}</b> emite <code>{x.signal}</code>, <b>{x.to === "." ? "la escena" : x.to}</b> ejecuta <code>{x.method}</code></span></li>)}</ul></>}
        {s.objects.length > 0 && <div className="actions"><button onClick={() => { picks.only([`scene:${s.path}`]); nav.go("replicar"); }}>Replicar esta escena</button></div>}
      </article>}
    </div>
  );
}

function Objects({ scene, notes }: { scene: Scene; notes?: Notes }) {
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(60);
  const withCode = scene.objects.filter((o) => o.scripts.length).length;
  const [only, setOnly] = useState(false);
  const shown = useMemo(() => scene.objects.filter((o) => (/[\p{L}\p{N}]/u.test(o.name) || o.scripts.length > 0) && (!only || o.scripts.length) && `${o.name} ${o.type ?? ""} ${o.parts.join(" ")} ${o.scripts.join(" ")}`.toLowerCase().includes(filter.toLowerCase())), [scene, only, filter]);
  return <>
    {scene.objects.length > 12 && <div className="filters"><input type="search" aria-label="Filtrar objetos" placeholder="Filtrar objetos" value={filter} onChange={(e) => setFilter(e.target.value)} />
      {withCode > 0 && <label><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Solo con código ({withCode})</label>}</div>}
    <ul>{shown.slice(0, limit).map((o, i) => <Thing key={i} o={o} notes={notes} depth={o.parent && o.parent !== "." && !filter && !only ? o.parent.split("/").length : 0} />)}</ul>
    {shown.length > limit && <button className="link" onClick={() => setLimit(limit + 200)}>Ver más ({num(shown.length - limit)})</button>}
    {scene.total > scene.objects.length && <p className="note">Se detallan {num(scene.objects.length)} de {num(scene.total)} objetos.</p>}
  </>;
}

function Thing({ o, depth, notes }: { o: GameObject; depth: number; notes?: Notes }) {
  const nav = useNav();
  const values = Object.entries(o.values).filter(([, v]) => Object.keys(v).length);
  const kinds = [...new Set([o.type, ...o.parts, o.prefab && `copia de ${o.prefab.split("/").pop()!.replace(/\.\w+$/, "")}`].filter((x): x is string => !!x))];
  return (
    <li style={{ paddingLeft: Math.min(depth, 6) * 16 }}>
      <details className="object"><summary><b>{o.name || "sin nombre"}</b>{kinds.slice(0, 4).map((k) => <span key={k} className="kind">{k}</span>)}{o.scripts.length > 0 && <span className="kind code-kind">{o.scripts.map((p) => p.split("/").pop()).join(", ")}</span>}</summary>
        {o.tag && <p>Etiqueta: {o.tag}</p>}{o.prefab && <p>Copia de <button className="sym" onClick={() => nav.open(o.prefab!)}>{o.prefab}</button></p>}
        {o.scripts.map((p) => <p key={p}><button className="sym" onClick={() => nav.go("piezas", { archivo: p })}>{p.split("/").pop()}</button>{notes?.files[p]?.what && <> <Rich text={notes.files[p].what} /></>}</p>)}
        {values.map(([k, v]) => <Values key={k} values={v} />)}
        {!values.length && !o.scripts.length && !o.prefab && !o.tag && <p className="muted">Sin valores propios.</p>}</details>
    </li>
  );
}

function Assets({ assets }: { assets: ProfileProps["profile"]["assets"] }) {
  const max = Math.max(...assets.map((a) => a.files), 1);
  return <ul className="assets">{assets.map((a, i) => <li key={a.kind}><details><summary><b>{a.kind}</b><span className="bar-track" aria-hidden="true"><i style={{ width: `${Math.max((a.files / max) * 100, 1)}%`, background: `var(${COLORS[i % COLORS.length]})` }} /></span>
    <span className="end">{plural(a.files, "archivo", "archivos")}, {(a.bytes / 1e6).toLocaleString("es", { maximumFractionDigits: a.bytes < 1e7 ? 1 : 0 })} MB</span></summary>
    <p className="names">{a.names.map((n) => n.split("/").pop()).join(", ")}{a.files > a.names.length && "…"}</p></details></li>)}</ul>;
}
