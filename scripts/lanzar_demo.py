"""Lanza la pantalla de demostración para presentar el trabajo.

Hace cuatro cosas:
  1. Copia la base de ejemplo a data/demo.db, así lo que se pruebe en la demo
     (usuarios nuevos, compras) no ensucia la base que se entrega.
  2. Carga unos clientes de demostración (data/demo_clientes.json) para tener
     a mano casos listos para mostrar: uno sin compras, otro con 2, uno con 5 y
     otro con 8, cada uno con sus géneros favoritos.
  3. Levanta la API sobre esa copia.
  4. Abre la demo en el navegador (http://127.0.0.1:8000/demo).

Por defecto arranca de cero cada vez. Para conservar lo que se haya creado en la
demo (por ejemplo clientes nuevos de la vez anterior):
    python scripts/lanzar_demo.py --conservar

Uso:  python scripts/lanzar_demo.py
Para cortarla: Ctrl+C.
"""
import json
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
CLIENTES = RAIZ / "data" / "demo_clientes.json"
PUERTO = 8000


def sembrar(ruta_db: Path, ruta_clientes: Path = CLIENTES) -> int:
    """Carga en la base los clientes de data/demo_clientes.json. Devuelve cuántos agregó.

    Si un alias ya existe lo saltea, así se puede correr más de una vez sin duplicar.
    Las compras se buscan por nombre de película (no por id) para que el archivo
    siga andando si cambian los ids.
    """
    from recomendador import db

    clientes = json.loads(Path(ruta_clientes).read_text(encoding="utf-8"))
    con = db.conectar(ruta_db)
    try:
        ids = {fila["name"]: fila["id"] for fila in con.execute("SELECT id, name FROM items")}
        agregados = 0
        for c in clientes:
            if db.existe_username(con, c["username"]):
                continue
            atributos = {"generos_favoritos": c["generos_favoritos"]} if c.get("generos_favoritos") else {}
            usuario = db.insertar_usuario(con, c["username"], atributos)
            for compra in c.get("compras", []):
                db.registrar_preferencia(con, usuario["id"], ids[compra["pelicula"]], compra.get("nota"), fuente="api")
            agregados += 1
        return agregados
    finally:
        con.close()


def main():
    conservar = "--conservar" in sys.argv
    if conservar and COPIA.exists():
        print("Se conserva la base de la demo anterior (data/demo.db).")
    else:
        try:
            shutil.copyfile(ORIGEN, COPIA)
        except PermissionError:
            sys.exit("No pude copiar la base: seguramente la demo ya está corriendo. Cerrala (Ctrl+C) y probá de nuevo.")
    n = sembrar(COPIA)
    if n:
        print(f"Se cargaron {n} clientes de demostración.")
    os.environ["RECOMENDADOR_DB"] = str(COPIA)

    import uvicorn

    url = f"http://127.0.0.1:{PUERTO}/demo"
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Demo en {url}  (Ctrl+C para cortar)")
    uvicorn.run("recomendador.app:app", host="127.0.0.1", port=PUERTO, log_level="warning")


if __name__ == "__main__":
    main()
