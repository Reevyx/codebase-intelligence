import { useEffect, useMemo, useRef, useState } from "react";
import { type Explained, type ExplainedFunction, type FileContent, type Notes, type Piece, query, useApi } from "../api";
import type { ProfileProps } from "../App";
import { CodeView } from "../CodeView";
import { Icon } from "../icons";
import { useSeen } from "../memory";
import { useNav } from "../nav";
import { usePicks } from "../picks";
import { byRole, RoleIcon, roleOf, roleText } from "../roles";
import { Empty, EvidenceLink, Failure, Loading, num, plural, Rich } from "../ui";
import { isGame } from "./Overview";

const fileName = (path: string) => path.split("/").pop()!;
interface Mark { line: number; end: number }

/** Lector: a la izquierda las partes, en el centro para qué sirve cada cosa y a la derecha su código. */
export function Pieces({ profile: q, notes, base, run, project }: ProfileProps) {
  const nav = useNav();
  const [filter, setFilter] = useState("");
  const total = q.pieces.reduce((n, p) => n + p.files.length, 0);
  const seen = useSeen(project, total);
  const opened = nav.params.archivo ?? "";
  useEffect(() => { if (opened && q.pieces.some((p) => p.files.some((f) => f.path === opened))) seen.mark(opened); });
  const count = q.pieces.reduce((n, p) => n + p.files.filter((f) => seen.paths.has(f.path)).length, 0);
  if (!q.pieces.length) return <div className="page"><h1>Código explicado</h1><Empty title="No hay código que explicar"><p>{q.kind === "installed" ? "El código de este juego va compilado y no se abre." : "Este proyecto no tiene archivos de código reconocidos."}</p></Empty></div>;
  const file = opened;
  const current = q.pieces.find((p) => p.files.some((f) => f.path === file)) ?? q.pieces.find((p) => p.id === nav.params.pieza) ?? byRole(q.pieces)[0]![1][0]!;
  const low = filter.trim().toLowerCase();
  const hits = (p: Piece) => (!low || p.title.toLowerCase().includes(low) ? p.files : p.files.filter((f) => f.path.toLowerCase().includes(low)));
  const open = (p: Piece, path = "") => nav.set({ pieza: p.id, archivo: path });
  const groups = byRole(q.pieces).map(([role, ps]) => [role, ps.filter((p) => hits(p).length > 0)] as const).filter(([, ps]) => ps.length);
  return (
    <div className="reader">
      <nav className="outline" aria-label="Partes del proyecto">
        <h1>Código explicado</h1>
        {count > 0 && <p className="muted read">Has leído {count} de {plural(total, "archivo", "archivos")}</p>}
        <input type="search" aria-label="Filtrar partes y archivos" placeholder="Filtrar" value={filter} onChange={(e) => setFilter(e.target.value)} />
        {groups.map(([role, ps]) => <section key={role}><h2 style={{ "--c": `var(--r-${role})` } as React.CSSProperties}>{roleText(role, isGame(q))[0]}</h2>
          <ul>{ps.map((p) => <li key={p.id}>
            <button className="outline-part" aria-expanded={p === current || !!low} aria-current={p === current && !file ? "true" : undefined} onClick={() => open(p)}>{p.title}</button>
            {(p === current || !!low) && <ul>{hits(p).map((f) => <li key={f.path}><button aria-current={f.path === file ? "true" : undefined} title={f.path} onClick={() => open(p, f.path)}>{fileName(f.path)}{seen.paths.has(f.path) && f.path !== file && <><Icon name="hecho" size={14} /><span className="sr-only"> (leído)</span></>}</button></li>)}</ul>}
          </li>)}</ul></section>)}
        {groups.length === 0 && <p className="muted">Ninguna coincide.</p>}
      </nav>
      {file ? <FileReader key={file} {...{ base, run, path: file }} piece={current} onUp={() => open(current)} /> : <PieceDetail key={current.id} p={current} q={q} notes={notes} onFile={(path) => open(current, path)} />}
    </div>
  );
}

