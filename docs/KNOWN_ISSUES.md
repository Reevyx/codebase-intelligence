# Problemas y límites conocidos

## Análisis

- No se ejecuta ningún compilador ni comprobador de tipos. Lo que ellos deducen y aquí no se puede demostrar queda como desconocido: 9.242 llamadas en `hono` y 4.294 en `ky`.
- El JavaScript sin anotaciones es donde más llamadas quedan sin resolver.
- tree-sitter no entiende algunos archivos de TypeScript avanzado. En `hono`, `src/helper/factory/index.ts` se analiza a medias y unas 196 llamadas a sus funciones quedan sin destino.
- En Go y Java, llamar a un método de una interfaz lleva a la interfaz, no a la clase que se ejecutará.
- En Java, si varias sobrecargas encajan con lo que se sabe de los argumentos, no se elige ninguna.
- En Java, el código que se genera al compilar (Lombok, protobuf) no existe para el análisis.
- De una librería Java solo se conoce el paquete. Se asocia a su dependencia si el `groupId` coincide con el comienzo del paquete; Guava, por ejemplo, no coincide.
- En Python no se deduce el tipo de los elementos de una lista ni el de una variable de bucle, y no se sigue `isinstance`.
- Una función decorada con un decorador propio no aporta su tipo, porque el decorador puede cambiarlo.
- Si una clase hereda de una sola clase externa, un método que no está en el repositorio se atribuye a ella como inferencia.
- Rust: símbolos e imports, sin llamadas.
- C#, C, C++, GDScript y Lua: dos clases con el mismo nombre no se unen, y no se siguen sobrecargas ni plantillas.
- «Sin usos conocidos» es una lista de candidatos, no de código muerto.
- Los renombrados aparecen como eliminado y añadido.

## Encargos para una IA

- No se ha medido lo fiel que es la réplica. Depende de la IA y del tamaño del proyecto.
- Imágenes, sonidos y modelos se describen por nombre y tamaño; hay que copiarlos o crearlos aparte.
- El nombre y la explicación de una pieza salen de su carpeta, su nombre y sus comentarios. Si el proyecto usa nombres poco claros, las piezas también los tendrán.

## Juegos

- Un juego comercial compilado no se puede replicar desde aquí: solo se reconoce el motor y la tecnología.
- En Unreal, los Blueprints, los mapas y los materiales son binarios: solo consta su nombre.
- Unity guarda algunas escenas en binario si el proyecto lo pide así; esas no se leen.

## Página web

- Olvida los proyectos al recargar.
- GitHub limita las consultas sin cuenta a unas 60 por hora y conexión. Cada proyecto gasta dos.
- En proyectos muy grandes algunos archivos no caben en la memoria de la pestaña. La página avisa cuántos.
- Sin comparación de versiones, investigación de dependencias, IA conectada ni ejecución de pruebas.
- Comprobada solo en Edge.

## Aplicación para Windows

- No está firmada: Windows y el antivirus pueden avisar o tardar medio minuto en revisarla la primera vez.
- Solo Windows de 64 bits. Comprobada en un único equipo con Windows 11.
- La ejecución aislada de pruebas y el proveedor `anthropic` solo están en la instalación desde el código fuente.

## Ejecución aislada

- Solo pruebas de Python con pytest, en Python 3.12 para Linux. Lo que dependa de Windows, de otra versión, de la red o de programas no instalados fallará aquí.
- Un archivo sensible que una prueba necesite provoca un fallo falso. En `flask` ocurre con `tests/test_apps/.env`; la interfaz lo avisa.
- No se miden los subprocesos.
- La cobertura incluye las líneas que corren al importar.
- Si las pruebas sustituyen una función por otra, la llamada original aparece como «deducida y no vista» sin ser un error.
- Una bomba de procesos impide entregar la traza: solo queda la salida del programa.
- No se ejecuta un código distinto del analizado. Si cambió, hay que volver a analizar.

## Sin probar

- `scripts/sandbox.ps1` completo desde cero. Sus pasos se ejecutaron por separado.
- La síntesis con IA solo se ha probado con `qwen3.5:4b` en Ollama y repositorios pequeños. El proveedor de Anthropic y los compatibles con OpenAI solo se han probado con simulaciones.
- Que una cita exista no garantiza que respalde la frase: 3 de 32 afirmaciones revisadas eran flojas. La interfaz lo advierte.
- Un servidor local compatible con OpenAI (LM Studio, vLLM) podría recortar el prompt sin avisar. Con Ollama usa siempre `CODEINTEL_AI_PROVIDER=ollama`.
- Con un contexto de 6.000 tokens apenas cabe evidencia y casi todo queda como hipótesis. El valor por defecto es 16.384.
- La búsqueda general con Brave, por falta de clave.
- Repositorios de más de 2.000 archivos.
- `scripts/setup.ps1` en un equipo limpio.
- Otros sistemas operativos.

## No implementado

- Análisis binario. La interfaz lo indica en Ajustes.
- Ejecutar pruebas de lenguajes distintos de Python.
- Migraciones del índice: si cambia el esquema, hay que borrar `data/` y volver a analizar.

## Entorno

- El equipo de desarrollo se reinició solo el 14, el 24 y dos veces el 25 de diciembre de 2026, sin pantallazo azul registrado. Los dos primeros son anteriores al uso de WSL. La causa no se conoce y D: es un disco USB: conviene tener copia.
- Al abrir un `.zip`, sus archivos se extraen uno a uno. En un disco USB ocupado puede tardar minutos.
- Una carpeta local se lee del disco en cada búsqueda de texto. La búsqueda se detiene a los 8 s y lo avisa.
