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

Ejecutar:  uvicorn recomendador.app:app --app-dir src --reload
Documentación interactiva: http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import datos, db
from .modelos import Hibrido, hibrido_final

REENTRENAR_CADA = 100  # nuevas preferencias acumuladas antes de recalcular similitudes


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
