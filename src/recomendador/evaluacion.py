"""Evaluación offline de los modelos (fase de Modelado / Evaluación de CRISP-DM).

Protocolo: validación cruzada *por usuarios*. En cada pliegue, los usuarios de
prueba no se usan para entrenar (simulan clientes nuevos). De cada usuario de
prueba se "revelan" sus primeras `g` compras en orden cronológico y el modelo
debe acertar las restantes. Variando g (0, 1, 3, 5, 7) se mide el desempeño
desde el arranque en frío (g = 0) hasta un cliente con 7 compras, que es
justamente el comportamiento típico que describió el comitente (7-8 compras).

Métricas @k (k = tamaño del carrusel):
    precision@k  proporción de las k recomendaciones que el usuario efectivamente compró
    recall@k     proporción de las compras ocultas que aparecieron en el carrusel
    ndcg@k       como recall, pero premia que los aciertos estén más arriba
    hit_rate@k   proporción de usuarios con al menos un acierto en el carrusel
    cobertura    proporción del catálogo que llega a recomendarse alguna vez
"""
from __future__ import annotations

import time
from typing import Callable, Iterable

import numpy as np
import pandas as pd
from sklearn.model_selection import KFold

from .modelos import Recomendador


def separar_test_final(interacciones: pd.DataFrame, proporcion: float = 0.2, semilla: int = 42):
    """Separa usuarios en desarrollo y test final (por usuarios, no por compras).

    Es estratificado por cuartil de cantidad de compras: así los dos grupos
    tienen la misma mezcla de usuarios que compran poco y que compran mucho.
    Devuelve (ids_desarrollo, ids_test).
    """
    from sklearn.model_selection import train_test_split

    compras = interacciones.groupby("user_id").size()
    cuartil = pd.qcut(compras, 4, labels=False)
    return train_test_split(compras.index.to_numpy(), test_size=proporcion, stratify=cuartil, random_state=semilla)


def metricas_usuario(recomendados: list[int], relevantes: set[int], k: int) -> dict:
    rec = recomendados[:k]
    aciertos = [1.0 if i in relevantes else 0.0 for i in rec]
    dcg = sum(a / np.log2(p + 2) for p, a in enumerate(aciertos))
    idcg = sum(1.0 / np.log2(p + 2) for p in range(min(len(relevantes), k)))
    h = sum(aciertos)
    return {
        "precision": h / k,
        "recall": h / len(relevantes) if relevantes else 0.0,
        "ndcg": dcg / idcg if idcg else 0.0,
        "hit_rate": 1.0 if h > 0 else 0.0,
    }


def evaluar_en_usuarios(modelo: Recomendador, prueba: pd.DataFrame, g: int, k: int,
                        atributos: dict | None = None) -> dict:
    filas, recomendados_total = [], set()
    for uid, df in prueba.sort_values(["user_id", "timestamp"]).groupby("user_id", sort=False):
        if len(df) <= g:
            continue
        conocidos = df.iloc[:g]
        relevantes = set(df["item_id"].iloc[g:])
        historial = {int(i): (None if pd.isna(r) else float(r)) for i, r in zip(conocidos["item_id"], conocidos["rating"])}
        rec = modelo.recomendar(historial, (atributos or {}).get(uid, {}), k)
        recomendados_total.update(rec)
        filas.append(metricas_usuario(rec, relevantes, k))
    res = pd.DataFrame(filas).mean().to_dict() if filas else {}
    res["cobertura"] = len(recomendados_total) / modelo.n_items
    res["usuarios"] = len(filas)
    return res


def metricas_por_usuario(modelo: Recomendador, prueba: pd.DataFrame, g: int, k: int,
                         atributos: dict | None = None) -> tuple[pd.DataFrame, float]:
    """Igual que evaluar_en_usuarios, pero devuelve una fila por usuario.

    Sirve para comparar modelos usuario por usuario (mismos usuarios, mismo g)
    y para calcular intervalos de confianza con bootstrap. Devuelve el
    DataFrame (indexado por user_id) y la cobertura del catálogo.
    """
    filas, recomendados_total = {}, set()
    for uid, df in prueba.sort_values(["user_id", "timestamp"]).groupby("user_id", sort=False):
        if len(df) <= g:
            continue
        conocidos = df.iloc[:g]
        relevantes = set(df["item_id"].iloc[g:])
        historial = {int(i): (None if pd.isna(r) else float(r)) for i, r in zip(conocidos["item_id"], conocidos["rating"])}
        rec = modelo.recomendar(historial, (atributos or {}).get(uid, {}), k)
        recomendados_total.update(rec)
        filas[uid] = metricas_usuario(rec, relevantes, k)
    return pd.DataFrame.from_dict(filas, orient="index"), len(recomendados_total) / modelo.n_items


