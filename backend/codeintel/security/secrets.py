"""Detección y redacción de secretos. La redacción conserva los saltos de línea para no mover la evidencia."""

from __future__ import annotations

import re
from fnmatch import fnmatch

SENSITIVE_NAMES = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "id_rsa*",
    "id_ed25519*",
    "id_ecdsa*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    "credentials",
    "credentials.json",
    "service-account*.json",
    "secrets.y*ml",
    "secrets.json",
    ".htpasswd",
    "*.kdbx",
)
SAFE_NAMES = (".env.example", ".env.sample", ".env.template", ".env.dist", "*.pub")

MASK = "«REDACTADO»"

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("clave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?P<s>[\s\S]*?)(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)")),
    ("clave de AWS", re.compile(r"\b(?P<s>(?:AKIA|ASIA)[0-9A-Z]{16})\b")),
    ("token de GitHub", re.compile(r"\b(?P<s>gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("clave de API", re.compile(r"\b(?P<s>sk-[A-Za-z0-9_\-]{20,}|AIza[0-9A-Za-z_\-]{35}|xox[abprs]-[A-Za-z0-9\-]{10,})")),
    ("JWT", re.compile(r"\b(?P<s>eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,})\b")),
    ("credencial en URL", re.compile(r"[a-z][a-z0-9+.\-]*://[^\s:/@\"']+:(?P<s>[^\s@/\"'{}$]+)@")),
    (
        "credencial asignada",
        re.compile(
            r"(?i)[\w\-]*(?:password|passwd|secret|api[_\-]?key|access[_\-]?token|auth[_\-]?token|private[_\-]?key)"
            r"[\w\-]*[\"']?\s*(?::\s*\w+\s*)?[:=]\s*[\"'](?P<s>[^\"'\s]{8,})[\"']"
        ),
    ),
]
PLACEHOLDER = re.compile(r"(?i)example|changeme|change_me|placeholder|your[_\-]|xxxx|<.*>|\$\{|\{\{|dummy|^test|process\.env|REDACTADO")


def is_sensitive_name(name: str) -> bool:
    low = name.lower()
    if any(fnmatch(low, p) for p in SAFE_NAMES):
        return False
    return any(fnmatch(low, p) for p in SENSITIVE_NAMES)


def find_secrets(text: str) -> list[tuple[str, int]]:
    """Devuelve (tipo, línea). Nunca el valor."""
    out = []
    for label, pattern in PATTERNS:
        for m in pattern.finditer(text):
            if not PLACEHOLDER.search(m.group("s")):
                out.append((label, text.count("\n", 0, m.start("s")) + 1))
    return sorted(set(out), key=lambda t: t[1])


def redact(text: str) -> tuple[str, int]:
    count = 0

    def sub(m: re.Match[str]) -> str:
        nonlocal count
        secret = m.group("s")
        if PLACEHOLDER.search(secret):
            return m.group(0)
        count += 1
        start, end = m.start("s") - m.start(), m.end("s") - m.start()
        return m.group(0)[:start] + MASK + "\n" * secret.count("\n") + m.group(0)[end:]

    for _, pattern in PATTERNS:
        text = pattern.sub(sub, text)
    return text, count