function PieceDetail({ p, q, notes, onFile }: { p: Piece; q: ProfileProps["profile"]; notes?: Notes; onFile: (path: string) => void }) {
  const nav = useNav();
  const picks = usePicks();
  const host = useRef<HTMLElement>(null);
  useEffect(() => { if (host.current) host.current.scrollTop = 0; }, []);
  const links = (ids: string[]) => <div className="chips">{ids.map((id) => q.pieces.find((x) => x.id === id)).filter((x) => !!x).map((x) => <button key={x.id} className="chip" onClick={() => nav.set({ pieza: x.id, archivo: "" })}><i className="dot" style={{ background: `var(--r-${roleOf(x)})` }} />{x.title}</button>)}</div>;
  return (
    <article className="detail" ref={host}>
      <header className="detail-head"><RoleIcon role={roleOf(p)} size={24} /><div><h2>{p.title}</h2><p className="muted">{roleText(roleOf(p), isGame(q))[0]}, {plural(p.files.length, "archivo", "archivos")}, {num(p.loc)} líneas en <code>{p.folder}</code></p></div></header>
      {(p.about || p.hint) && <p className="lead">{p.about ? <Rich text={p.about} /> : `${p.hint}.`}{p.about_from && <> <EvidenceLink e={p.about_from} /></>}</p>}
      <h3>Qué hace cada archivo</h3>
      <ul className="filelist">{p.files.map((f) => { const n = notes?.files[f.path]; return <li key={f.path}><button onClick={() => onFile(f.path)}><code>{fileName(f.path)}</code>
        <span>{!notes ? "Leyendo…" : <Rich text={n?.what || "Sin descripción; ábrelo para ver su código."} />}</span><small>{n?.functions_total ? plural(n.functions_total, "función", "funciones") : plural(f.loc, "línea", "líneas")}</small></button></li>; })}</ul>
      {(p.uses.length > 0 || p.used_by.length > 0 || p.scenes.length > 0) && <div className="relation">
        {p.uses.length > 0 && <div><h3>Necesita a</h3>{links(p.uses)}</div>}{p.used_by.length > 0 && <div><h3>La necesitan</h3>{links(p.used_by)}</div>}
        {p.scenes.length > 0 && <div><h3>Aparece en las escenas</h3><div className="chips">{p.scenes.map((s) => <button key={s} className="chip" onClick={() => nav.go("juego", { escena: s })}>{s}</button>)}</div></div>}</div>}
      {p.routes.length > 0 && <><h3>Direcciones que atiende</h3><ul className="rows">{p.routes.map((r, i) => <li key={i}><b className="verb">{r.method}</b><code>{r.path}</code></li>)}</ul></>}
      <div className="actions"><button onClick={() => { picks.only([p.id]); nav.go("replicar"); }}><Icon name="replicar" />Replicar esta parte</button>
        <button className="quiet" onClick={() => picks.toggle(p.id)}>{picks.has(p.id) ? "Quitar de la selección" : "Añadir a la selección"}</button></div>
    </article>
  );
}

