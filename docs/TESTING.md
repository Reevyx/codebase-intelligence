# Pruebas

```powershell
scripts\test.ps1            # todo salvo el benchmark
scripts\test.ps1 -Offline   # sin las que usan internet
scripts\test.ps1 -Rapido    # sin navegador
scripts\test.ps1 -Perf      # añade el benchmark
```

| Archivo | Qué protege |
|---|---|
| `test_linker.py` | Repositorio `fixtures/shop` anotado a mano: 37 llamadas y 22 imports. Falla si falta o sobra una relación. |
| `test_types.py` | Tipos, fixtures de pytest, paquete propio y prefijos de router. También que lo dudoso no se adivine. |
| `test_types_js.py` | Lo mismo en JavaScript y TypeScript. |
| `test_go_java.py` | Go y Java: tipos, sobrecargas, clases interiores, librerías, manifiestos y rutas. |
| `test_analyzers.py` | Casos difíciles de cada lenguaje. |
| `test_ingestion.py` | Exclusiones, Git, archivos comprimidos, incremental y cancelación. |
| `test_security.py` | Escapes de ruta, secretos, origen de peticiones y SSRF. |
| `test_insight.py` | Informe, preguntas, impacto, flujos y comparación. |
| `test_execution.py` | Permisos, plan, traza falsificada y contraste. Las `sandbox` usan el entorno real con código hostil, y se omiten si no está preparado. |
| `test_games.py` | Godot, Unity, Unreal, juegos instalados, piezas y encargos. |
| `test_api.py`, `test_ai.py`, `test_research.py` | API, IA simulada e investigación. Una prueba `live` consulta internet. |
| `test_web.py` | Guardar y recuperar en el navegador: sin secretos, sin proyectos a medias y con datos dañados. |
| `test_perf.py` | Benchmark (`-m perf`). |
| `frontend/src/app.test.tsx` | Navegación, texto sin HTML, errores y consentimiento de IA. |
| `frontend/e2e-web/web.spec.ts` | La página publicada. |
| `frontend/e2e/app.spec.ts` | Recorrido completo en Edge, sin errores de consola. Deja capturas en `.cache/e2e/shots`. |

El e2e usa el Edge instalado y el puerto 8799, con datos propios en `.cache/e2e`.

## Exactitud en código real

Se eligen 100 llamadas al azar y se anota su destino leyendo el código, antes de ver el resultado del programa. Las anotó una IA, no una persona. Los datos y el método están en `benchmarks/exactitud/`.

Llamadas cuyo destino está en el propio repositorio:

| Repositorio | Versión | Correctas | Destino equivocado | Sin resolver |
|---|---|---|---|---|
| `click` 433aba86 | antes de las mejoras | 17 de 33 | 13 | 3 |
| `click` 433aba86 | actual | 33 de 33 | 0 | 0 |
| `flask` 49943b5a | antes de las mejoras | 12 de 27 | 10 | 5 |
| `flask` 49943b5a | **primera pasada, a ciegas** | **25 de 27** | **0** | **2** |
| `flask` 49943b5a | actual | 27 de 27 | 0 | 0 |

| `hono` 4e045df8 (TypeScript) | antes de las mejoras | 24 de 28 | 0 | 4 |
| `hono` 4e045df8 | actual | 26 de 28 | 0 | 2 |
| `ky` 1feef4d0 (TypeScript) | antes de las mejoras | 41 de 44 | 0 | 3 |
| `ky` 1feef4d0 | **primera pasada, a ciegas** | **41 de 44** | **0** | **3** |
| `ky` 1feef4d0 | actual | 44 de 44 | 0 | 0 |
| `mux` db9d1d00 (Go) | **primera pasada, a ciegas** | **44 de 46** | **0** | **2** |
| `mux` db9d1d00 | actual | 46 de 46 | 0 | 0 |
| `gson` e44a74aa (Java) | **primera pasada, a ciegas** | **56 de 56** | **0** | **0** |
| `gson` e44a74aa | actual | 56 de 56 | 0 | 0 |

**La cifra honesta es la de la pasada a ciegas.** Las demás usan ejemplos que sirvieron para corregir el programa. Con 27 a 56 casos el margen es amplio, y todos estos proyectos declaran bien sus tipos: en código sin tipos habrá más «desconocidos».

Las 2 de `mux` eran conversiones a un tipo propio, `headerMatcher(x)`, que no creaban ninguna relación. El evaluador las llama «error» porque hay otra llamada en la misma línea; el programa no afirmaba nada falso.

En las llamadas hacia fuera del repositorio o dinámicas, ninguna versión inventó un destino interno. Sin resolver, a ciegas y ahora:

