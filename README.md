# Sistema recomendador de películas

Trabajo práctico integrador de **Ciencia de Datos** (UTN Facultad Regional Concepción del Uruguay).
Autor: Matías Bochatay.

El comitente vende siempre las mismas 100 películas en una plataforma web. Hoy, el carrusel de la web muestra películas al azar. El objetivo de negocio es aumentar las ventas un 10% en 2026 respecto de 2025. Este proyecto reemplaza el carrusel aleatorio por un servicio REST que recomienda películas personalizadas a cada usuario, incluidos los usuarios nuevos sin historial.

## Estructura

```
api/openapi.yaml           Especificación de la API implementada (extiende trabajoFinal.yaml de la cátedra)
src/recomendador/
    db.py                  Esquema SQLite y acceso a datos
    datos.py               Extracción de datos de la base para entrenar/evaluar
    modelos.py             Modelos: aleatorio, popularidad, contenido, ítem-KNN, ALS y el híbrido
    evaluacion.py          Validación cruzada por usuarios y métricas @k
    app.py                 Servicio REST (FastAPI)
scripts/construir_bd.py    Arma data/recomendador.db a partir de data/raw (MovieLens)
data/raw/                  Datos de origen (MovieLens ml-latest-small)
data/recomendador.db       Base de datos de ejemplo ya construida
tests/test_api.py          Pruebas de la API
notebooks/                 Documentación CRISP-DM (notebook)
```

## Cómo ejecutarlo

Requiere Python 3.10 o superior.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt

python scripts/construir_bd.py    # (opcional) regenera la base desde data/raw
uvicorn recomendador.app:app --app-dir src --reload
```

La documentación interactiva queda en http://127.0.0.1:8000/docs. Desde ahí se pueden probar todas las llamadas.

Ejemplos con curl:

```bash
curl -X POST http://127.0.0.1:8000/user -H "Content-Type: application/json" \
     -d '{"username": "pepitaLaPistolera", "attributes": {"generos_favoritos": ["Comedy", "Animation"]}}'
curl "http://127.0.0.1:8000/user/593/recommend?n=5"
curl -X POST http://127.0.0.1:8000/user/593/preferences -H "Content-Type: application/json" \
     -d '{"item_id": 33, "rating": 5}'
```

Para correr las pruebas: `python -m pytest -q`

## Endpoints

| Método | Ruta | Origen |
|---|---|---|
| POST | `/user` | cátedra |
| GET | `/user/{userId}` | cátedra |
| GET | `/user/{userId}/recommend?n=` | cátedra |
| POST | `/user/{userId}/preferences` | extensión: la consigna pide registrar preferencias y la especificación no lo contemplaba |
| GET | `/user/{userId}/preferences` | extensión |
| GET | `/items`, `/item/{itemId}` | extensión: consulta del catálogo |

## Decisiones principales

- **Preferencias.** Cada fila de `preferences` es una compra o visualización (feedback implícito). La calificación de 0,5 a 5 es opcional (feedback explícito) y, cuando está, modula el peso de esa preferencia.
- **Modelo en producción: híbrido.** Combina el filtrado colaborativo ítem-ítem con popularidad y contenido. El peso del colaborativo crece con la cantidad de compras del usuario según `w = n / (n + β)`, así que no hay un umbral fijo de compras: el comitente aclaró que ese número puede cambiar.
- **Arranque en frío.** Un usuario sin compras recibe las películas más populares. Si al registrarse declaró `generos_favoritos`, esa lista se ajusta por contenido.
- **Sin re-entrenar por usuario.** Como el catálogo es fijo, el modelo aprende relaciones entre películas, y el perfil de cada usuario se calcula en el momento. Las similitudes se recalculan cada 100 preferencias nuevas.

## Datos

Se usa MovieLens *ml-latest-small* como historial de ventas del comitente:

> F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens Datasets: History and Context. ACM Transactions on Interactive Intelligent Systems (TiiS) 5, 4: 19:1–19:19. https://doi.org/10.1145/2827872

Se usa con fines académicos, bajo la licencia incluida en `data/raw/MOVIELENS_README.txt`. Esta redistribución mantiene las mismas condiciones de esa licencia y no implica respaldo de GroupLens ni de la Universidad de Minnesota.
