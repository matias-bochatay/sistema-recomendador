"""API REST del sistema recomendador (FastAPI).

Implementa la especificación de la cátedra (api/trabajoFinal.yaml):
    POST /user                      crear usuario
    GET  /user/{userId}             obtener usuario
    GET  /user/{userId}/recommend   n recomendaciones para el usuario

y la extiende (api/openapi.yaml) con lo que la consigna pide pero la
especificación original no trae:
    POST /user/{userId}/preferences registrar una preferencia (compra y/o calificación)
    GET  /user/{userId}/preferences listar las preferencias del usuario
    GET  /items, GET /item/{itemId} consultar el catálogo

y una pantalla de demostración para mostrar el sistema funcionando (no es parte de la
especificación, la agregué para presentar el trabajo):
    GET  /demo                      la página
    GET  /user/{userId}/explain     cuánto pesa cada parte del híbrido para ese usuario
    GET  /demo/usuarios             algunos usuarios de ejemplo (con distinta cantidad de compras)
    GET  /demo/clientes             todos los clientes, para la lista con scroll
    GET  /demo/aleatorio/{userId}   un carrusel al azar, como el que tiene hoy el comitente

Ejecutar:  uvicorn recomendador.app:app --app-dir src --reload
Documentación interactiva: http://127.0.0.1:8000/docs
Demo para presentar:       python scripts/lanzar_demo.py
"""
from __future__ import annotations

import pathlib
import random
import sqlite3
import threading
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import datos, db
from .modelos import Hibrido, hibrido_final

REENTRENAR_CADA = 100  # nuevas preferencias acumuladas antes de recalcular similitudes
PAGINA_DEMO = pathlib.Path(__file__).parent / "static" / "demo.html"


# ------------------------------------------------------------------ esquemas
class User(BaseModel):
    id: Optional[int] = Field(None, examples=[10], description="Opcional: si no se envía, se asigna automáticamente")
    username: str = Field(..., min_length=1, max_length=100, examples=["pepitaLaPistolera"])
    attributes: dict[str, Any] = Field(
        default_factory=dict,
        examples=[{"generos_favoritos": ["Comedy", "Animation"]}],
        description="Atributos libres. 'generos_favoritos' se usa para recomendar a usuarios sin historial.",
    )


class Item(BaseModel):
    id: int
    name: str
    attributes: dict[str, Any]


class ItemArray(BaseModel):
    items: list[Item]


class PreferenceIn(BaseModel):
    item_id: int = Field(..., examples=[42])
    rating: Optional[float] = Field(None, ge=0.5, le=5, examples=[4.5],
                                    description="Calificación opcional (0.5 a 5). Sin calificación = sólo compra.")


class Preference(BaseModel):
    user_id: int
    item_id: int
    rating: Optional[float]
    created_at: str


class Error(BaseModel):
    code: str
    message: str


class Explicacion(BaseModel):
    compras: int
    peso_colaborativo: float
    peso_popularidad: float
    peso_contenido: float
    texto: str


class UsuarioEjemplo(BaseModel):
    id: int
    username: str
    compras: int


def error(status: int, code: str, message: str):
    raise HTTPException(status_code=status, detail={"code": code, "message": message})


# ------------------------------------------------------------------ estado
class Estado:
    def __init__(self):
        self.lock = threading.Lock()
        self.con: sqlite3.Connection | None = None
        self.modelo: Hibrido | None = None
        self.pendientes = 0

    def entrenar(self):
        inter, items, _ = datos.cargar(self.con)
        # el híbrido con los hiperparámetros que salieron de la Fase 4
        self.modelo = hibrido_final().entrenar(inter, items)
        self.pendientes = 0


estado = Estado()


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    estado.con = db.conectar()
    db.crear_esquema(estado.con)
    if estado.con.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
        raise RuntimeError("La base no tiene ítems: ejecutar primero  python scripts/construir_bd.py")
    estado.entrenar()
    yield
    estado.con.close()


app = FastAPI(
    title="Sistema Recomendador de Películas - Ciencia de Datos",
    version="1.1.0",
    description="Implementación del TP integrador (UTN FRCU). Extiende la especificación de la cátedra "
                "con el registro de preferencias y la consulta del catálogo.",
    lifespan=ciclo_de_vida,
)
ERRORES = {"default": {"model": Error}}