| Repositorio | Llamadas externas o dinámicas | A ciegas | Actual |
|---|---|---|---|
| `click` | 67 | — | 4 |
| `flask` | 73 | — | 14 |
| `hono` | 72 | — | 10 |
| `ky` | 56 | 17 | 5 |
| `mux` | 54 | 0 | 0 |
| `gson` | 44 | 7 | 1 |

Sobre todas las llamadas, las que quedan sin resolver:

| Repositorio | Antes | Actual |
|---|---|---|
| `click` | 1.763 | 719 |
| `flask` | 1.602 | 465 |
| `hono` | 21.081 | 9.242 |
| `ky` | 8.239 | 4.294 |

**Lo que este examen no ve.** Comprueba que la relación correcta esté, pero no si sobra otra. Así se escapó un fallo ya corregido: `new Externa.Interna()` creaba además una relación con `Externa`. Apareció al comparar todas las relaciones entre versiones.

**Relaciones deducidas por tipos.** Para vigilar lo que sobra se leyó una muestra de relaciones en repositorios no usados para corregir:

| Repositorio | Relaciones leídas | Correctas |
|---|---|---|
| `zod` (TypeScript) | 45 | 45 |
| `jsoup` (Java) | 45 | 45 |
| `urfave/cli` (Go) | 35 | 35 |

`muestra.py`, `muestra_ts.py` y `muestra_go_java.py` sortean las llamadas de cada lenguaje. `comparar.py` lista las relaciones que cambian entre dos análisis.

```powershell
cd backend; $env:PYTHONPATH='.'
.venv\Scripts\python ..\benchmarks\exactitud\evaluar.py CARPETA_DE_FLASK ..\benchmarks\exactitud\flask-49943b5a.json ..\.cache\exactitud
```

La carpeta debe contener exactamente ese commit.

## Contraste con ejecuciones reales

Medido el 2026-12-26 ejecutando las pruebas de cada proyecto en el entorno aislado. Se comparan las llamadas deducidas por el análisis con las que ocurrieron. No hay anotación humana: decide el intérprete de Python.

| | `click` | `flask` |
|---|---|---|
| Pruebas | 2.699 correctas, 24 omitidas, 2 fallos previstos | 493 correctas, 1 fallida |
| Líneas ejecutadas | 5.551 de 6.990 | 3.583 de 4.240 |
| Llamadas internas deducidas | 3.486 | 1.634 |
| No alcanzadas por las pruebas | 329 | 178 |
| Ocurrieron tal cual | 3.079 | 891 |
| Acabaron en una subclase | 11 | 18 |
| Llegaron a través de otro código, como un decorador | 30 | 490 |
| Clases sin constructor propio que observar | 35 | 45 |
| **No se vieron** | **2** | **12** |
| Relaciones vistas solo al ejecutar | 1.843 | 1.389 |

Se leyeron las 14 que no se vieron y ninguna es un destino mal deducido:

- En `click`, las pruebas sustituyen esas 2 funciones por otras.
- En `flask`, 11 llevan a `ProxyMixin`, una clase declarada solo para los tipos. La otra pasa por un decorador y acaba en una subclase.

El fallo de `flask` se debe a que el entorno no copia `tests/test_apps/.env`.

De lo visto solo al ejecutar, la mayor parte es dinámica por naturaleza: funciones devueltas por otra (1.081 y 950), propiedades y llamadas implícitas.

## Réplicas a partir del encargo

Medido el 2026-12-26 con seis juegos públicos de Godot de cinco autores. Se genera el encargo en el nivel «Estructura», se construye el proyecto usando **solo ese texto** y se compara línea a línea con el original.

| Juego | Escenas | Código |
|---|---|---|
| `ArmanKianian/Godot_Asteroids` | 291 de 291 | 183 de 184 |
| `ArmanKianian/Godot_Breakout` | 182 de 182 | 89 de 89 |
| Juego de CodeNMore (Godot 3) | 271 de 272 | 302 de 302 |
| Juego de naves de twidds | 180 de 180 | 236 de 239 |
| Flappy Bird de JustNumie | 100 de 102 | 74 de 74 |
| Flappy Bird de ImTobes | 281 de 289 | 179 de 182 |
| **Total** | **1.305 de 1.316** | **1.063 de 1.070** |

De las líneas que faltan, unas son formas y estilos idénticos que el constructor une en uno, y otra es la misma lista de grupos escrita sin la última coma. En el código faltan avisos `print`, que se omiten a propósito, y una anotación del editor.

Tres réplicas se ejecutaron en Godot 4.8 sin ventana, con imágenes y sonidos de relleno, y un guion que juega solo:

