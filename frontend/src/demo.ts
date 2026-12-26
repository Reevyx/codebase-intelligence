import { ApiError, type FileContent, type SymbolInfo } from "./api";

/** Sustituye al servidor en la copia publicada: devuelve respuestas grabadas del programa real, nunca inventadas. */
interface Recording { index: Record<string, number>; pool: unknown[] }
type Init = { method?: string; body?: unknown };

const INSTALL = "La demostración no tiene servidor: instala la aplicación para usar esta función.";
let loading: Promise<Recording> | undefined;
const load = () => (loading ??= fetch("demo.json").then((r) => {
  if (!r.ok) throw new ApiError(`No se pudieron cargar los datos de la demostración (${r.status}).`, r.status);
  return r.json() as Promise<Recording>;
}).catch((e: unknown) => { loading = undefined; throw e; }));

export async function recorded(path: string, init?: Init): Promise<unknown> {
  const data = await load();
  const [route = "", search = ""] = path.split("?");
  const params = new URLSearchParams(search);
  params.delete("run");
  const take = (key: string, missing = INSTALL) => {
    const i = data.index[key];
    if (i === undefined) throw new ApiError(missing, 404);
    return data.pool[i];
  };
  if ((init?.method ?? (init?.body === undefined ? "GET" : "POST")) === "GET") {
    if (route.endsWith("/search")) return find(data, params);
    const key = [...params].sort(([a], [b]) => (a < b ? -1 : 1)).map(([k, v]) => `${k}=${v}`).join("&");
    return take(`GET ${route}?${key}`, route.endsWith("/graph") ? "Esta combinación de filtros no está grabada en la demostración." : INSTALL);
  }
  const body = (init?.body ?? {}) as Record<string, string | number>;
  if (route.endsWith("/runs")) return take(`RUN ${body.ref}`);
  if (route.endsWith("/compare")) return take(`COMPARE ${body.base} ${body.head}`);
  if (route.endsWith("/ask")) return take(`ASK ${String(body.question).trim()}`, "En la demostración solo se responden las preguntas sugeridas y «¿Quién usa `símbolo`?», por ejemplo con `OrderService`. La aplicación instalada responde cualquiera.");
  if (/\/research(\/plan)?$/.test(route)) {
    if (body.question) throw new ApiError("En la demostración solo está grabada la consulta sin pregunta: deja el campo vacío.", 404);
    return take(`${route.endsWith("/plan") ? "PLAN" : "RESEARCH"} ${body.ecosystem} ${body.package}`);
  }
  throw new ApiError(INSTALL, 404);
}

/** Misma búsqueda y mismo orden que el servidor, sobre los archivos grabados. */
function find(data: Recording, params: URLSearchParams) {
  const q = (params.get("q") ?? "").toLowerCase();
  const limit = Number(params.get("limit") ?? 100);
  const files = Object.entries(data.index).filter(([k]) => /^GET \/projects\/\d+\/file\?/.test(k)).map(([, i]) => data.pool[i] as FileContent);
  if (params.get("mode") === "text") {
    const hits = files.flatMap((f) => (f.text ?? "").split("\n").flatMap((text, i) => (text.toLowerCase().includes(q) ? [{ path: f.path, line: i + 1, text: text.trim().slice(0, 300) }] : [])));
    return { hits: hits.slice(0, limit), scanned: files.length, truncated: hits.length > limit ? `Se muestran las primeras ${limit} coincidencias.` : "" };
  }
  const rank = (s: SymbolInfo) => { const n = s.name.toLowerCase(); return n === q ? 0 : n.startsWith(q) ? 1 : n.includes(q) ? 2 : 3; };
  const hits = files.flatMap((f) => f.symbols).filter((s) => s.qualname.toLowerCase().includes(q))
    .sort((a, b) => rank(a) - rank(b) || a.qualname.length - b.qualname.length || (a.path < b.path ? -1 : 1));
  return { hits: hits.slice(0, limit), total: hits.length, files: files.map((f) => f.path).filter((p) => p.toLowerCase().includes(q)).sort((a, b) => a.length - b.length).slice(0, 20) };
}
