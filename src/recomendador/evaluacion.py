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

from typing import Callable, Iterable

import numpy as np
import pandas as pd
from sklearn.model_selection import KFold

from .modelos import Recomendador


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
