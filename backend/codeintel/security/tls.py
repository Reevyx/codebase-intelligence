"""Verificación TLS con el almacén de certificados del sistema operativo.

El paquete de certificados de httpx no incluye las autoridades instaladas en el equipo (antivirus o redes corporativas que
inspeccionan HTTPS), y la conexión falla. La verificación sigue activa en todos los casos.
"""

import ssl
from functools import lru_cache


@lru_cache(maxsize=1)
def system_context() -> ssl.SSLContext:
    return ssl.create_default_context()
