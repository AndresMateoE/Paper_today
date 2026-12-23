"""Repositorio SQLite local para papers, autores, revistas, reglas e historial de sync."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import TracebackType
from typing import Any

from paper_today.config import (
    DEFAULT_SAVED_TAGS,
    DEFAULT_SEED_AUTHORS,
    DEFAULT_SEED_KEYWORD_RULES,
    DEFAULT_TEST_JOURNALS,
    TAG_COLOR_PALETTE,
)
from paper_today.engine.dedup import (
    is_probable_duplicate,
    merge_papers,
    normalize_arxiv_id,
    normalize_doi,
    normalize_title,
)
from paper_today.models import (
    AuthorProfile,
    AuthorRef,
    EvaluationResult,
    FollowedAuthor,
    FollowedJournal,
    KeywordRule,
    Paper,
    SavedTag,
    StoredPaper,
    SyncReport,
)

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _sanitize_hex_color(color: str | None) -> str:
    value = (color or "").strip()
    if _HEX_COLOR_RE.match(value):
        return value.lower()
    return TAG_COLOR_PALETTE[0]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doi TEXT UNIQUE,
    arxiv_id TEXT UNIQUE,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    published_date TEXT,
    journal TEXT,
    abstract TEXT,
    url TEXT NOT NULL,
    oa_url TEXT,
    is_preprint INTEGER NOT NULL DEFAULT 0,
    cited_by_count INTEGER,
    status TEXT NOT NULL DEFAULT 'inbox',
    relevance_score REAL NOT NULL DEFAULT 0.0,
    match_reasons_json TEXT NOT NULL DEFAULT '[]',
    user_tags_json TEXT NOT NULL DEFAULT '[]',
    user_notes TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_papers_norm_title ON papers(normalized_title);
CREATE INDEX IF NOT EXISTS idx_papers_status ON papers(status);
CREATE INDEX IF NOT EXISTS idx_papers_score ON papers(relevance_score DESC);
CREATE INDEX IF NOT EXISTS idx_papers_pub_date ON papers(published_date DESC);

CREATE TABLE IF NOT EXISTS paper_authors (
    paper_id INTEGER NOT NULL,
    position_idx INTEGER NOT NULL,
    name TEXT NOT NULL,
    openalex_id TEXT,
    orcid TEXT,
    position TEXT,
    institution TEXT,
    country_code TEXT,
    PRIMARY KEY (paper_id, position_idx),
    FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS paper_topics (
    paper_id INTEGER NOT NULL,
    topic TEXT NOT NULL,
    PRIMARY KEY (paper_id, topic),
    FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS paper_sources (
    paper_id INTEGER NOT NULL,
    source_name TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_url TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE (source_name, source_id),
    FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS followed_authors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    openalex_id TEXT UNIQUE,
    orcid TEXT UNIQUE,
    institution TEXT,
    country_code TEXT,
    role_filter TEXT NOT NULL DEFAULT 'any',
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS followed_journals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    issn TEXT,
    openalex_id TEXT,
    kind TEXT NOT NULL DEFAULT 'rmn',
    rss_url TEXT,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS keyword_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    terms_json TEXT NOT NULL,
    require_any_json TEXT NOT NULL DEFAULT '[]',
    exclude_json TEXT NOT NULL DEFAULT '[]',
    weight REAL NOT NULL DEFAULT 25.0,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS saved_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#1d4ed8',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS author_network_cache (
    author_id TEXT PRIMARY KEY,
    profile_json TEXT,
    works_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dismissed_recommendations (
    kind TEXT NOT NULL,
    item_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    dismissed_at TEXT NOT NULL,
    PRIMARY KEY (kind, item_key)
);

CREATE TABLE IF NOT EXISTS author_signature_cache (
    author_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    year INTEGER,
    journal TEXT,
    url TEXT,
    cited_by_count INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    fetched_by_source_json TEXT NOT NULL,
    inserted_count INTEGER NOT NULL,
    merged_count INTEGER NOT NULL,
    skipped_count INTEGER NOT NULL,
    errors_json TEXT NOT NULL
);
"""