@app.exception_handler(HTTPException)
async def manejar_http(request: Request, exc: HTTPException):
    det = exc.detail if isinstance(exc.detail, dict) else {"code": str(exc.status_code), "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=det)


@app.exception_handler(RequestValidationError)
async def manejar_validacion(request: Request, exc: RequestValidationError):
    msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
    return JSONResponse(status_code=400, content={"code": "invalid_input", "message": msg})


def usuario_o_404(user_id: int) -> dict:
    u = db.obtener_usuario(estado.con, user_id)
    if u is None:
        error(404, "user_not_found", f"No existe el usuario {user_id}")
    return u


# ------------------------------------------------------------------ endpoints
@app.post("/user", response_model=User, responses=ERRORES, tags=["Sistema recomendador"],
          summary="Crear usuario.")
def crear_usuario(user: User):
    with estado.lock:
        if user.id is not None and db.obtener_usuario(estado.con, user.id):
            error(409, "user_exists", f"Ya existe un usuario con id {user.id}")
        if db.existe_username(estado.con, user.username):
            error(409, "username_exists", f"El username '{user.username}' ya está en uso")
        return db.insertar_usuario(estado.con, user.username, user.attributes, user.id)


@app.get("/user/{userId}", response_model=User, responses=ERRORES, tags=["Sistema recomendador"],
         summary="Obtener usuario.")
def obtener_usuario(userId: int = Path(..., description="ID del usuario")):
    return usuario_o_404(userId)


@app.get("/user/{userId}/recommend", response_model=ItemArray, tags=["Sistema recomendador"],
         responses={400: {"model": Error, "description": "Invalid ID supplied"},
                    404: {"model": Error, "description": "User not found"}, **ERRORES},
         summary="Recomendar")
def recomendar(userId: int = Path(..., description="ID del usuario"),
               n: int = Query(..., ge=1, description="número de items a recomendar")):
    if userId < 1:
        error(400, "invalid_id", "El ID de usuario debe ser un entero positivo")
    u = usuario_o_404(userId)
    historial = {p["item_id"]: p["rating"] for p in db.preferencias_usuario(estado.con, userId)}
    with estado.lock:
        ids = estado.modelo.recomendar(historial, u["attributes"], n)
    return {"items": [db.obtener_item(estado.con, i) for i in ids]}


@app.post("/user/{userId}/preferences", response_model=Preference, responses=ERRORES,
          tags=["Extensión: preferencias"], summary="Registrar preferencia",
          description="Registra que el usuario compró/vio la película y, opcionalmente, su calificación. "
                      "Si ya existía, actualiza la calificación.")
def registrar_preferencia(pref: PreferenceIn, userId: int = Path(..., description="ID del usuario")):
    usuario_o_404(userId)
    if db.obtener_item(estado.con, pref.item_id) is None:
        error(404, "item_not_found", f"No existe el ítem {pref.item_id}")
    with estado.lock:
        res = db.registrar_preferencia(estado.con, userId, pref.item_id, pref.rating)
        estado.pendientes += 1
        if estado.pendientes >= REENTRENAR_CADA:
            estado.entrenar()
    return res


@app.get("/user/{userId}/preferences", response_model=list[Preference], responses=ERRORES,
         tags=["Extensión: preferencias"], summary="Listar preferencias del usuario")
def listar_preferencias(userId: int = Path(..., description="ID del usuario")):
    usuario_o_404(userId)
    return [{"user_id": userId, **p} for p in db.preferencias_usuario(estado.con, userId)]


@app.get("/items", response_model=ItemArray, tags=["Extensión: catálogo"], summary="Listar el catálogo")
def listar_items():
    return {"items": db.listar_items(estado.con)}


@app.get("/item/{itemId}", response_model=Item, responses=ERRORES, tags=["Extensión: catálogo"],
         summary="Obtener película")
def obtener_item(itemId: int):
    it = db.obtener_item(estado.con, itemId)
    if it is None:
        error(404, "item_not_found", f"No existe el ítem {itemId}")
    return it


# ------------------------------------------------------------------ demo
def texto_explicacion(compras: int, pesos: dict, generos: list[str]) -> str:
    """Frase en castellano que explica de dónde salen las recomendaciones."""
    pct = lambda x: f"{x:.0%}"
    if compras == 0 and pesos["contenido"] == 0:
        return "Sin compras ni géneros: lo más vendido."
    if compras == 0:
        return f"Sin compras: {pct(pesos['popularidad'])} lo más vendido y {pct(pesos['contenido'])} géneros elegidos ({', '.join(generos)})."
    plural = "compra" if compras == 1 else "compras"
    return (f"Con {compras} {plural}: {pct(pesos['colaborativo'])} otros clientes parecidos, "
            f"{pct(pesos['popularidad'])} lo más vendido y {pct(pesos['contenido'])} películas parecidas a las que compró.")


@app.get("/demo", include_in_schema=False)
def pagina_demo():
    # sin caché, así el navegador siempre muestra la última versión de la página
    return FileResponse(PAGINA_DEMO, media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/user/{userId}/explain", response_model=Explicacion, responses=ERRORES, tags=["Extensión: demo"],
         summary="Explicar la recomendación",
         description="Devuelve cuánto pesa cada parte del híbrido (colaborativo, popularidad y contenido) para este usuario.")
def explicar(userId: int = Path(..., description="ID del usuario")):
    u = usuario_o_404(userId)
    historial = {p["item_id"]: p["rating"] for p in db.preferencias_usuario(estado.con, userId)}
    with estado.lock:
        pesos = estado.modelo.pesos(historial, u["attributes"])
    generos = u["attributes"].get("generos_favoritos") or []
    return {"compras": len(historial), "peso_colaborativo": pesos["colaborativo"],
            "peso_popularidad": pesos["popularidad"], "peso_contenido": pesos["contenido"],
            "texto": texto_explicacion(len(historial), pesos, generos)}


@app.get("/demo/usuarios", response_model=list[UsuarioEjemplo], tags=["Extensión: demo"],
         summary="Usuarios de ejemplo (del historial y de la demo)")
def usuarios_de_ejemplo():
    filas = estado.con.execute(
        """SELECT u.id, u.username, COUNT(p.id) AS compras FROM users u
           LEFT JOIN preferences p ON p.user_id = u.id
           WHERE u.username LIKE 'cliente_%' GROUP BY u.id ORDER BY u.id""").fetchall()
    elegidos, usados = [], set()
    for objetivo in (1, 3, 8, 10, 25, 60):
        mejor = min((f for f in filas if f["id"] not in usados), key=lambda f: (abs(f["compras"] - objetivo), f["id"]), default=None)
        if mejor is not None:
            usados.add(mejor["id"])
            elegidos.append({"id": mejor["id"], "username": mejor["username"], "compras": mejor["compras"]})
    historicos = sorted(elegidos, key=lambda x: x["compras"])
    # después van los clientes que no son del historial (los de la demo y los que se crearon en la pantalla)
    otros = estado.con.execute(
        """SELECT u.id, u.username, COUNT(p.id) AS compras FROM users u
           LEFT JOIN preferences p ON p.user_id = u.id
           WHERE u.username NOT LIKE 'cliente_%' GROUP BY u.id ORDER BY u.id DESC LIMIT 8""").fetchall()
    return historicos + [{"id": o["id"], "username": o["username"], "compras": o["compras"]} for o in reversed(otros)]


@app.get("/demo/clientes", response_model=list[UsuarioEjemplo], tags=["Extensión: demo"],
         summary="Todos los clientes con su cantidad de compras")
def todos_los_clientes():
    filas = estado.con.execute(
        """SELECT u.id, u.username, COUNT(p.id) AS compras FROM users u
           LEFT JOIN preferences p ON p.user_id = u.id GROUP BY u.id ORDER BY u.id""").fetchall()
    return [{"id": f["id"], "username": f["username"], "compras": f["compras"]} for f in filas]


@app.get("/demo/aleatorio/{userId}", response_model=ItemArray, responses=ERRORES, tags=["Extensión: demo"],
         summary="Carrusel al azar (el que tiene hoy el comitente)")
def carrusel_aleatorio(userId: int = Path(..., description="ID del usuario"), n: int = Query(10, ge=1)):
    usuario_o_404(userId)
    vistos = {p["item_id"] for p in db.preferencias_usuario(estado.con, userId)}
    disponibles = [i for i in db.listar_items(estado.con) if i["id"] not in vistos]
    return {"items": random.sample(disponibles, min(n, len(disponibles)))}
