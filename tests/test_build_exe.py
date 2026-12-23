"""Tests offline para el respaldo y preservación de datos en `scripts/build_exe.py`."""

from __future__ import annotations

from contextlib import closing
import importlib.util
import sqlite3
from pathlib import Path


def _load_build_exe_module():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "build_exe.py"
    spec = importlib.util.spec_from_file_location("build_exe_module", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _create_sample_wal_db(db_path: Path, marker: str) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, val TEXT)")
        conn.execute("INSERT INTO items (val) VALUES (?)", (marker,))
        conn.commit()


def _read_markers(db_path: Path) -> list[str]:
    with closing(sqlite3.connect(str(db_path))) as conn:
        return [row[0] for row in conn.execute("SELECT val FROM items ORDER BY id").fetchall()]


def test_copy_sqlite_safely_preserves_wal_data(tmp_path: Path) -> None:
    build_exe = _load_build_exe_module()
    src = tmp_path / "src" / "papers.db"
    dst = tmp_path / "dst" / "papers.db"
    _create_sample_wal_db(src, "paper-from-wal")

    build_exe.copy_sqlite_safely(src, dst)
    assert _read_markers(dst) == ["paper-from-wal"]


def test_populate_dist_state_modes(tmp_path: Path) -> None:
    build_exe = _load_build_exe_module()
    project_root = tmp_path / "project"
    dist_dir = project_root / "dist" / "PaperToday"
    backup_root = tmp_path / "backup"
    backup_root.mkdir()

    # Base y .env en la raíz del proyecto
    _create_sample_wal_db(project_root / "data" / "papers.db", "root-data")
    (project_root / ".env").write_text("OPENALEX_API_KEY=SECRET\n", encoding="utf-8")

    # 1. Primera build personal: copia data/papers.db de la raíz, NO copia .env
    dist_dir.mkdir(parents=True)
    s1 = build_exe.populate_dist_state(project_root, dist_dir, {}, for_sharing=False, include_env=False)
    assert s1["db"] == "copied_from_root"
    assert s1["env"] == "omitted"
    assert _read_markers(dist_dir / "data" / "papers.db") == ["root-data"]
    assert not (dist_dir / ".env").exists()

    # 2. Recompilación: preserva dist/PaperToday/data/papers.db sobre el de la raíz
    _create_sample_wal_db(dist_dir / "data" / "papers.db", "dist-newer-data")
    backed = build_exe.backup_existing_dist_state(dist_dir, backup_root)
    assert "db" in backed
    # Simular que PyInstaller recreó dist/PaperToday vacío
    dist_dir_rebuilt = tmp_path / "dist_rebuilt"
    dist_dir_rebuilt.mkdir()
    s2 = build_exe.populate_dist_state(project_root, dist_dir_rebuilt, backed, for_sharing=False, include_env=False)
    assert s2["db"] == "restored_from_dist"
    assert _read_markers(dist_dir_rebuilt / "data" / "papers.db") == ["dist-newer-data"]

    # 3. Modo --for-sharing: sin data/ ni .env
    dist_share = tmp_path / "dist_share"
    dist_share.mkdir()
    s3 = build_exe.populate_dist_state(project_root, dist_share, backed, for_sharing=True, include_env=True)
    assert s3 == {"db": "omitted", "env": "omitted"}
    assert not (dist_share / "data").exists()
    assert not (dist_share / ".env").exists()

    # 4. Modo --include-env: copia también .env de la raíz
    dist_env = tmp_path / "dist_env"
    dist_env.mkdir()
    s4 = build_exe.populate_dist_state(project_root, dist_env, {}, for_sharing=False, include_env=True)
    assert s4["env"] == "copied_from_root"
    assert "SECRET" in (dist_env / ".env").read_text(encoding="utf-8")
