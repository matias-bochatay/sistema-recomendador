"""Extracción de datos desde la base para entrenar/evaluar (fase de Preparación)."""
from __future__ import annotations

import pandas as pd

from . import db


def cargar(con=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Devuelve (interacciones, items, usuarios) como DataFrames.

    interacciones: user_id, item_id, rating, timestamp (datetime UTC), fuente
    """
    propia = con is None
    con = con or db.conectar()
    try:
        items = pd.read_sql("SELECT id, name, anio, generos, tags FROM items ORDER BY id", con)
        inter = pd.read_sql("SELECT user_id, item_id, rating, fuente, created_at FROM preferences", con)
        usuarios = pd.read_sql("SELECT id, username, attributes, created_at FROM users", con)
    finally:
        if propia:
            con.close()
    inter["timestamp"] = pd.to_datetime(inter.pop("created_at"), utc=True, format="ISO8601")
    return inter, items, usuarios
