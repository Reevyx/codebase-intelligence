/** Iconos de trazo de 24 px, dibujados para esta interfaz. */
const PATHS = {
  vista: "M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z",
  piezas: "M9 4h6v3.2a1.8 1.8 0 1 0 0 3.6V14h-3.2a1.8 1.8 0 1 1-3.6 0H5V8h3.2A1.8 1.8 0 0 0 9 6zM5 14v6h14v-6h-4",
  juego: "M7 8h10a4 4 0 0 1 4 4.5l-.6 4a2.3 2.3 0 0 1-4 1.2L15 16H9l-1.4 1.7a2.3 2.3 0 0 1-4-1.2l-.6-4A4 4 0 0 1 7 8zM8 10.5v3M6.5 12h3M15.5 11.2h.01M17.5 13h.01",
  mapa: "M6 8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM18 11.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM9 20.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM8.4 6.6l7.2 1.8M6.6 8.4l1.8 7.2M16.4 11l-5.6 5.3",
  replicar: "M9 9h11v11H9zM5 15H4V4h11v1M14.5 12v5M12 14.5h5",
  preguntar: "M4 5h16v11h-8l-4.5 4V16H4zM10 9a2 2 0 1 1 2.6 1.9c-.4.2-.6.5-.6 1M12 13.6h.01",
  carpeta: "M3 6h6l2 2.5h10V19H3z",
  enlace: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
  bajar: "M12 4v11M7.5 10.5 12 15l4.5-4.5M5 19h14",
  copiar: "M8 8h11v12H8zM5 16V4h11",
  hecho: "M5 12.5 10 17 19 7",
} as const;
export type IconName = keyof typeof PATHS;
export const Icon = ({ name, size = 18 }: { name: IconName; size?: number }) => (
  <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[name]} /></svg>
);
