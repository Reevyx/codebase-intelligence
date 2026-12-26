# Estado de la implementación

Actualizado: 2026-12-26.

## Funciona y está comprobado

| Función | Cómo se comprobó |
|---|---|
| Página web que analiza carpetas, ZIP y GitHub en la pestaña | Navegador, con tres repositorios públicos; mismas cifras que la aplicación (`web/paridad.py`) |
| Recordar lo examinado: proyectos, sección y archivo donde se dejó, archivos leídos y partes elegidas | Navegador: cerrar y volver, recargar dos veces seguidas, dos y tres pestañas, quitar sin abrir. No se ha probado con el navegador sin espacio |
| Aplicación para Windows sin instalar Python, Node ni Git | Ejecutable real, con un PATH vacío: abrir, analizar, descargar de GitHub, cerrar |
| Encargo para una IA: todo o por piezas, tres niveles de parecido | Seis juegos de Godot y ocho de Unity reconstruidos solo con el texto y comparados con el original. Tres de Godot se ejecutaron; los de Unity solo se compilaron (`docs/TESTING.md`). **No se ha medido cuánto lo respeta cada IA, ni se ha abierto una réplica en Unity, ni se ha reconstruido un proyecto de Unreal** |
| Proyectos de Godot, Unity y Unreal | Proyectos públicos reales de cada motor y pruebas del servidor |
| Reconocer juegos instalados | 12 juegos reales de Steam y Epic; en uno no se identificó el motor y así se indica |
| Resumen por papeles, mapa y partes | Navegador, en ordenador y teléfono, en claro y oscuro |
| Código explicado: qué hace cada archivo y función, cuándo se ejecuta y quién la usa | 120 pasos al azar comparados con su línea (`docs/TESTING.md`), pruebas del servidor y navegador. **No se ha medido lo que omiten** |
| Abrir carpeta | Navegador |
| Abrir URL de Git | `pallets/click` y `expressjs/express` por la API |
| Abrir archivo comprimido | Pruebas del servidor |
| Análisis con progreso, cancelación y reutilización de lo no cambiado | Pruebas del servidor y benchmark |
| Resumen, informe y exportación a Markdown | Navegador |
| Explorador, visor con líneas y citas que abren el código | Navegador |
| Búsqueda de símbolos, archivos y texto | Navegador |
| Arquitectura, grafo, llamadas e impacto | Navegador y repositorio anotado a mano |
| Rutas HTTP, con prefijos entre archivos, y su recorrido | Navegador y pruebas del servidor |
| Llamadas en Python, JavaScript, TypeScript, Go y Java | 600 llamadas de seis repositorios anotadas a mano (TESTING.md) |
| Dependencias de `pom.xml`, Gradle y `go.mod`; rutas de Spring y de seis routers de Go | Pruebas del servidor, solo con ejemplos pequeños |
| Abrir con doble clic | Los dos `.cmd`, ejecutados |
| Diagnósticos, ciclos, dependencias, entorno y pruebas relacionadas | Navegador |
| Preguntas en español con citas e historial | Navegador y pruebas del servidor |
| Investigación de paquetes en internet | Prueba real contra PyPI y OSV |
| Comparar versiones | Navegador |
| Ejecución aislada de pruebas de Python, cobertura y contraste con el análisis | Código hostil en el entorno real, y las pruebas de `click` y `flask` |
| Exclusiones, historial de análisis y quitar proyecto | Navegador |

## Incompleto

| Función | Qué falta |
|---|---|
| Síntesis con IA | Funciona con `qwen3.5:4b` en Ollama (ver TESTING.md). Falta probar Anthropic y los compatibles con OpenAI con un modelo real |
| Búsqueda general en la web | Probarla con una clave de Brave |
| Rust | Resolver llamadas |
| C#, C, C++, GDScript y Lua | Tipos deducidos y sobrecargas; hoy se unen clases por su nombre |
| Unreal | Los Blueprints y mapas son binarios y no se leen |
| Ejecución dinámica | Otros lenguajes. Hoy, solo Python |
| Análisis binario | Todo. Los juegos compilados solo se reconocen |

## Última comprobación

26 de diciembre de 2026. Servidor: 345 pruebas superadas y 1 omitida, porque exFAT no admite enlaces. Interfaz: 18 de componentes, 13 de la aplicación en navegador y 8 de la página web. Sin errores de ruff, mypy ni TypeScript. Las 2 de rendimiento no se han repetido desde el día 25.
