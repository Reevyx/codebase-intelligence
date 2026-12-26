"""Cliente web para documentación pública: solo HTTPS a direcciones públicas, con límites, caché y robots.txt."""

from __future__ import annotations

import ipaddress
import json
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from ..security.tls import system_context
from ..storage.db import Store

AGENT = "CodebaseIntelligence/0.1"
MAX_BYTES = 6_000_000


class WebError(RuntimeError):
    pass


@dataclass
class Page:
    url: str
    status: int
    body: str
    content_type: str
    retrieved_at: float
    cached: bool

    def json(self) -> dict:
        try:
            return json.loads(self.body)
        except ValueError as e:
            raise WebError(f"respuesta no válida de {urlparse(self.url).hostname}") from e


def public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError as e:
        raise WebError(f"no se pudo resolver {host}: sin conexión o el dominio no existe") from e
    return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


class WebClient:
    def __init__(
        self, store: Store, timeout: float = 20, transport: httpx.BaseTransport | None = None, resolver: Callable[[str], bool] = public_host
    ):
        self.store, self.timeout, self.transport, self.resolver = store, timeout, transport, resolver
        self._robots: dict[str, RobotFileParser] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def _check(self, url: str) -> str:
        u = urlparse(url)
        if u.scheme != "https" or not u.hostname or u.username or u.port not in {None, 443}:
            raise WebError("solo se consultan direcciones https públicas")
        if not self.resolver(u.hostname):
            raise WebError(f"{u.hostname} apunta a una red privada; consulta bloqueada")
        return u.hostname

    def _throttle(self, host: str) -> None:
        with self._lock:
            wait = self._last.get(host, 0) + 0.25 - time.monotonic()
            self._last[host] = time.monotonic() + max(wait, 0)
        if wait > 0:
            time.sleep(wait)

    def get(self, url: str, ttl: float, headers: dict[str, str] | None = None) -> Page:
        return self._fetch("GET", url, ttl, None, headers)

    def post(self, url: str, payload: dict, ttl: float) -> Page:
        return self._fetch("POST", url, ttl, payload, None)

    def _fetch(self, method: str, url: str, ttl: float, payload: dict | None, headers: dict[str, str] | None) -> Page:
        key = url if payload is None else f"{url}#{json.dumps(payload, sort_keys=True)}"
        now = time.time()
        row = self.store.row("SELECT * FROM web_cache WHERE url=?", key)
        if row and row["expires_at"] > now:
            return Page(row["title"] or url, row["status"], row["body"], row["content_type"], row["retrieved_at"], True)
        final, status, body, ctype = self._request(method, url, payload, headers)
        if status < 400 or status == 404:
            with self.store.tx() as c:
                c.execute("INSERT OR REPLACE INTO web_cache VALUES(?,?,?,?,?,?,?)", (key, status, final, body, ctype, now, now + ttl))
                c.execute("DELETE FROM web_cache WHERE expires_at<?", (now - 7 * 86400,))
        return Page(final, status, body, ctype, now, False)

    def _request(self, method: str, url: str, payload: dict | None, headers: dict[str, str] | None) -> tuple[str, int, str, str]:
        try:
            with httpx.Client(
                timeout=self.timeout, transport=self.transport, follow_redirects=False, trust_env=False, verify=system_context()
            ) as client:
                for _ in range(5):
                    host = self._check(url)
                    self._throttle(host)
                    with client.stream(method, url, json=payload, headers={"User-Agent": AGENT, **(headers or {})}) as r:
                        if r.is_redirect:  # cada salto se vuelve a validar
                            url, headers = urljoin(url, r.headers["location"]), None
                            continue
                        data = b""
                        for chunk in r.iter_bytes():
                            data += chunk
                            if len(data) > MAX_BYTES:
                                raise WebError(f"{host} devolvió una respuesta demasiado grande")
                        return url, r.status_code, data.decode(r.encoding or "utf-8", "replace"), r.headers.get("content-type", "")
        except httpx.TimeoutException as e:
            raise WebError(f"tiempo de espera agotado en {urlparse(url).hostname}") from e
        except httpx.HTTPError as e:
            raise WebError(f"no se pudo conectar con {urlparse(url).hostname}: {type(e).__name__}") from e
        raise WebError("demasiadas redirecciones")

    def allowed(self, url: str) -> bool:
        u = urlparse(url)
        base = f"https://{u.netloc}"
        if base not in self._robots:
            rp = RobotFileParser()
            try:
                page = self.get(f"{base}/robots.txt", 86400)
                rp.parse(page.body.splitlines() if page.status == 200 else [])
            except WebError:
                rp.parse([])
            self._robots[base] = rp
        return self._robots[base].can_fetch(AGENT, url)
