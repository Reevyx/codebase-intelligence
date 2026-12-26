"""Explicaciones de cada parte y función: salen del código y nunca afirman lo que no está."""

import time

from test_games import GODOT, UNITY

NAVE = """using UnityEngine;
using UnityEngine.SceneManagement;
public class Nave : MonoBehaviour {
  public GameObject bala;
  int vidas = 3;
  void Update() {
    if (Input.GetKeyDown(KeyCode.Space))
      Instantiate(bala, transform.position, Quaternion.identity);
    // Destroy(gameObject);
    if (vidas <= 0)
      SceneManager.LoadScene("Fin");
  }
  void Vacia() { }
}
"""


def explained(s, p, r, path):
    return s.explain.file(p, r, path)


def test_unity_functions_say_when_and_what(services, analyze, tmp_path):
    _, p, r = analyze(tmp_path / "juego", {**UNITY, "Assets/Scripts/Nave.cs": NAVE})
    d = explained(services, p, r, "Assets/Scripts/Nave.cs")
    update, empty = (next(f for f in d["functions"] if f["name"] == n) for n in ("Update", "Vacia"))
    text = " ".join(f"{x['if']} {x['text']}" for x in update["does"])
    assert "fotograma" in update["when"] and "espacio" in text.lower() and "`bala`" in text and "Fin" in text
    assert "elimina" not in text.lower() and "destruye" not in text.lower()  # lo comentado no se ejecuta
    assert empty["empty"] and not empty["does"]
    lines = NAVE.splitlines()
    assert all(update["line"] <= x["line"] <= update["end_line"] and lines[x["line"] - 1].strip() for x in update["does"])


def test_what_the_author_wrote_is_told_apart_from_what_is_deduced(services, analyze, tmp_path):
    _, p, r = analyze(tmp_path / "juego", {**UNITY, "Assets/Scripts/Nave.cs": NAVE})
    player = explained(services, p, r, "Assets/Scripts/Player.cs")
    assert player["written"] and "Mueve al héroe" in player["what"]
    assert not explained(services, p, r, "Assets/Scripts/Nave.cs")["written"]
    assert any(x["object"] == "Heroe" for x in player["placed"])
    speed = next(v for v in player["values"] if v["name"] == "velocidad")
    assert "7.5" in str(speed["edited"]["value"])  # el valor del editor manda sobre el del código


def test_godot_file_and_summary_agree(services, analyze, tmp_path):
    _, p, r = analyze(tmp_path / "salto", GODOT)
    summary = services.explain.summary(p, r)["files"]
    d = explained(services, p, r, "estado.gd")
    assert summary["estado.gd"]["what"] == d["what"] and d["functions"][0]["name"] == "sumar"
    assert any("puntos" in x["text"] for x in d["functions"][0]["does"])


def test_explain_endpoint(client, shop):
    pid = client.post("/api/projects", json={"source": str(shop)}).json()["id"]
    rid = client.post(f"/api/projects/{pid}/runs", json={"ref": ""}).json()["id"]
    end = time.time() + 60
    while client.get(f"/api/runs/{rid}").json()["status"] == "running" and time.time() < end:
        time.sleep(0.05)
    files = client.get(f"/api/projects/{pid}/explain").json()["files"]
    path = next(iter(files))
    assert client.get(f"/api/projects/{pid}/explain", params={"path": path}).json()["path"] == path
    for bad in ("no/existe.py", "../../secreto.txt"):
        assert client.get(f"/api/projects/{pid}/explain", params={"path": bad}).status_code == 404


def test_a_part_never_borrows_the_description_of_one_file(services, analyze, tmp_path):
    files = {
        f"servicios/{n}.py": f'"""Se ocupa por completo de {n}."""\ndef {n}():\n    return 1\n' for n in ("cobros", "envios", "avisos")
    }
    _, _, r = analyze(tmp_path / "app", files)
    piece = next(p for p in services.pieces.pieces(r["id"]) if len(p["files"]) == 3)
    assert piece["about"].startswith("`") and piece["about_from"]["path"].split("/")[-1] in piece["about"]
    assert piece["role"] and {p["role"] for p in services.pieces.pieces(r["id"])}


def test_godot_values_changed_in_the_editor(services, analyze, tmp_path):
    _, p, r = analyze(tmp_path / "salto", GODOT)
    life = next(v for v in explained(services, p, r, "jugador/player.gd")["values"] if v["name"] == "vida")
    assert life["value"] == "5" and life["edited"] == {"object": "Heroe", "value": "3"}


def test_calls_inside_a_condition_do_not_depend_on_it(services, analyze, tmp_path):
    body = """using UnityEngine;
public class Bala { public Bala(int n) { } }
public class Olas : MonoBehaviour {
  int Vivos() { return 0; }
  void Lanzar() { }
  void Update() {
    if (Vivos() == 0
        && Time.time > 3)
    {
      Lanzar();
      var b = new Bala(2);
    }
  }
}
"""
    _, p, r = analyze(tmp_path / "juego", {**UNITY, "Assets/Scripts/Olas.cs": body})
    does = next(f for f in explained(services, p, r, "Assets/Scripts/Olas.cs")["functions"] if f["name"] == "Update")["does"]
    steps = {x["text"]: x["if"] for x in does}
    assert steps["consulta `Vivos`"] == ""
    assert steps["pone en marcha `Lanzar`"].startswith("si ") and "Time.time > 3" in steps["pone en marcha `Lanzar`"]
    assert "crea un `Bala`" in steps
