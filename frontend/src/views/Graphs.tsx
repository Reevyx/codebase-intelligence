import { useMemo, useState } from "react";
import { type Evidence, type GraphData, type Modules, query, useApi } from "../api";
import { GraphCanvas, GROUPS, groupVar } from "../GraphCanvas";
import { useNav } from "../nav";
import { Empty, EvidenceLink, Load, Mark, num, plural, Tabs } from "../ui";
import type { ViewProps } from "../App";

export function Architecture({ base, run }: ViewProps) {
  const nav = useNav();
  const state = useApi<Modules>(`${base}/modules?${query({ run })}`);
  const [pick, setPick] = useState<{ node?: string; edge?: [string, string] }>({});
  const proof = useApi<Evidence[]>(pick.edge ? `${base}/modules/edge?${query({ src: pick.edge[0], dst: pick.edge[1], run })}` : null);
  const graph = useMemo(() => state.data && {
    nodes: state.data.nodes.map((n) => ({ id: n.id, label: n.label, group: n.layer, size: 16 + Math.min(Math.sqrt(n.loc) * 0.7, 44) })),
    edges: state.data.edges.map((e) => ({ id: `${e.src}\n${e.dst}`, src: e.src, dst: e.dst, weight: e.weight })),
  }, [state.data]);
  return (
    <Load state={state}>{(d) => {
      const node = d.nodes.find((n) => n.id === pick.node);
      const layers = GROUPS.filter((g) => d.nodes.some((n) => n.layer === g));
      return (
        <div className="page graphpage">
          <div className="page-head"><h1>Arquitectura</h1><div className="legend">{layers.map((g) => <span key={g}><i className="dot" style={{ background: `var(${groupVar(g)})` }} />{g}</span>)}</div></div>
          <p className="muted">Cada nodo es un directorio; el tamaño indica sus líneas. Las flechas son imports: selecciona una para ver los que la justifican.</p>
          <div className="graph-split">
            {graph && graph.nodes.length ? <GraphCanvas {...graph} layout="capas" label={`Mapa de ${d.nodes.length} módulos y ${d.edges.length} dependencias`} selected={pick.node ?? pick.edge?.join("\n")}
              onNode={(id) => setPick({ node: id })} onEdge={(id) => setPick({ edge: id.split("\n") as [string, string] })} /> : <Empty title="No hay código que representar" />}
            <aside className="graph-side">
              {node && <>
                <h2>{node.label}</h2>
                <p><Mark kind={node.layer_epistemic} /> {node.layer}: {node.layer_reason}.</p>
                <p className="muted">{plural(node.files, "archivo", "archivos")}, {num(node.loc)} líneas, {plural(node.symbols, "símbolo", "símbolos")}.</p>
                {node.external.length > 0 && <p>Usa librerías de {node.external.join(", ")}.</p>}
                <ul className="tree">{node.sample.map((p) => <li key={p}><button className="sym" onClick={() => nav.inspect(`file:${p}`)}>{p.split("/").pop()}</button></li>)}</ul>
                <button className="link" onClick={() => nav.go("grafo", { scope: node.id === "(raíz)" ? "" : `${node.id}/`, focus: "" })}>Ver sus archivos en el grafo</button>
              </>}
              {pick.edge && <><h2>{pick.edge[0]} → {pick.edge[1]}</h2><Load state={proof}>{(p) => <ul className="rows">{p.map((e, i) => <li key={i}><EvidenceLink e={e} /><span className="muted">{e.note}</span></li>)}</ul>}</Load></>}
              {!node && !pick.edge && <><h2>Módulos</h2><ul className="tree">{[...d.nodes].sort((a, b) => b.loc - a.loc).map((n) => <li key={n.id}><button className="sym" onClick={() => setPick({ node: n.id })}>{n.label}</button> <span className="muted">{num(n.loc)}</span></li>)}</ul></>}
            </aside>
          </div>
        </div>
      );
    }}</Load>
  );
}

