"""Modelos de recomendación.

Todos comparten la misma interfaz:

    modelo.entrenar(interacciones, items)
    modelo.puntajes(historial, atributos) -> np.ndarray de largo N_ITEMS
    modelo.recomendar(historial, atributos, n) -> lista de índices de ítems

donde
    interacciones: DataFrame con columnas user_id, item_id, rating (rating puede ser NaN)
    items:         DataFrame del catálogo con columnas id, generos, tags, anio
    historial:     dict {item_id: rating o None} del usuario a recomendar
    atributos:     dict con los atributos del usuario (ej. {"generos_favoritos": ["Comedy"]})

Los ítems se indexan internamente por posición (item_id - 1), ya que el
catálogo es fijo: 100 películas con ids 1..100.

Una ventaja clave del diseño: ningún modelo necesita re-entrenarse cuando
llega un usuario nuevo o cuando registra una preferencia. Los modelos
aprenden relaciones *entre películas* (o factores latentes de las películas),
y el perfil del usuario se calcula en el momento a partir de su historial.
Como el catálogo nunca cambia, esas relaciones son estables.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

RATING_NEUTRO = 2.75  # punto medio de la escala 0.5 - 5


# ------------------------------------------------------------------ utilidades
def matriz_interacciones(interacciones: pd.DataFrame, n_items: int) -> tuple[np.ndarray, np.ndarray]:
    """Devuelve (B, R): B binaria usuarios x ítems (compró / no compró) y R con ratings (0 = sin dato)."""
    usuarios = {u: i for i, u in enumerate(sorted(interacciones["user_id"].unique()))}
    B = np.zeros((len(usuarios), n_items), dtype=np.float64)
    R = np.zeros_like(B)
    fil = interacciones["user_id"].map(usuarios).to_numpy()
    col = interacciones["item_id"].to_numpy() - 1
    B[fil, col] = 1.0
    R[fil, col] = interacciones["rating"].fillna(0).to_numpy()
    return B, R


def escalar(v: np.ndarray) -> np.ndarray:
    """Min-max a [0, 1] para poder mezclar puntajes de modelos distintos."""
    lo, hi = float(np.min(v)), float(np.max(v))
    return np.zeros_like(v) if hi - lo < 1e-12 else (v - lo) / (hi - lo)


def peso_rating(rating) -> float:
    """Peso de una preferencia: una compra sin calificar vale 1; una calificada,
    más o menos según qué tan por encima/debajo del punto neutro esté."""
    if rating is None or (isinstance(rating, float) and np.isnan(rating)):
        return 1.0
    return float(rating) / RATING_NEUTRO  # 0.5 -> 0.18 ; 5 -> 1.82


class Recomendador:
    nombre = "base"

    def entrenar(self, interacciones: pd.DataFrame, items: pd.DataFrame) -> "Recomendador":
        self.n_items = len(items)
        return self

    def puntajes(self, historial: dict, atributos: dict | None = None) -> np.ndarray:
        raise NotImplementedError

    def recomendar(self, historial: dict, atributos: dict | None = None, n: int = 10) -> list[int]:
        s = np.asarray(self.puntajes(historial, atributos or {}), dtype=float).copy()
        vistos = [i - 1 for i in historial]
        s[vistos] = -np.inf
        n = max(0, min(n, self.n_items - len(vistos)))
        # desempate estable por id para que la salida sea determinística
        orden = np.lexsort((np.arange(self.n_items), -s))
        return [int(i) + 1 for i in orden[:n]]


# ---------------------------------------------------------- 0. línea de base
class Aleatorio(Recomendador):
    """Lo que hace hoy el carrusel del comitente: ítems al azar."""

    nombre = "aleatorio"

    def __init__(self, semilla: int = 0):
        self.rng = np.random.default_rng(semilla)

    def puntajes(self, historial, atributos=None):
        return self.rng.random(self.n_items)


# ---------------------------------------------------------- 1. popularidad
class Popularidad(Recomendador):
    """Recomienda lo más comprado. Resuelve el arranque en frío de usuarios."""

    nombre = "popularidad"

    def entrenar(self, interacciones, items):
        super().entrenar(interacciones, items)
        conteo = interacciones.groupby("item_id").size().reindex(items["id"], fill_value=0)
        self.pop = conteo.to_numpy(dtype=float)
        return self

    def puntajes(self, historial, atributos=None):
        return self.pop


# ---------------------------------------------------------- 2. basado en contenido
class Contenido(Recomendador):
    """Describe cada película con géneros + tags (TF-IDF) + década y recomienda
    las más parecidas al perfil del usuario (similitud coseno).

    Si el usuario no tiene historial pero declaró géneros favoritos al
    registrarse, el perfil se arma con esos géneros (arranque en frío)."""

    nombre = "contenido"

    def __init__(self, peso_generos: float = 1.0, peso_tags: float = 0.5, peso_decada: float = 0.3):
        self.pg, self.pt, self.pd = peso_generos, peso_tags, peso_decada

    def entrenar(self, interacciones, items):
        super().entrenar(interacciones, items)
        self.generos = sorted({g for gs in items["generos"] for g in gs.split("|") if g and g != "(no genres listed)"})
        G = np.array([[1.0 if g in gs.split("|") else 0.0 for g in self.generos] for gs in items["generos"]])
        tfidf = TfidfVectorizer(tokenizer=lambda s: [t for t in s.split("|") if t], token_pattern=None,
                                lowercase=True, min_df=2)
        textos = items["tags"].fillna("").tolist()
        T = tfidf.fit_transform(textos).toarray() if any(textos) else np.zeros((len(items), 0))
        decadas = sorted({(a // 10) * 10 for a in items["anio"].dropna().astype(int)})
        D = np.array([[1.0 if (not pd.isna(a) and (int(a) // 10) * 10 == d) else 0.0 for d in decadas]
                      for a in items["anio"]])
        self.n_gen = len(self.generos)
        self.X = np.hstack([
            self.pg * normalize(G),
            self.pt * (normalize(T) if T.shape[1] else T),
            self.pd * D,
        ])
        self.Xn = normalize(self.X)
        return self

    def perfil(self, historial, atributos) -> np.ndarray | None:
        if historial:
            idx = [i - 1 for i in historial]
            w = np.array([peso_rating(r) - 1.0 if r is not None else 1.0 for r in historial.values()])
            # si todas las calificaciones son neutras, se usa peso 1 (sólo compras)
            if np.allclose(w, 0):
                w = np.ones_like(w)
            return w @ self.Xn[idx]
        favs = (atributos or {}).get("generos_favoritos") or []
        if favs:
            v = np.zeros(self.X.shape[1])
            for g in favs:
                if g in self.generos:
                    v[self.generos.index(g)] = 1.0
            return v if v.any() else None
        return None

    def puntajes(self, historial, atributos=None):
        p = self.perfil(historial, atributos)
        if p is None or not np.any(p):
            return np.zeros(self.n_items)
        return self.Xn @ (p / (np.linalg.norm(p) + 1e-12))


# ---------------------------------------------------------- 3. colaborativo ítem-ítem
class ItemKNN(Recomendador):
    """Filtrado colaborativo basado en ítems: dos películas son parecidas si las
    compran los mismos usuarios (coseno sobre la matriz binaria). El puntaje de
    una película es la suma de su similitud con las que el usuario ya compró,
    usando sólo sus k vecinas más cercanas."""

    nombre = "item_knn"

    def __init__(self, k: int = 30, usar_rating: bool = True):
        self.k, self.usar_rating = k, usar_rating

    def entrenar(self, interacciones, items):
        super().entrenar(interacciones, items)
        B, _ = matriz_interacciones(interacciones, self.n_items)
        Bn = normalize(B, axis=0)
        S = Bn.T @ Bn
        np.fill_diagonal(S, 0.0)
        if self.k < self.n_items - 1:
            umbral = -np.sort(-S, axis=0)[self.k - 1]  # k-ésima mayor similitud por columna
            S = np.where(S >= umbral[None, :], S, 0.0)
        self.S = S
        return self

    def puntajes(self, historial, atributos=None):
        if not historial:
            return np.zeros(self.n_items)
        idx = np.array([i - 1 for i in historial])
        w = np.array([peso_rating(r) if self.usar_rating else 1.0 for r in historial.values()])
        return self.S[:, idx] @ w


# ---------------------------------------------------------- 4. factorización de matrices
class ALSImplicito(Recomendador):
    """Factorización de matrices para feedback implícito (Hu, Koren y Volinsky, 2008),
    entrenada con mínimos cuadrados alternados (ALS).

    Cada película queda representada por un vector de `factores` dimensiones
    latentes. Para un usuario nuevo no hace falta re-entrenar: su vector se
    calcula en el momento resolviendo un problema de mínimos cuadrados con las
    películas que compró ("fold-in")."""

    nombre = "als"

    def __init__(self, factores: int = 16, reg: float = 0.1, alpha: float = 10.0, iteraciones: int = 15,
                 semilla: int = 0):
        self.f, self.reg, self.alpha, self.iters, self.semilla = factores, reg, alpha, iteraciones, semilla

    def _resolver(self, Y, YtY, filas_idx, confianzas):
        """Vector óptimo de un usuario (o ítem) dado el otro lado fijo."""
        A = YtY + self.reg * np.eye(self.f)
        b = np.zeros(self.f)
        for j, c in zip(filas_idx, confianzas):
            y = Y[j]
            A += (c - 1.0) * np.outer(y, y)
            b += c * y
        return np.linalg.solve(A, b)

    def entrenar(self, interacciones, items):
        super().entrenar(interacciones, items)
        B, R = matriz_interacciones(interacciones, self.n_items)
        rng = np.random.default_rng(self.semilla)
        n_u = B.shape[0]
        C = 1.0 + self.alpha * np.where(R > 0, R / RATING_NEUTRO, B)  # confianza
        X = rng.normal(0, 0.01, (n_u, self.f))
        Y = rng.normal(0, 0.01, (self.n_items, self.f))
        por_usuario = [np.nonzero(B[u])[0] for u in range(n_u)]
        por_item = [np.nonzero(B[:, i])[0] for i in range(self.n_items)]
        for _ in range(self.iters):
            YtY = Y.T @ Y
            for u in range(n_u):
                X[u] = self._resolver(Y, YtY, por_usuario[u], C[u, por_usuario[u]])
            XtX = X.T @ X
            for i in range(self.n_items):
                Y[i] = self._resolver(X, XtX, por_item[i], C[por_item[i], i])
        self.Y, self.YtY = Y, Y.T @ Y
        return self

    def vector_usuario(self, historial):
        idx = [i - 1 for i in historial]
        conf = [1.0 + self.alpha * (peso_rating(r)) for r in historial.values()]
        return self._resolver(self.Y, self.YtY, idx, conf)

    def puntajes(self, historial, atributos=None):
        if not historial:
            return np.zeros(self.n_items)
        return self.Y @ self.vector_usuario(historial)


# ---------------------------------------------------------- 5. híbrido
class Hibrido(Recomendador):
    """Combina un modelo colaborativo con popularidad + contenido según cuánto
    sabemos del usuario:

        puntaje = w * colaborativo + (1 - w) * [ (1-c) * popularidad + c * contenido ]
        w = n / (n + beta)      (n = cantidad de películas que compró)

    Con n = 0 (usuario nuevo) w = 0 y se recomienda por popularidad, ajustada
    por los géneros que declaró si los hay (con su propio peso, peso_contenido_frio). A medida que compra, el peso del
    colaborativo crece solo, sin reglas fijas sobre "cuántas compras" (el
    comitente avisó que ese número puede cambiar)."""

    nombre = "hibrido"

    def __init__(self, colaborativo: Recomendador | None = None, beta: float = 3.0, peso_contenido: float = 0.5,
                 contenido: Contenido | None = None, peso_contenido_frio: float | None = None):
        self.cf = colaborativo or ItemKNN()
        self.pop = Popularidad()
        self.cont = contenido or Contenido()
        self.beta, self.c = beta, peso_contenido
        # peso del contenido SOLO para el usuario sin compras (n = 0). Se ajusta aparte porque ahí
        # lo único que hay son los géneros favoritos que declaró. Si no se pasa, se usa el mismo c.
        self.c_frio = peso_contenido_frio

    def entrenar(self, interacciones, items):
        super().entrenar(interacciones, items)
        for m in (self.cf, self.pop, self.cont):
            m.entrenar(interacciones, items)
        return self

    def pesos(self, historial, atributos=None) -> dict:
        """Cuánto pesa cada parte en la recomendación de este usuario (suman 1).

        Sirve para explicar por qué se recomienda lo que se recomienda: es la
        misma cuenta que hace puntajes(), pero devolviendo sólo los pesos.
        """
        n = len(historial)
        hay_contenido = bool(np.any(self.cont.puntajes(historial, atributos)))
        if n == 0:
            c = self.c if self.c_frio is None else self.c_frio
            c = c if hay_contenido else 0.0
            return {"colaborativo": 0.0, "popularidad": 1 - c, "contenido": c}
        w = n / (n + self.beta)
        c = self.c if hay_contenido else 0.0
        return {"colaborativo": w, "popularidad": (1 - w) * (1 - c), "contenido": (1 - w) * c}

    def puntajes(self, historial, atributos=None):
        n = len(historial)
        w = n / (n + self.beta)
        pop = escalar(self.pop.puntajes(historial, atributos))
        cont = self.cont.puntajes(historial, atributos)
        if n == 0:
            # usuario nuevo: sólo popularidad y géneros favoritos (si los hay)
            c = self.c if self.c_frio is None else self.c_frio
            return pop if not np.any(cont) else (1 - c) * pop + c * escalar(cont)
        frio = pop if not np.any(cont) else (1 - self.c) * pop + self.c * escalar(cont)
        return w * escalar(self.cf.puntajes(historial, atributos)) + (1 - w) * frio


# ---------------------------------------------------------- modelo final
# Hiperparámetros que salieron de la búsqueda con validación cruzada de la Fase 4
# (están guardados también en resultados/hiperparametros.json). El modelo que
# usa la API es siempre este, así el notebook y la API no se pueden desfasar.
HIPERPARAMETROS_FINALES = {
    "k": 75,                # vecinos por película en ItemKNN
    "usar_rating": True,    # las compras con mejor nota pesan más
    "beta": 0.5,            # con 1 compra el colaborativo ya pesa 67%
    "peso_contenido": 0.25, # con compras: en la parte "fría", 25% contenido y 75% popularidad
    "peso_contenido_frio": 0.4,  # sin compras: 40% géneros favoritos y 60% popularidad
    "peso_generos": 1.0,
    "peso_tags": 0.5,
    "peso_decada": 1.0,
}


def hibrido_final() -> Hibrido:
    """Arma el híbrido con los hiperparámetros elegidos (sin entrenar)."""
    hp = HIPERPARAMETROS_FINALES
    return Hibrido(
        colaborativo=ItemKNN(k=hp["k"], usar_rating=hp["usar_rating"]),
        beta=hp["beta"],
        peso_contenido=hp["peso_contenido"],
        contenido=Contenido(peso_generos=hp["peso_generos"], peso_tags=hp["peso_tags"], peso_decada=hp["peso_decada"]),
        peso_contenido_frio=hp["peso_contenido_frio"],
    )
