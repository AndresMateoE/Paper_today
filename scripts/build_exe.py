"""Script para empaquetar Paper Today como carpeta portable con `.exe` (PyInstaller).

Uso:
    # Build personal (preserva dist/PaperToday/data/papers.db o copia data/papers.db de la raíz):
    uv run python scripts/build_exe.py

    # Build personal completa (incluye también tu .env con la API key):
    uv run python scripts/build_exe.py --include-env

    # Build limpia para compartir con colegas (sin data/ ni .env):
    uv run python scripts/build_exe.py --for-sharing

La base `data/papers.db` y `.env` siempre quedan afuera del binario para no perder datos al actualizar.
"""

from __future__ import annotations

import argparse
from contextlib import closing
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def copy_sqlite_safely(src_db: Path, dst_db: Path) -> None:
    """Copia una base SQLite de forma consistente (segura con modo WAL)."""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    if dst_db.exists():
        dst_db.unlink()
    with closing(sqlite3.connect(str(src_db))) as src_conn, closing(sqlite3.connect(str(dst_db))) as dst_conn:
        src_conn.backup(dst_conn)


def backup_existing_dist_state(dist_dir: Path, backup_root: Path) -> dict[str, Path]:
    """Respalda `papers.db` y `.env` ya existentes en `dist/PaperToday/` antes de recompilar."""
    backed_up: dict[str, Path] = {}
    existing_db = dist_dir / "data" / "papers.db"
    if existing_db.exists():
        dst = backup_root / "papers.db"
        copy_sqlite_safely(existing_db, dst)
        backed_up["db"] = dst

    existing_env = dist_dir / ".env"
    if existing_env.exists():
        dst = backup_root / ".env"
        shutil.copy2(existing_env, dst)
        backed_up["env"] = dst

    return backed_up


def populate_dist_state(
    project_root: Path,
    dist_dir: Path,
    backed_up: dict[str, Path],
    for_sharing: bool = False,
    include_env: bool = False,
) -> dict[str, str]:
    """Restaura/copia `data/papers.db` y `.env` en `dist/PaperToday/` según el modo."""
    summary = {"db": "omitted", "env": "omitted"}
    if for_sharing:
        return summary

    dist_db = dist_dir / "data" / "papers.db"
    if "db" in backed_up and backed_up["db"].exists():
        copy_sqlite_safely(backed_up["db"], dist_db)
        summary["db"] = "restored_from_dist"
    else:
        root_db = project_root / "data" / "papers.db"
        if root_db.exists():
            copy_sqlite_safely(root_db, dist_db)
            summary["db"] = "copied_from_root"

    dist_env = dist_dir / ".env"
    if "env" in backed_up and backed_up["env"].exists():
        shutil.copy2(backed_up["env"], dist_env)
        summary["env"] = "restored_from_dist"
    elif include_env:
        root_env = project_root / ".env"
        if root_env.exists():
            shutil.copy2(root_env, dist_env)
            summary["env"] = "copied_from_root"

    return summary


def build_pyinstaller_args(
    project_root: Path,
    workpath: Path | None = None,
    specpath: Path | None = None,
) -> list[str]:
    """Construye los argumentos para PyInstaller en modo `--onedir`."""
    sep = ";" if os.name == "nt" else ":"
    web_dir = project_root / "src" / "paper_today" / "web"
    templates_src = web_dir / "templates"
    static_src = web_dir / "static"
    entry = project_root / "scripts" / "run_app.py"

    args = [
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
    ]
    if workpath is not None:
        args.extend(["--workpath", str(workpath)])
    if specpath is not None:
        args.extend(["--specpath", str(specpath)])
    args.append(str(entry))
    return args


def _remove_dir_with_retry(path: Path, retries: int = 3) -> None:
    for attempt in range(retries):
        if not path.exists():
            return
        try:
            shutil.rmtree(path)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(0.8)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compila PaperToday.exe en dist/PaperToday/.")
    parser.add_argument(
        "--for-sharing",
        action="store_true",
        help="Genera una carpeta limpia sin data/papers.db ni .env, lista para compartir.",
    )
    parser.add_argument(
        "--include-env",
        action="store_true",
        help="Copia también tu .env (API key) a dist/PaperToday/. Solo para uso personal.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project_root = Path(__file__).resolve().parent.parent
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print(
            "PyInstaller no está instalado todavía.\n"
            "Instalá el extra de compilación con:\n"
            "  uv sync --all-extras\n"
            "y volvé a correr:\n"
            "  uv run python scripts/build_exe.py"
        )
        return 1

    dist_dir = project_root / "dist" / "PaperToday"
    temp_root = Path(tempfile.mkdtemp(prefix="paper_today_pyi_"))
    backup_root = temp_root / "backup"
    workpath = temp_root / "build"
    specpath = temp_root / "spec"
    backup_root.mkdir(parents=True, exist_ok=True)
    workpath.mkdir(parents=True, exist_ok=True)
    specpath.mkdir(parents=True, exist_ok=True)

    backed_up: dict[str, Path] = {}
    try:
        if not args.for_sharing and dist_dir.exists():
            backed_up = backup_existing_dist_state(dist_dir, backup_root)
            if backed_up:
                print(f"Respaldo temporal creado: {', '.join(sorted(backed_up))}")

        # Limpiar dist/PaperToday antes de PyInstaller (evita bloqueos parciales en OneDrive)
        if dist_dir.exists():
            _remove_dir_with_retry(dist_dir)

        cmd = build_pyinstaller_args(project_root, workpath=workpath, specpath=specpath)
        print("Ejecutando PyInstaller (workpath temporal fuera de OneDrive)...")
        result = subprocess.run(cmd, cwd=str(project_root), check=False)
        if result.returncode != 0:
            return result.returncode

        for filename in (".env.example", "README.md"):
            src = project_root / filename
            if src.exists():
                shutil.copy2(src, dist_dir / filename)

        state = populate_dist_state(
            project_root=project_root,
            dist_dir=dist_dir,
            backed_up=backed_up,
            for_sharing=args.for_sharing,
            include_env=args.include_env,
        )

        # Limpiar cualquier PaperToday.spec viejo si existiera en la raíz
        old_spec = project_root / "PaperToday.spec"
        if old_spec.exists():
            try:
                old_spec.unlink()
            except OSError:
                pass

        print(f"\n[OK] Carpeta portable generada en: {dist_dir}")
        if args.for_sharing:
            print("Modo --for-sharing: sin data/ ni .env (lista para comprimir en .zip y compartir).")
        else:
            db_msg = {
                "restored_from_dist": "Se conservó tu base previa de dist/PaperToday/data/papers.db.",
                "copied_from_root": "Se copió tu base actual data/papers.db dentro de dist/PaperToday/data/.",
                "omitted": "No se encontró data/papers.db previo (se creará uno nuevo al abrir).",
            }[state["db"]]
            env_msg = {
                "restored_from_dist": "Se conservó tu dist/PaperToday/.env previo.",
                "copied_from_root": "Se copió tu .env (API key) dentro de dist/PaperToday/.",
                "omitted": "No se copió .env por seguridad (cargá tu API key en Configuración o usá --include-env).",
            }[state["env"]]
            print(f"  - Datos: {db_msg}")
            print(f"  - API key: {env_msg}")
            print("  - Para generar una copia limpia sin tus datos para colegas, usá: --for-sharing")
        return 0
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
