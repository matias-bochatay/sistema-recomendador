# Sistema recomendador de películas

Trabajo práctico integrador de **Ciencia de Datos** (UTN Facultad Regional Concepción del Uruguay).
Autor: Matías Bochatay.

El comitente vende siempre las mismas 100 películas en una plataforma web. Hoy, el carrusel de la web muestra películas al azar. El objetivo de negocio es aumentar las ventas un 10% en 2026 respecto de 2025. Este proyecto reemplaza el carrusel aleatorio por un servicio REST que recomienda películas personalizadas a cada usuario, incluidos los usuarios nuevos sin historial.

La documentación CRISP-DM completa está en el notebook [`notebooks/TP_Final_CRISP-DM.ipynb`](notebooks/TP_Final_CRISP-DM.ipynb). Está ejecutado, así que se puede leer directamente en GitHub con todos los resultados y gráficos. También hay una copia en PDF en [`docs/TP_Final_CRISP-DM.pdf`](docs/TP_Final_CRISP-DM.pdf), y el reporte para el comitente en [`docs/Reporte_para_el_comitente.pdf`](docs/Reporte_para_el_comitente.pdf).

## Resultados en pocas palabras

- Se compararon 6 modelos (aleatorio, popularidad, contenido, ItemKNN, ALS e híbrido) con validación cruzada de 5 pliegues por usuarios, y se ajustaron sus hiperparámetros. Después se evaluaron con un test final de 119 usuarios que no se usó para decidir nada.
- El **híbrido** (ItemKNN + popularidad + contenido) mejora al carrusel aleatorio entre **+66% y +91%** en NDCG@10, según cuántas compras tenga el usuario. También funciona con usuarios sin compras.
- Con datos históricos no se puede demostrar que las ventas suban un 10%: eso se tiene que confirmar con una prueba A/B. El plan está en la Fase 6 del notebook.

## Estructura

