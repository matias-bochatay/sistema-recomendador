"""Pruebas de las funciones de evaluación (separar usuarios y calcular métricas)."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from recomendador import datos, evaluacion as ev  # noqa: E402


def test_metricas_con_lista_perfecta():
    # si los 3 ítems comprados están primeros, la precision es 3/10 y el ndcg es 1
    m = ev.metricas_usuario([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], {1, 2, 3}, 10)
    assert m["precision"] == 0.3
    assert m["recall"] == 1.0
    assert abs(m["ndcg"] - 1.0) < 1e-9
    assert m["hit_rate"] == 1.0


def test_metricas_sin_aciertos():
    m = ev.metricas_usuario([1, 2, 3], {50, 60}, 3)
    assert m["precision"] == 0 and m["recall"] == 0 and m["ndcg"] == 0 and m["hit_rate"] == 0


def test_test_final_no_comparte_usuarios():
    inter, _, _ = datos.cargar()
    desarrollo, test = ev.separar_test_final(inter)
    assert not set(desarrollo) & set(test)
    assert len(desarrollo) + len(test) == inter["user_id"].nunique()
    assert abs(len(test) / inter["user_id"].nunique() - 0.2) < 0.01


def test_separacion_es_siempre_la_misma():
    inter, _, _ = datos.cargar()
    a = ev.separar_test_final(inter)
    b = ev.separar_test_final(inter)
    assert list(a[1]) == list(b[1])


def test_generos_favoritos_simulados():
    inter, items, _ = datos.cargar()
    fav = ev.generos_favoritos_simulados(inter, items)
    assert len(fav) == inter["user_id"].nunique()
    todos = {g for gs in items["generos"] for g in gs.split("|")}
    for atributos in fav.values():
        assert 1 <= len(atributos["generos_favoritos"]) <= 2
        assert set(atributos["generos_favoritos"]) <= todos
        assert "IMAX" not in atributos["generos_favoritos"]