export function Graph({ base, run }: ViewProps) {
  const nav = useNav();
  const p = nav.params;
  const level = p.level === "symbol" ? "symbol" : "file";
  const focus = p.focus ?? "";
  const depth = p.depth ?? "1";
  const [scope, setScope] = useState(p.scope ?? "");
  const state = useApi<GraphData>(`${base}/graph?${query({ run, level, focus, depth, external: p.ext === "1", tests: p.tests !== "0", scope: p.scope })}`);
  const graph = useMemo(() => state.data && {
    nodes: state.data.nodes.map((n) => ({
      id: n.id, label: n.kind === "file" ? (n.path ?? n.label).split("/").pop()! : n.label, focus: n.id === focus, size: n.id === focus ? 28 : 18,
      group: n.kind === "external" ? "Infraestructura" : n.category === "test" ? "Pruebas" : ["class", "interface"].includes(n.kind) ? "Datos" : "Presentación",
    })),
    edges: state.data.edges.map((e, i) => ({ id: `e${i}`, src: e.src, dst: e.dst, weight: e.count, line: e.epistemic === "observed" ? "solid" as const : "dashed" as const })),
  }, [state.data, focus]);
  const [edge, setEdge] = useState<string>();
  const chosen = edge && state.data?.edges[Number(edge.slice(1))];
  return (
    <div className="page graphpage">
      <div className="page-head"><h1>Grafo de dependencias</h1><div className="legend"><span><i className="stroke" />observada</span><span><i className="stroke dashed" />inferida</span></div></div>
      <div className="filters">
        <Tabs label="Nivel" value={level} onChange={(v) => nav.set({ level: v, focus: "" })} items={[["file", "Archivos"], ["symbol", "Símbolos"]]} />
        <form onSubmit={(e) => { e.preventDefault(); nav.set({ scope }); }}><input aria-label="Limitar a una carpeta" placeholder="Limitar a carpeta/" value={scope} onChange={(e) => setScope(e.target.value)} /></form>
        <label><input type="checkbox" checked={p.ext === "1"} onChange={(e) => nav.set({ ext: e.target.checked ? "1" : "" })} /> Librerías</label>
        <label><input type="checkbox" checked={p.tests !== "0"} onChange={(e) => nav.set({ tests: e.target.checked ? "" : "0" })} /> Pruebas</label>
        {focus && <>
          <label>Distancia <select value={depth} onChange={(e) => nav.set({ depth: e.target.value })}>{["1", "2", "3", "4"].map((n) => <option key={n}>{n}</option>)}</select></label>
          <button onClick={() => nav.set({ focus: "" })}>Quitar foco</button>
        </>}
        {p.sym && p.sym !== focus && <button onClick={() => nav.set({ focus: p.sym!, level: p.sym!.startsWith("file:") ? "file" : "symbol" })}>Centrar en lo inspeccionado</button>}
      </div>
      <Load state={state}>{(d) => <>
        <p className="muted" role="status">
          {chosen ? <>{chosen.src.split("::").pop()?.replace("file:", "")} → {chosen.dst.split("::").pop()?.replace("file:", "")}: {chosen.origin}. <EvidenceLink e={chosen} /></>
            : d.truncated ? `Se muestran los ${num(d.nodes.length)} nodos más conectados${d.total > d.nodes.length ? ` de ${num(d.total)}` : ""}. Limita por carpeta o céntrate en un elemento.` : `${plural(d.nodes.length, "nodo", "nodos")}, ${plural(d.edges.length, "relación", "relaciones")}.`}
        </p>
        {graph && graph.nodes.length ? <GraphCanvas {...graph} layout={focus ? "capas" : "organico"} selected={p.sym} onNode={(id) => { setEdge(undefined); if (!id.startsWith("ext:")) nav.inspect(id); }} onEdge={setEdge} label={`Grafo con ${d.nodes.length} nodos y ${d.edges.length} relaciones`} />
          : <Empty title="Ningún elemento cumple estos filtros" />}
      </>}</Load>
    </div>
  );
}
