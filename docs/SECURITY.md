# Seguridad

El contenido de un repositorio y el de una página web se tratan siempre como datos, nunca como instrucciones.

| Riesgo | Protección |
|---|---|
| Ejecutar código ajeno | El análisis nunca ejecuta: Python se lee con `ast`, sin importar. Solo se ejecutan pruebas en el entorno aislado, con permiso en cada ocasión (abajo). |
| Configuración Git maliciosa | Hooks, fsmonitor y filtros anulados; solo se leen objetos. Clonado únicamente por HTTPS. |
| Rutas y enlaces que salen de la carpeta | `safe_join`; los enlaces simbólicos y uniones no se siguen. |
| Archivos comprimidos hostiles | Se rechazan rutas absolutas, `..` y enlaces; hay tope de tamaño. |
| Secretos | Los archivos sensibles, como `.env`, no se leen. Los secretos detectados se ocultan antes de guardar. |
| Otra web que llame a la API local | Se comprueban `Host`, `Origin` y `Sec-Fetch-Site`. Solo escucha en 127.0.0.1. |
| HTML dentro del código | React escapa el texto, CSP estricta y enlaces externos solo `https`. |
| SSRF al investigar | Se bloquean direcciones privadas, también tras redirecciones. |
| Filtrar datos al investigar | Se envían nombre y versión del paquete, y se muestran antes. Las dependencias privadas no se consultan. |
| Enviar código a una IA | Desactivada por defecto. Con un proveedor externo, cada envío muestra el texto exacto y pide permiso. |
| Instrucciones ocultas en el código | La evidencia va delimitada, la IA no tiene herramientas y las citas inexistentes se descartan. |

## Página web, aplicación y encargos

- **La página no tiene servidor.** La carpeta se lee dentro de la pestaña y no se envía. Solo hay conexiones a GitHub, y solo si pegas un enlace o abres un ejemplo. Una prueba lo comprueba.
- **Todo se sirve desde la propia página**, con cada descarga del motor fijada por su sha256 al compilar.
- **La aplicación no está firmada.** Junto a la descarga hay un `.sha256` para comprobarla.
- **Los juegos instalados son de solo lectura.** No se desempaqueta, descifra ni descompila nada.
- **Un encargo es texto que tú pegas en una IA.** «La estructura» incluye los pasos de cada función y «Exacto», los archivos completos: ambos llevan código del proyecto. Los secretos detectados ya van ocultos, pero revisa el texto si el proyecto es privado.

## Ejecución aislada

Las pruebas de un repositorio corren en `codeintel-sandbox`, una distribución de WSL dedicada, nunca en Windows ni en el proceso del servidor.

| Capa | Qué impide |
|---|---|
| Distribución propia, sin montaje de discos ni interoperabilidad | Leer o lanzar nada de Windows |
| bubblewrap con espacios de nombres propios | Ver la red, otros procesos u otros archivos. El sistema es de solo lectura |
| Usuario sin privilegios ni capacidades | Montar, crear espacios de nombres o elevar permisos |
| Filtro seccomp | Usar `AF_VSOCK`, el canal de WSL con Windows que el aislamiento de red no cubre, y llamadas peligrosas del núcleo |
| cgroup y tmpfs | Pasar de 1.536 MB de memoria, 256 procesos o 512 MB de archivos |
| Tiempo máximo | Bucles infinitos. Lo observado hasta entonces se conserva |

- **Sin comprobación no hay ejecución.** Una sonda intenta conectarse, escribir y lanzar un programa de Windows justo antes de cada ejecución. Si algo lo logra, el código no corre. Fuera del aislamiento esa misma sonda falla en todos los puntos, como debe.
- **Permisos separados.** Ejecutar y descargar paquetes se autorizan aparte. Mientras hay red solo corre `pip download`, que no ve el repositorio y solo acepta paquetes compilados, así que no ejecuta instaladores.
- **Qué se copia.** Los archivos del análisis, sin los sensibles (`.env`, claves). La copia se borra al terminar.
- **Qué vuelve.** La traza la ha podido alterar el código ejecutado. Se valida su forma y se descarta lo que no corresponda al repositorio.

Riesgos que quedan:

- Todas las distribuciones de WSL comparten el núcleo de Linux. Un fallo del núcleo permitiría salir del aislamiento. No ejecutes código que creas malicioso.
- Un repositorio malicioso puede falsear sus propios resultados con una traza bien formada.
- Los secretos escritos dentro del código sí se copian, aunque no hay red por la que sacarlos.

## Límites

- No hay usuarios ni contraseñas: cualquier programa de tu sesión de Windows puede usar la API local.
- La detección de secretos se basa en patrones y entropía. Puede fallar.
- `/api/fs` permite recorrer los nombres de las carpetas del equipo desde la propia interfaz.
- El índice de `data/` guarda el código analizado sin cifrar.
- La página web guarda en el navegador, sin cifrar, el índice y los archivos de texto de cada proyecto; de los sensibles, como `.env`, solo el nombre. Quien use ese mismo perfil del navegador puede verlos. «Quitar» los borra.
- No se ha hecho una auditoría externa.
