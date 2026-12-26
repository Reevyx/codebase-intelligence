import { createContext, useCallback, useContext, useMemo, useState } from "react";

/** Piezas y escenas elegidas para replicar. Se recuerdan por proyecto mientras la pestaña siga abierta. */
interface Picks { ids: string[]; has: (id: string) => boolean; toggle: (id: string) => void; only: (ids: string[]) => void }
const Ctx = createContext<Picks>({ ids: [], has: () => false, toggle: () => undefined, only: () => undefined });
export const usePicks = () => useContext(Ctx);

export function PicksProvider({ project, children }: { project: number; children: React.ReactNode }) {
  const key = `elegidas-${project}`;
  const [ids, set] = useState<string[]>(() => { try { return JSON.parse(sessionStorage.getItem(key) ?? "[]") as string[]; } catch { return []; } });
  const only = useCallback((next: string[]) => { set(next); sessionStorage.setItem(key, JSON.stringify(next)); }, [key]);
  const value = useMemo<Picks>(() => ({ ids, only, has: (id) => ids.includes(id), toggle: (id) => only(ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]) }), [ids, only]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
