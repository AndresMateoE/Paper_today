"""Lanzador inteligente del servidor web local de Paper Today.

Características:
- Si Paper Today ya está corriendo en el puerto indicado (`/api/health`),
  abre una pestaña del navegador y sale con código 0 (cero errores de puerto ocupado).
- Si el puerto está ocupado por otro programa, busca el siguiente puerto libre.
- Registra el callback del botón `⏻ Apagar` de la web para cerrar limpiamente.

Uso:
    uv run python scripts/run_app.py
    uv run python scripts/run_app.py --port 8080 --no-browser
"""

from __future__ import annotations

import argparse
import socket
import threading
import webbrowser

import httpx
import uvicorn

from paper_today.web import create_app


def is_paper_today_running(host: str, port: int) -> bool:
    """Devuelve True si ya hay una instancia de Paper Today respondiendo en host:port."""
    try:
        resp = httpx.get(f"http://{host}:{port}/api/health", timeout=1.0)
        if resp.status_code != 200:
            return False
        data = resp.json()
        return isinstance(data, dict) and data.get("app") == "paper-today"
    except (httpx.HTTPError, ValueError):
        return False


def find_available_port(host: str, start_port: int, max_tries: int = 20) -> int:
    """Devuelve el primer puerto TCP libre a partir de `start_port`."""
    for offset in range(max_tries):
        candidate = start_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    return start_port


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inicia la interfaz web local de Paper Today.")
    parser.add_argument("--host", default="127.0.0.1", help="Host local (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Puerto HTTP preferido (default: 8000).")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="No abrir el navegador automáticamente al iniciar.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    host = args.host
    port = args.port

    # 1. Si Paper Today ya está corriendo en ese puerto, reutilizarlo sin error
    if is_paper_today_running(host, port):
        url = f"http://{host}:{port}"
        print(f"Paper Today ya estaba abierto en {url}. Abriendo pestaña en el navegador...")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    # 2. Si el puerto está ocupado por otro programa, buscar el siguiente libre
    free_port = find_available_port(host, port)
    if free_port != port:
        # Verificar si Paper Today estuviera en algún puerto vecino? Solo avisamos del cambio
        print(f"El puerto {port} estaba ocupado por otro programa. Usando puerto libre {free_port}.")
    url = f"http://{host}:{free_port}"

    server_holder: dict[str, uvicorn.Server] = {}

    def _shutdown() -> None:
        srv = server_holder.get("server")
        if srv is not None:
            srv.should_exit = True

    app = create_app(shutdown_callback=_shutdown)
    uv_config = uvicorn.Config(app, host=host, port=free_port, log_level="info")
    server = uvicorn.Server(uv_config)
    server_holder["server"] = server

    if not args.no_browser:
        timer = threading.Timer(1.0, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()

    print(f"Paper Today corriendo en {url} (usá el botón 'Apagar' en la web o Ctrl+C para cerrar)")
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
