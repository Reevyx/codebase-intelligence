// Compila la página de GitHub Pages en frontend/dist-web: monta el motor, compila la interfaz y los junta.
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const front = resolve(root, "frontend");
const venv = [resolve(root, "backend/.venv/Scripts/python.exe"), resolve(root, "backend/.venv/bin/python")].find(existsSync);
execFileSync(venv ?? "python", [resolve(root, "web/montar.py")], { stdio: "inherit" });
execFileSync(process.execPath, [resolve(front, "node_modules/vite/bin/vite.js"), "build", "--mode", "web"], { stdio: "inherit", cwd: front });
cpSync(resolve(front, "engine"), resolve(front, "dist-web/engine"), { recursive: true });
writeFileSync(resolve(front, "dist-web/.nojekyll"), "");
