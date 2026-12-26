import json

import pytest

from codeintel.ingestion import git
from codeintel.security.paths import PathViolation, safe_join
from codeintel.security.secrets import MASK, find_secrets, is_sensitive_name, redact

KEY = "AKIA" + "Q3EGRIVZ7K2PLMNB"


@pytest.mark.parametrize(
    "p", ["", "../x", "a/../../x", "/etc/passwd", "C:\\Windows\\win.ini", "\\\\srv\\c", "a\x00b", "f.py:stream", "..\\x"]
)
def test_safe_join_rejects(tmp_path, p):
    with pytest.raises(PathViolation):
        safe_join(tmp_path, p)


def test_redaction_keeps_lines():
    text = f'a = 1\nkey = "{KEY}"\npem = """-----BEGIN RSA PRIVATE KEY-----\nabc\ndef\n-----END RSA PRIVATE KEY-----"""\nz = 2\nurl = "postgres://u:hunter2secret@h/db"\npassword: str = "sup3rs3creto!"\n'
    out, n = redact(text)
    assert n == 4 and out.count("\n") == text.count("\n")
    assert not any(x in out for x in (KEY, "abc", "hunter2secret", "sup3rs3creto"))
    assert [ln for _, ln in find_secrets(text)] == [2, 3, 8, 9]


def test_placeholders_are_not_secrets():
    assert find_secrets('password = "changeme123"\ntoken_secret = "${SECRET_VALUE}"\napi_key = os.environ["API_KEY"]\n') == []


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".env", True),
        (".env.production", True),
        (".env.example", False),
        ("id_rsa", True),
        ("id_rsa.pub", False),
        ("server.key", True),
        ("main.py", False),
    ],
)
def test_sensitive_names(name, expected):
    assert is_sensitive_name(name) is expected


@pytest.mark.parametrize(
    "url",
    [
        "ext::sh -c calc",
        "file:///c/x",
        "git@github.com:a/b",
        "https://u:p@github.com/a/b",
        "--upload-pack=x",
        "http://a.b/c",
        "https://a.b/c --x",
    ],
)
def test_clone_rejects_unsafe_urls(tmp_path, url):
    with pytest.raises(git.GitError):
        git.clone(url, tmp_path / "x")


@pytest.mark.parametrize("ref", ["--output=x", "", "a\nb", "no-existe"])
def test_hostile_refs(tmp_path, ref):
    with pytest.raises(git.GitError):
        git.resolve(tmp_path, ref)


def test_foreign_host_and_origin_are_blocked(client):
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 403
    assert client.get("/api/health", headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/health", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    r = client.get("/api/health", headers={"origin": "http://localhost:5173"})
    assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]


def test_secret_never_leaves_through_the_api(client, tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.py").write_text(f'AWS = "{KEY}"\ndef f():\n    return "{KEY}"\n')
    (root / ".env").write_text("TOKEN=valor-privado-123\n")
    (root / "docker-compose.yml").write_text('services:\n  db:\n    image: "postgres://u:claveprivada9@h/x"\n')
    pid = client.post("/api/projects", json={"source": str(root)}).json()["id"]
    rid = client.post(f"/api/projects/{pid}/runs", json={}).json()["id"]
    wait(client, rid)
    base = f"/api/projects/{pid}"
    blobs = [
        client.get(base + u).text
        for u in (
            "/file?path=a.py",
            "/file?path=.env",
            "/search?q=AKIA&mode=text",
            "/search?q=valor-privado&mode=text",
            "/overview",
            "/report",
            "/report?format=md",
            "/dependencies",
            "/findings",
        )
    ]
    blobs.append(client.post(base + "/ask/preview", json={"question": "¿qué hace `f`?"}).text)
    for b in blobs:
        assert KEY not in b and "valor-privado-123" not in b and "claveprivada9" not in b
    assert MASK in json.loads(blobs[0])["text"]
    assert any(f["rule"] == "secret" for f in json.loads(blobs[8])["findings"])


@pytest.mark.parametrize("path", ["../../etc/passwd", "C:/Windows/win.ini", "..%5C..%5Cx", "a.py/../../x"])
def test_file_endpoint_stays_inside(client, tmp_path, path):
    root = tmp_path / "r"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    pid = client.post("/api/projects", json={"source": str(root)}).json()["id"]
    wait(client, client.post(f"/api/projects/{pid}/runs", json={}).json()["id"])
    assert client.get(f"/api/projects/{pid}/file", params={"path": path}).status_code == 400


def wait(client, rid):
    import time

    for _ in range(200):
        r = client.get(f"/api/runs/{rid}").json()
        if r["status"] != "running":
            assert r["status"] == "done", r["error"]
            return r
        time.sleep(0.05)
    raise AssertionError("el análisis no terminó")
