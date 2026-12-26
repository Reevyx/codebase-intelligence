import { useMemo } from "react";
import type { ProfileProps } from "../App";
import { GraphCanvas } from "../GraphCanvas";
import { useNav } from "../nav";
import { Empty } from "../ui";
import { coloring } from "./Overview";

/** Qué pieza necesita a cuál. */
export function PieceMap({ profile: q }: ProfileProps) {
  const nav = useNav();
  const paint = useMemo(() => coloring(q.pieces), [q]);
  const graph = useMemo(() => {
    const edges = q.pieces.flatMap((p) => p.uses.map((u) => ({ id: `${p.id}\n${u}`, src: p.id, dst: u })));
    const joined = new Set(edges.flatMap((e) => [e.src, e.dst]));
    return { alone: q.pieces.filter((p) => !joined.has(p.id)), edges, nodes: q.pieces.filter((p) => joined.has(p.id)).map((p) => ({ id: p.id, label: p.title, group: "", color: paint.of(p), size: 20 + Math.min(Math.sqrt(p.loc) * 0.7, 44) })) };
  }, [q, paint]);
  return (
    <div className="page graphpage">
      <div className="page-head"><h1>Mapa</h1><div className="legend">{paint.legend.map(([name, c]) => <span key={name}><i className="dot" style={{ background: c }} />{name}</span>)}</div></div>
      <p className="muted">Cada flecha va de una pieza a otra que necesita. Pulsa una pieza para abrirla.</p>
      {graph.nodes.length ? <GraphCanvas nodes={graph.nodes} edges={graph.edges} layout="columnas" label={`Mapa de ${graph.nodes.length} piezas y ${graph.edges.length} relaciones`} onNode={(id) => nav.go("piezas", { pieza: id })} />
        : <Empty title="No se encontraron relaciones entre las piezas"><p>En los juegos, muchas uniones se hacen en las escenas y no en el código.</p></Empty>}
      {graph.alone.length > 0 && <div className="alone"><span className="muted">Sin relación conocida con las demás:</span> <div className="chips">{graph.alone.map((p) => <button key={p.id} className="chip" onClick={() => nav.go("piezas", { pieza: p.id })}>{p.title}</button>)}</div></div>}
    </div>
  );
}
