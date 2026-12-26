import json

import httpx
import pytest

from codeintel.models import Dependency
from codeintel.research.extract import parse_html, passages
from codeintel.research.service import ResearchService, minimize
from codeintel.research.web import WebClient, WebError, public_host
from codeintel.storage.db import Store

PYPI = {
    "info": {
        "name": "Demo",
        "version": "2.1.0",
        "summary": "Demo",
        "project_urls": {"Documentation": "https://docs.demo.example/", "Source": "https://github.com/o/demo"},
        "classifiers": [],
        "requires_python": ">=3.9",
    },
    "releases": {"1.0.0": [{"upload_time": "2020-01-02T00:00:00", "yanked": False}], "2.1.0": [{"upload_time": "2024-05-06T00:00:00"}]},
}
OSV = {
    "vulns": [
        {
            "id": "GHSA-x",
            "aliases": ["CVE-2021-1"],
            "summary": "Fallo",
            "database_specific": {"severity": "HIGH"},
            "affected": [
                {"package": {"name": "demo"}, "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.2"}]}]}
            ],
        }
    ]
}
DOC = "<html><head><title>Docs</title></head><body><nav>timeout menu</nav><p>Set the timeout option to change how long the client waits for a reply.</p><script>timeout()</script></body></html>"
DEP = Dependency(ecosystem="pypi", name="demo", spec="==1.0.0", installed="1.0.0", path="requirements.txt", line=3)


@pytest.fixture
def web(tmp_path):
    log = []

    def handler(req):
        log.append(req)
        u = str(req.url)
        if "robots.txt" in u:
            return httpx.Response(200, text="User-agent: *\nDisallow: /privado")
        if "pypi.org" in u:
            return httpx.Response(200, json=PYPI)
        if "osv.dev" in u:
            return httpx.Response(200, json=OSV)
        if "api.github.com" in u:
            return httpx.Response(
                200,
                json=[
                    {
                        "tag_name": "v2.1.0",
                        "html_url": "https://github.com/o/demo/releases/tag/v2.1.0",
                        "published_at": "2024-05-06T00:00:00Z",
                        "body": "- Breaking: removed the old timeout argument from the client",
                    }
                ],
            )
        if "docs.demo" in u:
            return httpx.Response(200, text=DOC, headers={"content-type": "text/html"})
        if "salto" in u:
            return httpx.Response(302, headers={"location": "https://interno.example/"})
        return httpx.Response(404)

    c = WebClient(Store(tmp_path / "w.db"), transport=httpx.MockTransport(handler), resolver=lambda h: "interno" not in h)
    c.log = log
    return c


def test_research_cites_every_external_claim(web):
    r = ResearchService(web).run(DEP, "¿Cómo configuro el tiempo de espera en MiClienteInterno?", {"MiClienteInterno"})
    ids = {s.id for s in r.sources}
    assert r.latest == "2.1.0" and all(c.sources and set(c.sources) <= ids for c in r.external)
    text = " ".join(c.text for c in r.external)
    assert "salto de versión mayor" in text and "CVE-2021-1" in text and "Corregido en 1.2" in text
    docs = next(s for s in r.sources if s.kind == "documentación oficial")
    assert docs.excerpts == ["Set the timeout option to change how long the client waits for a reply."] and docs.retrieved_at
    assert r.repository[0].evidence[0].path == "requirements.txt"


def test_private_terms_never_leave(web):
    ResearchService(web).run(DEP, "¿Por qué falla `clave_interna` en src/pagos/cobro.py con PagoSecreto timeout?", {"PagoSecreto"})
    sent = " ".join(str(q.url) + q.content.decode() + json.dumps(dict(q.headers)) for q in web.log).lower()
    assert not any(x in sent for x in ("clave_interna", "pagos", "cobro", "pagosecreto"))


def test_minimize():
    assert minimize('¿Cómo migrar `foo_bar` de src/x.py a "mi texto" en AcmeBilling y validación?', {"acme"}) == ["migration", "validation"]


def test_private_dependency_is_refused(web):
    with pytest.raises(WebError, match="interna"):
        ResearchService(web).run(DEP.model_copy(update={"public": False}), "", set())
    assert web.log == []


def test_cache_records_age(web):
    a, b = web.get("https://pypi.org/x", 60), web.get("https://pypi.org/x", 60)
    assert (a.cached, b.cached) == (False, True) and a.retrieved_at == b.retrieved_at and len(web.log) == 1
    assert (
        not web.get("https://pypi.org/x", 60).cached or web.get("https://pypi.org/y", -1) and not web.get("https://pypi.org/y", 60).cached
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://pypi.org/",
        "https://interno.example/",
        "https://ok.example/salto",
        "https://u:p@pypi.org/",
        "https://pypi.org:8443/",
        "file:///c:/x",
    ],
)
def test_ssrf_is_blocked(web, url):
    with pytest.raises(WebError):
        web.get(url, 1)


def test_private_addresses():
    assert not public_host("localhost") and not public_host("127.0.0.1") and not public_host("169.254.169.254")


def test_robots(web):
    assert web.allowed("https://docs.demo.example/a") and not web.allowed("https://docs.demo.example/privado/x")


def test_offline_is_reported(tmp_path):
    def down(req):
        raise httpx.ConnectError("sin red")

    r = ResearchService(WebClient(Store(tmp_path / "w.db"), transport=httpx.MockTransport(down), resolver=lambda h: True)).run(
        DEP, "", set()
    )
    assert r.external == [] and any("no se pudo conectar" in u for u in r.unavailable)


def test_html_extraction():
    title, blocks, links = parse_html(DOC + '<a href="/x#y">Guía</a>', "https://a.b/")
    assert title == "Docs" and not any("menu" in b for b in blocks) and links == [("https://a.b/x", "Guía")]
    assert passages(blocks, {"nada"}) == []


@pytest.mark.live
def test_live_sources(tmp_path):
    """Internet real: PyYAML 5.3.1 tiene un aviso conocido corregido en 5.4 (CVE-2020-14343)."""
    r = ResearchService(WebClient(Store(tmp_path / "w.db"))).run(
        Dependency(ecosystem="pypi", name="PyYAML", spec="==5.3.1", installed="5.3.1", path="r.txt"), "load loader", set()
    )
    assert any("CVE-2020-14343" in c.text for c in r.external), r.unavailable
    assert {s.kind for s in r.sources} >= {"registro oficial", "avisos de seguridad"}
