# Codebase Intelligence

Abre un repositorio y responde qué hace, cómo se conecta y qué se rompe si cambias algo. Cada afirmación enlaza al archivo y la línea que la respaldan, e indica si se observó en el código, se dedujo o es solo una hipótesis.

**[Ver la demostración](https://reevyx.github.io/codebase-intelligence/)**: la interfaz real con resultados grabados de un proyecto de ejemplo. Para analizar tu código hay que instalar la aplicación.

Funciona en tu equipo, sin cuenta y sin IA. Analizar no ejecuta nada. Si quieres, puede ejecutar las pruebas de un proyecto Python en un entorno aislado, siempre con tu permiso.

## Empezar

Requiere Windows, Python 3.12 o posterior, Node 22 o posterior y Git.

La primera vez, instala desde PowerShell:

```powershell
git clone https://github.com/Reevyx/codebase-intelligence
cd codebase-intelligence
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

Después, haz doble clic en uno de estos archivos. Se abre el navegador; cierra la ventana negra para terminar.

- **`Abrir Codebase Intelligence.cmd`**: uso normal.
- **`Abrir con IA local.cmd`**: además redacta respuestas con Ollama, que debe estar abierto.

Escribe la ruta de una carpeta, un `.zip` o `.tar.gz`, o la URL HTTPS de un repositorio Git, y pulsa **Analizar repositorio**.

### Entorno aislado (opcional)

Para ejecutar pruebas hace falta WSL 2. Este script crea una distribución propia dentro de la carpeta del proyecto, sin tocar las que ya tengas. Descarga unos 390 MB y tarda varios minutos:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\sandbox.ps1
```

Con `-Quitar` se elimina.

## Qué ofrece

- Resumen, informe exportable a Markdown y preguntas en español con respuestas citadas.
- Mapa de arquitectura y grafo de archivos o símbolos.
- Búsqueda (Ctrl+K), visor de código, quién llama a qué e impacto de un cambio.
- Recorrido de cada ruta HTTP hasta la base de datos, la red o los archivos.
- Ejecución aislada de las pruebas de Python: resultados, cobertura, qué pruebas pasan por cada función y qué llamadas ocurrieron de verdad. Está en la sección **Pruebas**.
- Ciclos, posibles secretos, excepciones silenciadas y código sin usos conocidos.
- Dependencias, con consulta opcional de versiones y avisos de seguridad en internet. Antes de consultar muestra qué datos saldrán.
- Comparación entre commits, ramas o etiquetas.

Python, JavaScript, TypeScript, Go y Java se analizan por completo. De Rust y C# solo se extraen símbolos e imports.

## Configuración opcional

| Variable | Efecto |
|---|---|
| `CODEINTEL_AI_CONTEXT` | Solo con Ollama: tokens de contexto. Por defecto, 16384. |
| `CODEINTEL_AI_PROVIDER` | `anthropic`, `ollama`, `openai` u `openai-compatible`. Sin ella no hay IA. |
| `CODEINTEL_AI_MODEL`, `CODEINTEL_AI_BASE_URL`, `CODEINTEL_AI_API_KEY` | Datos del proveedor. Con `anthropic` instala antes el extra: `pip install -e .[ai]` en `backend`. |
| `CODEINTEL_DATA_DIR` | Dónde se guarda el índice. Por defecto, `data/`. |
| `CODEINTEL_MAX_FILE_BYTES`, `CODEINTEL_MAX_FILES`, `CODEINTEL_MAX_ARCHIVE_BYTES`, `CODEINTEL_KEEP_RUNS` | Límites. |
| `BRAVE_API_KEY` | Activa la búsqueda web general. Sin probar con una clave real. |

Límites conocidos: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md). Desarrollo: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) y [docs/TESTING.md](docs/TESTING.md).
