# Decisiones

| # | Decisión | Motivo | Coste aceptado |
|---|---|---|---|
| 1 | Hechos por archivo y enlace global posterior | Caché sencilla y correcta | El enlace se repite entero en cada análisis |
| 2 | `ast` para Python y tree-sitter para el resto | `ast` es exacto; tree-sitter tolera errores de sintaxis | No hay tipos de TypeScript |
| 3 | Guardar cada llamada sin resolver con su motivo | No inventar | Los porcentajes parecen más bajos que en otras herramientas |
| 4 | SQLite detrás de `Store`, grafo en memoria | Sin servicios que instalar | Repositorios enormes ocupan memoria |
| 5 | Ocultar secretos antes de guardar, conservando las líneas | Ni el índice ni la IA los ven | Algún falso positivo queda oculto |
| 6 | Respuestas deterministas y síntesis con IA aparte | Funciona sin IA y se puede comprobar | Preguntas muy libres reciben respuestas más rígidas |
| 7 | Permiso por envío para proveedores externos | El código puede ser privado | Un clic más |
| 8 | CodeMirror en lugar de Monaco | Pesa menos y basta para leer | No hay autocompletado, que no se necesita |
| 9 | Certificados del sistema para HTTPS | El antivirus del equipo intercepta HTTPS con una raíz que solo está en Windows. La verificación sigue activa | Ninguno conocido |
| 10 | `safe.directory=*` solo en las órdenes de la aplicación | D: es exFAT y no guarda propietario, así que Git rechazaría todo. Solo se leen objetos, con hooks y filtros anulados | La protección de Git se sustituye por ese endurecimiento |
| 11 | Ejecución dinámica desactivada (sustituida por la 20) | No hay aislamiento instalado ni adaptador probado | Sin trazas ni cobertura real |
| 12 | Dirección con todo el estado y sin biblioteca de rutas | Enlaces compartibles con poco código | Enrutador propio, muy pequeño |
| 13 | API nativa de Ollama en vez de la compatible con OpenAI | La compatible recortó un prompt de 4.716 tokens a 2.050 sin avisar | Un proveedor más que mantener |
| 14 | Rutas de tipo que el analizador escribe y el enlazador recorre | Los hechos siguen siendo por archivo y cacheables | No equivale a un comprobador de tipos |
| 15 | El paquete que define el repositorio es interno aunque un ejemplo lo declare como dependencia | En `click` y `flask` los tests aparecían desconectados del código | Un paquete externo con el mismo nombre se confundiría |
| 16 | Una llamada a un método de interfaz lleva a la interfaz en Go y Java, y en TypeScript queda sin resolver si es una propiedad con una función | Es lo único que demuestra el código | El impacto no llega solo a las clases que la implementan |
| 17 | En Go, importar un paquete enlaza con todos sus archivos, pero cuenta como un import | Go importa paquetes, no archivos | Un archivo parece depender de vecinos que no usa |
| 18 | Los ciclos de Java tienen severidad baja | Java los admite sin fallos al cargar | Un acoplamiento fuerte destaca menos |
| 19 | Sin compiladores de Go, Java ni TypeScript | Compilar puede ejecutar código del repositorio y descargar dependencias | Algunas llamadas quedan sin resolver |
| 20 | Distribución de WSL propia con bubblewrap, en vez de Docker | WSL ya estaba en el equipo, cabe en D: y no necesita un servicio residente | Comparte núcleo con las demás distribuciones |
| 21 | El entorno no se activa hasta superar su comprobación, y se repite antes de cada ejecución | Un aislamiento supuesto no es aislamiento | Unas décimas de segundo por ejecución |
| 22 | Solo paquetes compilados de PyPI | Un paquete con código fuente ejecuta su instalador mientras hay red | Algunos paquetes antiguos no se pueden instalar |
| 23 | De `addopts` solo se conservan las opciones que eligen pruebas | Las de cobertura o paralelismo exigen complementos y falsean la traza. Quitarlas todas hizo que `click` ejecutara sus pruebas de estrés | Alguna prueba puede comportarse distinto |
| 24 | El repositorio no se instala: se añade a la ruta de Python y se declara su nombre y versión | Instalarlo ejecutaría su código de construcción | Fallan las pruebas que necesitan sus comandos o complementos instalados |
| 25 | Lo observado no modifica el grafo | Una ejecución muestra lo que pasó, no todo lo que puede pasar | Hay que mirar las dos cosas |
| 26 | Ejecutar el motor de Python en el navegador en vez de grabar una demostración o alquilar un servidor | La página analiza de verdad y ningún archivo sale del equipo | Descarga de unos 18 MB la primera vez; límite de memoria de la pestaña |
| 27 | Ventana de Edge o Chrome en modo aplicación, en vez de Electron | Windows ya trae Edge: la descarga pesa unos 30 MB | Usa un perfil propio dentro de `datos` |
| 28 | De un juego comercial instalado solo se leen nombres, tamaños y archivos de texto | Desempaquetar o descompilar eludiría sus protecciones y su licencia | No hay réplica exacta: el encargo pide un juego propio |
| 29 | Los encargos se redactan sin IA, con datos leídos del proyecto | Son repetibles, no inventan y no envían nada | El texto es más rígido |
| 30 | El encargo se parte en mensajes y solo el último pide empezar | Muchas IA recortan mensajes largos sin avisar | Hay que pegar varios en proyectos grandes |
| 31 | «Estructura» incluye los pasos de cada función | Sin ellos, la réplica inventaba velocidades, reglas y direcciones | El encargo es más largo y se parece más al código original |
| 32 | De una escena de Unity se cuenta todo lo cambiado en el editor y solo se callan los valores de fábrica | Una lista de propiedades «interesantes» perdía conexiones, textos y capas | Hay que mantener la lista de valores de fábrica; los encargos son más largos |
| 33 | La pantalla de espera enseña los pasos y archivos reales, guardados solo en memoria | Se ve qué hace el programa sin escribir más en el disco | Al terminar no queda registro de ese detalle |
| 34 | Las explicaciones de cada archivo y función se deducen con reglas, sin IA | Son repetibles, funcionan sin conexión, cada frase enlaza a su línea y no se envía nada | Solo se explica lo que las reglas reconocen; el tono es más seco |
| 35 | La frase de una parte con varios archivos nombra el archivo del que sale | Mostrar la descripción de un archivo como si fuera la de toda la parte engañaba | Frases algo más largas |
| 36 | Partes agrupadas por papel (jugador, mundo, reglas, datos…) con un color fijo, en vez de rectángulos por tamaño | El tamaño no explica para qué sirve algo | Ya no se ve de un vistazo qué parte tiene más código |
| 37 | El mapa oculta las flechas que se deducen de otras y las enseña al señalar una parte | Con todas a la vez no se seguía ninguna | Hay que pasar por la parte para ver todas sus relaciones |
| 38 | La página guarda el índice y los archivos leídos en IndexedDB, y solo escribe una pestaña | Al volver no hay que analizar otra vez, y nada sale del equipo | Ocupa sitio en el navegador; las demás pestañas no guardan |
| 39 | Dónde se quedó cada uno, lo leído y lo elegido se guardan en la interfaz, no en el índice | Son de quien mira, no del proyecto | En la aplicación se pierden si cambia el puerto |
| 40 | Los números de proyecto y de análisis no se reutilizan nunca | Al quitar un proyecto, el siguiente heredaba su número y mostraba las explicaciones del anterior | Una tabla más, que se crea sola en los índices ya existentes |
