import { resolve } from "node:path";
import { expect, type Page, test } from "@playwright/test";

const REPO = resolve(import.meta.dirname, "../../.cache/e2e/repos/shop");
const shot = (page: Page, name: string) => page.screenshot({ path: resolve(import.meta.dirname, `../../.cache/e2e/shots/${name}.png`) });
const go = async (page: Page, name: string, title: string | RegExp) => {
  await page.getByRole("navigation", { name: "Secciones" }).getByRole("button", { name, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
};

test.describe.configure({ mode: "serial" });
let page: Page;
const problems: string[] = [];

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  page.on("pageerror", (e) => problems.push(`excepción: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`consola: ${m.text()}`); });
});
test.afterAll(async () => { await page.close(); });
test.afterEach(() => { expect(problems.splice(0)).toEqual([]); });

test("abre y analiza un repositorio local", async ({ request }) => {
  for (const p of await (await request.get("/api/projects")).json()) expect((await request.delete(`/api/projects/${p.id}`)).ok()).toBe(true);
  await page.goto("/");
  await page.getByLabel(/O pega un enlace de GitHub/).fill(REPO);
  const step = page.waitForSelector(".work-steps [aria-current=step]");  // desde antes de pulsar: con los hechos ya guardados dura un instante
  await page.getByRole("button", { name: "Abrir", exact: true }).click();
  await step;  // la espera cuenta lo que hace
  await expect(page.locator(".intro h1")).toHaveText("shop", { timeout: 30_000 });  // se analiza solo
  await expect(page.locator(".part").first()).toBeVisible();
  await shot(page, "01-vista");
  await page.getByRole("button", { name: /Detalle técnico/ }).click();
  await go(page, "Cifras", "Cifras del análisis");
  await expect(page.getByText("Llamadas con destino conocido")).toBeVisible();
});

test("elige una pieza y copia el encargo para una IA", async () => {
  await go(page, "Resumen", "shop");
  await page.locator(".part").first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Código explicado" })).toBeVisible();
  const title = await page.locator(".detail h2").textContent();
  await page.locator(".filelist button").first().click();
  await expect(page.locator(".explain .source")).toBeVisible();
  await page.locator(".fn").first().click();
  await expect(page.locator(".code-side .cm-hit-first")).toBeVisible();  // la función señalada se ve en el código
  await shot(page, "01a-lector");
  await page.locator(".crumb").click();
  await page.getByRole("button", { name: "Replicar esta parte" }).click();
  await expect(page.getByRole("heading", { level: 2, name: /Tu encargo está listo/ })).toBeVisible();
  await expect(page.locator(".choose input:checked")).toHaveCount(1);
  await page.getByRole("radio", { name: /Exacto/ }).check();
  await expect(page.locator(".result:not(.stale) .messages pre").first()).toContainText(title!);
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.getByRole("button", { name: /^Copiar/ }).first().click();
  expect((await page.evaluate(() => navigator.clipboard.readText())).replaceAll("\r\n", "\n")).toBe(await page.locator(".messages pre").first().textContent());
  await shot(page, "01b-replicar");
  await go(page, "Mapa", "Mapa");
  await page.waitForTimeout(800);
  await shot(page, "01c-mapa");
});

test("busca un símbolo y llega a su código, sus llamadas y su impacto", async () => {
  await page.keyboard.press("Control+k");
  await page.keyboard.type("OrderService");
  await page.locator(".results li button").first().click();
  const inspector = page.getByRole("complementary").filter({ has: page.locator(".cm-editor") });
  await expect(inspector.getByRole("heading", { level: 2 })).toHaveText(/OrderService/);
  await expect(inspector.locator(".cm-hit-first")).toContainText("class OrderService");
  await shot(page, "02-inspector");
  await inspector.getByRole("button", { name: "Impacto" }).click();
  await expect(inspector.getByText(/orders\.py/).first()).toBeVisible();
  await shot(page, "03-impacto");
});

test("busca texto exacto y abre la línea", async () => {
  await page.getByRole("searchbox").fill("class OrderService");
  await page.getByRole("button", { name: "Texto exacto" }).click();
  await page.locator(".results li button").first().click();
  await expect(page.locator(".cm-hit-first")).toContainText("class OrderService");
});

test("responde con citas y guarda el historial", async () => {
  await go(page, "Preguntar", /Preguntar/);
  await page.getByLabel("Pregunta", { exact: true }).fill("¿Quién usa `OrderService`?");
  await page.getByRole("button", { name: "Investigar" }).click();
  await expect(page.locator(".answer .evidence").first()).toBeVisible();
  await expect(page.locator(".history li")).toHaveCount(1);
  await shot(page, "04-preguntar");
  await page.reload();
  await expect(page.locator(".answer h2")).toContainText("OrderService");
});

test("arquitectura y grafo se dibujan", async () => {
  await go(page, "Carpetas", "Carpetas");
  await expect(page.locator(".graph canvas").first()).toBeVisible();
  await page.locator(".graph-side .sym").first().click();
  await page.waitForTimeout(800);
  await shot(page, "05-arquitectura");
  await go(page, "Grafo", /Grafo/);
  await expect(page.getByText(/nodos?, \d+ relaci/)).toBeVisible();
  await page.waitForTimeout(1500);
  await shot(page, "06-grafo");
  await page.getByRole("button", { name: "Símbolos", exact: true }).click();
  await expect(page.getByText(/nodos?, \d+ relaci/)).toBeVisible();
});

test("explorador de archivos", async () => {
  await go(page, "Código", "Código");
  await page.getByLabel("Filtrar archivos").fill("db.py");
  await page.getByRole("button", { name: "backend/app/db.py" }).click();
  await expect(page.locator(".cm-editor")).toBeVisible();
  await page.getByLabel("Filtrar archivos").fill("");
  await shot(page, "07-codigo");
});

test("sigue una ruta HTTP hasta sus efectos", async () => {
  await go(page, "API y flujos", /API/);
  await page.locator(".routes button:not([disabled])").filter({ hasText: "POST" }).first().click();
  await expect(page.getByText(/Alcanza \d+/)).toBeVisible();
  await shot(page, "08-flujo");
});

test("diagnósticos, dependencias, pruebas e informe", async () => {
  await go(page, "Diagnósticos", "Diagnósticos");
  await shot(page, "09-diagnosticos");
  await page.getByRole("button", { name: /^Ciclos/ }).click();
  await expect(page.getByText(/cycle_a\.py/).first()).toBeVisible();
  await go(page, "Dependencias", /Dependencias/);
  await page.locator("td .sym").first().click();
  await page.getByRole("button", { name: "Preparar consulta" }).click();
  await expect(page.getByText(/Esto es lo que saldrá de tu equipo|dependencia interna o privada/)).toBeVisible();
  await shot(page, "10-dependencias");
  await go(page, "Pruebas", "Pruebas");
  await shot(page, "11-pruebas");
  await go(page, "Informe", /Informe/);
  await expect(page.locator(".report .claim").first()).toBeVisible();
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Exportar Markdown" }).click()]);
  expect(file.suggestedFilename()).toMatch(/\.md$/);
});

test("ejecuta las pruebas aisladas solo tras autorizarlo y muestra lo observado", async ({ request }) => {
  test.setTimeout(120_000);
  const ready = (await (await request.get("/api/capabilities")).json()).execution.available;
  await go(page, "Pruebas", "Pruebas");
  const start = page.getByRole("button", { name: "Autorizar y ejecutar" });
  if (!ready) {
    await expect(page.getByText(/sandbox\.ps1/)).toBeVisible();
    await expect(start).toHaveCount(0);
    return;
  }
  await page.getByLabel(/Paquetes de PyPI/).fill("");
  await start.scrollIntoViewIfNeeded();
  await shot(page, "11b-permiso");
  await start.click();
  await expect(page.getByText(/1 fallida\. Pasaron/)).toBeVisible({ timeout: 90_000 });
  await expect(page.locator(".execution pre").first()).toContainText("NoneType");
  await shot(page, "11c-ejecucion");
  await page.getByRole("button", { name: "Contraste con el análisis" }).click();
  await expect(page.getByText(/ocurrieron tal cual/)).toBeVisible();
  await page.getByRole("button", { name: "Cobertura", exact: true }).click();
  await page.locator(".execution td .sym").filter({ hasText: "db.py" }).click();
  await shot(page, "11d-cobertura");
  await page.getByRole("searchbox").fill("OrderService.find");
  await page.locator(".results li button").first().click();
  await page.locator(".inspector").getByRole("button", { name: "En ejecución" }).click();
  await expect(page.getByText(/1 prueba pasó por aquí/)).toBeVisible();
  await shot(page, "11e-inspector");
});

test("compara dos versiones", async () => {
  await go(page, "Versiones", /Comparar/);
  await page.getByLabel("Base").selectOption("v1");
  await page.getByLabel("Nueva").selectOption("main");
  await page.getByRole("button", { name: "Comparar", exact: true }).click();
  await expect(page.getByRole("button", { name: /funcion_nueva/ }).first()).toBeVisible({ timeout: 30_000 });
  await shot(page, "12-versiones");
});

test("tema oscuro y pantalla estrecha sin desbordes", async () => {
  await go(page, "Resumen", "shop");
  const other = page.getByRole("button", { name: "Tema oscuro" });
  if (await other.isVisible()) await other.click();
  await go(page, "Carpetas", "Carpetas");
  await page.waitForTimeout(800);
  await shot(page, "13-oscuro");
  await go(page, "Resumen", "shop");
  await page.setViewportSize({ width: 400, height: 850 });
  await page.locator(".inspector .close").click();
  await expect(page.locator(".inspector")).toHaveCount(0);
  await shot(page, "14-estrecho");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });
});

test("ajustes: exclusiones, capacidades y quitar el proyecto sin tocar la carpeta", async () => {
  await go(page, "Ajustes", /Ajustes/);
  await page.getByLabel("Reglas de exclusión").fill("native/");
  await page.getByRole("button", { name: "Guardar exclusiones" }).click();
  await expect(page.getByText(/^Guardado/)).toBeVisible();
  await shot(page, "15-ajustes");
  await page.getByRole("button", { name: "Quitar proyecto" }).click();
  await page.getByRole("button", { name: /^Sí, quitar/ }).click();
  await expect(page.getByLabel(/O pega un enlace de GitHub/)).toBeVisible();
  await shot(page, "16-inicio");
});
