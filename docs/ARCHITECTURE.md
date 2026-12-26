# Arquitectura

```
Origen (carpeta, archivo, commit)
  → ingestion   qué se lee, qué se omite y por qué; manifiestos
  → security    rutas contenidas, secretos ocultos antes de guardar nada
  → analyzers   hechos por archivo, sin conocer los demás (cacheables)
  → graph       el enlazador resuelve imports, tipos y llamadas entre archivos
  → storage     SQLite: archivos, símbolos, relaciones, no resueltos, hallazgos
  → services    piezas, encargos, informe, preguntas, impacto, flujos, comparación
  → api         FastAPI en 127.0.0.1, que también sirve la interfaz
```

## Servidor (`backend/codeintel`)

| Paquete | Responsabilidad |
|---|---|
| `models.py` | Modelos compartidos: `Evidence`, `Claim`, `Epistemic`, `EdgeKind` y los hechos por archivo. |
| `ingestion/` | `sources` recorre carpetas o commits; `git` va endurecido; `archive` extrae sin escapes; `manifests` lee dependencias y configuración. |
| `analyzers/` | `python` usa `ast`; los demás, tree-sitter. `static` es la base de `go` y `java`; `light` cubre C#, C, C++, GDScript y Lua; `generic`, Rust. Todos cumplen `base.Analyzer`. |
| `graph/linker.py` | Une los hechos. Es el único lugar donde nace una relación entre archivos. |
| `graph/static_types.py` | Parte del enlazador para Go y Java: paquetes, herencia, sobrecargas. |
| `graph/algorithms.py` | Ciclos, alcance y caminos. |
| `ingestion/engines.py`, `ingestion/installed.py` | Reconocen el motor de un juego y leen sus escenas, controles y ajustes; encuentran los juegos instalados. |
| `storage/db.py` | `Store`, única puerta a SQLite. |
| `services/` | `indexer` ejecuta y cancela; `graphs` mantiene el grafo en memoria; `insight`, `qa`, `compare`, `findings` y `knowledge` construyen las respuestas. |
| `services/pieces.py`, `services/replicate.py` | Dividen el proyecto en piezas con nombre comprensible y redactan el encargo para una IA, partido en mensajes. |
| `services/explain.py` | Explica con reglas, sin IA, qué hace cada archivo y función, cuándo se ejecuta y quién la usa. Cada paso guarda su línea. |
| `services/execution.py`, `services/trace.py` | Ejecutar pruebas en el entorno aislado, e interpretar la traza y contrastarla con el grafo. |
| `sandbox/` | Programas que se envían a la distribución de WSL: preparación, ejecutor, sonda y trazador. El servidor no los importa. |
| `research/` | Registros, OSV, GitHub y documentación, con un cliente protegido contra SSRF. |
| `ai/` | Proveedores y síntesis con citas comprobadas. |
| `api/app.py` | Rutas HTTP, control de origen y CSP. |
| `desktop.py` | Aplicación empaquetada: arranca el servidor, abre una ventana de Edge o Chrome y termina al cerrarla. |
| `web.py` | El mismo motor dentro del navegador. |

Identificadores: `file:ruta`, `sym:ruta::nombre` (los duplicados añaden `#2`), `ext:ecosistema:paquete` y `env:NOMBRE`.

**Análisis incremental.** Los hechos de cada archivo se guardan por hash del texto normalizado y versión del analizador. Al volver a analizar solo se procesa lo que cambió. El enlace se rehace entero, porque un archivo puede cambiar lo que otro resuelve. Si cambias lo que extrae un analizador, sube su versión.

**Rutas de tipo.** El analizador describe el tipo de una expresión con lo que ve en el archivo, y el enlazador lo recorre entre archivos. `Context>command>make()` significa «de un `Context`, el atributo `command`, y lo que devuelve su método `make`». Un `!` final indica `await` y `@runner`, un fixture de pytest. Si un tramo no se puede establecer, toda la ruta queda como desconocida.