| Réplica | Qué ocurrió |
|---|---|
| Asteroids | Puntos, vidas, oleadas, partida nueva y mejor marca funcionan durante 3 minutos de juego |
| Flappy Bird de JustNumie | El piloto pasa 9 tubos y choca; sin aletear se pierde a los 0,8 segundos |
| Naves de twidds | 4 asteroides destruidos, 200 puntos; la nave acelera |

**De dónde se partía.** La primera réplica, Breakout, se escribió a mano con el encargo de la versión 0.2.0. Arrancaba, pero coincidían 71 de 89 valores de escena y 7 de 19 números del código: faltaban las medidas, el tamaño de la ventana y lo que hace cada función.

**Lo que esta prueba no demuestra:**

- Mide si el encargo contiene la información, no si una IA concreta la obedece. Las seis réplicas de la tabla las construyó un programa, `construir.py`, que copia lo que dice el texto. No se ha probado con ChatGPT, Gemini ni otras.
- Los fallos encontrados en los seis juegos se corrigieron y se volvió a medir con los mismos. No es una cifra a ciegas.
- Son juegos pequeños, con funciones de menos de 80 líneas casi siempre. De las más largas el encargo solo incluye los pasos que fijan valores o condiciones.
- Unreal no se ha reconstruido: solo se comprobó el texto que se genera.

```powershell
python benchmarks\replicas\construir.py ENCARGO.md CARPETA_NUEVA
python benchmarks\replicas\lineas.py ORIGINAL CARPETA_NUEVA -v
python benchmarks\replicas\rellenos.py CARPETA_NUEVA ENCARGO.md
```

`lineas.py` compara el texto sin usar el lector de la aplicación, para ver también lo que ese lector se calla.

### Unity

Medido el 2026-12-26 con ocho juegos públicos de Unity de ocho autores, de la misma forma. «A ciegas» es el resultado del primer intento, antes de corregir nada con ese juego; con los dos primeros se encontraron los fallos iniciales.

| Juego | Código, v0.2.1 → v0.2.2 | A ciegas | Propiedades de escena que faltaban, v0.2.1 → v0.2.2 |
|---|---|---|---|
| `zigurous/unity-asteroids-tutorial` | 194 → 200 de 200 | no | 108 → 0 |
| `aritazandi/Unity-Flappy-Bird-Clone` | 57 → 76 de 76 | no | 46 → 0 |
| `isobe-h/breakout` | 61 → 84 de 84 | 84 | 62 → 1 |
| `Shorkie/Asteroids-Clone` | 372 → 442 de 442 | 420 | 121 → 25 |
| `the-zgl/unity-breakout-game` | 474 → 540 de 549 | 489 | 2 → 0 |
| `tech-chieftain/Unity-Flappy-Bird-Clone` | 51 → 70 de 70 | 70 | 26 → 0 |
| `Maxime-Antoine/Breakout` | 74 → 81 de 81 | 81 | 212 → 16 |
| `cdakin-so/Kessler` | 1.003 → 1.041 de 1.043 | 1.040 | 110 → 4 |
| **Total** | **2.286 → 2.534 de 2.545** | | **687 → 46** |

Las 46 se buscaron a mano en el encargo: están, escritas de otra forma (una curva en una línea, el nombre de una capa en vez de su número), o son valores de fábrica. No falta ninguna que cambie el juego.

El código original y el de cada réplica se compilaron con las bibliotecas de Unity 2021.3. **Las réplicas no añaden ningún error**: seis compilan limpias; `the-zgl` y `cdakin-so` ya tienen 5 y 36 errores en el original, por paquetes que no están en esas bibliotecas.

**Lo que no demuestra:**

- **Ninguna réplica se ha abierto ni jugado en Unity**: hace falta una cuenta y una licencia.
- Como en Godot, las réplicas las construye un programa que copia el texto. No se ha probado con ninguna IA.
- El medidor lee las escenas por su cuenta, pero usa la lista de valores de fábrica de la aplicación.
- No se comparan los guiones del editor ni las pruebas: 7 archivos de `the-zgl` y 2 de `cdakin-so`. Tampoco un guion vacío de este último.
- Un noveno juego, `AngelC21/UnityBreakoutGame`, guarda sus escenas en binario y no se pudo medir. La aplicación lo avisa y explica cómo cambiarlo.

```powershell
python benchmarks\replicas\unity.py ORIGINAL ENCARGO.md CARPETA_NUEVA -v
```

## Explicaciones

26 de diciembre de 2026. Una IA comparó 120 pasos elegidos al azar con la línea de la que salen, en nueve proyectos que no se usaron para escribir las reglas, salvo el de prueba.

| Muestra | Correctos | Defectos |
|---|---|---|
| 60 pasos de 4 juegos | 58 | Una llamada hecha dentro de una condición figuraba como dependiente de ella; un `new` descrito como «pone en marcha» |
| 60 pasos de 4 juegos y `fixtures/shop` | 59 | Una llave de más en un valor devuelto |

