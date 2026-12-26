import { useEffect, useState } from "react";
import { type Answer, api, type Capabilities, message, query, type Research, useApi } from "../api";
import { useNav } from "../nav";
import { Claims, CONFIDENCE, Empty, Failure, Load, Loading, Sections } from "../ui";
import { ResearchResult } from "./Dependencies";
import type { ViewProps } from "../App";

const EXAMPLES = ["¿Qué hace este repositorio?", "¿Cómo arranca la aplicación?", "¿Hay dependencias circulares?", "¿Cómo funciona el manejo de errores?", "¿Qué variables de entorno necesita?"];
type Item = { id: number; kind: string; question: string; created_at: string };

export function Ask({ base, run, caps }: ViewProps & { caps?: Capabilities }) {
  const nav = useNav();
  const id = nav.params.inv;
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<{ prompt: string; files: string[]; characters: number } | null>(null);
  const history = useApi<Item[]>(`${base}/history`);
  const item = useApi<{ kind: string; question: string; run_id: number; answer: Answer | Research }>(id ? `${base}/history/${id}` : null);
  useEffect(() => { if (item.data) setQuestion(item.data.kind === "pregunta" ? item.data.question : ""); }, [item.data]);

  const ask = async (q: string, ai = false) => {
    if (q.trim().length < 2) return;
    setQuestion(q); setBusy(true); setError(""); setPreview(null);
    try {
      const a = await api<Answer>(`${base}/ask?${query({ run })}`, { body: { question: q, use_ai: ai, allow_external: ai } });
      history.reload();
      nav.set({ inv: String(a.id) });
    } catch (e) { setError(message(e)); } finally { setBusy(false); }
  };
  const withAi = async () => {
    if (caps?.ai.local) return ask(question, true);
    setError("");
    try { setPreview(await api(`${base}/ask/preview?${query({ run })}`, { body: { question } })); } catch (e) { setError(message(e)); }
  };

  return (
    <div className="page ask">
      <div className="ask-main">
        <h1>Preguntar al repositorio</h1>
        <form onSubmit={(e) => { e.preventDefault(); void ask(question); }}>
          <label htmlFor="q" className="sr-only">Pregunta</label>
          <textarea id="q" rows={2} value={question} placeholder="¿Quién usa `NombreDeClase`?" onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(question); } }} />
          <button className="primary" disabled={busy || question.trim().length < 2}>Investigar</button>
        </form>
        {error && <Failure text={error} />}
        {busy && <Loading what="Reuniendo evidencia" />}
        {preview && caps && (
          <div className="consent" role="dialog" aria-label="Autorizar envío">
            <h3>Se enviarán {preview.characters.toLocaleString("es")} caracteres a {caps.ai.provider} ({caps.ai.model})</h3>
            <p>Incluyen fragmentos de {preview.files.length} archivos. Los secretos detectados ya están ocultos.</p>
            <details><summary>Revisar el texto exacto</summary><pre>{preview.prompt}</pre></details>
            <div className="actions"><button className="primary" onClick={() => ask(question, true)}>Autorizar este envío</button><button onClick={() => setPreview(null)}>Cancelar</button></div>
          </div>
        )}
        {!busy && !id && !preview && <Empty title="Prueba con una de estas preguntas"><div className="chips">{EXAMPLES.map((e) => <button key={e} className="chip" onClick={() => ask(e)}>{e}</button>)}</div>
          <p className="muted">Escribe un símbolo entre comillas invertidas para preguntar por él. Las respuestas salen del índice, sin IA.</p></Empty>}
        {!busy && id && <Load state={item}>{(d) => d.kind === "pregunta"
          ? <AnswerView a={d.answer as Answer} old={d.run_id !== run} ai={caps?.ai.configured ? withAi : undefined} />
          : <ResearchResult r={d.answer as Research} />}</Load>}
      </div>
      <aside className="history" aria-label="Historial de investigaciones">
        <h3>Historial</h3>
        <Load state={history}>{(h) => h.length === 0 ? <p className="muted">Tus preguntas quedarán aquí.</p>
          : <ul>{h.map((x) => <li key={x.id}><button aria-current={String(x.id) === id} onClick={() => nav.set({ inv: String(x.id) })}>{x.question}<small>{x.kind}</small></button></li>)}</ul>}</Load>
      </aside>
    </div>
  );
}

function AnswerView({ a, old, ai }: { a: Answer; old: boolean; ai?: () => void }) {
  return (
    <article className="answer">
      <h2>{a.question}</h2>
      <p className="muted">Investigado como «{a.intent}» · confianza {CONFIDENCE[a.confidence]} · {a.mode}</p>
      {old && <p className="banner">Esta respuesta corresponde a un análisis anterior.</p>}
      {a.synthesis ? (
        <section className="block synthesis">
          <h3>Síntesis de {a.synthesis.model}</h3>
          <p>{a.synthesis.summary}</p>
          <p className="note">Redactado por un modelo, que puede equivocarse. Se comprueba que cada cita existe, no que demuestre la frase: ábrela antes de fiarte.</p>
          <Claims items={a.synthesis.claims} />
          {a.synthesis.unknowns.length > 0 && <><h4>Lo que no se sabe</h4><ul>{a.synthesis.unknowns.map((u, i) => <li key={i}>{u}</li>)}</ul></>}
          {a.synthesis.rejected_citations > 0 && <p className="note">Se descartaron {a.synthesis.rejected_citations} citas que no correspondían a ninguna evidencia.</p>}
        </section>
      ) : ai && <button onClick={ai}>Sintetizar con IA</button>}
      <Sections items={a.sections} />
      {a.limitations.length > 0 && <section className="block"><h3>Límites de esta respuesta</h3><ul>{a.limitations.map((l) => <li key={l}>{l}</li>)}</ul></section>}
      {a.next_steps.length > 0 && <section className="block"><h3>Siguiente paso</h3><ul>{a.next_steps.map((l) => <li key={l}>{l}</li>)}</ul></section>}
      <p className="note">Métodos: {a.methods.join(", ")}.</p>
    </article>
  );
}
