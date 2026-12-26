import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { App } from "./App";
import type { Claim, FileInfo } from "./api";
import { NavProvider, parseAt, parseHash, toHash } from "./nav";
import { Claims, Rich } from "./ui";
import { buildTree } from "./views/Explore";
import { ResearchResult } from "./views/Dependencies";
import { Execution } from "./views/Execution";
import { PicksProvider } from "./picks";
import { squarify } from "./Treemap";
import { Replicate } from "./views/Replicate";
import { next } from "./Home";
import { Work } from "./Work";
import type { Profile } from "./api";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
/** Servidor simulado: la primera ruta que encaja responde. */
function server(routes: [string, unknown, number?][]) {
  const calls: { url: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const hit = routes.find(([p]) => url.startsWith(`/api${p}`));
    return hit ? json(hit[1], hit[2]) : json({ detail: `sin simular: ${url}` }, 404);
  });
  return calls;
}
const mount = (ui: React.ReactNode = <App />) => render(<NavProvider>{ui}</NavProvider>);
const caps = { analyzers: [], git: true, ai: { configured: true, provider: "anthropic", model: "m", local: false }, research: { registries: [], search: false }, execution: { available: false, reason: "" }, binary: { available: false, reason: "" }, data_dir: "" };
const meta = { files: 1, indexed: 1, cached: 0, loc: 10, languages: [], status: {}, skipped: {}, symbols: {}, edges: {}, calls: {}, unresolved: {}, seconds: {} };
const project = { id: 1, name: "tienda", root: "D:\\tienda", origin: "local", settings: {}, last_run: { id: 7, project_id: 1, ref: "", commit_sha: "", status: "done", phase: "", done: 0, total: 0, error: "", meta, started_at: "", finished_at: "" } };

describe("navegación", () => {
  test("la dirección se conserva al ida y vuelta, con rutas que llevan símbolos", () => {
    const l = { project: 3, view: "grafo" as const, params: { at: "a b/ñ&?.py:3-9", sym: "sym:a.py::C.m#2" } };
    expect(parseHash(toHash(l))).toEqual(l);
    expect(parseAt(l.params.at)).toEqual({ path: "a b/ñ&?.py", line: 3, end: 9 });
  });
  test("una dirección inválida lleva a un estado seguro", () => {
    expect(parseHash("#/x/nada")).toEqual({ project: null, view: "resumen", params: {} });
    expect(parseAt("sin-linea")).toBeNull();
  });
});

test("el texto del repositorio nunca se interpreta como HTML", () => {
  const { container } = render(<Rich text={"usa `<img src=x>` y <script>alert(1)</script>"} />);
  expect(container.querySelector("img, script")).toBeNull();
  expect(container.querySelector("code")?.textContent).toBe("<img src=x>");
});

test("las afirmaciones dicen cómo se saben y su cita abre la línea", async () => {
  const claims: Claim[] = [{ text: "x", epistemic: "hypothesis", confidence: "low", evidence: [{ path: "src/a.py", line: 4, end_line: 8 }] }];
  window.location.hash = "#/1/resumen";
  mount(<Claims items={claims} />);
  expect(screen.getByText("Hipótesis")).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "a.py:4" }));
  await waitFor(() => expect(parseHash(window.location.hash).params.at).toBe("src/a.py:4-8"));
});

test("las fuentes externas solo enlazan a https", () => {
  mount(<ResearchResult r={{ package: "p", ecosystem: "npm", question: "", installed: "", latest: "", repository: [], external: [], unavailable: [], sent: [],
    sources: [{ id: "F1", url: "javascript:alert(1)", title: "mala", kind: "k", primary: true, retrieved_at: "2026-01-01T00:00:00Z", cached: false, excerpts: [] }] }} />);
  expect(screen.getByText("mala").getAttribute("href")).toBeNull();
});

test("árbol de archivos", () => {
  const f = (path: string) => ({ path }) as FileInfo;
  const t = buildTree([f("a/b/c.py"), f("a/d.py"), f("e.py"), f("node_modules/")]);
  expect([...t.dirs.keys()]).toEqual(["a"]);
  expect(t.dirs.get("a")!.dirs.get("b")!.files[0]!.path).toBe("a/b/c.py");
  expect(t.files.map((x) => x.path)).toEqual(["e.py", "node_modules/"]);
});

test("si el servidor no responde se explica y se puede reintentar", async () => {
  vi.stubGlobal("fetch", async () => { throw new TypeError("red"); });
  mount();
  expect((await screen.findByRole("alert")).textContent).toContain("No hay conexión");
  server([["/projects", []], ["/capabilities", caps]]);
  await userEvent.click(screen.getByRole("button", { name: "Reintentar" }));
  expect(await screen.findByLabelText(/O pega un enlace de GitHub/)).toBeTruthy();
});

test("abrir una ruta inválida muestra el motivo del servidor", async () => {
  vi.stubGlobal("fetch", async (_: string, i?: RequestInit) => (i?.method === "POST" ? json({ detail: "la carpeta no existe" }, 400) : json([])));
  mount();
  await userEvent.type(await screen.findByLabelText(/O pega un enlace de GitHub/), "D:/nada");
  await userEvent.click(screen.getByRole("button", { name: "Abrir" }));
  expect((await screen.findByRole("alert")).textContent).toBe("la carpeta no existe");
});

