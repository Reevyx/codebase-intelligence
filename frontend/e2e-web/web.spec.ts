import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, type Page, test } from "@playwright/test";

const SHOTS = resolve(import.meta.dirname, "../../.cache/e2e-web/shots");
const SHOP = resolve(import.meta.dirname, "../../backend/tests/fixtures/shop");
const MORE = ["Código", "Cifras", "Carpetas", "Grafo", "API y flujos", "Diagnósticos", "Dependencias", "Pruebas", "Informe", "Ajustes"];
const menu = (page: Page, name: string | RegExp) => page.getByRole("navigation", { name: "Secciones" }).getByRole("button", { name, exact: true }).click();
let problems: string[];
let outside: string[];

test.beforeEach(async ({ page }) => {
  problems = []; outside = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
  page.on("request", (r) => { if (/^https?:/.test(r.url()) && new URL(r.url()).origin !== new URL(page.url() || r.url()).origin) outside.push(r.url()); });
  await page.goto("./");
  outside = [];  // la primera carga se cuenta desde una página en blanco
});
test.afterEach(() => { expect(problems).toEqual([]); });

test("una carpeta del equipo se analiza sin que nada salga de él", async ({ page }) => {
  await page.getByLabel("Carpeta del proyecto").setInputFiles(SHOP);
  await expect(page.locator(".intro h1")).toHaveText("shop", { timeout: 80_000 });
  await page.screenshot({ path: `${SHOTS}/vista.png` });
  await page.getByRole("button", { name: /Detalle técnico/ }).click();
  for (const name of [...MORE, "Código explicado", "Mapa", "Preguntar"]) {
    await menu(page, name);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForTimeout(500);
    await expect(page.locator(".failure, [role=alert]"), name).toHaveCount(0);
    await page.screenshot({ path: `${SHOTS}/${name.replaceAll(" ", "-")}.png` });
  }
  await menu(page, "Código explicado");
  await page.locator(".outline button").nth(1).click();
  await expect(page.locator(".explain .source, .filelist")).toBeVisible();
  await menu(page, "Preguntar");
  await page.getByLabel("Pregunta", { exact: true }).fill("¿Quién usa `OrderService`?");
  await page.getByRole("button", { name: "Investigar" }).click();
  await expect(page.locator(".answer .evidence").first()).toBeVisible();
  await menu(page, "Replicar con IA");
  await expect(page.getByRole("heading", { level: 2, name: /Tu encargo está listo/ })).toBeVisible();
  expect(outside).toEqual([]);
});

test("un ZIP se abre igual que la carpeta", async ({ page }) => {
  const zip = resolve(SHOTS, "../tienda.zip");
  mkdirSync(SHOTS, { recursive: true });
  execFileSync("python", ["-I", "-c", "import shutil,sys; shutil.make_archive(sys.argv[1][:-4], 'zip', sys.argv[2])", zip, SHOP]);
  await page.getByLabel("Archivo ZIP").setInputFiles(zip);
  await expect(page.locator(".intro h1")).toHaveText(/tienda/, { timeout: 80_000 });
  await expect(page.locator(".part").first()).toBeVisible();
});

for (const [i, name] of ["juego", "react", "fastapi"].entries())
  test(`ejemplo de GitHub: ${name}`, async ({ page }) => {
    await page.locator(".card").nth(i).click();
    await expect(page.locator(".intro")).toBeVisible({ timeout: 80_000 });
    await page.screenshot({ path: `${SHOTS}/ejemplo-${name}.png` });
    if (name === "juego") { await menu(page, "Escenas y objetos"); await expect(page.getByText("Escenas (28)")).toBeVisible(); }
    await menu(page, "Replicar con IA");
    await expect(page.getByRole("heading", { level: 2, name: /Tu encargo está listo/ })).toBeVisible();
    expect(outside.filter((u) => !/^https:\/\/(api\.github|raw\.githubusercontent)\.com\//.test(u))).toEqual([]);
  });

test("pantalla de teléfono sin desbordes", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  expect(await fits()).toBe(true);
  await page.screenshot({ path: `${SHOTS}/movil-inicio.png` });
  await page.getByLabel("Carpeta del proyecto").setInputFiles(SHOP);
  await expect(page.locator(".intro")).toBeVisible({ timeout: 80_000 });
  for (const name of ["Resumen", "Código explicado", "Mapa", "Preguntar", "Replicar con IA"]) {
    await menu(page, name);
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${SHOTS}/movil-${name.replaceAll(" ", "-")}.png` });
    expect(await fits(), name).toBe(true);
  }
});

test("lo examinado sigue ahí al volver, y se puede quitar", async ({ page, context }) => {
  test.setTimeout(170_000);
  const saved = page.getByText("Se guarda en este navegador", { exact: false });
  await page.getByLabel("Carpeta del proyecto").setInputFiles(SHOP);
  await expect(page.locator(".intro h1")).toHaveText("shop", { timeout: 80_000 });
  await menu(page, "Código explicado");
  await page.locator(".filelist button").first().click();
  const file = await page.locator(".explain h2").textContent();
  await page.waitForTimeout(400);
  await page.getByRole("button", { name: "Proyectos" }).click();
  await expect(saved).toBeVisible({ timeout: 30_000 });
  await page.close();

  const again = await context.newPage();  // pestaña nueva: la memoria de la anterior ya no existe
  again.on("pageerror", (e) => problems.push(e.message));
  await again.goto("./");
  const row = again.locator(".recent-open").first();
  await expect(row).toContainText(`ibas por ${file}`);
  await again.screenshot({ path: `${SHOTS}/vuelta.png` });
  await row.click();
  await expect(again.locator(".explain h2")).toHaveText(file!, { timeout: 60_000 });
  await expect(again.locator(".cm-content")).not.toBeEmpty();
  await again.getByRole("button", { name: "Proyectos" }).click();
  await again.getByRole("button", { name: /^Quitar shop/ }).click();
  await again.getByRole("button", { name: "Sí, quitar" }).click();
  await expect(again.locator(".recent")).toHaveCount(0);
  await again.waitForTimeout(2500);
  await again.reload();
  await again.waitForTimeout(12_000);
  await expect(again.locator(".recent")).toHaveCount(0);
});

test("con dos pestañas solo escribe una, y ninguna pisa lo que guardó la otra", async ({ page, context }) => {
  test.setTimeout(170_000);
  const says = (p: Page, text: string) => expect(p.getByText(text, { exact: false })).toBeVisible({ timeout: 40_000 });
  await page.getByLabel("Carpeta del proyecto").setInputFiles(SHOP);
  await expect(page.locator(".intro h1")).toHaveText("shop", { timeout: 80_000 });
  await page.getByRole("button", { name: "Proyectos" }).click();
  await says(page, "Se guarda en este navegador");

  const second = await context.newPage();
  await second.goto("./");
  await says(second, "en otra pestaña");
  await page.close();
  await says(second, "Se guarda en este navegador");  // al cerrarse la primera, sigue guardando la segunda

  const third = await context.newPage();
  await third.goto("./");
  await says(third, "en otra pestaña");
  await second.getByRole("button", { name: /^Quitar shop/ }).click();  // sin haberlo abierto en esta pestaña
  await second.getByRole("button", { name: "Sí, quitar" }).click();
  await expect(second.locator(".recent")).toHaveCount(0);
  await second.waitForTimeout(2500);
  await second.close();
  await says(third, "Otra pestaña guardó cambios");
});
