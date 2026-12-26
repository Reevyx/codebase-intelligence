import { useState } from "react";
import type { Piece } from "../api";
import type { ProfileProps } from "../App";
import { Icon } from "../icons";
import { useNav } from "../nav";
import { usePicks } from "../picks";
import { Empty, EvidenceLink, KIND, num, plural } from "../ui";
import { coloring } from "./Overview";

export function Pieces({ profile: q }: ProfileProps) {
  const nav = useNav();
  const picks = usePicks();
  const [filter, setFilter] = useState("");
  const paint = coloring(q.pieces);
  if (!q.pieces.length) return <div className="page"><h1>Piezas</h1><Empty title="No hay código que separar en piezas"><p>{q.kind === "installed" ? "El código de este juego va compilado y no se abre." : "Este proyecto no tiene archivos de código reconocidos."}</p></Empty></div>;
  const low = filter.toLowerCase();
  const shown = q.pieces.filter((p) => `${p.title} ${p.folder} ${p.hint} ${p.files.map((f) => f.path).join(" ")}`.toLowerCase().includes(low));
  const current = q.pieces.find((p) => p.id === nav.params.pieza) ?? shown[0];
  return (
    <div className="page master">
      <div className="page-head"><h1>Piezas</h1><input type="search" aria-label="Filtrar piezas" placeholder="Filtrar" value={filter} onChange={(e) => setFilter(e.target.value)} /></div>
      <p className="muted">Marca las que quieras replicar juntas.</p>
      <div className="split">
        <ul className="pieces" aria-label="Lista de piezas">
          {shown.map((p) => <li key={p.id} style={{ "--c": paint.of(p) } as React.CSSProperties}>
            <input type="checkbox" aria-label={`Elegir ${p.title} para replicar`} checked={picks.has(p.id)} onChange={() => picks.toggle(p.id)} />
            <button aria-current={p === current ? "true" : undefined} onClick={() => nav.set({ pieza: p.id })}><b>{p.title}</b><small>{p.hint || p.folder}</small></button>
          </li>)}
          {shown.length === 0 && <li className="muted pad">Ninguna coincide.</li>}
        </ul>
        {current && <Detail key={current.id} p={current} all={q.pieces} />}
      </div>
    </div>
  );
}

function Detail({ p, all }: { p: Piece; all: Piece[] }) {
  const nav = useNav();
  const picks = usePicks();
  const links = (ids: string[]) => <div className="chips">{ids.map((id) => all.find((x) => x.id === id)).filter((x) => !!x).map((x) => <button key={x.id} className="chip" onClick={() => nav.set({ pieza: x.id })}>{x.title}</button>)}</div>;
  return (
    <article className="detail">
      <h2>{p.title}</h2>
      <p className="lead">{p.about || p.hint || "El código no describe para qué sirve."}{p.about_from && <> <EvidenceLink e={p.about_from} /></>}</p>
      <p className="muted">{plural(p.files.length, "archivo", "archivos")} · {num(p.loc)} líneas · <code>{p.folder}</code></p>
      <div className="actions"><button className="primary" onClick={() => { picks.only([p.id]); nav.go("replicar"); }}><Icon name="replicar" />Replicar esta pieza</button>
        <button onClick={() => picks.toggle(p.id)}>{picks.has(p.id) ? "Quitar de la selección" : "Añadir a la selección"}</button></div>
      {(p.uses.length > 0 || p.used_by.length > 0) && <div className="relation">
        {p.used_by.length > 0 && <div><h3>La usan</h3>{links(p.used_by)}</div>}{p.uses.length > 0 && <div><h3>Necesita</h3>{links(p.uses)}</div>}</div>}
      {p.scenes.length > 0 && <><h3>Aparece en las escenas</h3><div className="chips">{p.scenes.map((s) => <button key={s} className="chip" onClick={() => nav.go("juego", { escena: s })}>{s}</button>)}</div></>}
      {p.routes.length > 0 && <><h3>Direcciones que atiende</h3><ul className="rows">{p.routes.map((r, i) => <li key={i}><b className="verb">{r.method}</b><code>{r.path}</code></li>)}</ul></>}
      {p.main.length > 0 && <><h3>Lo más importante</h3><ul className="rows">{p.main.map((s) => <li key={s.id}><button className="sym" onClick={() => nav.inspect(s.id)}>{s.name}</button><span className="muted">{s.doc || `${KIND[s.kind]} en ${s.path.split("/").pop()}`}</span></li>)}</ul></>}
      <details className="why" open={p.files.length <= 6}><summary>Archivos</summary><ul className="rows">{p.files.map((f) => <li key={f.path}><button className="sym" onClick={() => nav.open(f.path)}>{f.path}</button><span className="end muted">{plural(f.loc, "línea", "líneas")}</span></li>)}</ul></details>
    </article>
  );
}
