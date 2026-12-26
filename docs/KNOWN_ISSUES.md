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

## Explicaciones del código

- Se reconocen acciones habituales de Unity y Godot, asignaciones, llamadas, valores devueltos y condiciones. Lo demás no aparece. En C# y GDScript se explica más que en el resto.
- Una condición que termina con `return` no se menciona en los pasos siguientes, aunque dependan de ella.
- «Hace X» describe lo que pide el código, no su intención ni si funciona bien.
- En proyectos con más de 400 archivos, el resumen solo describe los mayores. Los demás se explican al abrirlos.

## Encargos para una IA

- El encargo contiene casi todo lo de un juego pequeño de Godot, pero no se ha medido cuánto lo respeta cada IA. En Unity se comparó el texto de ocho juegos y se compiló su código, pero ninguna réplica se ha abierto en Unity. Con Unreal no se ha reconstruido ningún proyecto.
- De una función de más de 80 líneas solo van los pasos que fijan valores o condiciones. Para tenerla entera, usa «Exacto».
- Un valor de escena de más de 1.200 caracteres, como un mapa de casillas, no se copia: el encargo avisa y remite al original. Los complementos de Godot (`addons`) se nombran, pero hay que instalarlos aparte.
- Imágenes, sonidos y modelos se describen por su nombre, y los PNG y GIF también por sus medidas; hay que copiarlos o crearlos aparte.
- El nombre y la explicación de una pieza salen de su carpeta, su nombre y sus comentarios. Si el proyecto usa nombres poco claros, las piezas también los tendrán.

## Juegos

- Un juego comercial compilado no se puede replicar desde aquí: solo se reconoce el motor y la tecnología.
- En Unreal, los Blueprints, los mapas y los materiales son binarios: solo consta su nombre.
- Unity guarda algunas escenas en binario si el proyecto lo pide así; esas no se leen. El encargo lo avisa y dice cómo guardarlas como texto.

## Página web

- Recuerda los proyectos solo en el navegador donde se abrieron. Se pierden si se borran sus datos o en una ventana privada, y el navegador puede borrarlos si le falta espacio.
- Con la página abierta en dos pestañas solo guarda una; la otra lo avisa.
- Un proyecto guardado es una copia de cuando se abrió: para ver cambios hay que abrir la carpeta otra vez.
- Al cambiar la versión del índice, lo guardado se descarta y hay que analizar de nuevo.
- GitHub limita las consultas sin cuenta a unas 60 por hora y conexión. Cada proyecto gasta dos.
- En proyectos muy grandes algunos archivos no caben en la memoria de la pestaña. La página avisa cuántos.
- Sin comparación de versiones, investigación de dependencias, IA conectada ni ejecución de pruebas.
- Comprobada solo en Edge.

## Aplicación para Windows

- Un programa propio que use la API local y pida cerrar la conexión en cada petición puede sufrir cortes en respuestas grandes. Con la conexión abierta, como hacen los navegadores, no hubo ninguno en 200.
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
