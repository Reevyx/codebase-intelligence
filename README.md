# Codebase Intelligence

Abre un proyecto o un juego, mira de qué piezas está hecho y copia un encargo listo para que una IA lo recree, entero o por partes.

**[Usar en el navegador](https://reevyx.github.io/codebase-intelligence/)** · **[Descargar para Windows](https://github.com/Reevyx/codebase-intelligence/releases/latest/download/CodebaseIntelligence-Windows.zip)**

![Vista general de un juego de Godot](docs/img/vista.png)

## Cómo se usa

1. Elige una carpeta, un `.zip` o un enlace público de GitHub. El análisis empieza solo.
2. Mira la **Vista general**: qué es, con qué está construido y sus piezas, por tamaño.
3. Pulsa **Replicar**. Elige todo o solo algunas piezas, cuánto debe parecerse y qué quieres cambiar.
4. Copia los mensajes y pégalos en ChatGPT, Claude, Gemini o la IA que uses.

El encargo incluye los archivos, los nombres, los valores, las escenas y los controles que se leyeron del proyecto. Al final pide a la IA que compruebe el resultado. Con «Exacto» incluye también el código original.

## Qué entiende

| Proyecto | Qué se lee |
|---|---|
| Juegos de Godot y Unity con su proyecto | Escenas, objetos y valores, código, controles, capas, etiquetas y recursos |
| Proyectos de Unreal | Código C++, módulos, complementos, controles y recursos. Los Blueprints y mapas son binarios: solo constan por su nombre |
| Aplicaciones, webs, servidores y librerías | Piezas, direcciones HTTP, datos, dependencias y cómo se conecta todo |
| Juegos comerciales instalados | Motor, versión y tecnologías incluidas. **Su código va compilado y no se abre**, así que el encargo sirve para crear un juego propio del mismo estilo, no una copia |

Python, JavaScript, TypeScript, Go y Java se analizan por completo. De C#, C++, C, GDScript y Lua se leen clases, funciones, valores iniciales y usos entre clases. De Rust, solo símbolos e imports.

Que la IA consiga un resultado idéntico depende de ella y del tamaño del proyecto. En proyectos grandes conviene ir pieza a pieza.

## ¿Navegador o aplicación?

| | Navegador | Aplicación para Windows |
|---|---|---|
| Instalar | Nada | Descomprimir y abrir |
| Tus archivos | Se leen dentro de la pestaña; no se suben | Se leen en tu equipo |
| Recordar proyectos | No: se olvidan al recargar | Sí |
| Encontrar tus juegos instalados | No | Sí |
| Comparar versiones, investigar dependencias y usar una IA conectada | No | Sí |

**Al abrir la aplicación por primera vez**, Windows puede avisar de que no conoce al autor, porque el programa no está firmado. Pulsa «Más información» y «Ejecutar de todas formas». Puedes comprobar la descarga con el archivo `.sha256` que la acompaña. Tus proyectos quedan en la carpeta `datos`, junto al programa. Para desinstalarla, borra la carpeta.

Analizar nunca ejecuta el proyecto. Los archivos sensibles, como `.env`, no se leen, y las claves detectadas dentro del código se ocultan. Los encargos «La estructura» y «Exacto» contienen código del proyecto: al pegarlos en una IA, se lo envías a ella. «La idea» no lleva código. Comprueba la licencia antes de publicar una réplica.

## Para quien programa

En **Detalle técnico** hay visor de código, grafo, rutas HTTP con su recorrido, diagnósticos, dependencias, pruebas, comparación de versiones e informe en Markdown. Cada dato enlaza al archivo y la línea, e indica si se observó o se dedujo.

### Desde el código fuente

Requiere Windows, Python 3.12 o posterior, Node 22 o posterior y Git.

```powershell
git clone https://github.com/Reevyx/codebase-intelligence
cd codebase-intelligence
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

Después, haz doble clic en **`Abrir Codebase Intelligence.cmd`**. Con **`Abrir con IA local.cmd`** además redacta respuestas con Ollama, que debe estar abierto.

### Ejecutar pruebas en un entorno aislado

Solo desde el código fuente, con WSL 2 y para proyectos de Python. Este script crea una distribución propia sin tocar las que ya tengas; descarga unos 390 MB. Con `-Quitar` se elimina.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\sandbox.ps1
```

### Configuración opcional

| Variable | Efecto |
|---|---|
| `CODEINTEL_AI_PROVIDER` | `anthropic`, `ollama`, `openai` u `openai-compatible`. Sin ella no hay IA conectada; los encargos no la necesitan. |
| `CODEINTEL_AI_MODEL`, `CODEINTEL_AI_BASE_URL`, `CODEINTEL_AI_API_KEY` | Datos del proveedor. `anthropic` solo funciona desde el código fuente, con `pip install -e .[ai]` en `backend`. |
| `CODEINTEL_AI_CONTEXT` | Solo con Ollama: tokens de contexto. Por defecto, 16384. |
| `CODEINTEL_DATA_DIR` | Dónde se guarda el índice. |
| `CODEINTEL_MAX_FILE_BYTES`, `CODEINTEL_MAX_FILES`, `CODEINTEL_MAX_ARCHIVE_BYTES`, `CODEINTEL_KEEP_RUNS` | Límites. |
| `BRAVE_API_KEY` | Activa la búsqueda web general. Sin probar con una clave real. |

Más: [límites conocidos](docs/KNOWN_ISSUES.md), [arquitectura](docs/ARCHITECTURE.md), [pruebas](docs/TESTING.md) y [seguridad](docs/SECURITY.md).
