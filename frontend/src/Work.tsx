import { useEffect, useState } from "react";
import { num } from "./ui";

/** Lo que el programa está haciendo de verdad en este momento: pasos y, debajo, los últimos archivos tocados. */
export interface WorkStep { name: string; note: string; state: "done" | "now" | "next" }
export interface WorkLine { text: string; detail: string }
export interface Activity { steps: WorkStep[]; lines: WorkLine[] }

const clock = (s: number) => (s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`);

export function Work({ title, activity, done = 0, total = 0, children }: { title: string; activity?: Activity | null; done?: number; total?: number; children?: React.ReactNode }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => { const t0 = Date.now(); const t = setInterval(() => setSeconds(Math.round((Date.now() - t0) / 1000)), 1000); return () => clearInterval(t); }, []);
  const steps = activity?.steps ?? [];
  const now = steps.find((s) => s.state === "now");
  return (
    <div className="work">
      <h1>{title}</h1>
      <progress value={total ? done : undefined} max={total || undefined} aria-label="Progreso" />
      <p className="work-now"><span role="status">{now?.name ?? "Empezando"}</span>{total > 0 && <span>{num(done)} de {num(total)}</span>}<span className="work-time">{clock(seconds)}</span></p>
      <ol className="work-steps">
        {steps.map((s) => (
          <li key={s.name} className={s.state} aria-current={s.state === "now" ? "step" : undefined}>
            <span className="mark" aria-hidden="true">{s.state === "done" ? "✓" : ""}</span>
            <b>{s.name}</b>{s.state === "done" && s.note && <small>{s.note}</small>}
            {s.state === "now" && !!activity?.lines.length && (
              <ul className="work-lines" aria-label="Últimos archivos">
                {activity.lines.map((x, i) => <li key={`${x.text}-${i}`}><code title={x.text}><bdi>{x.text}</bdi></code>{x.detail && <span>{x.detail}</span>}</li>)}
              </ul>
            )}
          </li>
        ))}
      </ol>
      {children}
    </div>
  );
}
