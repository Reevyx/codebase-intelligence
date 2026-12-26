import type { Piece } from "./api";

/** Papel que cumple cada parte. El mismo color e icono en todas las pantallas. */
export type Role = "jugador" | "mundo" | "logica" | "interfaz" | "sonido" | "datos" | "api" | "apoyo";
const ROLES: Record<Role, { name: string; what: string; soft?: [string, string]; path: string }> = {
  jugador: { name: "Jugador y controles", what: "Lo que maneja quien juega", soft: ["Acciones", "Lo que se puede hacer"], path: "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 21a7.5 7.5 0 0 1 15 0" },
  mundo: { name: "Mundo y enemigos", what: "Lo que rodea a quien juega", soft: ["Contenido", "Los elementos que se manejan"], path: "M3 19l6-10 4 6 2.5-3.5L21 19zM17 7.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z" },
  logica: { name: "Reglas del juego", what: "Lo que decide qué pasa", soft: ["Lógica", "Las reglas y operaciones"], path: "M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5" },
  api: { name: "Comunicación", what: "Lo que entra y sale por la red", path: "M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4" },
  datos: { name: "Datos", what: "Lo que se guarda y se recupera", path: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3zM5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3" },
  interfaz: { name: "Interfaz y efectos", what: "Lo que se ve en la pantalla", soft: ["Interfaz", "Lo que se ve y se toca"], path: "M3 5h18v14H3zM3 9.5h18M6 7.2h.01M8.5 7.2h.01" },
  sonido: { name: "Sonido", what: "Música y efectos", path: "M4 9.5h3.5L12 5.5v13l-4.500-4H4zM15.500 9a4 4 0 0 1 0 6M18 6.500a8 8 0 0 1 0 11" },
  apoyo: { name: "Apoyo", what: "Herramientas que usan las demás partes", path: "M14.500 6.500a4 4 0 0 1 5-3.800l-2.700 2.700 1.800 1.800 2.700-2.700a4 4 0 0 1-5.300 4.900L8 17.500A2.100 2.100 0 1 1 5 14.500l8-8z" },
};
const ORDER = Object.keys(ROLES) as Role[];
export const roleOf = (p: Piece): Role => (p.role && p.role in ROLES ? p.role : "logica");
export const roleColor = (r: Role) => `var(--r-${r})`;
export const roleText = (r: Role, game: boolean): [string, string] => (!game && ROLES[r].soft) || [ROLES[r].name, ROLES[r].what];

export const RoleIcon = ({ role, size = 18 }: { role: Role; size?: number }) => (
  <span className="role" style={{ "--c": roleColor(role), width: size + 14, height: size + 14 } as React.CSSProperties} aria-hidden="true">
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={ROLES[role].path} /></svg>
  </span>
);

/** Partes agrupadas por papel, en un orden fijo. */
export const byRole = (pieces: Piece[]) => ORDER.map((r) => [r, pieces.filter((p) => roleOf(p) === r)] as const).filter(([, ps]) => ps.length > 0);