def generos_favoritos_simulados(interacciones: pd.DataFrame, items: pd.DataFrame, cantidad: int = 2,
                                ruido: bool = False, semilla: int = 0) -> dict:
    """Inventa los "géneros favoritos" que un usuario nuevo declararía al registrarse.

    MovieLens no trae ese dato, así que lo simulamos: para cada usuario tomamos
    los `cantidad` géneros más frecuentes entre las películas que calificó con 4 o
    más (o entre todas las que compró, si no calificó ninguna así). "IMAX" se
    saltea porque es un formato, no un género.

    Ojo: se arma con todas las compras del usuario, o sea que es un caso
    optimista (el usuario conoce bien sus gustos). Con ruido=True se cambia
    uno de los géneros por otro al azar, para ver qué pasa si el usuario
    declara algo que no coincide del todo con lo que después compra.
    """
    rng = np.random.default_rng(semilla)
    generos_item = {int(i): [g for g in gs.split("|") if g not in ("IMAX", "(no genres listed)", "")]
                    for i, gs in zip(items["id"], items["generos"])}
    todos = sorted({g for gs in generos_item.values() for g in gs})
    favoritos = {}
    for uid, df in interacciones.groupby("user_id"):
        buenas = df[df["rating"] >= 4]
        base = buenas if len(buenas) else df
        conteo = pd.Series([g for i in base["item_id"] for g in generos_item[int(i)]]).value_counts()
        # desempate por orden alfabético para que el resultado sea siempre el mismo
        top = sorted(conteo.index, key=lambda g: (-conteo[g], g))[:cantidad]
        if ruido and top:
            otros = [g for g in todos if g not in top]
            top[-1] = str(rng.choice(otros))
        favoritos[uid] = {"generos_favoritos": top}
    return favoritos


def validacion_cruzada(fabrica: Callable[[], Recomendador], interacciones: pd.DataFrame, items: pd.DataFrame,
                       gs: Iterable[int] = (0, 1, 3, 5, 7), k: int = 10, pliegues: int = 5, semilla: int = 42,
                       atributos: dict | None = None) -> pd.DataFrame:
    """Devuelve una fila por (pliegue, g) con las métricas promedio."""
    usuarios = np.array(sorted(interacciones["user_id"].unique()))
    kf = KFold(n_splits=pliegues, shuffle=True, random_state=semilla)
    salida = []
    for p, (i_tr, i_te) in enumerate(kf.split(usuarios)):
        tr = interacciones[interacciones["user_id"].isin(usuarios[i_tr])]
        te = interacciones[interacciones["user_id"].isin(usuarios[i_te])]
        modelo = fabrica().entrenar(tr, items)
        for g in gs:
            m = evaluar_en_usuarios(modelo, te, g, k, atributos)
            m.update({"pliegue": p, "g": g, "modelo": modelo.nombre})
            salida.append(m)
    return pd.DataFrame(salida)


def resumen(cv: pd.DataFrame, metricas=("precision", "recall", "ndcg", "hit_rate", "cobertura")) -> pd.DataFrame:
    """Media ± desvío entre pliegues, por modelo y g."""
    agg = cv.groupby(["modelo", "g"])[list(metricas)].agg(["mean", "std"])
    return agg


def busqueda_grilla(crear: Callable[..., Recomendador], grilla: list[dict], interacciones: pd.DataFrame,
                    items: pd.DataFrame, gs: Iterable[int] = (1, 3, 5, 7), metrica: str = "ndcg",
                    **kwargs) -> pd.DataFrame:
    """Prueba cada combinación de hiperparámetros con validación cruzada.

    `crear` arma el modelo a partir de un diccionario de hiperparámetros, por
    ejemplo crear(k=30) -> ItemKNN(k=30). Para cada combinación de la grilla se
    corre validacion_cruzada() y se guarda el promedio de la métrica en cada g.

    Para elegir la mejor combinación se usa el promedio sobre todos los g
    ("puntaje"), así no gana un modelo que sólo anda bien con muchas compras.
    También se guarda el desvío entre pliegues, para ver si las diferencias
    entre combinaciones son reales o son ruido.
    """
    filas = []
    for params in grilla:
        t0 = time.perf_counter()
        cv = validacion_cruzada(lambda: crear(**params), interacciones, items, gs=gs, **kwargs)
        segundos = time.perf_counter() - t0
        por_g = cv.groupby("g")[metrica].mean()
        # promedio por pliegue (sobre los g) para sacar el desvío entre pliegues
        por_pliegue = cv.groupby("pliegue")[metrica].mean()
        fila = dict(params)
        fila.update({f"{metrica}_g{g}": v for g, v in por_g.items()})
        fila.update({"puntaje": por_g.mean(), "desvio": por_pliegue.std(),
                     "cobertura": cv["cobertura"].mean(), "segundos": segundos})
        filas.append(fila)
    return pd.DataFrame(filas).sort_values("puntaje", ascending=False).reset_index(drop=True)
