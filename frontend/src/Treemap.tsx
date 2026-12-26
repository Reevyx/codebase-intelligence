import { useEffect, useRef, useState } from "react";

export interface Tile { id: string; title: string; note: string; value: number; color: string }
interface Box { x: number; y: number; w: number; h: number }

/** Reparte un rectángulo en áreas proporcionales, lo más cuadradas posible. */
export function squarify(values: number[], W: number, H: number): Box[] {
  const total = values.reduce((a, b) => a + b, 0) || 1;
  const area = values.map((v) => (v / total) * W * H);
  const out: Box[] = [];
  let [x, y, w, h] = [0, 0, W, H];
  for (let i = 0; i < area.length;) {
    const side = Math.min(w, h) || 1;
    const worst = (row: number[]) => { const s = row.reduce((a, b) => a + b, 0); return Math.max(...row.map((r) => Math.max((side * side * r) / (s * s), (s * s) / (side * side * r)))); };
    let row = [area[i]!];
    while (i + row.length < area.length && worst([...row, area[i + row.length]!]) <= worst(row)) row = [...row, area[i + row.length]!];
    const thick = row.reduce((a, b) => a + b, 0) / side;
    let at = 0;
    for (const r of row) {
      const len = r / thick;
      out.push(w >= h ? { x, y: y + at, w: thick, h: len } : { x: x + at, y, w: len, h: thick });
      at += len;
    }
    if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
    i += row.length;
  }
  return out;
}

export function Treemap({ tiles, onPick, label }: { tiles: Tile[]; onPick: (id: string) => void; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 1000, h: 400 });
  useEffect(() => {
    if (!host.current || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(([e]) => e && setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    o.observe(host.current);
    return () => o.disconnect();
  }, []);
  const sorted = [...tiles].sort((a, b) => b.value - a.value);
  const top = sorted[0]?.value ?? 1;
  const boxes = squarify(sorted.map((t) => Math.max(t.value, top * 0.025)), size.w, size.h);  // las diminutas siguen siendo pulsables
  return (
    <div className="treemap" ref={host} role="group" aria-label={label}>
      {sorted.map((t, i) => {
        const b = boxes[i]!;
        return (
          <button key={t.id} className="tile" title={`${t.title}: ${t.note}`} aria-label={`${t.title}, ${t.note}`} onClick={() => onPick(t.id)}
            style={{ left: b.x, top: b.y, width: Math.max(b.w - 4, 6), height: Math.max(b.h - 4, 6), "--c": t.color } as React.CSSProperties}>
            {b.w > 74 && b.h > 34 && <b>{t.title}</b>}{b.w > 90 && b.h > 58 && <small>{t.note}</small>}
          </button>
        );
      })}
    </div>
  );
}
