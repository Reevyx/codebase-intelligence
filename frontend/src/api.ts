import { useCallback, useEffect, useState } from "react";

export type Epistemic = "observed" | "inferred" | "dynamic" | "hypothesis" | "unknown";
export type Confidence = "high" | "medium" | "low";
export interface Evidence { path: string; line: number; end_line?: number | null; note?: string }
export interface Claim { text: string; epistemic: Epistemic; confidence: Confidence; evidence: Evidence[]; symbol?: string | null }
export interface Section { title: string; claims: Claim[]; data?: Record<string, unknown> }
export interface EdgeInfo { kind: string; path: string; line: number; origin: string; epistemic: Epistemic; confidence: Confidence; detail: string }
export interface Node { id: string; label: string; kind: string; path: string | null; line: number | null; end_line: number | null; category: string | null }
export interface Unresolved { path: string; line: number; kind: string; text: string; reason: string; scope: string }
export interface Language { language: string; files: number; loc: number; support: "full" | "syntax" | "none" }
export interface RunMeta {
  git?: { commit: string; branch: string; subject: string; author_date: string } | null;
  files: number; indexed: number; cached: number; loc: number; languages: Language[];
  status: Record<string, number>; skipped: Record<string, number>; symbols: Record<string, number>;
  edges: Record<string, number>; calls: Record<string, number>; unresolved: Record<string, number>; seconds: Record<string, number>;
}
export interface Run {
  id: number; project_id: number; ref: string; commit_sha: string; status: "running" | "done" | "failed" | "cancelled" | "interrupted";
  phase: string; done: number; total: number; error: string; meta: RunMeta; started_at: string; finished_at: string | null;
}
export interface Project { id: number; name: string; root: string; origin: string; settings: { exclude?: string[]; head?: string }; last_run: Run | null }
export interface Finding { rule: string; severity: "high" | "medium" | "low" | "info"; title: string; detail: string; epistemic: Epistemic; evidence: Evidence[] }
export interface FileInfo { path: string; language: string; category: string; size: number; loc: number; status: string; reason: string }
export interface SymbolInfo {
  id: string; path: string; name: string; qualname: string; kind: string; line: number; end_line: number; signature: string; doc: string;
  exported: boolean; parent: string | null; complexity: number;
}
export interface FileContent extends FileInfo { text: string | null; notice?: string; redactions: number; stale: boolean; symbols: SymbolInfo[] }
export interface CallItem extends Node { sites: EdgeInfo[]; has_more: boolean }
export interface Calls { node: Node; items: CallItem[]; unresolved: Unresolved[]; unresolved_total: number; transitive: number }
export interface Affected extends Node { distance: number; via: string; edge: EdgeInfo | null }
export interface Route { method: string; path: string; line: number; handler: string; framework: string; file: string; handler_id: string }
export interface Impact {
  targets: Node[]; direct: number; affected: Affected[]; tests: Affected[]; routes: Route[]; possible: Unresolved[]; possible_total: number;
  truncated: boolean; note: string;
}
export interface Hop { from: Node; to: Node; edge: EdgeInfo | null }
export interface Flow {
  start: Node; reached: number; sinks: { category: string; operation: string; hops: Hop[] }[]; env: (EdgeInfo & { name: string })[];
  unresolved: Unresolved[]; unresolved_total: number;
}
export interface ModuleNode {
  id: string; label: string; files: number; loc: number; symbols: number; routes: number; external: string[]; layer: string;
  layer_reason: string; layer_epistemic: Epistemic; sample: string[];
}
export interface Modules { depth: number; nodes: ModuleNode[]; edges: { src: string; dst: string; weight: number }[] }
export interface GraphData {
  nodes: Node[]; total: number; truncated: boolean;
  edges: { src: string; dst: string; kind: string; epistemic: Epistemic; confidence: Confidence; origin: string; count: number; path: string; line: number }[];
}
export interface Answer {
  id: number; question: string; intent: string; methods: string[]; sections: Section[]; limitations: string[]; next_steps: string[];
  confidence: Confidence; mode: string; target: string | null;
  synthesis: { provider: string; model: string; summary: string; claims: Claim[]; unknowns: string[]; rejected_citations: number } | null;
}
export interface Dependency {
  ecosystem: string; name: string; spec: string; installed: string; scope: string; path: string; line: number; public: boolean;
  category: string | null; used_by: number;
}
export interface Research {
  package: string; ecosystem: string; question: string; installed: string; latest: string; unavailable: string[]; sent: string[];
  repository: { text: string; evidence: Evidence[] }[];
  external: { text: string; sources: string[]; severity: string }[];
  sources: { id: string; url: string; title: string; kind: string; primary: boolean; retrieved_at: string; cached: boolean; excerpts: string[] }[];
}
export interface Capabilities {
  analyzers: { name: string; languages: string[]; support: string; limits: string; extracts: string[]; confidence: string; on_error: string }[];
  git: boolean; ai: { configured: boolean; provider: string; model: string; local: boolean };
  research: { registries: string[]; search: boolean }; execution: { available: boolean; reason: string };
  binary: { available: boolean; reason: string }; data_dir: string;
}

