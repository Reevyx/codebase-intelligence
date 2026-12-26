import { lazy, Suspense, useState } from "react";
import { api, message, type Project } from "./api";
import { ago, forget, type Place, recall, type Seen } from "./memory";
import { useNav } from "./nav";
import { Failure, plural } from "./ui";

const Keep = import.meta.env.MODE === "web" ? lazy(() => import("./engine/Keep")) : null;
const SHORT = 5;

/** Lo que ya se examinó, primero lo último. Pulsar uno vuelve al punto donde se dejó. */
export function Recent({ projects, reload }: { projects: Project[]; reload: () => void }) {
  const nav = useNav();
  const [all, setAll] = useState(false);
  const [asking, setAsking] = useState<number | null>(null);
  const [error, setError] = useState("");
  const rows = projects.map((p) => ({ p, place: recall<Place>("sitio", p.id), seen: recall<Seen>("vistos", p.id) })).sort((a, b) => (b.place?.when ?? 0) - (a.place?.when ?? 0) || b.p.id - a.p.id);
  const remove = async (id: number) => {
    setAsking(null); setError("");
    try { await api(`/projects/${id}`, { method: "DELETE" }); forget(id); reload(); } catch (e) { setError(message(e)); }
  };
  return (
    <section className="recent" aria-label="Sigue donde lo dejaste">
      <h2>Sigue donde lo dejaste</h2>
      {error && <Failure text={error} />}
      <ul>{(all ? rows : rows.slice(0, SHORT)).map(({ p, place, seen }) => <li key={p.id}>
        <button className="recent-open" onClick={() => nav.select(p.id)}>
          <b>{p.name}</b>
          <span>{p.last_run ? [p.last_run.meta.label, place?.label && `ibas por ${place.label}`].filter(Boolean).join(", ") : "Sin analizar"}</span>
          {(place || seen) && <small>{[place && ago(place.when), seen && `${seen.paths.length} de ${plural(seen.total, "archivo leído", "archivos leídos")}`].filter(Boolean).join(", ")}</small>}
        </button>
        {asking === p.id ? <span className="recent-ask"><button onClick={() => void remove(p.id)}>Sí, quitar</button><button className="quiet" onClick={() => setAsking(null)}>No</button></span>
          : <button className="quiet" aria-label={`Quitar ${p.name}`} title="Quita el análisis guardado. No toca tu carpeta." onClick={() => setAsking(p.id)}>Quitar</button>}
      </li>)}</ul>
      {rows.length > SHORT && !all && <button className="link" onClick={() => setAll(true)}>Ver los {rows.length}</button>}
      {Keep && <Suspense><Keep /></Suspense>}
    </section>
  );
}
