"""Script para empaquetar Paper Today como carpeta portable con `.exe` (PyInstaller).

Uso:
    uv sync --extra build
    uv run python scripts/build_exe.py

Resultado:
    dist/PaperToday/PaperToday.exe  (carpeta portable: no requiere instalar Python ni uv)
    La base `data/papers.db` y `.env` quedan afuera del binario para no perder datos al actualizar.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def build_pyinstaller_args(project_root: Path) -> list[str]:
    """Construye los argumentos para PyInstaller en modo `--onedir`."""
    sep = ";" if os.name == "nt" else ":"
    web_dir = project_root / "src" / "paper_today" / "web"
    templates_src = web_dir / "templates"
    static_src = web_dir / "static"
    entry = project_root / "scripts" / "run_app.py"

    return [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "PaperToday",
        "--paths",
        str(project_root / "src"),
        "--add-data",
        f"{templates_src}{sep}paper_today/web/templates",
        "--add-data",
        f"{static_src}{sep}paper_today/web/static",
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "paper_today.web.app",
        str(entry),
    ]


def main() -> int:
    project_root = Path(__file__).resolve().parent.parent
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print(
            "PyInstaller no está instalado todavía.\n"
            "Instalá el extra de compilación con:\n"
            "  uv sync --extra build\n"
            "y volvé a correr:\n"
            "  uv run python scripts/build_exe.py"
        )
        return 1

    cmd = build_pyinstaller_args(project_root)
    print("Ejecutando PyInstaller...")
    result = subprocess.run(cmd, cwd=str(project_root), check=False)
    if result.returncode != 0:
        return result.returncode

    dist_dir = project_root / "dist" / "PaperToday"
    for filename in (".env.example", "README.md"):
        src = project_root / filename
        if src.exists():
            shutil.copy2(src, dist_dir / filename)

    print(f"\n[OK] Carpeta portable generada en: {dist_dir}")
    print("Compartí esa carpeta comprimida en .zip; tus colegas solo abren PaperToday.exe.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
