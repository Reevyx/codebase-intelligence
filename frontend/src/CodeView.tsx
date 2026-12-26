import { go } from "@codemirror/lang-go";
import { java } from "@codemirror/lang-java";
import { javascript } from "@codemirror/lang-javascript";
import { json } from "@codemirror/lang-json";
import { markdown } from "@codemirror/lang-markdown";
import { python } from "@codemirror/lang-python";
import { rust } from "@codemirror/lang-rust";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { EditorState, type Extension, RangeSetBuilder } from "@codemirror/state";
import { Decoration, EditorView, lineNumbers } from "@codemirror/view";
import { tags as t } from "@lezer/highlight";
import { useEffect, useRef } from "react";

const LANGS: Record<string, () => Extension> = {
  python, go, java, rust, json, markdown,
  javascript: () => javascript({ jsx: true }), typescript: () => javascript({ typescript: true }), tsx: () => javascript({ jsx: true, typescript: true }),
};
const style = HighlightStyle.define([
  { tag: [t.keyword, t.modifier, t.controlKeyword], color: "var(--code-key)" },
  { tag: [t.string, t.special(t.string)], color: "var(--code-str)" },
  { tag: [t.comment, t.meta], color: "var(--code-com)", fontStyle: "italic" },
  { tag: [t.number, t.bool, t.null], color: "var(--code-num)" },
  { tag: [t.function(t.variableName), t.definition(t.variableName), t.function(t.propertyName)], color: "var(--code-fn)" },
  { tag: [t.typeName, t.className, t.tagName], color: "var(--code-type)" },
]);

export function CodeView({ text, language, line, end }: { text: string; language: string; line: number; end?: number }) {
  const host = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!host.current) return;
    const lang = LANGS[language];
    const doc = EditorState.create({ doc: text }).doc;
    const from = Math.min(Math.max(line, 1), doc.lines);
    const to = Math.min(Math.max(end ?? from, from), doc.lines);
    const marks = new RangeSetBuilder<Decoration>();
    for (let n = from; n <= to; n++) {
      const at = doc.line(n).from;
      marks.add(at, at, Decoration.line({ class: n === from ? "cm-hit cm-hit-first" : "cm-hit" }));
    }
    const view = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: text,
        extensions: [
          lineNumbers(), EditorState.readOnly.of(true), EditorView.editable.of(false), syntaxHighlighting(style),
          EditorView.decorations.of(marks.finish()), EditorView.contentAttributes.of({ "aria-label": "Código fuente", tabindex: "0" }),
          ...(lang ? [lang()] : []),
        ],
      }),
    });
    const frame = requestAnimationFrame(() => view.dispatch({ effects: EditorView.scrollIntoView(doc.line(from).from, { y: "start", yMargin: 80 }) }));
    return () => { cancelAnimationFrame(frame); view.destroy(); };
  }, [text, language, line, end]);
  return <div className="code" ref={host} />;
}