```
api/openapi.yaml           Especificación de la API implementada (extiende trabajoFinal.yaml de la cátedra)
src/recomendador/
    db.py                  Esquema SQLite y acceso a datos
    datos.py               Extracción de datos de la base para entrenar/evaluar
    modelos.py             Modelos: aleatorio, popularidad, contenido, ítem-KNN, ALS y el híbrido
    evaluacion.py          Validación cruzada por usuarios, métricas @k y búsqueda de hiperparámetros
    app.py                 Servicio REST (FastAPI)
    static/demo.html       Pantalla de demostración (una sola página, sin librerías)
scripts/construir_bd.py    Arma data/recomendador.db a partir de data/raw (MovieLens)
scripts/lanzar_demo.py     Lanza la demo para presentar el trabajo (sobre una copia de la base)
data/demo_clientes.json    Clientes de demostración que se cargan al lanzar la demo
data/raw/                  Datos de origen (MovieLens ml-latest-small)
data/recomendador.db       Base de datos de ejemplo ya construida
resultados/                Resultados de las búsquedas de hiperparámetros (los lee el notebook)
tests/                     Pruebas automáticas (API y evaluación)
notebooks/                 Documentación CRISP-DM (notebook)
docs/                      El notebook en PDF y el reporte para el comitente (PDF)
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

## Demo para presentar el trabajo

Hay una pantalla sencilla para mostrar el sistema funcionando, sin usar curl ni Swagger:

```bash
python scripts/lanzar_demo.py
```

Copia la base de ejemplo a `data/demo.db` (así la base que se entrega no se ensucia), carga cuatro clientes de demostración (`data/demo_clientes.json`: `ana_comedia` sin compras, `lucas_animacion` con 2, `sofia_accion` con 5 y `martin_drama` con 8), levanta la API y abre http://127.0.0.1:8000/demo en el navegador. Por defecto arranca de cero cada vez; con `python scripts/lanzar_demo.py --conservar` se mantiene lo que se haya creado en la demo anterior. Desde ahí se puede:

- registrar un cliente nuevo con un alias y hasta 2 géneros favoritos, o elegir uno que ya tiene compras: la lista trae primero algunos clientes de ejemplo y después los 592 de la base, con scroll (también se puede buscar por id);
- ver el carrusel con las 10 películas recomendadas y un cartelito que explica cuánto pesa cada parte del modelo (lo más vendido, películas parecidas y lo que compraron otros clientes);
- comprar una película, con nota opcional, y ver cómo cambia el carrusel al instante;
- comparar contra el carrusel actual del comitente (películas al azar).

Para cortarla hay que apretar Ctrl+C en la terminal donde está corriendo. Si sólo se cierra la terminal, a veces el programa queda abierto y sigue ocupando el puerto 8000; en ese caso, la próxima vez que se lance usa el 8001 (o el siguiente libre) y avisa. Si falta alguna librería, el script lo dice y muestra qué Python está usando y cómo instalarlas.

La demo usa los mismos endpoints de la API más tres que agregué sólo para la pantalla: `GET /demo`, `GET /user/{userId}/explain` y `GET /demo/usuarios` (más `GET /demo/aleatorio/{userId}`).

Para abrir el notebook: `python -m notebook` y elegir `notebooks/TP_Final_CRISP-DM.ipynb`. Las búsquedas de hiperparámetros tardan alrededor de media hora, por eso sus resultados quedan guardados en `resultados/`. Si el archivo existe, el notebook lo lee; para recalcular todo hay que poner `RECALCULAR = True` en la Fase 4.

## Endpoints

| Método | Ruta | Origen |
|---|---|---|
| POST | `/user` | cátedra |
| GET | `/user/{userId}` | cátedra |
| GET | `/user/{userId}/recommend?n=` | cátedra |
| POST | `/user/{userId}/preferences` | extensión: la consigna pide registrar preferencias y la especificación no lo contemplaba |
| GET | `/user/{userId}/preferences` | extensión |
| GET | `/items`, `/item/{itemId}` | extensión: consulta del catálogo |

Los errores devuelven siempre `{code, message}`: 400 si algún dato es inválido, 404 si no existe el usuario o la película, 409 si el id o el username ya existen.

## Decisiones principales

- **Preferencias.** Cada fila de `preferences` es una compra o visualización (feedback implícito). La calificación de 0,5 a 5 es opcional (feedback explícito) y, cuando está, modula el peso de esa preferencia.
- **Modelo en producción: híbrido.** Combina el filtrado colaborativo ítem-ítem con popularidad y contenido. El peso del colaborativo crece con la cantidad de compras del usuario según `w = n / (n + β)`, así que no hay un umbral fijo de compras: el comitente aclaró que ese número puede cambiar. Los hiperparámetros elegidos están en `modelos.HIPERPARAMETROS_FINALES` y salen de la Fase 4 del notebook.
- **Arranque en frío.** Un usuario sin compras recibe una mezcla de popularidad (60%) y de las películas que coinciden con los géneros que declaró al registrarse (40%). Si no declaró ninguno, recibe las más populares. Desde la primera compra, el colaborativo empieza a pesar.
- **Sin re-entrenar por usuario.** Como el catálogo es fijo, el modelo aprende relaciones entre películas, y el perfil de cada usuario se calcula en el momento. Las similitudes se recalculan cada 100 preferencias nuevas.

## Datos

Se usa MovieLens *ml-latest-small* como historial de ventas del comitente:

> F. Maxwell Harper and Joseph A. Konstan. 2015. The MovieLens Datasets: History and Context. ACM Transactions on Interactive Intelligent Systems (TiiS) 5, 4: 19:1–19:19. https://doi.org/10.1145/2827872

Se usa con fines académicos, bajo la licencia incluida en `data/raw/MOVIELENS_README.txt`. Esta redistribución mantiene las mismas condiciones de esa licencia y no implica respaldo de GroupLens ni de la Universidad de Minnesota.