Los tres defectos se corrigieron después; las cifras son anteriores a la corrección. En 32 de 349 funciones no se reconoció ningún paso y así se indica. La muestra no mide lo que las explicaciones **omiten**.

## Rendimiento

Medido el 2026-12-25 con `test_perf.py`: Windows 11, 12 hilos, 15 GB de RAM, índice en disco USB exFAT.

| | 500 archivos | 2.000 archivos |
|---|---|---|
| Líneas | 35.166 | 140.916 |
| Primer análisis | 3,0 s | 11,8 s |
| Repetir sin cambios | 0,8 s | 4,5 s |
| Repetir con 10 archivos cambiados | 0,9 s | 3,3 s |
| Memoria máxima | 96 MB | 193 MB |
| Índice tras tres análisis | 13 MB | 74 MB |
| Primer resumen | 189 ms | 694 ms |
| Buscar símbolo / texto | 9 / 130 ms | 24 / 371 ms |
| Impacto | 20 ms | 27 ms |
| Imports hallados | 1.486 de 1.486 | 5.986 de 5.986 |
| Llamadas resueltas | 7.430 de 7.430 | 29.930 de 29.930 |

**Método.** El generador crea mitad Python y mitad TypeScript con un grafo conocido, y lo guarda en un commit para que la escritura de archivos no falsee la medida. Las consultas son la mediana de cinco. La memoria se muestrea cada 50 ms.

**Límites.**

- Una sola ejecución por tamaño, con otros programas usando el disco: los tiempos varían. Una medida anterior de 500 archivos dio 5,4 s.
- El código sintético es regular y sin dinamismo: la exactitud no se traslada a proyectos reales.
- Una carpeta local en un disco lento añade el tiempo de recorrerla, que aquí no se mide.

**Repositorios reales** (abiertos por URL el 2026-12-24, con la versión anterior a las mejoras de exactitud):

| | Archivos | Clonar | Analizar | Llamadas con destino interno | Externas o del lenguaje | Sin resolver |
|---|---|---|---|---|---|---|
| `pallets/click` | 91 | 43,9 s | 1,7 s | 1.493 | 4.948 | 1.763 |
| `expressjs/express` | 142 | 13,3 s | 2,4 s | 1.238 | 3.818 | 6.685 |

En estos dos no hay relaciones anotadas a mano, así que solo se conoce la cobertura, no la exactitud. `express` es JavaScript sin tipos y encadena métodos: la mayoría de sus llamadas quedó como desconocida, y no se ha vuelto a medir.

## IA con un modelo real

25 de diciembre de 2026, `qwen3.5:4b` en Ollama 0.34.4 con una RTX 4050 de 6 GB, sobre `pallets/click`.

| Pregunta | Tokens leídos | Tiempo | Afirmaciones | Citas rechazadas |
|---|---|---|---|---|
| ¿Quién usa `echo`? | 4.739 | 22,6 s | 9 | 0 |
| ¿Cómo funciona `Context`? | 5.066 | 21,6 s | 9 | 0 |
| ¿Qué hace este proyecto? | 3.734 | 9,0 s | 4 | 0 |
| ¿Qué se rompe si cambio `make_context`? | 2.875 | 17,8 s | 10 | 0 |
| ¿Cómo se cifran las contraseñas? (no existe) | 495 | 3,9 s | 0, dice que no se sabe | 0 |

**Exactitud.** Una IA leyó las 32 afirmaciones junto al código citado: 29 se sostienen y 3 son flojas. Es una sola lectura, con un repositorio y un modelo; no es una medida general.

**Casos límite con el modelo real.** Un prompt que no cabe y un modelo ausente dan un error claro. Un comentario del repositorio con órdenes falsas fue ignorado en la única prueba hecha; no demuestra inmunidad.

## Página web

```powershell
cd frontend
npm run build:web      # reúne el motor y compila en dist-web
npm run e2e:web        # carpeta, ZIP, tres repositorios de GitHub y teléfono; volver y dos pestañas; con WEB_URL prueba la publicada
cd ..
backend\.venv\Scripts\python web\paridad.py CARPETA   # compara el resultado con el de escritorio
```

`e2e:web` comprueba también que, al abrir una carpeta, la pestaña no se conecta a ningún otro sitio.

## Aplicación para Windows

```powershell
cd frontend; npm run build; cd ..
backend\.venv\Scripts\pip install -e backend[app]
backend\.venv\Scripts\python scripts\empaquetar.py
```

Tarda unos dos minutos. Prueba el resultado en una carpeta vacía. `--sin-ventana` arranca solo el servidor. Si algo falla, mira `datos\registro.txt`.
