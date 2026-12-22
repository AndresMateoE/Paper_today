"""Lanzador del servidor web local de Paper Today (Hito 2).

Uso:
    uv run python scripts/run_app.py
    uv run python scripts/run_app.py --port 8080 --no-browser
"""

from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn

from paper_today.web import create_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inicia la interfaz web local de Paper Today.")
    parser.add_argument("--host", default="127.0.0.1", help="Host local (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Puerto HTTP (default: 8000).")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="No abrir el navegador automáticamente al iniciar.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    url = f"http://{args.host}:{args.port}"

    if not args.no_browser:
        timer = threading.Timer(1.0, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()

    print(f"Paper Today corriendo en {url} (Ctrl+C para detener)")
    uvicorn.run(create_app(), host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
