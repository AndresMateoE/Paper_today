"""Deduplicación y fusión de papers provenientes de múltiples fuentes.

Resuelve casos reales como:
1. Preprint en arXiv + versión publicada en revista (mismo título/autores o DOI).
2. Mismo trabajo indexado en dos repositorios distintos (ej. arXiv + Zenodo).
3. Enriquecimiento cruzado: cuando una fuente trae el abstract y la otra trae el DOI
   y la revista oficial (común en editoriales cerradas como Elsevier).
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from paper_today.models import AuthorRef, Paper

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_MULTISPACE_RE = re.compile(r"\s+")
_ARXIV_VERSION_RE = re.compile(r"v\d+$", re.IGNORECASE)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_doi(doi: str | None) -> str | None:
    """Devuelve el DOI normalizado en minúsculas sin prefijos, o `None` si está vacío."""
    if not doi:
        return None
    value = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if value.startswith(prefix):
            value = value[len(prefix) :].strip()
    return value or None


def normalize_arxiv_id(arxiv_id: str | None) -> str | None:
    """Normaliza un ID de arXiv quitando URL base y versión (`v1`, `v2`, ...)."""
    if not arxiv_id:
        return None
    value = arxiv_id.strip().lower()
    for prefix in ("https://arxiv.org/abs/", "http://arxiv.org/abs/", "https://arxiv.org/pdf/", "http://arxiv.org/pdf/"):
        if value.startswith(prefix):
            value = value[len(prefix) :]
    if value.endswith(".pdf"):
        value = value[:-4]
    value = value.strip("/")
    if not value:
        return None
    value = _ARXIV_VERSION_RE.sub("", value)
    return value or None


def normalize_title(title: str) -> str:
    """Normaliza un título para comparar entre fuentes ignorando formato y acentos."""
    if not title:
        return ""
    text = _HTML_TAG_RE.sub(" ", title)
    text = _strip_accents(text).lower()
    text = _NON_ALNUM_RE.sub(" ", text)
    return _MULTISPACE_RE.sub(" ", text).strip()


def normalize_journal_name(name: str | None) -> str:
    """Normaliza un nombre de revista ignorando puntuación, acentos y artículo 'The '."""
    if not name:
        return ""
    norm = normalize_title(name)
    if norm.startswith("the "):
        norm = norm[4:].strip()
    return norm


def _are_twin_journal_editions(j1: str | None, j2: str | None) -> bool:
    """Detecta ediciones gemelas (ej. 'Angewandte Chemie' vs. '... International Edition')."""
    n1 = normalize_journal_name(j1)
    n2 = normalize_journal_name(j2)
    if not n1 or not n2 or n1 == n2:
        return False
    short, long = (n1, n2) if len(n1) < len(n2) else (n2, n1)
    if not long.startswith(short + " "):
        return False
    suffix = long[len(short) + 1 :]
    return any(
        suffix.startswith(marker)
        for marker in ("international", "english", "german", "chinese", "edition")
    )


def extract_author_surnames(authors: list[AuthorRef]) -> set[str]:
    """Extrae apellidos normalizados de una lista de autores para desambiguación."""
    surnames: set[str] = set()
    for author in authors:
        cleaned = _NON_ALNUM_RE.sub(" ", _strip_accents(author.name).lower())
        parts = [p for p in cleaned.split() if len(p) > 1]
        if parts:
            surnames.add(parts[-1])
    return surnames


def is_probable_duplicate(existing: Paper, incoming: Paper) -> bool:
    """Determina si dos registros representan el mismo trabajo científico."""
    existing_doi = normalize_doi(existing.doi)
    incoming_doi = normalize_doi(incoming.doi)
    if existing_doi and incoming_doi and existing_doi == incoming_doi:
        return True

    existing_arxiv = normalize_arxiv_id(existing.arxiv_id)
    incoming_arxiv = normalize_arxiv_id(incoming.arxiv_id)
    if existing_arxiv and incoming_arxiv and existing_arxiv == incoming_arxiv:
        return True

    # Si ambos son artículos revisados con DOIs distintos, solo fusionar si son ediciones gemelas
    if existing_doi and incoming_doi and existing_doi != incoming_doi:
        if not existing.is_preprint and not incoming.is_preprint:
            norm_a = normalize_title(existing.title)
            norm_b = normalize_title(incoming.title)
            surnames_a = extract_author_surnames(existing.authors)
            surnames_b = extract_author_surnames(incoming.authors)
            dates_close = True
            if existing.published_date and incoming.published_date:
                dates_close = abs((existing.published_date - incoming.published_date).days) <= 30
            is_twin = (
                len(norm_a) >= 25
                and norm_a == norm_b
                and dates_close
                and bool(surnames_a & surnames_b)
                and _are_twin_journal_editions(existing.journal, incoming.journal)
            )
            if not is_twin:
                return False
            return True

    norm_a = normalize_title(existing.title)
    norm_b = normalize_title(incoming.title)
    if len(norm_a) < 20 or len(norm_b) < 20:
        return False

    is_title_match = norm_a == norm_b or SequenceMatcher(None, norm_a, norm_b).ratio() >= 0.92
    if not is_title_match:
        return False

    surnames_a = extract_author_surnames(existing.authors)
    surnames_b = extract_author_surnames(incoming.authors)
    if surnames_a and surnames_b:
        return bool(surnames_a & surnames_b)

    # Si alguna fuente no trajo autores, validamos con cercanía temporal (<= 2 años)
    if existing.published_date and incoming.published_date:
        delta_days = abs((existing.published_date - incoming.published_date).days)
        return delta_days <= 730

    return True


def _author_richness_score(authors: list[AuthorRef]) -> int:
    """Puntúa cuánta metadata útil tiene una lista de autores (IDs, ORCID, institución)."""
    score = len(authors)
    for author in authors:
        if author.openalex_id:
            score += 3
        if author.orcid:
            score += 2
        if author.institution:
            score += 1
        if author.position:
            score += 1
    return score


def merge_papers(existing: Paper, incoming: Paper) -> Paper:
    """Fusiona dos registros del mismo trabajo preservando la metadata más completa."""
    # Elegir abstract no vacío más largo
    abs_existing = (existing.abstract or "").strip()
    abs_incoming = (incoming.abstract or "").strip()
    merged_abstract: str | None
    if len(abs_incoming) > len(abs_existing):
        merged_abstract = abs_incoming or None
    else:
        merged_abstract = abs_existing or None

    # Preferir DOI normalizado existente o entrante; si entra versión publicada sobre preprint, priorizarla
    doi_existing = normalize_doi(existing.doi)
    doi_incoming = normalize_doi(incoming.doi)
    incoming_upgrades_preprint = existing.is_preprint and not incoming.is_preprint
    incoming_is_intl_twin = (
        not existing.is_preprint
        and not incoming.is_preprint
        and _are_twin_journal_editions(existing.journal, incoming.journal)
        and "international" in normalize_journal_name(incoming.journal)
        and "international" not in normalize_journal_name(existing.journal)
    )

    if incoming_upgrades_preprint or incoming_is_intl_twin:
        merged_doi = doi_incoming or doi_existing
        merged_journal = incoming.journal or existing.journal
        merged_url = incoming.url or (f"https://doi.org/{merged_doi}" if merged_doi else existing.url)
        merged_date = incoming.published_date or existing.published_date
        merged_is_preprint = False
        merged_source_name = incoming.source_name
        merged_source_id = incoming.source_id
    else:
        merged_doi = doi_existing or doi_incoming
        merged_journal = existing.journal or incoming.journal
        if existing.journal and "preprint" in existing.journal.lower() and incoming.journal and "preprint" not in incoming.journal.lower():
            merged_journal = incoming.journal
        merged_url = existing.url or incoming.url
        merged_date = existing.published_date or incoming.published_date
        merged_is_preprint = existing.is_preprint and incoming.is_preprint
        merged_source_name = existing.source_name
        merged_source_id = existing.source_id

    merged_arxiv = normalize_arxiv_id(existing.arxiv_id) or normalize_arxiv_id(incoming.arxiv_id)
    merged_oa_url = existing.oa_url or incoming.oa_url

    # Preferir el título más descriptivo / limpio
    merged_title = existing.title
    if len(incoming.title.strip()) > len(existing.title.strip()):
        merged_title = incoming.title.strip()

    # Elegir la lista de autores más rica
    if _author_richness_score(incoming.authors) > _author_richness_score(existing.authors):
        merged_authors = list(incoming.authors)
    else:
        merged_authors = list(existing.authors)

    # Unión ordenada de topics sin duplicados (case-insensitive)
    seen_topics: set[str] = set()
    merged_topics: list[str] = []
    for topic in list(existing.topics) + list(incoming.topics):
        key = topic.strip().lower()
        if key and key not in seen_topics:
            seen_topics.add(key)
            merged_topics.append(topic.strip())

    # Máximo número de citas conocido
    cites_values = [v for v in (existing.cited_by_count, incoming.cited_by_count) if v is not None]
    merged_cites = max(cites_values) if cites_values else None

    return Paper(
        title=merged_title,
        source_name=merged_source_name,
        source_id=merged_source_id,
        url=merged_url,
        published_date=merged_date,
        authors=merged_authors,
        journal=merged_journal,
        abstract=merged_abstract,
        doi=merged_doi,
        arxiv_id=merged_arxiv,
        oa_url=merged_oa_url,
        topics=merged_topics,
        cited_by_count=merged_cites,
        is_preprint=merged_is_preprint,
    )
