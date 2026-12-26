import { useMemo, useState } from "react";
import type { Piece } from "../api";
import type { ProfileProps } from "../App";
import { useNav } from "../nav";
import { byRole, RoleIcon, roleColor, roleOf, roleText } from "../roles";
import { Empty, plural } from "../ui";
import { isGame } from "./Overview";

const W = 204, H = 62;

/** Coloca las partes en columnas: quien necesita algo queda a la izquierda de lo que necesita. */
export function place(pieces: Piece[]) {
  const by = new Map(pieces.map((p) => [p.id, p]));
  const edges = pieces.flatMap((p) => p.uses.filter((u) => by.has(u)).map((u) => [p.id, u] as const));
  const joined = new Set(edges.flat());
  const level = new Map<string, number>();
  const visit = (id: string, trail: Set<string>): number => {  // distancia hasta la parte de la que nadie más depende hacia abajo
    if (level.has(id)) return level.get(id)!;
    trail.add(id);
    const next = by.get(id)!.uses.filter((u) => by.has(u) && !trail.has(u)).map((u) => visit(u, trail) + 1);
    trail.delete(id);
    const n = Math.max(0, ...next);
    level.set(id, n);
    return n;
  };
  for (const id of joined) visit(id, new Set());
  const top = Math.max(0, ...level.values());
  const columns: string[][] = Array.from({ length: top + 1 }, () => []);
  for (const p of pieces) if (joined.has(p.id)) columns[top - level.get(p.id)!]!.push(p.id);
  const row = new Map<string, number>();
  columns.forEach((c, x) => {  // cada parte, a la altura media de las que la señalan
    if (x) { const pull = (id: string) => { const from = edges.filter(([, b]) => b === id).map(([a]) => row.get(a)).filter((n) => n !== undefined); return from.length ? from.reduce((n, m) => n + m, 0) / from.length : 0.5; }; c.sort((a, b) => pull(a) - pull(b)); }
    c.forEach((id, i) => row.set(id, (i + 0.5) / c.length));
  });
  const tall = Math.max(1, ...columns.map((c) => c.length));
  const down = columns.length > 4 && tall < 6;  // muchos niveles: de arriba abajo, que a lo ancho no cabe
  const [size, gap, side, space] = down ? [H, 50, W, 24] : [W, 68, H, 18];
  const along = columns.length * (size + gap) - gap, across = tall * (side + space) - space;
  const at = new Map<string, { x: number; y: number }>();
  columns.forEach((c, n) => c.forEach((id, i) => {
    const a = n * (size + gap), b = i * (side + space) + ((tall - c.length) * (side + space)) / 2;
    at.set(id, down ? { x: b, y: a } : { x: a, y: b });
  }));
  const depth = (id: string) => top - level.get(id)!;
  const onward = (id: string) => by.get(id)!.uses.filter((u) => by.has(u) && depth(u) > depth(id));
  const reach = new Map<string, Set<string>>();
  const below = (id: string): Set<string> => {
    if (!reach.has(id)) reach.set(id, new Set(onward(id).flatMap((u) => [u, ...below(u)])));
    return reach.get(id)!;
  };
  /** Relaciones que ya se deducen de otras: si A usa B y B usa C, la flecha de A a C solo estorba. */
  const implied = new Set(edges.filter(([a, b]) => onward(a).some((u) => u !== b && below(u).has(b))).map(([a, b]) => `${a}\n${b}`));
  return { at, edges, implied, down, width: down ? across : along, height: down ? along : across, alone: pieces.filter((p) => !joined.has(p.id)) };
}

/** Qué parte necesita a cuál. */
export function PieceMap({ profile: q }: ProfileProps) {
  const nav = useNav();
  const map = useMemo(() => place(q.pieces), [q]);
  const [near, setNear] = useState("");
  const step = map.down ? H + 50 : W + 68;
  const line = (a: string, b: string) => {
    const flip = (q: { x: number; y: number }) => (map.down ? { m: q.y, c: q.x + W / 2 } : { m: q.x, c: q.y + H / 2 });
    const size = map.down ? H : W, side = (map.down ? W : H) / 2, all = map.down ? map.width : map.height;
    const p = flip(map.at.get(a)!), t = flip(map.at.get(b)!), pt = (m: number, c: number) => (map.down ? `${c} ${m}` : `${m} ${c}`);
    if (Math.abs(t.m - p.m) > step * 1.5 || t.m === p.m) {  // salta niveles: rodea por fuera en vez de pasar por detrás de otras cajas
      const low = p.c + t.c < all, edge = low ? -side : side, out = low ? -52 : all + 52, from = p.m + size / 2, to = t.m + size / 2, d = (to - from) / 4;
      return `M${pt(from, p.c + edge)}C${pt(from + d, out)} ${pt(to - d, out)} ${pt(to, t.c + edge)}`;
    }
    const back = t.m < p.m, from = back ? p.m : p.m + size, to = back ? t.m + size : t.m, bend = (to - from) / 2;
    return `M${pt(from, p.c)}C${pt(from + bend, p.c)} ${pt(to - bend, t.c)} ${pt(to, t.c)}`;
  };
  const shown = map.edges.filter(([a, b]) => a === near || b === near || !map.implied.has(`${a}\n${b}`));
  const open = (id: string) => nav.go("piezas", { pieza: id, archivo: "" });
  const linked = (id: string) => !near || id === near || map.edges.some(([a, b]) => (a === near && b === id) || (b === near && a === id));
  return (
    <div className="page">
      <div className="page-head"><h1>Mapa</h1><div className="legend">{byRole(q.pieces).map(([r]) => <span key={r}><i className="dot" style={{ background: roleColor(r) }} />{roleText(r, isGame(q))[0]}</span>)}</div></div>
      <p className="muted">Cada flecha va de una parte a otra que necesita para funcionar. Pulsa una para leerla.{map.implied.size > 0 && " Las que se deducen de otras aparecen al señalar la parte."}</p>
      {map.at.size ? <div className="map" tabIndex={0} role="group" aria-label={`Mapa de ${map.at.size} partes y ${map.edges.length} relaciones`}><div style={{ width: map.width, height: map.height }}>
        <svg width={map.width} height={map.height} aria-hidden="true"><defs><marker id="punta" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z" fill="context-stroke" /></marker></defs>
          {shown.map(([a, b]) => <path key={`${a}\n${b}`} className={near && (a === near || b === near) ? "near" : near ? "far" : ""} d={line(a, b)} markerEnd="url(#punta)" />)}</svg>
        {q.pieces.filter((p) => map.at.has(p.id)).map((p) => <button key={p.id} className={`box${linked(p.id) ? "" : " far"}`} style={{ left: map.at.get(p.id)!.x, top: map.at.get(p.id)!.y, width: W, height: H }} onClick={() => open(p.id)}
          onMouseEnter={() => setNear(p.id)} onMouseLeave={() => setNear("")} onFocus={() => setNear(p.id)} onBlur={() => setNear("")}><RoleIcon role={roleOf(p)} size={16} /><span><b>{p.title}</b><small>{plural(p.files.length, "archivo", "archivos")}</small></span></button>)}
      </div></div>
        : <Empty title="No se encontraron relaciones entre las partes"><p>En los juegos, muchas uniones se hacen en las escenas y no en el código.</p></Empty>}
      {map.alone.length > 0 && <section className="alone"><h2>Sin relación conocida con las demás</h2><div className="chips">{map.alone.map((p) => <button key={p.id} className="chip" onClick={() => open(p.id)}><i className="dot" style={{ background: roleColor(roleOf(p)) }} />{p.title}</button>)}</div></section>}
    </div>
  );
}
