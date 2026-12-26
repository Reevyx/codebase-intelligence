import type { Language, Piece, Profile } from "../api";
import type { ProfileProps } from "../App";
import { groupVar } from "../GraphCanvas";
import { Icon } from "../icons";
import { useNav } from "../nav";
import { Treemap } from "../Treemap";
import { EvidenceLink, num, plural, Rich } from "../ui";

const PALETTE = ["--g0", "--g1", "--g2", "--g3", "--g4", "--g5"];
const NAMES: Record<string, string> = { gdscript: "GDScript", csharp: "C#", cpp: "C++", c: "C", typescript: "TypeScript", javascript: "JavaScript", python: "Python", html: "HTML", css: "CSS", scss: "SCSS", sql: "SQL", go: "Go", java: "Java", rust: "Rust", lua: "Lua", shader: "Shaders", gdshader: "Shaders", shell: "Shell", ruby: "Ruby", php: "PHP", kotlin: "Kotlin", swift: "Swift", vue: "Vue", svelte: "Svelte", dart: "Dart" };
export const languageName = (l: string) => NAMES[l] ?? l;

/** Colorea por capa cuando se conoce; si casi nada tiene capa (juegos), por carpeta. */
export function coloring(pieces: Piece[]): { of: (p: Piece) => string; legend: [string, string][] } {
  const known = pieces.filter((p) => p.layer !== "Sin clasificar").length >= pieces.length * 0.5;
  const key = known ? (p: Piece) => p.layer : (p: Piece) => p.folder;
  const size = new Map<string, number>();
  for (const p of pieces) size.set(key(p), (size.get(key(p)) ?? 0) + p.loc);
  const keys = [...size].sort((a, b) => b[1] - a[1]).map(([k]) => k);
  const color = (k: string) => (known ? groupVar(k) : PALETTE[keys.indexOf(k)] ?? "--g6");
  const legend = keys.filter((_, i) => known || i < PALETTE.length).map((k): [string, string] => [known ? k : k.split("/").at(-1)!, `var(${color(k)})`]);
  return { of: (p) => `var(${color(key(p))})`, legend: known || keys.length <= PALETTE.length ? legend : [...legend, ["otras", "var(--g6)"]] };
}

const megas = (b: number) => (b > 1e9 ? `${(b / 1e9).toLocaleString("es", { maximumFractionDigits: 1 })} GB` : b > 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`);

export function Overview({ profile: q, loc, files, languages }: ProfileProps & { loc: number; files: number; languages: Language[] }) {
  const nav = useNav();
  const paint = coloring(q.pieces);
  const code = languages.filter((l) => l.loc);
  const facts = [
    q.scenes.length > 0 && plural(q.scenes.length, "escena", "escenas"), q.pieces.length > 0 && plural(q.pieces.length, "pieza", "piezas"),
    loc > 0 && `${num(loc)} líneas de código`, plural(files, "archivo", "archivos"), q.kind === "installed" && q.bytes ? megas(q.bytes) : false,
  ].filter(Boolean) as string[];
  return (
    <div className="page">
      <section className="intro">
        <p className="what">{q.label}{q.engine?.version && ` ${q.engine.version}`}{q.dimension && `, ${q.dimension}`}</p>
        <h1>{q.name}</h1>
        {q.readme?.intro ? <p className="lead"><Rich text={q.readme.intro} /></p> : q.company && <p className="lead">De {q.company}</p>}
        <p className="muted">{facts.join(" · ")}</p>
        <div className="actions"><button className="primary big" onClick={() => nav.go("replicar")}><Icon name="replicar" size={20} />{q.kind === "installed" ? "Crear uno parecido con IA" : "Replicar con una IA"}</button>
          {q.scenes.length > 0 ? <button className="big" onClick={() => nav.go("juego")}>Ver el juego por dentro</button> : q.pieces.length > 0 && <button className="big" onClick={() => nav.go("piezas")}>Ver las piezas</button>}</div>
      </section>
      {q.old && <p className="banner">Este análisis es de una versión anterior del programa. Pulsa «Volver a analizar» para ver piezas y escenas.</p>}
      {q.pieces.length > 0 && <section className="block">
        <div className="page-head"><h2>De qué está hecho</h2><div className="legend">{paint.legend.map(([name, c]) => <span key={name}><i className="dot" style={{ background: c }} />{name}</span>)}</div></div>
        <Treemap label="Piezas del proyecto, por tamaño" onPick={(id) => nav.go("piezas", { pieza: id })} tiles={q.pieces.map((p) => ({ id: p.id, title: p.title, note: p.about ? p.hint || plural(p.files.length, "archivo", "archivos") : p.hint || `${num(p.loc)} líneas`, value: p.loc, color: paint.of(p) }))} />
      </section>}
      {q.kind === "installed" && <section className="block note-box"><h2>Es un juego ya compilado</h2><p>Se reconoce con qué está hecho, pero su código y sus recursos van cerrados y no se abren. Sirve de referencia para encargar un juego propio del mismo estilo.</p></section>}
      <div className="columns">
        <section className="block"><h2>Construido con</h2>
          <ul className="tech">
            {q.engine && <li><b>{q.engine.name}</b><span>{q.engine.version || "motor"}{q.engine.backend && `, ${q.engine.backend}`}</span></li>}
            {code.slice(0, 4).map((l) => <li key={l.language}><b>{languageName(l.language)}</b><span>{Math.max(1, Math.round((l.loc / (loc || 1)) * 100))} % del código</span></li>)}
            {q.middleware.slice(0, 8).map((m) => <li key={m.name}><b>{m.name}</b><span>{m.purpose}</span></li>)}
          </ul>
          {code.length === 0 && !q.engine && <p className="muted">No se reconoció código ni un motor de juego.</p>}
        </section>
        <Start q={q} />
      </div>
      <details className="why"><summary>Cómo se sabe</summary><ul className="rows">{q.why.map((w, i) => <li key={i}><span><Rich text={w.text} /></span><EvidenceLink e={w} /></li>)}
        {q.license && <li><span>Licencia {q.license.name}</span><EvidenceLink e={{ path: q.license.path, line: 1 }} /></li>}</ul>
        <button className="link" onClick={() => nav.go("detalles")}>Ver las cifras del análisis</button></details>
    </div>
  );
}

function Start({ q }: { q: Profile }) {
  if (q.inputs.length) return <section className="block"><h2>Cómo se juega</h2><Keys inputs={q.inputs.slice(0, 8)} /></section>;
  if (q.entrypoints.length) return <section className="block"><h2>Por dónde empieza</h2><ul className="rows">{q.entrypoints.slice(0, 4).map((e, i) => <li key={i}><code>{e.name}</code><span>{e.detail}</span><EvidenceLink e={e} /></li>)}</ul></section>;
  return null;
}

export const Keys = ({ inputs }: { inputs: Profile["inputs"] }) => (
  <ul className="keys">{inputs.map((i) => <li key={i.action}><span>{i.action.replaceAll("_", " ")}</span><span>{i.keys.length ? i.keys.map((k) => <kbd key={k}>{k}</kbd>) : <small>sin asignar</small>}</span></li>)}</ul>
);