export interface TestCase { id: string; path: string; line: number; outcome: string; seconds: number; detail: string }
export interface SeenCall { src: Node; dst: Node; path: string; line: number; count: number; why: string }
export interface ExecutionResult {
  command: string; folder: string; packages: string[]; installed: string[]; left_out: string[]; isolation: Record<string, boolean>; executed_at: string;
  exit_code: number; seconds: number; timed_out: boolean; killed: number; python: string; output: string; output_bytes: number; traced: boolean; note: string;
  finished?: boolean; outcomes?: Record<string, number>; tests?: TestCase[]; tests_total?: number; errors?: { path: string; detail: string }[]; lost?: string[];
  coverage?: { path: string; lines: number; hit: number; missing: [number, number][] }[]; functions?: { total: number; executed: number };
  comparison?: {
    static: number; not_executed: number; confirmed: number; override: number; indirect: number; opaque: number; unseen: number; observed: number; new: number;
    new_reasons: Record<string, number>; new_items: SeenCall[]; unseen_items: Omit<SeenCall, "count" | "why">[];
  };
}
export interface ExecutionJob { status: "running" | "done" | "failed" | "cancelled"; phase: string; error: string; run_id: number; isolation: Record<string, boolean> }
export interface ExecutionState { status: { available: boolean; reason: string }; job: ExecutionJob | null; result: ExecutionResult | null }
export interface ExecutionPlan {
  supported: boolean; reason: string; tests: number; folder: string; command: string; packages: string[]; omitted_packages: string[];
  requires_python: string; memory_mb: number; max_seconds: number;
}
export type Seen = { traced: false } | {
  traced: true; executed: boolean; from_outside: boolean; callers: (Node & { site: number; count: number })[]; callees: (Node & { site: number; count: number })[];
  tests: { id: string; path: string; line: number; outcome: string }[]; tests_total: number;
};

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

/** Verdadero en la copia publicada en GitHub Pages, que muestra respuestas grabadas y no tiene servidor. */
export const DEMO = import.meta.env.MODE === "demo";
export const REPO_URL = "https://github.com/Reevyx/codebase-intelligence";

export async function api<T>(path: string, init?: { method?: string; body?: unknown; signal?: AbortSignal }): Promise<T> {
  if (import.meta.env.MODE === "demo") return (await import("./demo")).recorded(path, init) as Promise<T>;
  let r: Response;
  try {
    r = await fetch(`/api${path}`, {
      method: init?.method ?? (init?.body === undefined ? "GET" : "POST"),
      headers: init?.body === undefined ? undefined : { "Content-Type": "application/json" },
      body: init?.body === undefined ? undefined : JSON.stringify(init.body),
      signal: init?.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError("No hay conexión con el servidor local. Comprueba que siga en marcha.", 0);
  }
  if (!r.ok) {
    const d = await r.json().catch(() => null);
    const detail = d?.detail;
    throw new ApiError(typeof detail === "string" ? detail : `El servidor respondió con el estado ${r.status}.`, r.status);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

export const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function query(params: Record<string, string | number | boolean | undefined>) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
  return q.toString();
}

/** Carga datos; `path` nulo significa «todavía no». Conserva el dato anterior mientras llega el nuevo. */
export function useApi<T>(path: string | null) {
  const [state, set] = useState<{ data?: T; error?: string; path?: string }>({});
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    const c = new AbortController();
    api<T>(path, { signal: c.signal }).then(
      (data) => !c.signal.aborted && set({ data, path }),
      (e) => !c.signal.aborted && set({ error: message(e), path }),
    );
    return () => c.abort();
  }, [path, tick]);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data: state.data, error: state.path === path ? state.error : undefined, loading: !!path && state.path !== path, reload };
}

/** Lanza un análisis y espera a que termine, informando del progreso real que publica el servidor. */
export async function analyze(project: number, ref: string, onProgress: (r: Run) => void): Promise<Run> {
  let run = await api<Run>(`/projects/${project}/runs`, { body: { ref } });
  while (run.status === "running") {
    onProgress(run);
    await new Promise((ok) => setTimeout(ok, 400));
    run = await api<Run>(`/runs/${run.id}`);
  }
  return run;
}