function FileReader({ base, run, path, piece, onUp }: { base: string; run: number; path: string; piece: Piece; onUp: () => void }) {
  const nav = useNav();
  const state = useApi<Explained>(`${base}/explain?${query({ run, path })}`);
  const content = useApi<FileContent>(`${base}/file?${query({ run, path })}`);
  const [mark, setMark] = useState<Mark>({ line: 1, end: 0 });
  const d = state.data;
  const wanted = nav.params.funcion;
  const chosen = useMemo(() => d?.functions.find((f) => f.id === wanted), [d, wanted]);
  useEffect(() => { if (chosen) setMark({ line: chosen.line, end: chosen.end_line }); }, [chosen]);
  const side = useRef<HTMLElement>(null);
  /** Marca unas líneas a petición de quien lee. En pantallas estrechas, el código está más abajo: se baja hasta él. */
  const show = (line: number, end: number) => { setMark({ line, end }); side.current?.scrollIntoView({ block: "nearest" }); };
  const pick = (f: ExplainedFunction) => { nav.set({ funcion: f.id }); show(f.line, f.end_line); };
  /** Salta a otra función: si es de este archivo, se resalta; si no, se abre el suyo. */
  const jump = (id: string) => {
    const here = d?.functions.find((f) => f.id === id);
    if (here) { pick(here); document.getElementById(`f-${here.line}`)?.scrollIntoView({ block: "nearest" }); }
    else if (id.startsWith("sym:") || id.startsWith("file:")) nav.set({ archivo: id.replace(/^\w+:/, "").split("::")[0]!, funcion: id });
  };
  const scenes = d ? [...new Set(d.placed.map((x) => x.scene))] : [];
  return <>
    <article className="explain">
      <button className="crumb" onClick={onUp}><i className="dot" style={{ background: `var(--r-${roleOf(piece)})` }} />{piece.title}</button>
      <h2>{fileName(path)}</h2>
      {state.error ? <Failure text={state.error} retry={state.reload} /> : !d ? <Loading what="Leyendo el código" /> : <>
        <p className="lead">{d.what ? <Rich text={d.what} /> : "No se reconoce nada que resumir. Mira el código."}</p>
        <p className="source">{d.written ? "Lo dejó escrito quien hizo el código." : d.what && "Deducido de lo que hace el código."}</p>
        {d.placed.length > 0 && <section><h3>Quién lo lleva</h3><div className="chips">{scenes.slice(0, 8).map((s) => <button key={s} className="chip" onClick={() => nav.go("juego", { escena: s })}>{[...new Set(d.placed.filter((x) => x.scene === s).map((x) => x.object))].slice(0, 3).join(", ")} <small>en {s}</small></button>)}</div></section>}
        {d.values.length > 0 && <details className="settings" open={d.values.length <= 6}><summary>Valores que puedes ajustar ({d.values.length})</summary><ul>{d.values.map((v) => <li key={v.line}><button onClick={() => show(v.line, v.line)}><code>{v.name}</code><span>{v.edited ? `${v.edited.value} en ${v.edited.object}` : v.value || "se elige en el editor"}</span></button></li>)}</ul></details>}
        {d.functions.length > 0 && <section><h3>Qué hace cada función</h3>
          <ol className="functions">{d.functions.map((f) => <Fn key={f.id} f={f} on={mark.line === f.line && mark.end === f.end_line} mark={mark} onPick={() => pick(f)} onLine={(line) => show(line, line)} onJump={jump} />)}</ol></section>}
      </>}
    </article>
    <section className="code-side" ref={side} aria-label={`Código de ${fileName(path)}`}>
      <div className="code-head"><code title={path}>{path}</code>{d && <span>{plural(content.data?.loc ?? piece.files.find((f) => f.path === path)?.loc ?? 0, "línea", "líneas")}</span>}</div>
      {content.error ? <Failure text={content.error} /> : !content.data ? <Loading what="Abriendo el código" /> : content.data.text === null ? <p className="muted pad">{content.data.notice}</p> : <CodeView text={content.data.text} language={content.data.language} line={mark.line} end={mark.end} />}
    </section>
  </>;
}

function Fn({ f, on, mark, onPick, onLine, onJump }: { f: ExplainedFunction; on: boolean; mark: Mark; onPick: () => void; onLine: (line: number) => void; onJump: (id: string) => void }) {
  const groups: { when: string; steps: ExplainedFunction["does"] }[] = [];
  for (const s of f.does) { const last = groups.at(-1); if (last && last.when === s.if) last.steps.push(s); else groups.push({ when: s.if, steps: [s] }); }
  return (
    <li id={`f-${f.line}`} className={on ? "on" : ""}>
      <button className="fn" onClick={onPick} aria-pressed={on} title="Ver en el código"><code>{f.name}</code>{f.owner && f.owner !== f.name && <small>{f.owner}</small>}</button>
      {f.doc && <p><Rich text={f.doc} /></p>}
      <p className="when"><Icon name="reloj" size={15} /><span>{f.when ? <Rich text={f.when} /> : <>Cuando la usa {f.callers.map((c, i) => <span key={c.id}>{i > 0 && (i === f.callers.length - 1 ? " o " : ", ")}<button className="ref" onClick={() => onJump(c.id)}>{c.name}</button></span>)}</>}</span></p>
      {groups.map((g, i) => <div key={i} className={g.when ? "cond" : undefined}>{g.when && <p><Rich text={`${g.when[0]!.toUpperCase()}${g.when.slice(1)}:`} /></p>}
        <ul className="steps">{g.steps.map((s) => <li key={`${s.line}-${s.text}`} className={mark.line === s.line && mark.end === s.line ? "here" : ""}><button onClick={() => onLine(s.line)} title={`Ver la línea ${s.line}`}><Rich text={s.text} /></button>{s.to && <button className="go" aria-label={`Ir a ${s.text.match(/`([^`]+)`/)?.[1] ?? "la función"}`} title="Ir a esa función" onClick={() => onJump(s.to!)}><Icon name="ir" size={14} /></button>}</li>)}</ul></div>)}
      {f.more > 0 && <p className="muted">Y {f.more} pasos más en el código.</p>}
      {!f.does.length && <p className="muted">{f.empty ? "Está vacía: no hace nada." : "No hay pasos que resumir; mira su código."}</p>}
    </li>
  );
}
