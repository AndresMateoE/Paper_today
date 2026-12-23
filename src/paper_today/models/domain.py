"""Clases del dominio científico (papers, autores, revistas y reglas).

Estas dataclasses representan el formato unificado interno del programa,
independientemente de si el dato vino de OpenAlex, arXiv o (en hitos futuros) RSS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(slots=True)
class AuthorRef:
    """Referencia a un autor dentro de un paper concreto."""

    name: str
    openalex_id: str | None = None
    orcid: str | None = None
    position: str | None = None  # "first", "middle" o "last"
    institution: str | None = None
    country_code: str | None = None


@dataclass(slots=True)
class AuthorProfile:
    """Perfil resumido de un investigador devuelto por una búsqueda de autores."""

    openalex_id: str
    display_name: str
    orcid: str | None = None
    institution: str | None = None
    country_code: str | None = None
    works_count: int = 0
    cited_by_count: int = 0


@dataclass(slots=True)
class JournalProfile:
    """Representación de una revista científica."""

    name: str
    issn: str | None = None
    openalex_id: str | None = None
    publisher: str | None = None


@dataclass(slots=True)
class Paper:
    """Representación unificada de un artículo o preprint."""

    title: str
    source_name: str  # Ej: "openalex" o "arxiv"
    source_id: str
    url: str
    published_date: date | None
    authors: list[AuthorRef] = field(default_factory=list)
    journal: str | None = None
    abstract: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    oa_url: str | None = None
    topics: list[str] = field(default_factory=list)
    cited_by_count: int | None = None
    is_preprint: bool = False

    @property
    def has_abstract(self) -> bool:
        """Indica si el paper trae resumen público no vacío."""
        return bool(self.abstract and self.abstract.strip())

    @property
    def first_author(self) -> str:
        """Nombre del primer autor o '—' si no hay autores."""
        if not self.authors:
            return "—"
        for author in self.authors:
            if author.position == "first":
                return author.name
        return self.authors[0].name

    @property
    def last_author(self) -> str:
        """Nombre del último autor (suele ser el PI) o '—' si no hay autores."""
        if not self.authors:
            return "—"
        for author in self.authors:
            if author.position == "last":
                return author.name
        return self.authors[-1].name


@dataclass(slots=True)
class FollowedAuthor:
    """Investigador seguido por el usuario."""

    id: int | None
    display_name: str
    openalex_id: str | None = None
    orcid: str | None = None
    institution: str | None = None
    country_code: str | None = None
    role_filter: str = "any"  # "any" | "last" | "first"
    enabled: bool = True


@dataclass(slots=True)
class FollowedJournal:
    """Revista seguida por el usuario."""

    id: int | None
    name: str
    issn: str | None = None
    openalex_id: str | None = None
    kind: str = "rmn"  # "rmn" (especializada) | "general" (requiere match extra)
    rss_url: str | None = None
    enabled: bool = True


@dataclass(slots=True)
class KeywordRule:
    """Regla temática con sinónimos, contexto obligatorio y exclusiones."""

    id: int | None
    name: str
    terms: list[str]
    require_any: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    weight: float = 25.0
    enabled: bool = True


@dataclass(slots=True)
class EvaluationResult:
    """Resultado explicable del motor de relevancia para un paper."""

    score: float
    match_reasons: list[str] = field(default_factory=list)
    matched_author: bool = False
    matched_journal: bool = False
    matched_rules: list[str] = field(default_factory=list)


@dataclass(slots=True)
class StoredPaper:
    """Paper ya persistido en SQLite con su estado de triage y evaluación."""

    id: int
    paper: Paper
    sources: list[str] = field(default_factory=list)
    status: str = "inbox"  # "inbox" | "saved" | "dismissed"
    relevance_score: float = 0.0
    match_reasons: list[str] = field(default_factory=list)
    user_tags: list[str] = field(default_factory=list)
    user_notes: str = ""
    first_seen_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class SyncReport:
    """Resumen de una corrida de sincronización multi-fuente."""

    started_at: str
    finished_at: str
    fetched_by_source: dict[str, int] = field(default_factory=dict)
    inserted_count: int = 0
    merged_count: int = 0
    skipped_count: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SavedTag:
    """Carpeta / etiqueta personalizable con nombre y color para Guardados."""

    id: int | None
    name: str
    color: str = "#1d4ed8"


@dataclass(slots=True)
class AuthorRecommendation:
    """Sugerencia explicable de investigador generada por `RecommenderEngine`."""

    key: str
    display_name: str
    openalex_id: str | None = None
    orcid: str | None = None
    institution: str | None = None
    country_code: str | None = None
    score: float = 0.0
    explanation: str = ""
    signals: list[str] = field(default_factory=list)
    signature_paper_title: str | None = None
    signature_paper_url: str | None = None
    signature_paper_year: int | None = None
    signature_paper_citations: int | None = None


@dataclass(slots=True)
class JournalRecommendation:
    """Sugerencia explicable de revista científica generada por `RecommenderEngine`."""

    key: str
    name: str
    issn: str | None = None
    score: float = 0.0
    explanation: str = ""
    signals: list[str] = field(default_factory=list)
    suggested_kind: str = "rmn"  # "rmn" | "general"
    sample_authors: list[str] = field(default_factory=list)


