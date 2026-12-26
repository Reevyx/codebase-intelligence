"""Abstracción de proveedores de IA. Opcional: sin configuración explícita, el producto funciona sin IA."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

import httpx

from ..security.tls import system_context

MAX_CHARS = 60_000
LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class AIError(RuntimeError):
    pass


class Provider(Protocol):
    name: str
    model: str

    @property
    def max_chars(self) -> int:
        """Tamaño máximo del prompt."""
        ...

    @property
    def local(self) -> bool:
        """True: los datos no salen del equipo."""
        ...

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]: ...


def parse_json(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError as e:
        raise AIError("el modelo no devolvió JSON válido") from e
    if not isinstance(value, dict):
        raise AIError("el modelo no devolvió un objeto JSON")
    return value


@dataclass
class AnthropicProvider:
    model: str = "claude-opus-5-6"
    name: str = "anthropic"
    local: bool = False
    client: Any = None
    max_chars: int = MAX_CHARS

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        try:
            import anthropic
        except ImportError as e:
            raise AIError("falta el paquete `anthropic`; instálalo con: pip install -e .[ai]") from e
        client = self.client or anthropic.Anthropic(timeout=180.0, http_client=anthropic.DefaultHttpxClient(verify=system_context()))
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 16000,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        }
        if self.model.startswith(("claude-opus-5", "claude-sonnet-5-", "claude-fable-5-")):
            # si un clasificador rechaza la petición, la API la reintenta con otro modelo en la misma llamada
            request |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        try:
            r = client.beta.messages.create(**request)
        except anthropic.AuthenticationError as e:
            raise AIError("credenciales de Anthropic rechazadas") from e
        except anthropic.RateLimitError as e:
            raise AIError("límite de peticiones de Anthropic alcanzado; inténtalo más tarde") from e
        except anthropic.APIStatusError as e:
            raise AIError(f"Anthropic respondió con el estado {e.status_code}") from e
        except anthropic.APIConnectionError as e:
            raise AIError("no se pudo conectar con Anthropic") from e
        except anthropic.AnthropicError as e:
            raise AIError("Anthropic no está configurado: falta ANTHROPIC_API_KEY") from e
        if r.stop_reason != "end_turn":
            raise AIError(f"respuesta incompleta del modelo ({r.stop_reason})")
        return parse_json("".join(b.text for b in r.content if b.type == "text"))


@dataclass
class OpenAICompatibleProvider:
    """Cualquier servidor con /chat/completions, incluidos los locales (LM Studio, vLLM)."""

    base_url: str
    model: str
    api_key: str = ""
    name: str = "openai-compatible"
    transport: httpx.BaseTransport | None = None
    max_chars: int = MAX_CHARS

    @property
    def local(self) -> bool:
        return urlparse(self.base_url).hostname in LOOPBACK

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "respuesta", "schema": schema, "strict": True}},
        }
        try:
            with httpx.Client(timeout=300, transport=self.transport, verify=system_context()) as c:
                r = c.post(f"{self.base_url.rstrip('/')}/chat/completions", json=body, headers=headers)
                r.raise_for_status()
                choice = r.json()["choices"][0]
                content = choice["message"]["content"]
        except httpx.HTTPStatusError as e:
            raise AIError(f"el proveedor respondió con el estado {e.response.status_code}") from e
        except httpx.HTTPError as e:
            raise AIError(f"no se pudo conectar con el proveedor: {type(e).__name__}") from e
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise AIError("respuesta del proveedor con formato inesperado") from e
        if choice.get("finish_reason") == "length":
            raise AIError("respuesta incompleta del modelo (length)")
        return parse_json(content or "")


@dataclass
class OllamaProvider:
    """API nativa de Ollama. La compatible con OpenAI no deja fijar el contexto y recorta el prompt sin avisar."""

    model: str
    base_url: str = "http://localhost:11434"
    context: int = 16_384
    name: str = "ollama"
    transport: httpx.BaseTransport | None = None

    ANSWER_TOKENS = 3_000
    CHARS_PER_TOKEN = 3  # prudente: en código real se midieron unos 3,5

    @property
    def local(self) -> bool:
        # los modelos «cloud» se piden al servidor local, pero se ejecutan en ollama.com
        return urlparse(self.base_url).hostname in LOOPBACK and not self.model.endswith(("-cloud", ":cloud"))

    @property
    def max_chars(self) -> int:
        return min(MAX_CHARS, max(0, self.context - self.ANSWER_TOKENS - 500) * self.CHARS_PER_TOKEN)

    def complete_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "format": schema,
            "think": False,
            "stream": False,
            "truncate": False,  # mejor un error que una respuesta sobre medio prompt
            "options": {"num_ctx": self.context, "num_predict": self.ANSWER_TOKENS, "temperature": 0},
        }
        try:
            with httpx.Client(timeout=300, transport=self.transport, verify=system_context()) as c:
                r = c.post(f"{self.base_url.rstrip('/').removesuffix('/v1')}/api/chat", json=body)
                r.raise_for_status()
                data = r.json()
                content = data["message"]["content"]
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                raise AIError(f"Ollama no tiene el modelo «{self.model}»") from e
            if e.response.status_code == 400 and "context" in e.response.text.lower():
                raise AIError(f"la evidencia no cabe en el contexto de {self.context} tokens; sube CODEINTEL_AI_CONTEXT") from e
            raise AIError(f"Ollama respondió con el estado {e.response.status_code}") from e
        except httpx.HTTPError as e:
            raise AIError(f"no se pudo conectar con Ollama: {type(e).__name__}") from e
        except (KeyError, TypeError, ValueError) as e:
            raise AIError("respuesta de Ollama con formato inesperado") from e
        if data.get("done_reason") == "length":
            raise AIError("respuesta incompleta del modelo (length)")
        return parse_json(content or "")


def from_env() -> Provider | None:
    """Solo se activa con CODEINTEL_AI_PROVIDER: tener una clave en el entorno no basta para enviar código fuera."""
    kind = os.environ.get("CODEINTEL_AI_PROVIDER", "").lower()
    model = os.environ.get("CODEINTEL_AI_MODEL", "")
    if kind == "anthropic":
        return AnthropicProvider(model=model or "claude-opus-5-6")
    base = os.environ.get("CODEINTEL_AI_BASE_URL", "")
    if kind == "ollama" and model:
        context = os.environ.get("CODEINTEL_AI_CONTEXT", "")
        return OllamaProvider(
            model,
            base or "http://localhost:11434",
            context=max(4096, int(context)) if context.isdigit() else 16_384,
        )
    if kind in {"openai", "openai-compatible"}:
        base = base or ("https://api.openai.com/v1" if kind == "openai" else "")
        if base and model:
            return OpenAICompatibleProvider(base, model, os.environ.get("CODEINTEL_AI_API_KEY", ""))
    return None
