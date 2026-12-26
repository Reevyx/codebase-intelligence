import { useState } from "react";

/** Lo que se recuerda de cada proyecto en este equipo: por dónde iba la persona, qué archivos ha leído y qué estaba preparando. */
export interface Place { hash: string; when: number; label: string }
export interface Seen { paths: string[]; total: number }
const KEYS = ["sitio", "vistos", "elegidas", "encargo"] as const;

export function recall<T>(kind: string, project: number): T | null {
  try { return JSON.parse(localStorage.getItem(`${kind}-${project}`) ?? "null") as T | null; } catch { return null; }
}
export function keep(kind: (typeof KEYS)[number], project: number, value: unknown) {
  try { localStorage.setItem(`${kind}-${project}`, JSON.stringify(value)); } catch { /* sin espacio o sin permiso: no se recuerda, pero todo sigue */ }
}
/** Si se pierde el índice, los números empiezan otra vez: un proyecto nuevo no debe heredar lo anterior. */
export const forget = (project: number) => KEYS.forEach((k) => localStorage.removeItem(`${k}-${project}`));

export function useSeen(project: number, total: number) {
  const [paths, set] = useState(() => new Set(recall<Seen>("vistos", project)?.paths));
  const mark = (path: string) => { if (paths.has(path)) return; const next = new Set(paths).add(path); set(next); keep("vistos", project, { paths: [...next], total }); };
  return { paths, mark };
}

export function ago(when: number, now = Date.now()) {
  const f = new Intl.RelativeTimeFormat("es", { numeric: "auto" });
  const min = Math.round((when - now) / 60_000);
  if (min > -1) return "ahora mismo";
  return min > -60 ? f.format(min, "minute") : min > -1440 ? f.format(Math.round(min / 60), "hour") : f.format(Math.round(min / 1440), "day");
}