class PaperRepository:
    """Gestiona la base de datos SQLite local de `Paper Today`."""

    def __init__(self, db_path: str | Path = "data/papers.db") -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(self.db_path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> PaperRepository:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def init_db(self) -> None:
        """Crea tablas e índices de manera idempotente."""
        with self._conn:
            self._conn.executescript(_SCHEMA_SQL)

    def seed_defaults_if_empty(self) -> None:
        """Carga autores, revistas y reglas de RMN por defecto si esas tablas están vacías."""
        authors_count = self._conn.execute("SELECT COUNT(*) FROM followed_authors").fetchone()[0]
        if authors_count == 0:
            for item in DEFAULT_SEED_AUTHORS:
                self.add_followed_author(
                    FollowedAuthor(
                        id=None,
                        display_name=item["display_name"],
                        openalex_id=item.get("openalex_id"),
                        orcid=item.get("orcid"),
                        institution=item.get("institution"),
                        country_code=item.get("country_code"),
                        role_filter=item.get("role_filter", "any"),
                    )
                )

        journals_count = self._conn.execute("SELECT COUNT(*) FROM followed_journals").fetchone()[0]
        if journals_count == 0:
            for item in DEFAULT_TEST_JOURNALS:
                self.add_followed_journal(
                    FollowedJournal(
                        id=None,
                        name=str(item["name"]),
                        issn=item.get("issn"),
                        kind=str(item.get("kind") or "rmn"),
                        rss_url=item.get("rss_url"),
                    )
                )
        else:
            # Migración suave Hito 3: completar rss_url por defecto solo si la revista aún no tiene uno
            for item in DEFAULT_TEST_JOURNALS:
                default_rss = item.get("rss_url")
                if not default_rss:
                    continue
                with self._conn:
                    self._conn.execute(
                        """
                        UPDATE followed_journals
                        SET rss_url = ?
                        WHERE LOWER(name) = LOWER(?) AND (rss_url IS NULL OR TRIM(rss_url) = '')
                        """,
                        (default_rss, str(item["name"])),
                    )

        rules_count = self._conn.execute("SELECT COUNT(*) FROM keyword_rules").fetchone()[0]
        if rules_count == 0:
            for item in DEFAULT_SEED_KEYWORD_RULES:
                self.add_keyword_rule(
                    KeywordRule(
                        id=None,
                        name=item["name"],
                        terms=list(item["terms"]),
                        require_any=list(item.get("require_any", [])),
                        exclude=list(item.get("exclude", [])),
                        weight=float(item.get("weight", 25.0)),
                    )
                )

        tags_count = self._conn.execute("SELECT COUNT(*) FROM saved_tags").fetchone()[0]
        if tags_count == 0:
            for item in DEFAULT_SAVED_TAGS:
                self.add_tag(name=item["name"], color=item["color"])

        # Migración suave: si ya había tags en papers.user_tags_json que no existen en saved_tags, crearlos
        existing_tag_names = {
            row["name"].lower()
            for row in self._conn.execute("SELECT name FROM saved_tags").fetchall()
        }
        used_rows = self._conn.execute(
            "SELECT DISTINCT user_tags_json FROM papers WHERE user_tags_json != '[]'"
        ).fetchall()
        color_idx = len(existing_tag_names)
        for row in used_rows:
            try:
                tags_list = json.loads(row["user_tags_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            for raw_tag in tags_list:
                tag_name = str(raw_tag).strip()
                if tag_name and tag_name.lower() not in existing_tag_names:
                    color = TAG_COLOR_PALETTE[color_idx % len(TAG_COLOR_PALETTE)]
                    self.add_tag(tag_name, color=color)
                    existing_tag_names.add(tag_name.lower())
                    color_idx += 1

    # ------------------------------------------------------------------
    # CRUD básico de configuración (autores, revistas, keywords)
    # ------------------------------------------------------------------

    def add_followed_author(self, author: FollowedAuthor) -> int:
        if author.role_filter not in ("any", "last", "first"):
            raise ValueError(f"role_filter inválido: {author.role_filter}")
        # Evitar duplicados si ya existe por openalex_id o orcid
        if author.openalex_id:
            row = self._conn.execute(
                "SELECT id FROM followed_authors WHERE openalex_id = ?",
                (author.openalex_id,),
            ).fetchone()
            if row:
                with self._conn:
                    self._conn.execute(
                        "UPDATE followed_authors SET enabled = 1, role_filter = ? WHERE id = ?",
                        (author.role_filter, int(row["id"])),
                    )
                return int(row["id"])
        if author.orcid:
            row = self._conn.execute(
                "SELECT id FROM followed_authors WHERE orcid = ?",
                (author.orcid,),
            ).fetchone()
            if row:
                with self._conn:
                    self._conn.execute(
                        "UPDATE followed_authors SET enabled = 1, role_filter = ? WHERE id = ?",
                        (author.role_filter, int(row["id"])),
                    )
                return int(row["id"])
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO followed_authors
                    (display_name, openalex_id, orcid, institution, country_code, role_filter, enabled)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    author.display_name.strip(),
                    author.openalex_id or None,
                    author.orcid or None,
                    author.institution,
                    author.country_code,
                    author.role_filter,
                    1 if author.enabled else 0,
                ),
            )
            return int(cursor.lastrowid)

    def toggle_followed_author(self, author_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE followed_authors SET enabled = CASE WHEN enabled = 1 THEN 0 ELSE 1 END WHERE id = ?",
                (author_id,),
            )

    def update_followed_author_role(self, author_id: int, role_filter: str) -> None:
        if role_filter not in ("any", "last", "first"):
            raise ValueError(f"role_filter inválido: {role_filter}")
        with self._conn:
            self._conn.execute(
                "UPDATE followed_authors SET role_filter = ? WHERE id = ?",
                (role_filter, author_id),
            )

    def delete_followed_author(self, author_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM followed_authors WHERE id = ?", (author_id,))

    def list_followed_authors(self, enabled_only: bool = False) -> list[FollowedAuthor]:
        sql = "SELECT * FROM followed_authors"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY display_name ASC"
        rows = self._conn.execute(sql).fetchall()
        return [
            FollowedAuthor(
                id=int(row["id"]),
                display_name=row["display_name"],
                openalex_id=row["openalex_id"],
                orcid=row["orcid"],
                institution=row["institution"],
                country_code=row["country_code"],
                role_filter=row["role_filter"],
                enabled=bool(row["enabled"]),
            )
            for row in rows
        ]

    def add_followed_journal(self, journal: FollowedJournal) -> int:
        clean_name = journal.name.strip()
        if not clean_name:
            raise ValueError("El nombre de la revista no puede estar vacío.")
        kind = journal.kind if journal.kind in ("rmn", "general") else "rmn"
        existing = self._conn.execute(
            "SELECT id FROM followed_journals WHERE LOWER(name) = LOWER(?)",
            (clean_name,),
        ).fetchone()
        if existing:
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE followed_journals
                    SET issn = COALESCE(?, issn), openalex_id = COALESCE(?, openalex_id),
                        kind = ?, rss_url = COALESCE(?, rss_url), enabled = 1
                    WHERE id = ?
                    """,
                    (
                        journal.issn or None,
                        journal.openalex_id or None,
                        kind,
                        journal.rss_url or None,
                        int(existing["id"]),
                    ),
                )
            return int(existing["id"])
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO followed_journals (name, issn, openalex_id, kind, rss_url, enabled)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_name,
                    journal.issn or None,
                    journal.openalex_id or None,
                    kind,
                    journal.rss_url or None,
                    1 if journal.enabled else 0,
                ),
            )
            return int(cursor.lastrowid)

    def toggle_followed_journal(self, journal_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE followed_journals SET enabled = CASE WHEN enabled = 1 THEN 0 ELSE 1 END WHERE id = ?",
                (journal_id,),
            )

    def delete_followed_journal(self, journal_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM followed_journals WHERE id = ?", (journal_id,))

    def update_followed_journal_rss(self, journal_id: int, rss_url: str | None) -> None:
        clean_url = (rss_url or "").strip() or None
        if clean_url is not None and not clean_url.lower().startswith(("http://", "https://")):
            raise ValueError("La URL del feed RSS debe comenzar con http:// o https://")
        with self._conn:
            self._conn.execute(
                "UPDATE followed_journals SET rss_url = ? WHERE id = ?",
                (clean_url, journal_id),
            )

    def list_followed_journals(self, enabled_only: bool = False) -> list[FollowedJournal]:
        sql = "SELECT * FROM followed_journals"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY kind DESC, name ASC"
        rows = self._conn.execute(sql).fetchall()
        return [
            FollowedJournal(
                id=int(row["id"]),
                name=row["name"],
                issn=row["issn"],
                openalex_id=row["openalex_id"],
                kind=row["kind"],
                rss_url=row["rss_url"],
                enabled=bool(row["enabled"]),
            )
            for row in rows
        ]

    def add_keyword_rule(self, rule: KeywordRule) -> int:
        clean_name = rule.name.strip()
        if not clean_name:
            raise ValueError("El nombre de la regla no puede estar vacío.")
        terms = [t.strip() for t in rule.terms if t.strip()]
        if not terms:
            raise ValueError("La regla debe tener al menos un término.")
        require_any = [t.strip() for t in rule.require_any if t.strip()]
        exclude = [t.strip() for t in rule.exclude if t.strip()]
        existing = self._conn.execute(
            "SELECT id FROM keyword_rules WHERE LOWER(name) = LOWER(?)",
            (clean_name,),
        ).fetchone()
        if existing:
            with self._conn:
                self._conn.execute(
                    """
                    UPDATE keyword_rules
                    SET terms_json = ?, require_any_json = ?, exclude_json = ?, weight = ?, enabled = 1
                    WHERE id = ?
                    """,
                    (
                        json.dumps(terms, ensure_ascii=False),
                        json.dumps(require_any, ensure_ascii=False),
                        json.dumps(exclude, ensure_ascii=False),
                        float(rule.weight),
                        int(existing["id"]),
                    ),
                )
            return int(existing["id"])
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO keyword_rules
                    (name, terms_json, require_any_json, exclude_json, weight, enabled)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_name,
                    json.dumps(terms, ensure_ascii=False),
                    json.dumps(require_any, ensure_ascii=False),
                    json.dumps(exclude, ensure_ascii=False),
                    float(rule.weight),
                    1 if rule.enabled else 0,
                ),
            )
            return int(cursor.lastrowid)

    def toggle_keyword_rule(self, rule_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE keyword_rules SET enabled = CASE WHEN enabled = 1 THEN 0 ELSE 1 END WHERE id = ?",
                (rule_id,),
            )

    def delete_keyword_rule(self, rule_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM keyword_rules WHERE id = ?", (rule_id,))

    # ------------------------------------------------------------------
    # CRUD de carpetas / etiquetas (saved_tags)
    # ------------------------------------------------------------------

    def list_tags(self) -> list[SavedTag]:
        rows = self._conn.execute(
            "SELECT id, name, color FROM saved_tags ORDER BY LOWER(name) ASC"
        ).fetchall()
        return [
            SavedTag(id=int(row["id"]), name=row["name"], color=row["color"])
            for row in rows
        ]

    def add_tag(self, name: str, color: str = "#1d4ed8") -> int:
        clean_name = " ".join(name.split()).strip()
        if not clean_name:
            raise ValueError("El nombre de la carpeta/etiqueta no puede estar vacío.")
        if clean_name == "__untagged__":
            raise ValueError("Nombre reservado.")
        safe_color = _sanitize_hex_color(color)
        existing = self._conn.execute(
            "SELECT id FROM saved_tags WHERE LOWER(name) = LOWER(?)",
            (clean_name,),
        ).fetchone()
        if existing:
            with self._conn:
                self._conn.execute(
                    "UPDATE saved_tags SET color = ? WHERE id = ?",
                    (safe_color, int(existing["id"])),
                )
            return int(existing["id"])
        with self._conn:
            cursor = self._conn.execute(
                "INSERT INTO saved_tags (name, color, created_at) VALUES (?, ?, ?)",
                (clean_name, safe_color, _utc_now_iso()),
            )
            return int(cursor.lastrowid)

    def update_tag(self, tag_id: int, name: str, color: str) -> None:
        clean_name = " ".join(name.split()).strip()
        if not clean_name:
            raise ValueError("El nombre de la carpeta/etiqueta no puede estar vacío.")
        if clean_name == "__untagged__":
            raise ValueError("Nombre reservado.")
        safe_color = _sanitize_hex_color(color)
        row = self._conn.execute(
            "SELECT name FROM saved_tags WHERE id = ?", (tag_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Etiqueta no encontrada.")
        old_name = row["name"]
        conflict = self._conn.execute(
            "SELECT id FROM saved_tags WHERE LOWER(name) = LOWER(?) AND id != ?",
            (clean_name, tag_id),
        ).fetchone()
        if conflict:
            raise ValueError(f"Ya existe una carpeta/etiqueta llamada '{clean_name}'.")
        with self._conn:
            self._conn.execute(
                "UPDATE saved_tags SET name = ?, color = ? WHERE id = ?",
                (clean_name, safe_color, tag_id),
            )
            if old_name != clean_name:
                paper_rows = self._conn.execute(
                    "SELECT id, user_tags_json FROM papers WHERE user_tags_json != '[]'"
                ).fetchall()
                for prow in paper_rows:
                    tags = json.loads(prow["user_tags_json"])
                    if old_name in tags:
                        updated = list(dict.fromkeys(clean_name if t == old_name else t for t in tags))
                        self._conn.execute(
                            "UPDATE papers SET user_tags_json = ? WHERE id = ?",
                            (json.dumps(updated, ensure_ascii=False), int(prow["id"])),
                        )

    def delete_tag(self, tag_id: int) -> None:
        row = self._conn.execute(
            "SELECT name FROM saved_tags WHERE id = ?", (tag_id,)
        ).fetchone()
        if row is None:
            return
        tag_name = row["name"]
        with self._conn:
            self._conn.execute("DELETE FROM saved_tags WHERE id = ?", (tag_id,))
            paper_rows = self._conn.execute(
                "SELECT id, user_tags_json FROM papers WHERE user_tags_json != '[]'"
            ).fetchall()
            for prow in paper_rows:
                tags = json.loads(prow["user_tags_json"])
                if tag_name in tags:
                    filtered = [t for t in tags if t != tag_name]
                    self._conn.execute(
                        "UPDATE papers SET user_tags_json = ? WHERE id = ?",
                        (json.dumps(filtered, ensure_ascii=False), int(prow["id"])),
                    )

    def get_saved_tag_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        rows = self._conn.execute(
            "SELECT je.value AS tag, COUNT(*) AS cnt "
            "FROM papers p, json_each(p.user_tags_json) je "
            "WHERE p.status = 'saved' "
            "GROUP BY je.value"
        ).fetchall()
        for row in rows:
            counts[str(row["tag"])] = int(row["cnt"])
        untagged = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM papers WHERE status = 'saved' AND user_tags_json = '[]'"
            ).fetchone()[0]
        )
        counts["__untagged__"] = untagged
        return counts

    # ------------------------------------------------------------------
    # Caché local del mapa de coautoría (ahorra créditos y acelera sliders)
    # ------------------------------------------------------------------

    def get_cached_author_network(
        self, author_id: str, max_age_days: int = 7
    ) -> tuple[AuthorProfile | None, list[Paper], str] | None:
        key = author_id.strip().upper()
        row = self._conn.execute(
            "SELECT profile_json, works_json, fetched_at FROM author_network_cache WHERE author_id = ?",
            (key,),
        ).fetchone()
        if not row:
            return None
        fetched_at = str(row["fetched_at"])
        if max_age_days > 0:
            try:
                fetched_dt = datetime.fromisoformat(fetched_at)
                if fetched_dt.tzinfo is None:
                    fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - fetched_dt > timedelta(days=max_age_days):
                    return None
            except ValueError:
                return None

        profile: AuthorProfile | None = None
        if row["profile_json"]:
            pdata = json.loads(row["profile_json"])
            profile = AuthorProfile(
                openalex_id=pdata.get("openalex_id") or key,
                display_name=pdata.get("display_name") or key,
                orcid=pdata.get("orcid"),
                institution=pdata.get("institution"),
                country_code=pdata.get("country_code"),
                works_count=int(pdata.get("works_count") or 0),
                cited_by_count=int(pdata.get("cited_by_count") or 0),
            )

        works_raw = json.loads(row["works_json"])
        works: list[Paper] = []
        for w in works_raw:
            authors = [
                AuthorRef(
                    name=a.get("name") or "Autor desconocido",
                    openalex_id=a.get("openalex_id"),
                    orcid=a.get("orcid"),
                    position=a.get("position"),
                    institution=a.get("institution"),
                    country_code=a.get("country_code"),
                )
                for a in w.get("authors") or []
            ]
            works.append(
                Paper(
                    title=w.get("title") or "Sin título",
                    source_name="openalex",
                    source_id=w.get("source_id") or "",
                    url=w.get("url") or "",
                    published_date=_parse_iso_date(w.get("published_date")),
                    authors=authors,
                    journal=w.get("journal"),
                    doi=w.get("doi"),
                    cited_by_count=w.get("cited_by_count"),
                    is_preprint=bool(w.get("is_preprint")),
                )
            )
        return profile, works, fetched_at

    def save_cached_author_network(
        self,
        author_id: str,
        profile: AuthorProfile | None,
        works: list[Paper],
    ) -> None:
        key = author_id.strip().upper()
        profile_json = None
        if profile is not None:
            profile_json = json.dumps(
                {
                    "openalex_id": profile.openalex_id,
                    "display_name": profile.display_name,
                    "orcid": profile.orcid,
                    "institution": profile.institution,
                    "country_code": profile.country_code,
                    "works_count": profile.works_count,
                    "cited_by_count": profile.cited_by_count,
                },
                ensure_ascii=False,
            )
        works_payload = [
            {
                "source_id": w.source_id,
                "title": w.title,
                "published_date": w.published_date.isoformat() if w.published_date else None,
                "journal": w.journal,
                "url": w.url,
                "doi": w.doi,
                "cited_by_count": w.cited_by_count,
                "is_preprint": w.is_preprint,
                "authors": [
                    {
                        "name": a.name,
                        "openalex_id": a.openalex_id,
                        "orcid": a.orcid,
                        "position": a.position,
                        "institution": a.institution,
                        "country_code": a.country_code,
                    }
                    for a in w.authors
                ],
            }
            for w in works
        ]
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO author_network_cache (author_id, profile_json, works_json, fetched_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(author_id) DO UPDATE SET
                    profile_json = excluded.profile_json,
                    works_json = excluded.works_json,
                    fetched_at = excluded.fetched_at
                """,
                (key, profile_json, json.dumps(works_payload, ensure_ascii=False), _utc_now_iso()),
            )

    def list_all_cached_author_networks(self, max_age_days: int = 14) -> dict[str, list[Paper]]:
        """Devuelve todas las redes de coautoría vigentes guardadas en SQLite."""
        rows = self._conn.execute("SELECT author_id FROM author_network_cache").fetchall()
        networks: dict[str, list[Paper]] = {}
        for row in rows:
            aid = str(row["author_id"])
            cached = self.get_cached_author_network(aid, max_age_days=max_age_days)
            if cached is not None:
                _, works, _ = cached
                networks[aid] = works
        return networks

    # ------------------------------------------------------------------
    # Recomendaciones (descartes y papers representativos cacheados)
    # ------------------------------------------------------------------

    def dismiss_recommendation(self, kind: str, item_key: str, display_name: str = "") -> None:
        if kind not in ("author", "journal"):
            raise ValueError(f"Tipo de recomendación inválido: {kind}")
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO dismissed_recommendations (kind, item_key, display_name, dismissed_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(kind, item_key) DO UPDATE SET
                    display_name = excluded.display_name,
                    dismissed_at = excluded.dismissed_at
                """,
                (kind, item_key.strip(), display_name.strip(), _utc_now_iso()),
            )

    def list_dismissed_recommendations(self, kind: str) -> set[str]:
        rows = self._conn.execute(
            "SELECT item_key FROM dismissed_recommendations WHERE kind = ?",
            (kind,),
        ).fetchall()
        return {str(row["item_key"]) for row in rows}

    def count_dismissed_recommendations(self) -> int:
        return int(
            self._conn.execute("SELECT COUNT(*) FROM dismissed_recommendations").fetchone()[0]
        )

    def clear_dismissed_recommendations(self) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM dismissed_recommendations")

    def get_author_signature_papers(
        self, author_ids: list[str], max_age_days: int = 30
    ) -> dict[str, dict[str, Any]]:
        cleaned = list(dict.fromkeys(a.strip().upper() for a in author_ids if a and a.strip()))
        if not cleaned:
            return {}
        placeholders = ",".join("?" for _ in cleaned)
        rows = self._conn.execute(
            f"SELECT * FROM author_signature_cache WHERE author_id IN ({placeholders})",
            cleaned,
        ).fetchall()
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days) if max_age_days > 0 else None
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            if cutoff is not None:
                try:
                    dt = datetime.fromisoformat(str(row["fetched_at"]))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt < cutoff:
                        continue
                except ValueError:
                    continue
            result[str(row["author_id"])] = {
                "title": row["title"],
                "year": row["year"],
                "journal": row["journal"] or "",
                "url": row["url"] or "",
                "cited_by_count": int(row["cited_by_count"] or 0),
            }
        return result

    def save_author_signature_papers(self, items: dict[str, dict[str, Any]]) -> None:
        if not items:
            return
        now = _utc_now_iso()
        with self._conn:
            for author_id, info in items.items():
                title = str(info.get("title") or "").strip()
                if not title:
                    continue
                self._conn.execute(
                    """
                    INSERT INTO author_signature_cache
                        (author_id, title, year, journal, url, cited_by_count, fetched_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(author_id) DO UPDATE SET
                        title = excluded.title,
                        year = excluded.year,
                        journal = excluded.journal,
                        url = excluded.url,
                        cited_by_count = excluded.cited_by_count,
                        fetched_at = excluded.fetched_at
                    """,
                    (
                        author_id.strip().upper(),
                        title,
                        info.get("year"),
                        info.get("journal") or "",
                        info.get("url") or "",
                        int(info.get("cited_by_count") or 0),
                        now,
                    ),
                )

    def list_keyword_rules(self, enabled_only: bool = False) -> list[KeywordRule]:
        sql = "SELECT * FROM keyword_rules"
        if enabled_only:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY name ASC"
        rows = self._conn.execute(sql).fetchall()
        return [
            KeywordRule(
                id=int(row["id"]),
                name=row["name"],
                terms=json.loads(row["terms_json"]),
                require_any=json.loads(row["require_any_json"]),
                exclude=json.loads(row["exclude_json"]),
                weight=float(row["weight"]),
                enabled=bool(row["enabled"]),
            )
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Reconstrucción de StoredPaper y búsqueda de duplicados
    # ------------------------------------------------------------------

    def _hydrate_papers(self, rows: list[sqlite3.Row]) -> list[StoredPaper]:
        """Hidrata una lista de filas en lote (evita el problema N+1 de SQLite)."""
        if not rows:
            return []

        paper_ids = [int(row["id"]) for row in rows]
        placeholders = ",".join("?" for _ in paper_ids)

        authors_by_paper: dict[int, list[AuthorRef]] = {pid: [] for pid in paper_ids}
        for a in self._conn.execute(
            f"SELECT * FROM paper_authors WHERE paper_id IN ({placeholders}) "
            "ORDER BY paper_id ASC, position_idx ASC",
            paper_ids,
        ).fetchall():
            authors_by_paper[int(a["paper_id"])].append(
                AuthorRef(
                    name=a["name"],
                    openalex_id=a["openalex_id"],
                    orcid=a["orcid"],
                    position=a["position"],
                    institution=a["institution"],
                    country_code=a["country_code"],
                )
            )

        topics_by_paper: dict[int, list[str]] = {pid: [] for pid in paper_ids}
        for t in self._conn.execute(
            f"SELECT paper_id, topic FROM paper_topics WHERE paper_id IN ({placeholders})",
            paper_ids,
        ).fetchall():
            topics_by_paper[int(t["paper_id"])].append(t["topic"])

        sources_by_paper: dict[int, list[tuple[str, str]]] = {pid: [] for pid in paper_ids}
        for s in self._conn.execute(
            f"SELECT paper_id, source_name, source_id FROM paper_sources "
            f"WHERE paper_id IN ({placeholders}) ORDER BY paper_id ASC, fetched_at ASC",
            paper_ids,
        ).fetchall():
            sources_by_paper[int(s["paper_id"])].append((s["source_name"], s["source_id"]))

        result: list[StoredPaper] = []
        for row in rows:
            paper_id = int(row["id"])
            source_entries = sources_by_paper[paper_id]
            source_names: list[str] = []
            primary_source_name = "unknown"
            primary_source_id = str(paper_id)
            if source_entries:
                primary_source_name, primary_source_id = source_entries[0]
                for sname, _ in source_entries:
                    if sname not in source_names:
                        source_names.append(sname)

            paper = Paper(
                title=row["title"],
                source_name=primary_source_name,
                source_id=primary_source_id,
                url=row["url"],
                published_date=_parse_iso_date(row["published_date"]),
                authors=authors_by_paper[paper_id],
                journal=row["journal"],
                abstract=row["abstract"],
                doi=row["doi"],
                arxiv_id=row["arxiv_id"],
                oa_url=row["oa_url"],
                topics=topics_by_paper[paper_id],
                cited_by_count=row["cited_by_count"],
                is_preprint=bool(row["is_preprint"]),
            )
            result.append(
                StoredPaper(
                    id=paper_id,
                    paper=paper,
                    sources=source_names,
                    status=row["status"],
                    relevance_score=float(row["relevance_score"]),
                    match_reasons=json.loads(row["match_reasons_json"]),
                    user_tags=json.loads(row["user_tags_json"]),
                    user_notes=row["user_notes"],
                    first_seen_at=row["first_seen_at"],
                    updated_at=row["updated_at"],
                )
            )
        return result

    def _hydrate_paper(self, row: sqlite3.Row) -> StoredPaper:
        return self._hydrate_papers([row])[0]

    def get_paper(self, paper_id: int) -> StoredPaper | None:
        row = self._conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        return self._hydrate_paper(row) if row else None

    def find_duplicate(self, paper: Paper) -> StoredPaper | None:
        """Busca un paper existente que corresponda al mismo trabajo científico."""
        # 1. Coincidencia exacta por (source_name, source_id)
        if paper.source_name and paper.source_id:
            src_row = self._conn.execute(
                "SELECT paper_id FROM paper_sources WHERE source_name = ? AND source_id = ?",
                (paper.source_name, paper.source_id),
            ).fetchone()
            if src_row:
                return self.get_paper(int(src_row["paper_id"]))

        # 2. Coincidencia exacta por DOI normalizado
        norm_doi = normalize_doi(paper.doi)
        if norm_doi:
            row = self._conn.execute("SELECT * FROM papers WHERE doi = ?", (norm_doi,)).fetchone()
            if row:
                return self._hydrate_paper(row)

        # 3. Coincidencia exacta por arXiv ID normalizado
        norm_arxiv = normalize_arxiv_id(paper.arxiv_id)
        if norm_arxiv:
            row = self._conn.execute("SELECT * FROM papers WHERE arxiv_id = ?", (norm_arxiv,)).fetchone()
            if row:
                return self._hydrate_paper(row)

        # 4. Candidatos por título normalizado exacto
        norm_title = normalize_title(paper.title)
        if len(norm_title) >= 20:
            rows = self._conn.execute(
                "SELECT * FROM papers WHERE normalized_title = ?",
                (norm_title,),
            ).fetchall()
            for row in rows:
                candidate = self._hydrate_paper(row)
                if is_probable_duplicate(candidate.paper, paper):
                    return candidate

            # 5. Fallback difuso sobre papers recientes (títulos con ligeras ediciones)
            recent_rows = self._conn.execute(
                "SELECT * FROM papers ORDER BY id DESC LIMIT 500"
            ).fetchall()
            for row in recent_rows:
                if row["normalized_title"] == norm_title:
                    continue
                candidate = self._hydrate_paper(row)
                if is_probable_duplicate(candidate.paper, paper):
                    return candidate

        return None

    def _replace_authors_and_topics(self, paper_id: int, paper: Paper) -> None:
        self._conn.execute("DELETE FROM paper_authors WHERE paper_id = ?", (paper_id,))
        for idx, author in enumerate(paper.authors):
            self._conn.execute(
                """
                INSERT INTO paper_authors
                    (paper_id, position_idx, name, openalex_id, orcid, position, institution, country_code)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paper_id,
                    idx,
                    author.name,
                    author.openalex_id,
                    author.orcid,
                    author.position,
                    author.institution,
                    author.country_code,
                ),
            )
        self._conn.execute("DELETE FROM paper_topics WHERE paper_id = ?", (paper_id,))
        for topic in dict.fromkeys(t.strip() for t in paper.topics if t.strip()):
            self._conn.execute(
                "INSERT OR IGNORE INTO paper_topics (paper_id, topic) VALUES (?, ?)",
                (paper_id, topic),
            )

    def upsert_paper(
        self,
        paper: Paper,
        evaluation: EvaluationResult | None = None,
    ) -> tuple[int, str]:
        """Inserta un paper nuevo o fusiona metadata si ya existe un duplicado.

        Preserva siempre el `status`, `user_tags` y `user_notes` del usuario.
        Devuelve `(paper_id, action)` donde `action` es `"inserted"`, `"merged"` o `"existing"`.
        """
        now = _utc_now_iso()
        existing = self.find_duplicate(paper)

        if existing is None:
            norm_doi = normalize_doi(paper.doi)
            norm_arxiv = normalize_arxiv_id(paper.arxiv_id)
            norm_title = normalize_title(paper.title)
            score = evaluation.score if evaluation else 0.0
            reasons = evaluation.match_reasons if evaluation else []

            with self._conn:
                cursor = self._conn.execute(
                    """
                    INSERT INTO papers (
                        doi, arxiv_id, title, normalized_title, published_date,
                        journal, abstract, url, oa_url, is_preprint, cited_by_count,
                        status, relevance_score, match_reasons_json, user_tags_json,
                        user_notes, first_seen_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'inbox', ?, ?, '[]', '', ?, ?)
                    """,
                    (
                        norm_doi,
                        norm_arxiv,
                        paper.title.strip(),
                        norm_title,
                        paper.published_date.isoformat() if paper.published_date else None,
                        paper.journal,
                        paper.abstract,
                        paper.url,
                        paper.oa_url,
                        1 if paper.is_preprint else 0,
                        paper.cited_by_count,
                        score,
                        json.dumps(reasons, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                paper_id = int(cursor.lastrowid)
                self._replace_authors_and_topics(paper_id, paper)
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO paper_sources
                        (paper_id, source_name, source_id, source_url, fetched_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (paper_id, paper.source_name, paper.source_id, paper.url, now),
                )
            return paper_id, "inserted"

        # Ya existe: comprobar si esta exacta (source_name, source_id) ya estaba registrada
        already_has_source_id = (
            self._conn.execute(
                "SELECT 1 FROM paper_sources WHERE paper_id = ? AND source_name = ? AND source_id = ?",
                (existing.id, paper.source_name, paper.source_id),
            ).fetchone()
            is not None
        )
        merged = merge_papers(existing.paper, paper)

        # Verificar si hubo enriquecimiento real o una nueva fuente
        metadata_changed = (
            (merged.abstract or "") != (existing.paper.abstract or "")
            or merged.doi != normalize_doi(existing.paper.doi)
            or merged.arxiv_id != normalize_arxiv_id(existing.paper.arxiv_id)
            or merged.journal != existing.paper.journal
            or merged.oa_url != existing.paper.oa_url
            or merged.is_preprint != existing.paper.is_preprint
            or merged.cited_by_count != existing.paper.cited_by_count
        )

        with self._conn:
            self._conn.execute(
                """
                UPDATE papers SET
                    doi = ?,
                    arxiv_id = ?,
                    title = ?,
                    normalized_title = ?,
                    published_date = ?,
                    journal = ?,
                    abstract = ?,
                    url = ?,
                    oa_url = ?,
                    is_preprint = ?,
                    cited_by_count = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    normalize_doi(merged.doi),
                    normalize_arxiv_id(merged.arxiv_id),
                    merged.title,
                    normalize_title(merged.title),
                    merged.published_date.isoformat() if merged.published_date else None,
                    merged.journal,
                    merged.abstract,
                    merged.url,
                    merged.oa_url,
                    1 if merged.is_preprint else 0,
                    merged.cited_by_count,
                    now,
                    existing.id,
                ),
            )
            if evaluation is not None:
                self._conn.execute(
                    "UPDATE papers SET relevance_score = ?, match_reasons_json = ? WHERE id = ?",
                    (
                        evaluation.score,
                        json.dumps(evaluation.match_reasons, ensure_ascii=False),
                        existing.id,
                    ),
                )
            self._replace_authors_and_topics(existing.id, merged)
            self._conn.execute(
                """
                INSERT OR IGNORE INTO paper_sources
                    (paper_id, source_name, source_id, source_url, fetched_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (existing.id, paper.source_name, paper.source_id, paper.url, now),
            )

        action = "merged" if (not already_has_source_id or metadata_changed) else "existing"
        return existing.id, action

    def update_evaluation(self, paper_id: int, evaluation: EvaluationResult) -> None:
        with self._conn:
            self._conn.execute(
                """
                UPDATE papers
                SET relevance_score = ?, match_reasons_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    evaluation.score,
                    json.dumps(evaluation.match_reasons, ensure_ascii=False),
                    _utc_now_iso(),
                    paper_id,
                ),
            )

    def update_paper_status(
        self,
        paper_id: int,
        status: str,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> None:
        if status not in ("inbox", "saved", "dismissed"):
            raise ValueError(f"Estado inválido: {status}")
        with self._conn:
            self._conn.execute(
                "UPDATE papers SET status = ?, updated_at = ? WHERE id = ?",
                (status, _utc_now_iso(), paper_id),
            )
            if tags is not None:
                self._conn.execute(
                    "UPDATE papers SET user_tags_json = ? WHERE id = ?",
                    (json.dumps(tags, ensure_ascii=False), paper_id),
                )
            if notes is not None:
                self._conn.execute(
                    "UPDATE papers SET user_notes = ? WHERE id = ?",
                    (notes, paper_id),
                )

    def list_papers(
        self,
        status: str | None = "inbox",
        min_score: float = 0.0,
        limit: int = 100,
        query: str | None = None,
        days_back: int | None = None,
        only_followed_authors: bool = False,
        only_preprints: bool = False,
        tag: str | None = None,
    ) -> list[StoredPaper]:
        clauses: list[str] = ["p.relevance_score >= ?"]
        params: list[object] = [min_score]
        if status is not None:
            clauses.append("p.status = ?")
            params.append(status)
        if days_back is not None and days_back > 0:
            cutoff = (date.today() - timedelta(days=days_back)).isoformat()
            clauses.append("p.published_date IS NOT NULL AND p.published_date >= ?")
            params.append(cutoff)
        if only_followed_authors:
            clauses.append("p.match_reasons_json LIKE ?")
            params.append("%Autor seguido%")
        if only_preprints:
            clauses.append("p.is_preprint = 1")
        if tag:
            if tag == "__untagged__":
                clauses.append("p.user_tags_json = '[]'")
            else:
                clauses.append("EXISTS (SELECT 1 FROM json_each(p.user_tags_json) WHERE value = ?)")
                params.append(tag)
        if query and query.strip():
            like = f"%{query.strip()}%"
            clauses.append(
                """(
                    p.title LIKE ? COLLATE NOCASE
                    OR COALESCE(p.abstract, '') LIKE ? COLLATE NOCASE
                    OR COALESCE(p.journal, '') LIKE ? COLLATE NOCASE
                    OR p.user_notes LIKE ? COLLATE NOCASE
                    OR EXISTS (
                        SELECT 1 FROM paper_authors pa
                        WHERE pa.paper_id = p.id AND pa.name LIKE ? COLLATE NOCASE
                    )
                )"""
            )
            params.extend([like, like, like, like, like])
        params.append(limit)
        where_sql = " AND ".join(clauses)
        rows = self._conn.execute(
            f"""
            SELECT p.* FROM papers p
            WHERE {where_sql}
            ORDER BY p.relevance_score DESC, COALESCE(p.published_date, '') DESC, p.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return self._hydrate_papers(rows)

    def get_last_sync_run(self) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        return {
            "id": int(row["id"]),
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "fetched_by_source": json.loads(row["fetched_by_source_json"]),
            "inserted_count": int(row["inserted_count"]),
            "merged_count": int(row["merged_count"]),
            "skipped_count": int(row["skipped_count"]),
            "errors": json.loads(row["errors_json"]),
        }

    def record_sync_run(self, report: SyncReport) -> int:
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO sync_runs (
                    started_at, finished_at, fetched_by_source_json,
                    inserted_count, merged_count, skipped_count, errors_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.started_at,
                    report.finished_at,
                    json.dumps(report.fetched_by_source, ensure_ascii=False),
                    report.inserted_count,
                    report.merged_count,
                    report.skipped_count,
                    json.dumps(report.errors, ensure_ascii=False),
                ),
            )
            return int(cursor.lastrowid)

    def get_stats(self) -> dict[str, int]:
        total = int(self._conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0])
        inbox = int(self._conn.execute("SELECT COUNT(*) FROM papers WHERE status = 'inbox'").fetchone()[0])
        saved = int(self._conn.execute("SELECT COUNT(*) FROM papers WHERE status = 'saved'").fetchone()[0])
        dismissed = int(
            self._conn.execute("SELECT COUNT(*) FROM papers WHERE status = 'dismissed'").fetchone()[0]
        )
        with_abstract = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM papers WHERE abstract IS NOT NULL AND TRIM(abstract) != ''"
            ).fetchone()[0]
        )
        multi_source = int(
            self._conn.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT paper_id FROM paper_sources
                    GROUP BY paper_id
                    HAVING COUNT(DISTINCT source_name) > 1
                )
                """
            ).fetchone()[0]
        )
        abstract_pct = (with_abstract * 100 // total) if total else 0
        return {
            "total": total,
            "inbox": inbox,
            "saved": saved,
            "dismissed": dismissed,
            "with_abstract": with_abstract,
            "abstract_pct": abstract_pct,
            "multi_source": multi_source,
        }

    # ------------------------------------------------------------------
    # Exportar / Importar perfil compartible (.json, sin secretos ni papers)
    # ------------------------------------------------------------------

    def export_profile(self) -> dict[str, Any]:
        authors = [
            {
                "display_name": a.display_name,
                "openalex_id": a.openalex_id,
                "orcid": a.orcid,
                "institution": a.institution,
                "country_code": a.country_code,
                "role_filter": a.role_filter,
                "enabled": a.enabled,
            }
            for a in self.list_followed_authors(enabled_only=False)
        ]
        journals = [
            {
                "name": j.name,
                "issn": j.issn,
                "openalex_id": j.openalex_id,
                "kind": j.kind,
                "rss_url": j.rss_url,
                "enabled": j.enabled,
            }
            for j in self.list_followed_journals(enabled_only=False)
        ]
        rules = [
            {
                "name": r.name,
                "terms": r.terms,
                "require_any": r.require_any,
                "exclude": r.exclude,
                "weight": r.weight,
                "enabled": r.enabled,
            }
            for r in self.list_keyword_rules(enabled_only=False)
        ]
        tags = [
            {"name": t.name, "color": t.color}
            for t in self.list_tags()
        ]
        return {
            "schema_version": 1,
            "exported_at": _utc_now_iso(),
            "authors": authors,
            "journals": journals,
            "keyword_rules": rules,
            "saved_tags": tags,
        }

    def import_profile(self, payload: dict[str, Any]) -> dict[str, int]:
        if not isinstance(payload, dict):
            raise ValueError("El archivo JSON debe contener un objeto de perfil.")

        counts = {"authors": 0, "journals": 0, "rules": 0, "tags": 0}

        for item in payload.get("authors") or []:
            if not isinstance(item, dict) or not str(item.get("display_name") or "").strip():
                continue
            role = str(item.get("role_filter") or "any")
            if role not in ("any", "last", "first"):
                role = "any"
            aid = self.add_followed_author(
                FollowedAuthor(
                    id=None,
                    display_name=str(item["display_name"]).strip(),
                    openalex_id=(str(item.get("openalex_id") or "").strip().upper() or None),
                    orcid=(str(item.get("orcid") or "").strip() or None),
                    institution=(str(item.get("institution") or "").strip() or None),
                    country_code=(str(item.get("country_code") or "").strip().upper() or None),
                    role_filter=role,
                    enabled=bool(item.get("enabled", True)),
                )
            )
            if item.get("enabled") is False:
                with self._conn:
                    self._conn.execute("UPDATE followed_authors SET enabled = 0 WHERE id = ?", (aid,))
            counts["authors"] += 1

        for item in payload.get("journals") or []:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            rss_raw = (str(item.get("rss_url") or "").strip() or None)
            if rss_raw and not rss_raw.lower().startswith(("http://", "https://")):
                rss_raw = None
            jid = self.add_followed_journal(
                FollowedJournal(
                    id=None,
                    name=str(item["name"]).strip(),
                    issn=(str(item.get("issn") or "").strip() or None),
                    openalex_id=(str(item.get("openalex_id") or "").strip() or None),
                    kind="general" if str(item.get("kind")) == "general" else "rmn",
                    rss_url=rss_raw,
                    enabled=bool(item.get("enabled", True)),
                )
            )
            if item.get("enabled") is False:
                with self._conn:
                    self._conn.execute("UPDATE followed_journals SET enabled = 0 WHERE id = ?", (jid,))
            counts["journals"] += 1

        for item in payload.get("keyword_rules") or []:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            terms = [str(t).strip() for t in (item.get("terms") or []) if str(t).strip()]
            if not terms:
                continue
            rid = self.add_keyword_rule(
                KeywordRule(
                    id=None,
                    name=str(item["name"]).strip(),
                    terms=terms,
                    require_any=[str(t).strip() for t in (item.get("require_any") or []) if str(t).strip()],
                    exclude=[str(t).strip() for t in (item.get("exclude") or []) if str(t).strip()],
                    weight=max(1.0, min(float(item.get("weight", 25.0)), 100.0)),
                    enabled=bool(item.get("enabled", True)),
                )
            )
            if item.get("enabled") is False:
                with self._conn:
                    self._conn.execute("UPDATE keyword_rules SET enabled = 0 WHERE id = ?", (rid,))
            counts["rules"] += 1

        for item in payload.get("saved_tags") or []:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            try:
                self.add_tag(
                    name=str(item["name"]).strip(),
                    color=str(item.get("color") or "#1d4ed8"),
                )
                counts["tags"] += 1
            except ValueError:
                continue

        return counts
