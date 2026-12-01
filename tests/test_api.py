"""Pruebas de la API REST.  Ejecutar:  python -m pytest -q"""
import os
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts"))


@pytest.fixture(scope="module")
def cliente(tmp_path_factory):
    ruta = tmp_path_factory.mktemp("db") / "test.db"
    os.environ["RECOMENDADOR_DB"] = str(ruta)
    import construir_bd
    construir_bd.main(ruta)
    from fastapi.testclient import TestClient
    from recomendador.app import app
    with TestClient(app) as c:
        yield c


def test_crear_y_obtener_usuario(cliente):
    r = cliente.post("/user", json={"username": "pepitaLaPistolera", "attributes": {"generos_favoritos": ["Comedy"]}})
    assert r.status_code == 200
    u = r.json()
    assert u["username"] == "pepitaLaPistolera" and u["id"] > 0
    assert cliente.get(f"/user/{u['id']}").json() == u


def test_username_duplicado(cliente):
    cliente.post("/user", json={"username": "repetido"})
    r = cliente.post("/user", json={"username": "repetido"})
    assert r.status_code == 409 and set(r.json()) == {"code", "message"}


def test_usuario_inexistente(cliente):
    assert cliente.get("/user/999999").status_code == 404
    assert cliente.get("/user/999999/recommend?n=5").status_code == 404


def test_parametros_invalidos(cliente):
    assert cliente.get("/user/abc/recommend?n=5").status_code == 400
    assert cliente.get("/user/1/recommend").status_code == 400      # n es obligatorio
    assert cliente.get("/user/1/recommend?n=0").status_code == 400


def test_recomendacion_usuario_historico(cliente):
    r = cliente.get("/user/1/recommend?n=10")
    assert r.status_code == 200
    items = r.json()["items"]
    vistos = {p["item_id"] for p in cliente.get("/user/1/preferences").json()}
    assert len(items) == 10 and len({i["id"] for i in items}) == 10
    assert not vistos & {i["id"] for i in items}, "no debe recomendar lo que ya compró"


def test_cold_start_y_preferencias(cliente):
    uid = cliente.post("/user", json={"username": "nuevo_sin_datos"}).json()["id"]
    frio = [i["id"] for i in cliente.get(f"/user/{uid}/recommend?n=5").json()["items"]]
    assert len(frio) == 5
    r = cliente.post(f"/user/{uid}/preferences", json={"item_id": frio[0], "rating": 5})
    assert r.status_code == 200 and r.json()["rating"] == 5
    despues = [i["id"] for i in cliente.get(f"/user/{uid}/recommend?n=5").json()["items"]]
    assert frio[0] not in despues
    assert cliente.post(f"/user/{uid}/preferences", json={"item_id": 1000}).status_code == 404
    assert cliente.post(f"/user/{uid}/preferences", json={"item_id": 1, "rating": 9}).status_code == 400


def test_n_mayor_al_catalogo(cliente):
    uid = cliente.post("/user", json={"username": "pide_todo"}).json()["id"]
    assert len(cliente.get(f"/user/{uid}/recommend?n=500").json()["items"]) == 100


def test_catalogo(cliente):
    assert len(cliente.get("/items").json()["items"]) == 100
    assert cliente.get("/item/1").json()["name"] == "Toy Story"
