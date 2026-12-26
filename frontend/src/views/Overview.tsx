import type { Language, Notes, Piece, Profile } from "../api";
import type { ProfileProps } from "../App";
import { Icon } from "../icons";
import { useNav } from "../nav";
import { byRole, RoleIcon, roleOf, roleText } from "../roles";
import { EvidenceLink, num, plural, Rich } from "../ui";

const NAMES: Record<string, string> = { gdscript: "GDScript", csharp: "C#", cpp: "C++", c: "C", typescript: "TypeScript", tsx: "TypeScript (TSX)", javascript: "JavaScript", python: "Python", html: "HTML", css: "CSS", scss: "SCSS", sql: "SQL", go: "Go", java: "Java", rust: "Rust", lua: "Lua", shader: "Shaders", gdshader: "Shaders", shell: "Shell", ruby: "Ruby", php: "PHP", kotlin: "Kotlin", swift: "Swift", vue: "Vue", svelte: "Svelte", dart: "Dart" };
export const languageName = (l: string) => NAMES[l] ?? l;
export const isGame = (q: Profile) => q.kind === "game" || q.kind === "installed" || q.scenes.length > 0;

/** Lo que se sabe de una parte, en una frase: lo que dejó escrito su autor o lo que hace su archivo principal, diciendo cuál es. */
export const about = (p: Piece, notes?: Notes) => {
  const main = p.files.find((f) => !f.language.includes("shader")) ?? p.files[0], what = main && notes?.files[main.path]?.what;
  if (p.about || !what) return p.about || p.hint || (notes ? "" : "Leyendo el código…");
  return p.files.length === 1 ? what : `${p.hint ? `${p.hint}. ` : ""}\`${fileName(main.path)}\`: ${what[0]!.toLowerCase()}${what.slice(1)}`;
};
const fileName = (path: string) => path.split("/").pop()!;
const megas = (b: number) => (b > 1e9 ? `${(b / 1e9).toLocaleString("es", { maximumFractionDigits: 1 })} GB` : b > 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.max(1, Math.round(b / 1e3))} kB`);

export function Overview({ profile: q, notes, loc, files, languages }: ProfileProps & { loc: number; files: number; languages: Language[] }) {
  const nav = useNav();
  const code = languages.filter((l) => l.loc);
  const facts = [
    q.pieces.length > 0 && plural(q.pieces.length, "parte", "partes"), q.scenes.length > 0 && plural(q.scenes.length, "escena", "escenas"),
    loc > 0 && `${num(loc)} líneas de código`, plural(files, "archivo", "archivos"), q.kind === "installed" && q.bytes ? megas(q.bytes) : false,
  ].filter(Boolean) as string[];
  return (
    <div className="page overview">
      <header className="intro">
        <h1>{q.name}</h1>
        {q.readme?.intro ? <p className="lead"><Rich text={q.readme.intro} /></p> : q.company && q.company !== "DefaultCompany" && <p className="lead">De {q.company}</p>}
        <p className="factline"><b>{q.label}{q.engine?.version && ` ${q.engine.version}`}{q.dimension && `, ${q.dimension}`}</b>{facts.map((f) => <span key={f}>{f}</span>)}</p>
        <div className="actions">{q.pieces.length > 0 && <button className="primary big" onClick={() => nav.go("piezas")}><Icon name="libro" size={20} />Leer el código explicado</button>}
          <button className={q.pieces.length ? "big" : "primary big"} onClick={() => nav.go("replicar")}><Icon name="replicar" size={20} />{q.kind === "installed" ? "Crear uno parecido con IA" : "Replicar con una IA"}</button></div>
      </header>
      {q.old && <p className="banner">Este análisis es de una versión anterior del programa. Pulsa «Volver a analizar» para ver sus partes y escenas.</p>}
      {q.kind === "installed" && <section className="note-box"><h2>Es un juego ya compilado</h2><p>Se reconoce con qué está hecho, pero su código y sus recursos van cerrados y no se abren. Sirve de referencia para encargar un juego propio del mismo estilo.</p></section>}
      <div className="overview-body">
        <div>{q.pieces.length > 0 && <Parts q={q} notes={notes} />}</div>
        <aside>
          <Start q={q} />
          {q.inputs.length > 0 && <section><h2>Cómo se juega</h2><Keys inputs={q.inputs.slice(0, 6)} /></section>}
          <section><h2>Construido con</h2>
            <ul className="tech">
              {q.engine && <li><b>{q.engine.name}</b><span>{q.engine.version || "motor"}{q.engine.backend && `, ${q.engine.backend}`}</span></li>}
              {code.slice(0, 4).map((l) => <li key={l.language}><b>{languageName(l.language)}</b><span>{Math.max(1, Math.round((l.loc / (loc || 1)) * 100))} % del código</span></li>)}
              {q.middleware.slice(0, 8).map((m) => <li key={m.name}><b>{m.name}</b><span>{m.purpose}</span></li>)}
            </ul>
            {code.length === 0 && !q.engine && <p className="muted">No se reconoció código ni un motor de juego.</p>}
          </section>
          <details className="why"><summary>Cómo se sabe</summary><ul className="rows">{q.why.map((w, i) => <li key={i}><span><Rich text={w.text} /></span><EvidenceLink e={w} /></li>)}
            {q.license && <li><span>Licencia {q.license.name}</span><EvidenceLink e={{ path: q.license.path, line: 1 }} /></li>}</ul>
            <button className="link" onClick={() => nav.go("detalles")}>Ver las cifras del análisis</button></details>
        </aside>
      </div>
    </div>
  );
}

/** Índice del proyecto: cada papel, sus partes y, si caben, para qué sirve cada archivo. */
function Parts({ q, notes }: { q: Profile; notes?: Notes }) {
  const nav = useNav();
  const small = q.pieces.reduce((n, p) => n + p.files.length, 0) <= 30;
  return (
    <section className="parts" aria-label="Para qué sirve cada parte">
      <h2>Para qué sirve cada parte</h2>
      {byRole(q.pieces).map(([role, pieces]) => {
        const [name, what] = roleText(role, isGame(q));
        return (
          <div key={role} className="part-role">
            <div className="part-head"><RoleIcon role={role} /><div><h3>{name}</h3><p>{what}</p></div></div>
            <ul>{pieces.map((p) => (
              <li key={p.id}>
                <button className="part" onClick={() => nav.go("piezas", { pieza: p.id, archivo: "" })}><b>{p.title}</b><small>{plural(p.files.length, "archivo", "archivos")}</small>
                  {!small && about(p, notes) && <span><Rich text={about(p, notes)} /></span>}</button>
                {small && <ul className="part-files">{p.files.map((f) => <li key={f.path}><button onClick={() => nav.go("piezas", { pieza: p.id, archivo: f.path })}><code>{fileName(f.path)}</code>
                  <span>{notes ? <Rich text={notes.files[f.path]?.what || plural(f.loc, "línea", "líneas")} /> : "…"}</span></button></li>)}</ul>}
              </li>
            ))}</ul>
          </div>
        );
      })}
    </section>
  );
}

/** Tres sitios por los que empezar a leer, según lo que se sabe del proyecto. */
function Start({ q }: { q: Profile }) {
  const nav = useNav();
  const steps: [string, string, () => void][] = [];
  const main = q.scenes.find((s) => s.main) ?? q.scenes.find((s) => !s.prefab);
  if (main) steps.push([main.name, main.main ? "La escena que se abre primero" : "Una de sus escenas", () => nav.go("juego", { escena: main.name })]);
  for (const e of q.entrypoints.slice(0, 1)) steps.push([fileName(e.path), "Por donde arranca el programa", () => nav.go("piezas", { archivo: e.path })]);
  const biggest = (ps: Piece[]) => ps.flatMap((p) => p.files.map((f) => ({ ...f, piece: p.id }))).sort((a, b) => b.loc - a.loc)[0];
  const add = (f: ReturnType<typeof biggest>, why: string) => { if (f && !steps.some(([n]) => n === fileName(f.path))) steps.push([fileName(f.path), why, () => nav.go("piezas", { pieza: f.piece, archivo: f.path })]); };
  if (isGame(q)) add(biggest(q.pieces.filter((p) => roleOf(p) === "jugador")), "El archivo más largo de los que maneja quien juega");
  const used = [...q.pieces].sort((a, b) => b.used_by.length - a.used_by.length)[0];
  if (used?.used_by.length) add(biggest([used]), `De «${used.title}», la parte que más usan las otras`);
  add(biggest(q.pieces), "El archivo con más código");
  if (!steps.length) return null;
  return <section><h2>Por dónde empezar</h2><ol className="start">{steps.slice(0, 3).map(([name, why, go]) => <li key={name}><button onClick={go}><b>{name}</b><span>{why}</span></button></li>)}</ol></section>;
}

const KEY: Record<string, string> = { UpArrow: "↑", DownArrow: "↓", LeftArrow: "←", RightArrow: "→", Up: "↑", Down: "↓", Left: "←", Right: "→", Space: "Espacio", Return: "Intro", Enter: "Intro", Escape: "Esc", LeftShift: "Mayús izq.", RightShift: "Mayús der.", LeftControl: "Ctrl izq.", RightControl: "Ctrl der." };
export const Keys = ({ inputs }: { inputs: Profile["inputs"] }) => (
  <ul className="keys">{inputs.map((i) => <li key={i.action}><span>{i.action.replaceAll("_", " ")}</span><span>{i.keys.length ? i.keys.map((k) => <kbd key={k} title={k}>{KEY[k] ?? k}</kbd>) : <small>sin asignar</small>}</span></li>)}</ul>
);
