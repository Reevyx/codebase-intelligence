# Informe de tienda-ejemplo

Análisis 3, terminado el 2026-12-26 06:06:00 UTC. Commit `96003700a4c4`.

Cada afirmación indica cómo se sabe: *observado* en el código, *inferido* estáticamente, *hipótesis* sin verificar o *desconocido*.

## 1. Resumen ejecutivo

- Repositorio de 35 entradas y 237 líneas de código, escrito sobre todo en python, typescript, javascript. *(observado)* Evidencia: `backend/app/services/orders.py:1`, `web/src/api/client.ts:1`, `backend/app/main.py:1`
- Sus puntos de entrada principales parecen ser `backend/app/main.py` (instancia de aplicación FastAPI), `web/server.js` (el servidor empieza a escuchar), `native/main.go` (función main). *(inferido)* Evidencia: `backend/app/main.py:9`, `web/server.js:18`, `native/main.go:9`
- 2 archivos no se analizaron por completo; las conclusiones sobre ellos son limitadas. *(observado)* Evidencia: `backend/app/broken.py:1`, `web/src/broken.ts:1`

## 2. Propósito y capacidades

- El manifiesto describe «shop-web» así: Interfaz de la tienda *(observado)* Evidencia: `web/package.json:3`
- `backend/app/main.py` se documenta como: Servicio de pedidos de la tienda. *(observado)* Evidencia: `backend/app/main.py:1`
- Expone 4 rutas HTTP (express, fastapi). *(observado)* Evidencia: `backend/app/api/orders.py:9`, `backend/app/api/orders.py:15`, `web/server.js:5`, `web/server.js:8`
- Usa capacidades de servidor web mediante fastapi, express. *(inferido)* Evidencia: `backend/app/api/orders.py:1`, `web/server.js:1`
- Usa capacidades de interfaz mediante react, react-dom. *(inferido)* Evidencia: `web/src/App.tsx:1`, `web/src/main.tsx:1`
- Usa capacidades de persistencia mediante sqlite3. *(inferido)* Evidencia: `backend/app/db.py:1`

## 3. Tecnologías

- python: 12 archivos y 138 líneas. *(observado)* Evidencia: `backend/app/services/orders.py:1`
- typescript: 8 archivos y 61 líneas. *(observado)* Evidencia: `web/src/api/client.ts:1`
- javascript: 2 archivos y 22 líneas. *(observado)* Evidencia: `web/server.js:1`
- go: 1 archivos y 9 líneas. *(observado)* Evidencia: `native/main.go:1`
- java: 1 archivos y 7 líneas. *(observado)* Evidencia: `native/Order.java:1`
- fastapi se importa en 2 archivos (servidor web). *(observado)* Evidencia: `backend/app/api/orders.py:1`, `backend/app/main.py:4`
- express se importa en 1 archivos (servidor web). *(observado)* Evidencia: `web/server.js:1`
- react se importa en 1 archivos (interfaz). *(observado)* Evidencia: `web/src/App.tsx:1`
- react-dom se importa en 1 archivos (interfaz). *(observado)* Evidencia: `web/src/main.tsx:1`
- vitest se importa en 1 archivos (pruebas). *(observado)* Evidencia: `web/src/App.test.tsx:1`

## 4. Arquitectura y responsabilidades

```mermaid
flowchart LR
  m0["backend/app<br/>API"]
  m1["web/src<br/>Presentación"]
  m2["web<br/>API"]
  m3["native<br/>Sin clasificar"]
  m4["backend/tests<br/>Pruebas"]
  m5["tools<br/>Infraestructura"]
  m4 -->|2| m0
```

- `backend/app`: 10 archivos, 125 líneas. Capa: API (declara 2 rutas HTTP). *(observado)* Evidencia: `backend/app/services/orders.py:1`, `backend/app/main.py:1`, `backend/app/plugins.py:1`
- `web/src`: 8 archivos, 61 líneas. Capa: Presentación (importa librerías de interfaz). *(inferido)* Evidencia: `web/src/api/client.ts:1`, `web/src/App.tsx:1`, `web/src/App.test.tsx:1`
- `web`: 2 archivos, 22 líneas. Capa: API (declara 2 rutas HTTP). *(observado)* Evidencia: `web/server.js:1`, `web/render.js:1`
- `native`: 2 archivos, 16 líneas. Capa: Sin clasificar (no hay evidencia suficiente para asignar una capa). *(desconocido)* Evidencia: `native/main.go:1`, `native/Order.java:1`
- `backend/tests`: 1 archivos, 7 líneas. Capa: Pruebas (todos sus archivos son pruebas). *(observado)* Evidencia: `backend/tests/test_orders.py:1`
- `tools`: 1 archivos, 6 líneas. Capa: Infraestructura (el directorio se llama «tools»). *(hipótesis)* Evidencia: `tools/slug.py:1`
- `backend/tests` depende de `backend/app` (2 imports). *(observado)* Evidencia: `backend/tests/test_orders.py:1`, `backend/tests/test_orders.py:2`

## 5. Arranque y flujo de ejecución

