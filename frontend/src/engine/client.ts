import { useSyncExternalStore } from "react";
import type { Activity } from "../Work";

/** Puente con el motor de análisis que corre dentro de la pestaña. Solo se usa en la versión web. */
export interface EngineState { status: "idle" | "loading" | "ready" | "failed"; phase: string; done: number; total: number; error: string; activity?: Activity | null; keep: "" | "saving" | "yes" | "full" | "other" | "stale" | "off" }
let state: EngineState = { status: "idle", phase: "", done: 0, total: 0, error: "", keep: "" };
const listeners = new Set<() => void>();
const update = (s: Partial<EngineState>) => { state = { ...state, ...s }; listeners.forEach((f) => f()); };
export const useEngine = () => useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, () => state);
export const onProgress = (f: (s: EngineState) => void) => { const g = () => f(state); listeners.add(g); return () => { listeners.delete(g); }; };

export const ENGINE_BASE = new URL("engine/", document.baseURI).href;
let worker: Worker | null = null;
let ready: Promise<void> | null = null;
let last = 0;
const waiting = new Map<number, { ok: (v: unknown) => void; no: (e: Error) => void }>();

function send<T>(op: string, args: unknown[], transfer: Transferable[] = []): Promise<T> {
  return new Promise<T>((ok, no) => {
    waiting.set(++last, { ok: ok as (v: unknown) => void, no });
    worker!.postMessage({ id: last, op, args }, transfer);
  });
}

export function start(): Promise<void> {
  if (ready) return ready;
  update({ status: "loading", phase: "Preparando el motor", error: "" });
  worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
  worker.onmessage = (e: MessageEvent<{ id?: number; value?: unknown; error?: string; progress?: Partial<EngineState> }>) => {
    const { id, value, error, progress } = e.data;
    if (progress) {
      // pide al navegador que no borre lo guardado cuando le falte sitio; Firefox pregunta, así que ahí no se pide
      if (progress.keep === "yes" && !/firefox/i.test(navigator.userAgent)) void navigator.storage?.persist?.().catch(() => undefined);
      return update(progress);
    }
    const w = waiting.get(id!);
    waiting.delete(id!);
    if (error === undefined) w?.ok(value); else w?.no(new Error(error));
  };
  worker.onerror = (e) => { for (const w of waiting.values()) w.no(new Error(e.message || "El motor se detuvo.")); waiting.clear(); };
  ready = send<void>("init", [ENGINE_BASE]).then(() => update({ status: "ready", phase: "" }), (e: Error) => {
    worker?.terminate();
    ready = null;
    update({ status: "failed", error: `No se pudo preparar el motor de análisis: ${e.message}` });
    throw new Error(state.error);
  });
  return ready;
}

export async function call<T>(op: string, args: unknown[], transfer: Transferable[] = []): Promise<T> {
  await start();
  return send<T>(op, args, transfer);
}

/** Misma forma que una respuesta HTTP: [estado, tipo, cuerpo]. */
export function request(method: string, path: string, body?: unknown) {
  const [route = "", search = ""] = path.split("?");
  return call<[number, string, string]>("request", [method, `/api${decodeURIComponent(route)}`, search, body === undefined ? "" : JSON.stringify(body)]);
}