| Forma | Significado | Lenguajes |
|---|---|---|
| `A>b>c()` | Atributo `b` de `A`; lo que devuelve su método `c` | Todos |
| `A>c(2)`, `A>c(2?)` | Con dos argumentos. `?`: si `c` es externa, su resultado puede ser del repositorio | Java |
| `#String` | Tipo del lenguaje | JS, TS, Go, Java |
| `T>{Array}` | Contenedor de `T`: `Array`, `Map`, `Promise`… | JS, TS, Go, Java |
| `T>[]`, `T>()`, `T>!` | Elemento, llamada a un valor, `await` | JS, TS, Go, Java |
| `T>@map,0` | Primer parámetro de la función que recibe `map` | JS, TS, Java |
| `T~` | Tipo con argumentos que no se siguen | JS, TS, Go, Java |
| `A\|B` | Uno de los dos | JS, TS |
| `$x`, `^Clase` | Nombre no local (campo, paquete o clase); el `this` de `Clase` | Go, Java |
| `f():1` | Segundo resultado de `f` | Go |

Una llamada cuyo método no existe en ningún tipo del repositorio se da por externa aunque no se sepa a qué paquete va. Se cuenta como `outside` y no crea relación.

**Routers montados.** `MountFact` guarda dónde se cuelga cada router. El enlazador suma los prefijos aunque estén en archivos distintos (FastAPI, Flask, Django y Express). Un prefijo calculado en ejecución se muestra como `/‹expresión›`.

**Ejecución aislada.** El servidor envía por la entrada de `wsl` el ejecutor, la petición y un tar con el repositorio; no se monta ninguna carpeta. El ejecutor comprueba el aislamiento, prepara los paquetes y lanza pytest con `ci_trace.py`. Este usa `sys.monitoring` y anota qué función llamó a cuál, qué líneas corrieron y qué prueba pasó por cada función. Cerrar la entrada mata todo lo que quede en marcha.

`trace.py` traduce esos nombres a símbolos y clasifica cada llamada deducida: ocurrió, acabó en una subclase, llegó a través de otro código, no se ejecutó o no se vio. Los resultados son registros `execution` y `execution_map` del análisis, y no alteran las relaciones estáticas.

**Comparar versiones.** Son dos análisis normales. Los commits se leen con `ls-tree` y `cat-file`, sin tocar el directorio de trabajo.

## Página web

La página publicada no tiene servidor. Un *worker* carga Python compilado a WebAssembly (Pyodide) y ejecuta en la pestaña **el mismo código** que la aplicación, llamando directamente a las rutas de FastAPI. Por eso las dos dan el mismo resultado; `web/paridad.py` lo comprueba.

- `web/montar.py` reúne el motor en `frontend/engine/`, con cada descarga fijada por su sha256. Todo se sirve desde la propia página.
- `web/wheels/` contiene los analizadores de tree-sitter compilados a WebAssembly; `web/ruedas.sh` explica cómo se hicieron.
- `frontend/src/engine/files.ts` lee la carpeta, el ZIP o GitHub. Primero entrega la lista de nombres; el motor responde qué archivos necesita y solo esos se leen.
- `frontend/src/engine/worker.ts` guarda en IndexedDB (`codebase-intelligence`) una copia del índice y un ZIP por proyecto. Al volver carga el índice; los archivos de cada proyecto se traen al abrirlo. Escribe una sola pestaña, la que tiene el turno (`navigator.locks`). Si al recibirlo ve que otra guardó cambios, no escribe y pide recargar.
- `frontend/src/memory.ts` recuerda en la interfaz dónde se quedó la persona, los archivos leídos, las partes elegidas y las opciones del encargo. La aplicación también lo usa.

## Aplicación para Windows

`scripts/empaquetar.py` usa PyInstaller y deja `release/CodebaseIntelligence-Windows.zip`. Los datos van a `datos/`, junto al ejecutable, o a la carpeta de la persona si ahí no se puede escribir. Sin Git instalado, los repositorios públicos de GitHub se descargan en ZIP.

## Interfaz (`frontend/src`)

`nav.tsx` guarda todo el estado visible en la dirección: `#/{proyecto}/{vista}?at=ruta:línea&sym=id`. Por eso funcionan los enlaces y el botón Atrás. `api.ts` contiene los tipos y `useApi`. `App.tsx` es el armazón; `Inspector.tsx`, el panel derecho; `views/`, las secciones. `Home.tsx` es la portada, `roles.tsx` da a cada papel su icono y color, y `picks.tsx` recuerda las piezas elegidas para replicar. El trazo de `Mark` indica la procedencia: continuo, discontinuo, punteado o hueco.

## Añadir un lenguaje

Implementa `Analyzer` en `analyzers/`, regístralo en el registro y añade un caso con relaciones anotadas a mano en `tests/`. Declara `support="syntax"` si no resuelve llamadas.