test("la IA externa no recibe nada hasta que se autoriza el envío", async () => {
  const answer = { id: 5, question: "¿q?", intent: "x", methods: [], sections: [], limitations: [], next_steps: [], confidence: "low", mode: "determinista", target: null, synthesis: null };
  const calls = server([["/projects/1/ask/preview", { prompt: "TEXTO EXACTO", files: ["a.py"], characters: 12 }], ["/projects/1/ask", answer], ["/projects/1/history/5", { kind: "pregunta", question: "¿q?", run_id: 7, answer }],
    ["/projects/1/history", []], ["/projects/1/runs", []], ["/projects/1/profile", { kind: "app", name: "tienda", scenes: [], pieces: [] }], ["/projects", [project]], ["/capabilities", caps]]);
  window.location.hash = "#/1/preguntar?inv=5";
  mount();
  await userEvent.click(await screen.findByRole("button", { name: "Sintetizar con IA" }));
  expect(await screen.findByText("TEXTO EXACTO")).toBeTruthy();
  expect(calls.some((c) => (c.body as { use_ai?: boolean })?.use_ai)).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Autorizar este envío" }));
  await waitFor(() => expect(calls.some((c) => (c.body as { allow_external?: boolean })?.allow_external)).toBe(true));
});

describe("ejecución aislada", () => {
  const plan = { supported: true, reason: "", tests: 2, folder: "", command: "python -m pytest", packages: ["pytest"], omitted_packages: [], requires_python: "", memory_mb: 1536, max_seconds: 900 };
  test("sin entorno explica el motivo y no ofrece ejecutar", async () => {
    server([["/projects/1/execution?", { status: { available: false, reason: "Falta el entorno." }, job: null, result: null }]]);
    mount(<Execution base="/projects/1" run={7} />);
    expect(await screen.findByText(/Falta el entorno/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /ejecutar/i })).toBeNull();
  });
  test("nada se ejecuta sin autorizar, y la descarga es un permiso aparte", async () => {
    const calls = server([["/projects/1/execution/plan", plan], ["/projects/1/execution?", { status: { available: true, reason: "" }, job: null, result: null }]]);
    mount(<Execution base="/projects/1" run={7} />);
    const go = await screen.findByRole("button", { name: "Autorizar y ejecutar" });
    expect(calls.some((c) => c.body)).toBe(false);
    expect((screen.getByRole("checkbox") as HTMLInputElement).checked).toBe(false);
    await userEvent.click(go);
    await waitFor(() => expect(calls.find((c) => c.body)?.body).toEqual({ consent: true, download: false, packages: ["pytest"], target: "", seconds: 300 }));
  });
});

test("el mapa de piezas ocupa todo el espacio sin solaparse ni salirse", () => {
  const values = [500, 300, 120, 60, 20, 5];
  const boxes = squarify(values, 800, 400);
  boxes.forEach((b, i) => {
    expect(b.w * b.h).toBeCloseTo((values[i]! / 1005) * 800 * 400, 3);
    expect(b.x >= -1e-6 && b.y >= -1e-6 && b.x + b.w <= 800 + 1e-6 && b.y + b.h <= 400 + 1e-6).toBe(true);
    for (const o of boxes.slice(i + 1)) expect(Math.min(b.x + b.w, o.x + o.w) - Math.max(b.x, o.x) > 1e-6 && Math.min(b.y + b.h, o.y + o.h) - Math.max(b.y, o.y) > 1e-6).toBe(false);
  });
});

test("el encargo pide solo las piezas marcadas y se copia mensaje a mensaje", async () => {
  sessionStorage.clear();
  const piece = (id: string, title: string) => ({ id, title, files: [{ path: `${id}.gd`, loc: 1, language: "gdscript" }] });
  const profile = { kind: "game", name: "Rana", scenes: [], pieces: [piece("a", "Jugador"), piece("b", "Enemigos")] } as unknown as Profile;
  const part = (n: number) => ({ title: `Parte ${n}`, text: `mensaje ${n}`, tokens: 300 });
  const calls = server([["/projects/1/replicate", { title: "", parts: [part(1), part(2)], tokens: 600, files: 1, pieces: [], omitted: [], warnings: [] }]]);
  const user = userEvent.setup();
  mount(<PicksProvider project={1}><Replicate base="/projects/1" run={7} project={1} profile={profile} /></PicksProvider>);
  await user.click((await screen.findAllByRole("button", { name: "Copiar el mensaje 1" }))[0]!);
  expect(await navigator.clipboard.readText()).toBe("mensaje 1");
  expect(calls.at(-1)!.body).toMatchObject({ targets: [], detail: "estructura" });
  await user.click(screen.getByRole("button", { name: "Solo algunas piezas" }));
  expect(screen.getByText(/Marca al menos una pieza/)).toBeTruthy();
  await user.click(screen.getByRole("checkbox", { name: /Enemigos/ }));
  await user.click(screen.getByRole("radio", { name: /Exacto/ }));
  await waitFor(() => expect(calls.at(-1)!.body).toMatchObject({ targets: ["b"], detail: "exacto" }));
});

test("la pantalla de espera cuenta el paso actual y los últimos archivos", () => {
  let s = next(null, "Leyendo la carpeta", 3);
  for (let i = 1; i <= 12; i++) s = next(s, "Copiando los archivos", i, 12, `Assets/${i}.cs`);
  expect(s.activity.steps).toEqual([{ name: "Leyendo la carpeta", note: "3 archivos", state: "done" }, { name: "Copiando los archivos", note: "12 de 12", state: "now" }]);
  expect(s.activity.lines.map((x) => x.text)).toEqual(Array.from({ length: 9 }, (_, i) => `Assets/${i + 4}.cs`));
  const { container } = render(<Work title="Leyendo Rana" activity={s.activity} done={s.done} total={s.total} />);
  expect(screen.getByRole("status").textContent).toBe("Copiando los archivos");
  expect(container.querySelector("[aria-current=step]")?.textContent).toContain("Assets/12.cs");
  expect(next(s, "Arrancando el motor").activity.lines).toEqual([]);
});
