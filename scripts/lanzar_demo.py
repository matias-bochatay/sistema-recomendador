"""Lanza la pantalla de demostración para presentar el trabajo.

Hace cinco cosas:
  1. Revisa que estén instaladas las librerías (y dice qué Python está usando).
  2. Busca un puerto libre, empezando por el 8000. Si hay una demo anterior que
     quedó abierta, usa el siguiente en vez de romperse.
  3. Copia la base de ejemplo a data/demo.db, así lo que se pruebe en la demo
     (usuarios nuevos, compras) no ensucia la base que se entrega.
  4. Carga unos clientes de demostración (data/demo_clientes.json) para tener
     a mano casos listos para mostrar: uno sin compras, otro con 2, uno con 5 y
     otro con 8, cada uno con sus géneros favoritos.
  5. Levanta la API sobre esa copia y abre la demo en el navegador.

Por defecto arranca de cero cada vez. Para conservar lo que se haya creado en la
demo (por ejemplo clientes nuevos de la vez anterior):
    python scripts/lanzar_demo.py --conservar

Uso:  python scripts/lanzar_demo.py
Para cortarla: Ctrl+C en la terminal donde está corriendo (si sólo se cierra la
terminal, a veces el programa queda abierto y ocupa el puerto).
"""
import json
import os
import shutil
import socket
import sys
import threading
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

ORIGEN = RAIZ / "data" / "recomendador.db"
CLIENTES = RAIZ / "data" / "demo_clientes.json"
PUERTO_INICIAL = 8000
LIBRERIAS = ("fastapi", "uvicorn", "pandas", "numpy", "sklearn")


def verificar_librerias():
    """Si falta algo, lo dice con claridad en vez de tirar un error largo."""
    problemas = []
    for nombre in LIBRERIAS:
        try:
            __import__(nombre)
        except ImportError as e:
            problemas.append(f"  - {nombre}: {e}")
    if problemas:
        sys.exit("No se pudieron cargar estas librerías:\n" + "\n".join(problemas) +
                 f"\n\nEstoy usando este Python: {sys.executable}\n"
                 "Si es el equivocado, elegí otro en Visual Studio Code (Ctrl+Shift+P > Python: Select Interpreter).\n"
                 f'Para instalarlas en este Python:  "{sys.executable}" -m pip install -r requirements.txt')


def puerto_libre(desde: int = PUERTO_INICIAL, cantidad: int = 11) -> int:
    """Primer puerto libre a partir de `desde`."""
    for puerto in range(desde, desde + cantidad):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", puerto))
                return puerto
            except OSError:
                continue
    sys.exit(f"No encontré ningún puerto libre entre el {desde} y el {desde + cantidad - 1}.")


def ruta_copia(puerto: int) -> Path:
    """El 8000 usa data/demo.db; si hay que usar otro puerto, su propia copia (así no se pisa la de otra demo abierta)."""
    return RAIZ / "data" / ("demo.db" if puerto == PUERTO_INICIAL else f"demo_{puerto}.db")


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
    sys.stdout.reconfigure(line_buffering=True)   # que los mensajes se vean enseguida, también en el panel de VS Code
    verificar_librerias()
    conservar = "--conservar" in sys.argv
    abrir_navegador = "--sin-navegador" not in sys.argv

    puerto = puerto_libre()
    if puerto != PUERTO_INICIAL:
        print(f"El puerto {PUERTO_INICIAL} está ocupado (seguramente quedó abierta una demo anterior). Uso el {puerto}.")
    copia = ruta_copia(puerto)

    if conservar and copia.exists():
        print(f"Se conserva la base de la demo anterior ({copia.name}).")
    else:
        try:
            shutil.copyfile(ORIGEN, copia)
        except PermissionError:
            sys.exit(f"No pude copiar la base a {copia.name}: otro programa la está usando.")
    n = sembrar(copia)
    if n:
        print(f"Se cargaron {n} clientes de demostración.")
    os.environ["RECOMENDADOR_DB"] = str(copia)

    import uvicorn

    url = f"http://127.0.0.1:{puerto}/demo"
    if abrir_navegador:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Demo en {url}  (Ctrl+C para cortar)")
    uvicorn.run("recomendador.app:app", host="127.0.0.1", port=puerto, log_level="warning")


if __name__ == "__main__":
    main()
