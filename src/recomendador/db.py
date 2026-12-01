"""Acceso a la base de datos SQLite del sistema recomendador.

Tablas:
    items        -> las 100 películas del catálogo (fijo, nunca cambia).
    users        -> usuarios de la plataforma (históricos + nuevos vía API).
    preferences  -> una fila por cada par usuario-película: la compra/visualización
                    (feedback implícito) y, opcionalmente, la calificación 0.5-5
                    (feedback explícito).
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DB_POR_DEFECTO = RAIZ / "data" / "recomendador.db"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS items (
    id            INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL,
    anio          INTEGER,
    generos       TEXT    NOT NULL,          -- separados por '|'
    tags          TEXT    NOT NULL DEFAULT '',-- etiquetas libres de usuarios, separadas por '|'
    movielens_id  INTEGER UNIQUE,
    imdb_id       TEXT,
    tmdb_id       INTEGER
);

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    username    TEXT    NOT NULL UNIQUE,
    attributes  TEXT    NOT NULL DEFAULT '{}',  -- JSON libre (ej. generos_favoritos)
    created_at  TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS preferences (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    item_id     INTEGER NOT NULL REFERENCES items(id),
    rating      REAL    CHECK (rating IS NULL OR (rating >= 0.5 AND rating <= 5)),
    fuente      TEXT    NOT NULL DEFAULT 'api',  -- 'historico' (MovieLens) o 'api'
    created_at  TEXT    NOT NULL,
    UNIQUE (user_id, item_id)
);

CREATE INDEX IF NOT EXISTS idx_pref_user ON preferences(user_id);
CREATE INDEX IF NOT EXISTS idx_pref_item ON preferences(item_id);
"""


def ruta_db() -> Path:
    return Path(os.environ.get("RECOMENDADOR_DB", DB_POR_DEFECTO))


def conectar(ruta: Path | str | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(ruta or ruta_db(), check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def crear_esquema(con: sqlite3.Connection) -> None:
    con.executescript(ESQUEMA)
    con.commit()


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- usuarios
def insertar_usuario(con, username: str, attributes: dict | None = None, user_id: int | None = None) -> dict:
    attrs = json.dumps(attributes or {}, ensure_ascii=False)
    if user_id is None:
        cur = con.execute(
            "INSERT INTO users (username, attributes, created_at) VALUES (?, ?, ?)",
            (username, attrs, ahora()),
        )
        user_id = cur.lastrowid
    else:
        con.execute(
            "INSERT INTO users (id, username, attributes, created_at) VALUES (?, ?, ?, ?)",
            (user_id, username, attrs, ahora()),
        )
    con.commit()
    return obtener_usuario(con, user_id)


def obtener_usuario(con, user_id: int) -> dict | None:
    fila = con.execute("SELECT id, username, attributes FROM users WHERE id = ?", (user_id,)).fetchone()
    if fila is None:
        return None
    return {"id": fila["id"], "username": fila["username"], "attributes": json.loads(fila["attributes"])}


def existe_username(con, username: str) -> bool:
    return con.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is not None


# ------------------------------------------------------------------- items
def item_a_dict(fila) -> dict:
    return {
        "id": fila["id"],
        "name": fila["name"],
        "attributes": {
            "anio": fila["anio"],
            "generos": fila["generos"].split("|") if fila["generos"] else [],
            "tags": [t for t in fila["tags"].split("|") if t],
            "imdb_id": fila["imdb_id"],
            "tmdb_id": fila["tmdb_id"],
        },
    }


def listar_items(con) -> list[dict]:
    return [item_a_dict(f) for f in con.execute("SELECT * FROM items ORDER BY id")]


def obtener_item(con, item_id: int) -> dict | None:
    fila = con.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return item_a_dict(fila) if fila else None


# ------------------------------------------------------------ preferencias
def registrar_preferencia(con, user_id: int, item_id: int, rating: float | None = None, fuente: str = "api") -> dict:
    """Inserta o actualiza la preferencia de un usuario por un ítem.

    Si el par ya existe, sólo se actualiza la calificación (si viene una nueva):
    una película comprada sigue comprada aunque después la califique.
    """
    con.execute(
        """
        INSERT INTO preferences (user_id, item_id, rating, fuente, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, item_id) DO UPDATE SET rating = COALESCE(excluded.rating, preferences.rating)
        """,
        (user_id, item_id, rating, fuente, ahora()),
    )
    con.commit()
    fila = con.execute(
        "SELECT user_id, item_id, rating, created_at FROM preferences WHERE user_id = ? AND item_id = ?",
        (user_id, item_id),
    ).fetchone()
    return dict(fila)


def preferencias_usuario(con, user_id: int) -> list[dict]:
    filas = con.execute(
        "SELECT item_id, rating, created_at FROM preferences WHERE user_id = ? ORDER BY created_at, id",
        (user_id,),
    )
    return [dict(f) for f in filas]
