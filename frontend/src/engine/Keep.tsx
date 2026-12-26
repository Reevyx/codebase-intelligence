import { useEngine } from "./client";

const PROBLEMS: Record<string, string> = {
  full: "No queda espacio en el navegador: lo último que abriste no se recordará.",
  other: "Tienes esta página abierta en otra pestaña. Lo que abras en esta no se guardará.",
  stale: "Otra pestaña guardó cambios que esta no conoce. Recarga la página para seguir guardando.",
  off: "Este navegador no deja guardar, quizá por ser una ventana privada. Todo se olvidará al cerrar.",
};
/** Dice si lo examinado se está guardando. Con `alert` solo aparece si hay un problema. */
export default function Keep({ alert = false }: { alert?: boolean }) {
  const { keep } = useEngine();
  const bad = PROBLEMS[keep];
  if (bad) return <p className="banner">{bad}</p>;
  return alert || !keep ? null : <p className="muted keep">{keep === "saving" ? "Guardando…" : "Se guarda en este navegador, sin subir nada. Si borras sus datos, se pierde."}</p>;
}
