import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { type Place, recall } from "./memory";

export const VIEWS = ["resumen", "piezas", "juego", "mapa", "replicar", "detalles", "preguntar", "arquitectura", "grafo", "codigo", "rutas", "diagnosticos", "dependencias", "pruebas", "versiones", "informe", "ajustes"] as const;
export type View = (typeof VIEWS)[number];
/** `at` = archivo:línea abierto en el inspector; `sym` = símbolo inspeccionado. */
export interface Location { project: number | null; view: View; params: Record<string, string> }

export function parseHash(hash: string): Location {
  const [path = "", search = ""] = hash.replace(/^#\/?/, "").split("?");
  const [id, view] = path.split("/");
  const project = Number(id);
  return {
    project: Number.isInteger(project) && project > 0 ? project : null,
    view: (VIEWS as readonly string[]).includes(view ?? "") ? (view as View) : "resumen",
    params: Object.fromEntries(new URLSearchParams(search)),
  };
}

export function toHash(l: Location) {
  if (!l.project) return "#/";
  const q = new URLSearchParams(Object.entries(l.params).filter(([, v]) => v !== "")).toString();
  return `#/${l.project}/${l.view}${q ? `?${q}` : ""}`;
}

export function parseAt(at: string | undefined) {
  const m = at?.match(/^(.*):(\d+)(?:-(\d+))?$/);
  return m ? { path: m[1]!, line: Number(m[2]), end: m[3] ? Number(m[3]) : undefined } : null;
}

interface Nav extends Location {
  go: (view: View, params?: Record<string, string>) => void;
  set: (params: Record<string, string>) => void;
  open: (path: string, line?: number, end?: number | null) => void;
  inspect: (id: string) => void;
  select: (project: number | null) => void;
}

const Ctx = createContext<Nav | null>(null);
export const useNav = () => {
  const n = useContext(Ctx);
  if (!n) throw new Error("useNav fuera de NavProvider");
  return n;
};

export function NavProvider({ children }: { children: React.ReactNode }) {
  const [loc, setLoc] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const h = () => setLoc(parseHash(window.location.hash));
    window.addEventListener("hashchange", h);
    return () => window.removeEventListener("hashchange", h);
  }, []);
  const nav = useMemo<Nav>(() => {
    const to = (l: Location) => { window.location.hash = toHash(l); };
    const { at = "", sym = "" } = loc.params;
    return {
      ...loc,
      go: (view, params = {}) => to({ ...loc, view, params: { at, sym, ...params } }),
      set: (params) => to({ ...loc, params: { ...loc.params, ...params } }),
      open: (path, line = 1, end) => to({ ...loc, params: { ...loc.params, sym: "", at: `${path}:${line}${end && end > line ? `-${end}` : ""}` } }),
      inspect: (id) => to({ ...loc, params: { ...loc.params, sym: id, at: id.startsWith("file:") ? `${id.slice(5)}:1` : "" } }),
      select: (project) => {  // se vuelve al punto donde se dejó
        const last = project ? recall<Place>("sitio", project) : null;
        const l = last ? parseHash(last.hash) : null;
        to(l && l.project === project ? l : { project, view: "resumen", params: {} });
      },
    };
  }, [loc]);
  return <Ctx.Provider value={nav}>{children}</Ctx.Provider>;
}
