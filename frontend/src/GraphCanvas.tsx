import cytoscape, { type Core, type ElementDefinition, type LayoutOptions, type StylesheetJson } from "cytoscape";
import dagre from "cytoscape-dagre";
import { useEffect, useRef } from "react";

cytoscape.use(dagre);

export interface GNode { id: string; label: string; group: string; size?: number; focus?: boolean; color?: string }
export interface GEdge { id: string; src: string; dst: string; weight?: number; line?: "solid" | "dashed" }
interface Props { nodes: GNode[]; edges: GEdge[]; layout: "capas" | "columnas" | "organico"; selected?: string; onNode: (id: string) => void; onEdge?: (id: string) => void; label: string }

export const GROUPS = ["Presentación", "API", "Dominio y servicios", "Datos", "Infraestructura", "Pruebas", "Sin clasificar"];
export const groupVar = (g: string) => `--g${GROUPS.includes(g) ? GROUPS.indexOf(g) : GROUPS.length - 1}`;

const paint = (n: GNode) => css(n.color?.match(/--[\w-]+/)?.[0] ?? groupVar(n.group));
const css = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";

const sheet = (big: boolean) => [
  { selector: "node", style: { label: "data(label)", "font-family": "Figtree Variable, sans-serif", "font-size": big ? 17 : 11, color: css("--ink"), "background-color": "data(color)", width: "data(size)", height: "data(size)", "text-valign": "bottom", "text-margin-y": 4, "text-max-width": big ? "210px" : "150px", "text-wrap": "ellipsis", "min-zoomed-font-size": 7 } },
  { selector: "node.focus", style: { "border-width": 3, "border-color": css("--ink"), "font-weight": 700 } },
  { selector: "node:selected", style: { "border-width": 3, "border-color": css("--signal") } },
  { selector: "edge", style: { width: "data(width)", "line-color": css("--edge"), "target-arrow-color": css("--edge"), "target-arrow-shape": "triangle", "arrow-scale": 0.8, "curve-style": "bezier" } },
  { selector: 'edge[line = "dashed"]', style: { "line-style": "dashed" } },
  { selector: ".dim", style: { opacity: 0.14 } },
  { selector: "edge.near, edge:selected", style: { "line-color": css("--signal"), "target-arrow-color": css("--signal"), "z-index": 9 } },
] as unknown as StylesheetJson;

/** Encaja el dibujo sin ampliarlo tanto que las letras de un grafo pequeño queden enormes. */
const fit = (c: Core) => { c.fit(undefined, 30); if (c.zoom() > 1.15) { c.zoom(1.15); c.center(); } };

export function GraphCanvas({ nodes, edges, layout, selected, onNode, onEdge, label }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const handlers = useRef({ onNode, onEdge });
  useEffect(() => { handlers.current = { onNode, onEdge }; });

  useEffect(() => {
    if (!host.current) return;
    const items: ElementDefinition[] = [
      ...nodes.map((n) => ({ data: { id: n.id, label: n.label, color: paint(n), size: n.size ?? 18 }, classes: n.focus ? "focus" : "" })),
      ...edges.map((e) => ({ data: { id: e.id, source: e.src, target: e.dst, width: Math.min(1 + Math.log2(e.weight ?? 1) * 0.7, 6), line: e.line ?? "solid" } })),
    ];
    const side = Math.max(500, Math.sqrt(nodes.length) * 110);  // el área crece con los nodos para que no se amontonen
    const options = (layout === "columnas" ? { name: "dagre", rankDir: "LR", nodeSep: 34, rankSep: 120, edgeSep: 14 } : layout === "capas"
      ? { name: "dagre", rankDir: "TB", nodeSep: 46, rankSep: 80 }
      : { name: "cose", animate: false, nodeRepulsion: () => 400000, idealEdgeLength: () => 90, edgeElasticity: () => 100, nodeOverlap: 20, componentSpacing: 60, randomize: true,
        boundingBox: { x1: 0, y1: 0, w: side * 1.3, h: side } }) as unknown as LayoutOptions;
    const big = layout === "columnas";
    const c = cytoscape({ container: host.current, elements: items, style: sheet(big), layout: options, minZoom: 0.08, maxZoom: 3 });
    c.on("tap", "node", (ev) => handlers.current.onNode(ev.target.id()));
    c.on("tap", "edge", (ev) => handlers.current.onEdge?.(ev.target.id()));
    c.on("mouseover", "node", (ev) => {
      const near = ev.target.closedNeighborhood();
      c.elements().not(near).addClass("dim");
      near.edges().addClass("near");
    });
    c.on("mouseout", "node", () => { c.elements().removeClass("dim near"); });
    const theme = new MutationObserver(() => {
      nodes.forEach((n) => c.getElementById(n.id).data("color", paint(n)));
      c.style(sheet(big));
    });
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    const resize = new ResizeObserver(() => { c.resize(); fit(c); });
    resize.observe(host.current);
    cy.current = c;
    return () => { theme.disconnect(); resize.disconnect(); c.destroy(); cy.current = null; };
  }, [nodes, edges, layout]);

  useEffect(() => {
    const c = cy.current;
    if (!c) return;
    c.elements().unselect();
    if (selected) c.getElementById(selected).select();
  }, [selected, nodes]);

  const zoom = (f: number) => { const c = cy.current; if (c) c.zoom({ level: c.zoom() * f, renderedPosition: { x: c.width() / 2, y: c.height() / 2 } }); };
  return (
    <div className="graph">
      <div className="graph-canvas" ref={host} role="img" aria-label={label} />
      <div className="graph-tools">
        <button onClick={() => zoom(1.3)} aria-label="Acercar">+</button>
        <button onClick={() => zoom(1 / 1.3)} aria-label="Alejar">−</button>
        <button onClick={() => cy.current && fit(cy.current)}>Ajustar</button>
      </div>
    </div>
  );
}
