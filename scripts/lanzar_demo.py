"""Lanza la pantalla de demostración para presentar el trabajo.

Hace tres cosas:
  1. Copia la base de ejemplo a data/demo.db, así lo que se pruebe en la demo
     (usuarios nuevos, compras) no ensucia la base que se entrega.
  2. Levanta la API sobre esa copia.
  3. Abre la demo en el navegador (http://127.0.0.1:8000/demo).

Cada vez que se corre arranca de cero, con la base limpia.
Uso:  python scripts/lanzar_demo.py
Para cortarla: Ctrl+C.
"""
import os
import shutil
import sys
import threading
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

ORIGEN = RAIZ / "data" / "recomendador.db"
COPIA = RAIZ / "data" / "demo.db"
PUERTO = 8000


def main():
    try:
        shutil.copyfile(ORIGEN, COPIA)
    except PermissionError:
        sys.exit("No pude copiar la base: seguramente la demo ya está corriendo. Cerrala (Ctrl+C) y probá de nuevo.")
    os.environ["RECOMENDADOR_DB"] = str(COPIA)

    import uvicorn

    url = f"http://127.0.0.1:{PUERTO}/demo"
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Demo en {url}  (Ctrl+C para cortar)")
    uvicorn.run("recomendador.app:app", host="127.0.0.1", port=PUERTO, log_level="warning")


if __name__ == "__main__":
    main()
