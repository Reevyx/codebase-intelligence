"""Extracción de texto y pasajes relevantes. El contenido web es dato no confiable: se muestra como cita, nunca se obedece."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlparse

SKIP = {"script", "style", "nav", "footer", "header", "noscript", "svg", "form", "button", "aside"}
BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "pre", "td", "dd", "dt", "blockquote", "section", "div", "article"}
VOID = {"br", "img", "hr", "input", "meta", "link", "source", "wbr"}


class _Text(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.title = ""
        self.blocks: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._buf: list[str] = []
        self._skip = 0
        self._in_title = False
        self._href: str | None = None
        self._anchor: list[str] = []

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buf)).strip()
        if text:
            self.blocks.append(text)
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "a" and (href := dict(attrs).get("href")):
            self._href, self._anchor = href, []
        if tag in BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag in SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag == "a" and self._href is not None:
            self.links.append((urldefrag(urljoin(self.base, self._href))[0], " ".join("".join(self._anchor).split())))
            self._href = None
        if tag in BLOCK:
            self._flush()

    def handle_data(self, data):
        if self._href is not None:  # los enlaces del menú también sirven para navegar
            self._anchor.append(data)
        if self._in_title:
            self.title += data
        elif not self._skip:
            self._buf.append(data)


def parse_html(html: str, base: str) -> tuple[str, list[str], list[tuple[str, str]]]:
    p = _Text(base)
    p.feed(html)
    p._flush()
    return " ".join(p.title.split()), p.blocks, p.links


def passages(blocks: list[str], terms: set[str], limit: int = 3, size: int = 420) -> list[str]:
    scored = []
    for i, b in enumerate(blocks):
        low = b.lower()
        score = sum(low.count(t) > 0 for t in terms)
        if score and len(b) > 40:
            scored.append((-score, i, b if len(b) <= size else b[:size].rsplit(" ", 1)[0] + "…"))
    return [b for _, _, b in sorted(scored)[:limit]]


def relevant_links(links: list[tuple[str, str]], base: str, terms: set[str], limit: int = 2) -> list[str]:
    host = urlparse(base).hostname
    out: dict[str, int] = {}
    for url, text in links:
        if urlparse(url).hostname == host and url.startswith("https://") and url.rstrip("/") != base.rstrip("/"):
            hay = f"{text} {urlparse(url).path}".lower()
            score = sum(t in hay for t in terms)
            if score:
                out[url] = max(score, out.get(url, 0))
    return [u for u, _ in sorted(out.items(), key=lambda kv: (-kv[1], len(kv[0])))[:limit]]
