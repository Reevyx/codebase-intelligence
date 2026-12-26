import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";

/** Copia el repositorio de prueba y le da dos versiones en Git. Todo queda dentro de .cache/e2e. */
export default function setup() {
  const root = resolve(import.meta.dirname, "../../.cache/e2e/repos");
  const repo = join(root, "shop");
  rmSync(root, { recursive: true, force: true });
  mkdirSync(root, { recursive: true });
  cpSync(resolve(import.meta.dirname, "../../backend/tests/fixtures/shop"), repo, { recursive: true });
  const git = (...args: string[]) => execFileSync("git", ["-c", "safe.directory=*", "-c", "user.name=prueba", "-c", "user.email=prueba@example.invalid", "-c", "core.autocrlf=false", ...args], { cwd: repo, stdio: "pipe" });
  git("init", "-q", "-b", "main");
  git("add", "-A");
  git("commit", "-q", "-m", "primera version");
  git("tag", "v1");
  const file = join(repo, "backend/app/services/orders.py");
  writeFileSync(file, `${readFileSync(file, "utf8")}\n\ndef funcion_nueva(dato):\n    return dato\n`);
  git("commit", "-q", "-am", "segunda version");
}
