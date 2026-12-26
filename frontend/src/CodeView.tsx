import { go } from "@codemirror/lang-go";
import { java } from "@codemirror/lang-java";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { python } from "@codemirror/lang-python";
import { rust } from "@codemirror/lang-rust";
import { HighlightStyle, StreamLanguage, syntaxHighlighting } from "@codemirror/language";
import { c, cpp, csharp, kotlin, shader } from "@codemirror/legacy-modes/mode/clike";
import { lua } from "@codemirror/legacy-modes/mode/lua";
import { Compartment, EditorState, type Extension, RangeSetBuilder, type Text } from "@codemirror/state";
import { Decoration, EditorView, lineNumbers } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import { useEffect, useRef } from "react";

const LANGS: Record<string, () => Extension> = {
  python, go, java, rust, json, markdown,
  javascript: () => javascript({ jsx: true }), typescript: () => javascript({ typescript: true }), tsx: () => javascript({ jsx: true, typescript: true }),
  csharp: () => StreamLanguage.define(csharp), cpp: () => StreamLanguage.define(cpp), c: () => StreamLanguage.define(c), kotlin: () => StreamLanguage.define(kotlin), lua: () => StreamLanguage.define(lua),
  shader: () => StreamLanguage.define(shader), gdshader: () => StreamLanguage.define(shader), gdscript: python,
};
const style = HighlightStyle.define([
  { tag: [t.keyword, t.modifier, t.controlKeyword], color: "var(--code-key)" },
  { tag: [t.string, t.special(t.string)], color: "var(--code-str)" },
  { tag: [t.comment, t.meta], color: "var(--code-com)", fontStyle: "italic" },
  { tag: [t.number, t.bool, t.null], color: "var(--code-num)" },
  { tag: [t.function(t.variableName), t.definition(t.variableName), t.function(t.propertyName)], color: "var(--code-fn)" },
  { tag: [t.typeName, t.className, t.tagName], color: "var(--code-type)" },
]);

/** Resalta de `line` a `end`. Sin `end` (0) no resalta nada: solo enseña el archivo. */
function marks(doc: Text, line: number, end?: number) {
  const out = new RangeSetBuilder<Decoration>();
  const from = Math.min(Math.max(line, 1), doc.lines);
  const to = end === 0 ? 0 : Math.min(Math.max(end ?? from, from), doc.lines);
  for (let n = from; n <= to; n++) {
    const at = doc.line(n).from;
    out.add(at, at, Decoration.line({ class: n === from ? "cm-hit cm-hit-first" : "cm-hit" }));
  }
  return EditorView.decorations.of(out.finish());
}

export function CodeView({ text, language, line, end }: { text: string; language: string; line: number; end?: number }) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<{ editor: EditorView; hit: Compartment } | null>(null);
  useEffect(() => {
    if (!host.current) return;
    const lang = LANGS[language];
    const hit = new Compartment();
    const editor = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: text,
        extensions: [
          lineNumbers(), EditorState.readOnly.of(true), EditorView.editable.of(false), syntaxHighlighting(style), hit.of([]),
          EditorView.contentAttributes.of({ "aria-label": "Código fuente", tabindex: "0" }), ...(lang ? [lang()] : []),
        ],
      }),
    });
    view.current = { editor, hit };
    return () => { view.current = null; editor.destroy(); };
  }, [text, language]);
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    const { doc } = v.editor.state;
    v.editor.dispatch({ effects: v.hit.reconfigure(marks(doc, line, end)) });
    const frame = requestAnimationFrame(() => {  // se mueve solo el código: la página se queda donde se estaba leyendo
      const e = view.current?.editor;
      if (e) e.scrollDOM.scrollTop = e.lineBlockAt(doc.line(Math.min(Math.max(line, 1), doc.lines)).from).top - 80;
    });
    return () => cancelAnimationFrame(frame);
  }, [text, language, line, end]);
  return <div className="code" ref={host} />;
}
