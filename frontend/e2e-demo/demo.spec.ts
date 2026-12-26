import { resolve } from "node:path";
import { expect, type Page, test } from "@playwright/test";

const SHOTS = resolve(import.meta.dirname, "../../.cache/demo-shots");
const SECTIONS = ["Resumen", "Preguntar", "Arquitectura", "Informe", "Código", "Grafo", "API y flujos", "Diagnósticos", "Dependencias", "Pruebas", "Versiones", "Ajustes"];
const go = (page: Page, name: string) => page.getByRole("navigation", { name: "Secciones" }).getByRole("button", { name, exact: true }).click();
let problems: string[];

test.beforeEach(async ({ page }) => {
  problems = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
  page.on("requestfailed", (r) => problems.push(r.url()));
  await page.goto("./");
  await expect(page.locator(".projects button")).toHaveCount(1);
  await page.screenshot({ path: `${SHOTS}/inicio.png` });
  await page.locator(".projects button").click();
  await expect(page.getByRole("heading", { level: 1, name: "Resumen" })).toBeVisible();
});
test.afterEach(() => { expect(problems).toEqual([]); });

test("todas las secciones cargan sin errores", async ({ page }) => {
  for (const name of SECTIONS) {
    await go(page, name);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForTimeout(500);
    await expect(page.locator(".failure, [role=alert]")).toHaveCount(0);
    await page.screenshot({ path: `${SHOTS}/${name.replaceAll(" ", "-")}.png` });
  }
});

test("busca, inspecciona y pregunta", async ({ page }) => {
  await page.getByRole("searchbox").fill("OrderService");
  await page.locator(".results li button").first().click();
  for (const tab of ["Quién lo llama", "A quién llama", "Impacto", "En ejecución"]) {
    await page.locator(".inspector").getByRole("button", { name: tab }).click();
    await page.waitForTimeout(200);
    await expect(page.locator(".failure, [role=alert]")).toHaveCount(0);
  }
  await page.screenshot({ path: `${SHOTS}/inspector.png` });
  await go(page, "Preguntar");
  await page.getByLabel("Pregunta", { exact: true }).fill("¿Quién usa `OrderService`?");
  await page.getByRole("button", { name: "Investigar" }).click();
  await expect(page.locator(".answer h2")).toContainText("OrderService");
  await page.getByLabel("Pregunta", { exact: true }).fill("¿Algo que no está grabado?");
  await page.getByRole("button", { name: "Investigar" }).click();
  await expect(page.getByText(/solo se responden las preguntas sugeridas/)).toBeVisible();
});

test("compara versiones, exporta el informe y cabe en un móvil", async ({ page }) => {
  await go(page, "Versiones");
  await page.getByLabel("Base").selectOption("v1");
  await page.getByRole("button", { name: "Comparar", exact: true }).click();
  await expect(page.getByRole("button", { name: /order_label/ }).first()).toBeVisible();
  await go(page, "Informe");
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Exportar Markdown" }).click()]);
  expect(file.suggestedFilename()).toBe("informe.md");
  await go(page, "Resumen");
  await page.setViewportSize({ width: 400, height: 850 });
  await expect(page.getByRole("button", { name: "Arquitectura", exact: true })).toBeInViewport();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: `${SHOTS}/movil.png` });
});
