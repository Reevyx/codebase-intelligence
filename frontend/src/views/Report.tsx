import { useState } from "react";
import { api, type Capabilities, download, message, type Project, query, type Run, type Section, useApi } from "../api";
import { Failure, Legend, Load, num, Sections } from "../ui";
import type { ViewProps } from "../App";

export function Report({ base, run, name }: ViewProps & { name: string }) {
  const save = async () => download(`informe-${name.replace(/[^\w.-]/g, "_")}.md`, await api<string>(`${base}/report?${query({ run, format: "md" })}`));
  const state = useApi<Section[]>(`${base}/report?${query({ run })}`);
  return (
    <div className="page"><div className="page-head"><h1>Informe del proyecto</h1><button className="primary" onClick={() => void save()}>Exportar Markdown</button></div>
      <Legend /><Load state={state}>{(s) => <div className="report"><Sections items={s} /></div>}</Load></div>
  );
}

const STATUS = { running: "en curso", done: "terminado", failed: "falló", cancelled: "cancelado", interrupted: "interrumpido" };

export function SettingsView({ base, project, caps, onRemoved, info }: ViewProps & { caps?: Capabilities; info: Project; onRemoved: () => void }) {
  const [exclude, setExclude] = useState((info.settings.exclude ?? []).join("\n"));
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [sure, setSure] = useState(false);
  const runs = useApi<Run[]>(`${base}/runs`);
  const save = async () => {
    setError("");
    try { await api(`/projects/${project}/settings`, { method: "PUT", body: { exclude: exclude.split("\n") } }); setNote("Guardado. Se aplicará en el próximo análisis."); } catch (e) { setError(message(e)); }
  };
  const remove = async () => { try { await api(`/projects/${project}`, { method: "DELETE" }); onRemoved(); } catch (e) { setError(message(e)); } };
  return (
    <div className="page"><h1>Ajustes y capacidades</h1>{error && <Failure text={error} />}
      <div className="columns"><div>
        <section className="block"><h3>Exclusiones</h3><p className="muted">Una regla por línea, con la sintaxis de .gitignore.</p>
          <textarea aria-label="Reglas de exclusión" rows={5} value={exclude} onChange={(e) => { setExclude(e.target.value); setNote(""); }} />
          <div className="actions"><button onClick={save}>Guardar exclusiones</button><span role="status">{note}</span></div></section>
        <section className="block"><h3>Análisis realizados</h3><Load state={runs}>{(r) => <div className="table"><table><thead><tr><th>Fecha</th><th>Versión</th><th>Estado</th><th>Archivos</th><th>Reutilizados</th><th>Segundos</th></tr></thead>
          <tbody>{r.map((x) => <tr key={x.id}><td>{new Date(`${x.started_at.replace(" ", "T")}Z`).toLocaleString("es")}</td><td>{x.ref ? x.ref.slice(0, 8) : "directorio"}</td><td title={x.error}>{STATUS[x.status]}</td><td>{num(x.meta.files)}</td><td>{num(x.meta.cached)}</td><td>{x.meta.seconds?.total ?? "—"}</td></tr>)}</tbody></table></div>}</Load></section>
        <section className="block"><h3>Quitar el proyecto</h3><p className="muted">Borra el índice{info.origin !== "local" ? " y la copia descargada" : ""}. {info.origin === "local" && "Tu carpeta no se toca."}</p>
          {sure ? <div className="actions"><button className="danger" onClick={remove}>Sí, quitar {info.name}</button><button onClick={() => setSure(false)}>Conservar</button></div> : <button onClick={() => setSure(true)}>Quitar proyecto</button>}</section>
      </div>{caps && <div>
        <section className="block"><h3>Lenguajes admitidos</h3>{caps.analyzers.map((a) => <div key={a.name} className="cap"><b>{a.languages.join(", ")}</b> <span className="kind">{a.support === "full" ? "completo" : a.support === "light" ? "básico" : "solo sintaxis"}</span><p className="muted">Extrae {a.extracts.join(", ")}. {a.limits}</p></div>)}</section>
        <section className="block"><h3>Inteligencia artificial</h3><p>{caps.ai.configured ? `${caps.ai.provider}, modelo ${caps.ai.model}. ${caps.ai.local ? "Se ejecuta en tu equipo." : "Se pedirá autorización en cada envío."}` : "Sin configurar. Todo lo demás funciona sin ella. Se activa con la variable CODEINTEL_AI_PROVIDER."}</p></section>
        <section className="block"><h3>Investigación en internet</h3><p>Consulta {caps.research.registries.join(", ")}. {caps.research.search ? "Búsqueda web activada." : "La búsqueda web general necesita una clave de Brave Search (BRAVE_API_KEY)."}</p></section>
        <section className="block"><h3>Ejecución de código</h3><p>{caps.execution.available ? "Disponible para pruebas de Python, siempre con tu permiso." : "No disponible."} {caps.execution.reason}</p></section>
        <section className="block"><h3>Análisis binario</h3><p>No disponible. {caps.binary.reason}</p></section>
        <p className="note">Datos guardados en {caps.data_dir}</p>
      </div>}</div></div>
  );
}