- Punto de entrada `main` en `native/main.go`: función main. *(observado)* Evidencia: `native/main.go:9`
- Punto de entrada `app.listen` en `web/server.js`: el servidor empieza a escuchar. *(observado)* Evidencia: `web/server.js:18`
- Después llama a `express`. *(observado)* Evidencia: `web/server.js:3`
- Después llama a `express.Application.get`. *(inferido)* Evidencia: `web/server.js:5`
- Después llama a `express.Application.get`. *(inferido)* Evidencia: `web/server.js:8`
- Después llama a `express.Application.listen`. *(inferido)* Evidencia: `web/server.js:18`
- Punto de entrada `createRoot` en `web/src/main.tsx`: montaje de la interfaz React. *(observado)* Evidencia: `web/src/main.tsx:4`
- Después llama a `react-dom/client.createRoot`. *(observado)* Evidencia: `web/src/main.tsx:4`
- Después llama a `App`, que a su vez llama a `fetchOrders`, `ApiClient`, `ApiClient.constructor`, `ApiClient.get`. *(observado)* Evidencia: `web/src/main.tsx:4`
- Punto de entrada `app` en `backend/app/main.py`: instancia de aplicación FastAPI. *(observado)* Evidencia: `backend/app/main.py:9`
- Después llama a `fastapi.FastAPI`. *(observado)* Evidencia: `backend/app/main.py:9`
- Después llama a `Database`. *(observado)* Evidencia: `backend/app/main.py:11`
- Después llama a `Database`. *(inferido)* Evidencia: `backend/app/main.py:11`
- Después llama a `startup`, que a su vez llama a `Database.connect`, `configure`. *(observado)* Evidencia: `backend/app/main.py:24`

## 6. Rutas de llamada críticas

- `Database` (backend/app/db.py) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `backend/app/db.py:6`, `backend/app/db.py:19`, `backend/app/main.py:11`, `backend/tests/test_orders.py:6`
- `Database.__init__` (backend/app/db.py) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `backend/app/db.py:7`, `backend/app/db.py:19`, `backend/app/main.py:11`, `backend/tests/test_orders.py:6`
- `Database.query` (backend/app/db.py) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `backend/app/db.py:14`, `backend/app/services/orders.py:13`, `backend/app/services/orders.py:17`
- `get_db` (backend/app/db.py) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `backend/app/db.py:18`, `backend/app/api/orders.py:10`, `backend/app/api/orders.py:16`
- `OrderService` (backend/app/services/orders.py) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `backend/app/services/orders.py:5`, `backend/app/api/orders.py:11`, `backend/app/api/orders.py:17`, `backend/tests/test_orders.py:6`
- `OrderService.__init__` (backend/app/services/orders.py) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `backend/app/services/orders.py:8`, `backend/app/api/orders.py:11`, `backend/app/api/orders.py:17`, `backend/tests/test_orders.py:6`
- `render` (web/render.js) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `web/render.js:1`, `web/server.js:6`, `web/server.js:14`
- `ApiClient` (web/src/api/client.ts) recibe usos desde 2 lugares distintos. *(observado)* Evidencia: `web/src/api/client.ts:8`, `web/src/App.tsx:10`, `web/src/api/client.ts:21`

## 7. Dependencias externas e integraciones

- sqlite3: persistencia, usado en 1 archivos. *(inferido)* Evidencia: `backend/app/db.py:1`
- Variable de entorno `DATABASE_URL`. *(observado)* Evidencia: `backend/app/main.py:10`
- Variable de entorno `PORT`. *(observado)* Evidencia: `web/server.js:18`
- Variable de entorno `POSTGRES_PASSWORD`: declarada, sin lecturas detectadas en el código. *(observado)* Evidencia: `docker-compose.yml:5`
- Variable de entorno `VITE_API_URL`. *(observado)* Evidencia: `web/src/api/client.ts:21`

## 8. Modelos de datos y persistencia

- Modelo o tabla `orders` (sentencia CREATE TABLE). *(observado)* Evidencia: `backend/app/db.py:3`
- El acceso a datos pasa por sqlite3 en 1 archivos. *(inferido)* Evidencia: `backend/app/db.py:1`

## 9. Pruebas y lagunas de verificación

- Hay 2 archivos de prueba con vitest. *(observado)* Evidencia: `backend/tests/test_orders.py:1`, `web/src/App.test.tsx:1`
- 3 de 17 archivos con código son usados por alguna prueba. No equivale a cobertura de líneas. *(inferido)* Evidencia: `backend/app/db.py:1`, `backend/app/services/orders.py:1`, `web/src/api/client.ts:1`
- Archivos extensos sin ninguna prueba relacionada: `backend/app/main.py`, `backend/app/plugins.py`, `web/server.js`, `backend/app/api/orders.py`, `web/src/App.tsx`, `native/main.go`. *(inferido)* Evidencia: `backend/app/main.py:1`, `backend/app/plugins.py:1`, `web/server.js:1`, `backend/app/api/orders.py:1`, `web/src/App.tsx:1`, `native/main.go:1`

## 10. Riesgos arquitectónicos

- Dependencia circular entre 2 archivos: backend/app/cycle_a.py → backend/app/cycle_b.py → backend/app/cycle_a.py *(observado)* Evidencia: `backend/app/cycle_a.py:1`
- Archivo no analizado: error de sintaxis en la línea 1: invalid syntax *(observado)* Evidencia: `backend/app/broken.py:1`
- Excepción descartada en silencio (2 casos): se captura cualquier excepción y se descarta sin registrarla *(observado)* Evidencia: `backend/app/services/orders.py:22`, `web/server.js:15`

## 11. Próximas investigaciones

- 13 de 65 llamadas no tienen destino conocido; el motivo más frecuente es «el destino llega como parámetro». Añadir anotaciones de tipo en los puntos centrales aumentaría la precisión. *(observado)*
- Revisar a mano 3 construcciones dinámicas que el análisis estático no puede seguir. *(observado)* Evidencia: `backend/app/plugins.py:5`, `backend/app/plugins.py:14`, `web/server.js:12`
- Investigar `backend/app/main.py`: es el archivo más extenso sin pruebas relacionadas. *(inferido)* Evidencia: `backend/app/main.py:1`
