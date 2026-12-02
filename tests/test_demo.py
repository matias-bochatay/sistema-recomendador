"""Pruebas de los endpoints de la pantalla de demostración."""
import os
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "scripts"))


@pytest.fixture(scope="module")
def cliente(tmp_path_factory):
    ruta = tmp_path_factory.mktemp("db_demo") / "test.db"
    os.environ["RECOMENDADOR_DB"] = str(ruta)
    import construir_bd
    construir_bd.main(ruta)
    from fastapi.testclient import TestClient
    from recomendador.app import app
    with TestClient(app) as c:
        yield c


def test_la_pagina_de_la_demo_se_sirve(cliente):
    r = cliente.get("/demo")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "Carrusel de recomendaciones" in r.text


def test_explicacion_de_un_usuario_nuevo_sin_generos(cliente):
    uid = cliente.post("/user", json={"username": "demo_sin_generos"}).json()["id"]
    e = cliente.get(f"/user/{uid}/explain").json()
    assert e["compras"] == 0
    assert e["peso_colaborativo"] == 0 and e["peso_contenido"] == 0 and e["peso_popularidad"] == 1
    assert "lo más vendido" in e["texto"]


def test_explicacion_de_un_usuario_nuevo_con_generos(cliente):
    uid = cliente.post("/user", json={"username": "demo_con_generos",
                                      "attributes": {"generos_favoritos": ["Animation"]}}).json()["id"]
    e = cliente.get(f"/user/{uid}/explain").json()
    assert e["peso_colaborativo"] == 0
    assert abs(e["peso_contenido"] - 0.4) < 1e-9 and abs(e["peso_popularidad"] - 0.6) < 1e-9
    assert "Animation" in e["texto"]


def test_los_pesos_suman_uno_y_el_colaborativo_crece_con_las_compras(cliente):
    uid = cliente.post("/user", json={"username": "demo_compras"}).json()["id"]
    anterior = -1
    for item in (1, 2, 3):
        cliente.post(f"/user/{uid}/preferences", json={"item_id": item})
        e = cliente.get(f"/user/{uid}/explain").json()
        suma = e["peso_colaborativo"] + e["peso_popularidad"] + e["peso_contenido"]
        assert abs(suma - 1) < 1e-9
        assert e["peso_colaborativo"] > anterior
        anterior = e["peso_colaborativo"]
    assert e["compras"] == 3


def test_usuario_inexistente_en_la_explicacion(cliente):
    assert cliente.get("/user/999999/explain").status_code == 404
    assert cliente.get("/demo/aleatorio/999999").status_code == 404


def test_usuarios_de_ejemplo_con_distinta_cantidad_de_compras(cliente):
    usuarios = cliente.get("/demo/usuarios").json()
    assert 3 <= len(usuarios) <= 6
    compras = [u["compras"] for u in usuarios]
    assert compras == sorted(compras) and len(set(u["id"] for u in usuarios)) == len(usuarios)


def test_carrusel_aleatorio_no_repite_ni_incluye_lo_comprado(cliente):
    r = cliente.get("/demo/aleatorio/1?n=10")
    assert r.status_code == 200
    ids = [i["id"] for i in r.json()["items"]]
    vistos = {p["item_id"] for p in cliente.get("/user/1/preferences").json()}
    assert len(ids) == 10 and len(set(ids)) == 10 and not set(ids) & vistos
