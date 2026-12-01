"""Construye la base de datos de ejemplo del sistema recomendador.

Fuente: MovieLens "ml-latest-small" (GroupLens, Universidad de Minnesota),
ubicado en data/raw/. Ver data/raw/MOVIELENS_README.txt para licencia y cita.

Pasos (fase de Preparación de los datos de CRISP-DM):
  1. Selección: el catálogo del comitente son 100 ítems fijos -> se toman las
     100 películas con más interacciones (las más vendidas).
  2. Limpieza: se separa el año del título, se normalizan géneros y tags
     (minúsculas, sin espacios repetidos, sin duplicados).
  3. Anonimización: los userId de MovieLens se reemplazan por ids correlativos
     y usernames genéricos (cliente_0001...); no se guarda ningún dato personal.
  4. Carga: items, usuarios históricos y sus preferencias (calificación 0.5-5).

Uso:  python scripts/construir_bd.py
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from recomendador import db  # noqa: E402

RAW = RAIZ / "data" / "raw"
N_ITEMS = 100


def separar_anio(titulo: str) -> tuple[str, int | None]:
    m = re.search(r"\((\d{4})\)\s*$", titulo.strip())
    if not m:
        return titulo.strip(), None
    return titulo[: m.start()].strip(), int(m.group(1))


def normalizar_tag(t: str) -> str:
    return re.sub(r"\s+", " ", str(t).strip().lower())


def main(ruta_db: Path | None = None) -> Path:
    ruta_db = Path(ruta_db or db.ruta_db())
    movies = pd.read_csv(RAW / "movies.csv")
    ratings = pd.read_csv(RAW / "ratings.csv")
    tags = pd.read_csv(RAW / "tags.csv")
    links = pd.read_csv(RAW / "links.csv")

    # 1. Selección del catálogo: las 100 películas con más interacciones
    top = ratings["movieId"].value_counts().head(N_ITEMS).index
    cat = movies[movies["movieId"].isin(top)].merge(links, on="movieId", how="left")
    cat = cat.sort_values("movieId").reset_index(drop=True)
    cat["id"] = range(1, len(cat) + 1)
    cat[["name", "anio"]] = cat["title"].apply(lambda t: pd.Series(separar_anio(t)))

    # 2. Tags normalizados por película (sin duplicados)
    tags = tags[tags["movieId"].isin(top)].copy()
    tags["tag"] = tags["tag"].map(normalizar_tag)
    tags_por_peli = tags.groupby("movieId")["tag"].apply(lambda s: "|".join(sorted(set(s))))
    cat["tags"] = cat["movieId"].map(tags_por_peli).fillna("")

    # 3. Preferencias sobre el catálogo y anonimización de usuarios
    pref = ratings[ratings["movieId"].isin(top)].copy()
    usuarios = sorted(pref["userId"].unique())
    mapa_usuarios = {u: i + 1 for i, u in enumerate(usuarios)}
    mapa_items = dict(zip(cat["movieId"], cat["id"]))
    pref["user_id"] = pref["userId"].map(mapa_usuarios)
    pref["item_id"] = pref["movieId"].map(mapa_items)
    pref["created_at"] = pref["timestamp"].map(
        lambda ts: datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat(timespec="seconds")
    )

    # 4. Carga
    if ruta_db.exists():
        ruta_db.unlink()
    ruta_db.parent.mkdir(parents=True, exist_ok=True)
    con = db.conectar(ruta_db)
    db.crear_esquema(con)

    con.executemany(
        "INSERT INTO items (id, name, anio, generos, tags, movielens_id, imdb_id, tmdb_id) VALUES (?,?,?,?,?,?,?,?)",
        [
            (
                int(r.id), r.name, None if pd.isna(r.anio) else int(r.anio), r.genres, r.tags, int(r.movieId),
                f"tt{int(r.imdbId):07d}" if not pd.isna(r.imdbId) else None,
                None if pd.isna(r.tmdbId) else int(r.tmdbId),
            )
            for r in cat.itertuples()
        ],
    )
    primera = pref.groupby("user_id")["created_at"].min()
    con.executemany(
        "INSERT INTO users (id, username, attributes, created_at) VALUES (?,?,?,?)",
        [(uid, f"cliente_{uid:04d}", '{"origen": "historico"}', primera[uid]) for uid in mapa_usuarios.values()],
    )
    con.executemany(
        "INSERT INTO preferences (user_id, item_id, rating, fuente, created_at) VALUES (?,?,?,'historico',?)",
        pref[["user_id", "item_id", "rating", "created_at"]].itertuples(index=False, name=None),
    )
    con.commit()

    n_u = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    n_p = con.execute("SELECT COUNT(*) FROM preferences").fetchone()[0]
    con.close()
    print(f"Base creada en {ruta_db}: {len(cat)} películas, {n_u} usuarios, {n_p} preferencias.")
    return ruta_db


if __name__ == "__main__":
    main()
