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
    assert r.headers["cache-control"] == "no-store"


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
    historicos = [u for u in usuarios if u["username"].startswith("cliente_")]
    assert 3 <= len(historicos) <= 6
    compras = [u["compras"] for u in historicos]
    assert compras == sorted(compras)
    assert len(set(u["id"] for u in usuarios)) == len(usuarios)


def test_los_clientes_creados_aparecen_en_la_lista(cliente):
    uid = cliente.post("/user", json={"username": "aparece_en_la_lista"}).json()["id"]
    assert uid in [u["id"] for u in cliente.get("/demo/usuarios").json()]


def test_clientes_de_demostracion(tmp_path):
    # los clientes del archivo se cargan, con sus compras, y no se duplican si se vuelve a correr
    import json
    import shutil

    import lanzar_demo
    from recomendador import db

    copia = tmp_path / "demo.db"
    shutil.copyfile(lanzar_demo.ORIGEN, copia)
    archivo = json.loads(lanzar_demo.CLIENTES.read_text(encoding="utf-8"))
    assert lanzar_demo.sembrar(copia) == len(archivo)
    assert lanzar_demo.sembrar(copia) == 0
    con = db.conectar(copia)
    for c in archivo:
        fila = con.execute("SELECT id FROM users WHERE username = ?", (c["username"],)).fetchone()
        n = con.execute("SELECT COUNT(*) FROM preferences WHERE user_id = ?", (fila["id"],)).fetchone()[0]
        assert n == len(c["compras"])
    con.close()


def test_carrusel_aleatorio_no_repite_ni_incluye_lo_comprado(cliente):
    r = cliente.get("/demo/aleatorio/1?n=10")
    assert r.status_code == 200
    ids = [i["id"] for i in r.json()["items"]]
    vistos = {p["item_id"] for p in cliente.get("/user/1/preferences").json()}
    assert len(ids) == 10 and len(set(ids)) == 10 and not set(ids) & vistos


def test_lista_de_todos_los_clientes(cliente):
    todos = cliente.get("/demo/clientes").json()
    ids = [u["id"] for u in todos]
    assert len(todos) >= 592 and ids == sorted(ids) and len(set(ids)) == len(ids)
    primero = next(u for u in todos if u["id"] == 1)
    assert primero["username"] == "cliente_0001"
    assert primero["compras"] == len(cliente.get("/user/1/preferences").json())


def test_si_el_puerto_esta_ocupado_usa_el_siguiente():
    import socket

    import lanzar_demo

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as ocupado:
        ocupado.bind(("127.0.0.1", 0))
        puerto = ocupado.getsockname()[1]
        assert lanzar_demo.puerto_libre(puerto, cantidad=3) != puerto


def test_cada_puerto_usa_su_propia_copia_de_la_base():
    import lanzar_demo

    assert lanzar_demo.ruta_copia(8000).name == "demo.db"
    assert lanzar_demo.ruta_copia(8001).name == "demo_8001.db"
