"""Adaptador para la API Atom pública de arXiv (https://export.arxiv.org/api/query)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

import httpx

from paper_today.config import AppConfig
from paper_today.models import AuthorRef, Paper
from paper_today.sources.base import SourceAdapter, SourceError

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = "http://www.w3.org/2005/Atom"
ARXIV_NS = "http://arxiv.org/schemas/atom"
NS = {"atom": ATOM_NS, "arxiv": ARXIV_NS}

_OPERATOR_RE = re.compile(r"\b(all|ti|abs|au|cat|co|jr|rn):")


def _clean_text(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = " ".join(text.split()).strip()
    return cleaned or None


def _extract_arxiv_id(raw_id: str | None) -> str:
    if not raw_id:
        return ""
    value = raw_id.strip()
    for prefix in ("https://arxiv.org/abs/", "http://arxiv.org/abs/"):
        if value.startswith(prefix):
            return value[len(prefix) :]
    return value.rstrip("/").split("/")[-1]


def parse_atom_feed(xml_text: str) -> list[Paper]:
    """Convierte el XML Atom de arXiv en una lista de objetos `Paper`.

    Es una función pura (sin red) para facilitar pruebas unitarias offline.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SourceError(f"No se pudo parsear el XML devuelto por arXiv: {exc}") from exc

    papers: list[Paper] = []
    for entry in root.findall("atom:entry", NS):
        raw_id = entry.findtext("atom:id", default="", namespaces=NS)
        arxiv_id = _extract_arxiv_id(raw_id)
        if not arxiv_id:
            continue

        # arXiv devuelve una entrada de error con id conteniendo 'api/errors' cuando hay mala query
        if "api/errors" in raw_id:
            error_msg = _clean_text(entry.findtext("atom:summary", namespaces=NS)) or "Error desconocido"
            raise SourceError(f"arXiv reportó un error en la consulta: {error_msg}")

        title = _clean_text(entry.findtext("atom:title", namespaces=NS)) or "Sin título"
        abstract = _clean_text(entry.findtext("atom:summary", namespaces=NS))

        published_raw = entry.findtext("atom:published", namespaces=NS)
        published_date: date | None = None
        if published_raw:
            try:
                published_date = date.fromisoformat(published_raw[:10])
            except ValueError:
                published_date = None

        author_elems = entry.findall("atom:author", NS)
        total_authors = len(author_elems)
        authors: list[AuthorRef] = []
        for idx, author_el in enumerate(author_elems):
            name = _clean_text(author_el.findtext("atom:name", namespaces=NS)) or "Autor desconocido"
            affil = _clean_text(author_el.findtext("arxiv:affiliation", namespaces=NS))
            if total_authors == 1 or idx == 0:
                position = "first"
            elif idx == total_authors - 1:
                position = "last"
            else:
                position = "middle"
            authors.append(
                AuthorRef(
                    name=name,
                    position=position,
                    institution=affil,
                )
            )

        doi_raw = _clean_text(entry.findtext("arxiv:doi", namespaces=NS))
        journal_ref = _clean_text(entry.findtext("arxiv:journal_ref", namespaces=NS))

        topics: list[str] = []
        for cat in entry.findall("atom:category", NS):
            term = cat.attrib.get("term")
            if term and term not in topics:
                topics.append(term)

        url = f"https://arxiv.org/abs/{arxiv_id}"
        oa_url: str | None = None
        for link in entry.findall("atom:link", NS):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                oa_url = link.attrib.get("href")
                break
        if oa_url is None:
            oa_url = f"https://arxiv.org/pdf/{arxiv_id}"

        papers.append(
            Paper(
                title=title,
                source_name="arxiv",
                source_id=arxiv_id,
                url=url,
                published_date=published_date,
                authors=authors,
                journal=journal_ref or "arXiv (preprint)",
                abstract=abstract,
                doi=doi_raw,
                arxiv_id=arxiv_id,
                oa_url=oa_url,
                topics=topics,
                is_preprint=True,
            )
        )

    return papers


class ArxivSource(SourceAdapter):
    """Consulta preprints recientes en arXiv usando su API Atom oficial."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.from_env()
        self._client = httpx.Client(
            timeout=self.config.request_timeout,
            headers={
                "User-Agent": f"PaperToday/0.1 (mailto:{self.config.openalex_email})",
            },
            follow_redirects=True,
        )

    @property
    def name(self) -> str:
        return "arxiv"

    def close(self) -> None:
        self._client.close()

    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 365,
        limit: int = 15,
    ) -> list[Paper]:
        """Busca preprints ordenados por fecha de envío más reciente."""
        clean_query = query.strip()
        if not clean_query:
            return []

        if _OPERATOR_RE.search(clean_query):
            search_query = clean_query
        elif " " in clean_query:
            search_query = f'all:"{clean_query}"'
        else:
            search_query = f"all:{clean_query}"

        try:
            response = self._client.get(
                ARXIV_API_URL,
                params={
                    "search_query": search_query,
                    "start": 0,
                    "max_results": limit,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                },
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"Error de red al consultar arXiv: {exc}") from exc

        if response.status_code >= 400:
            raise SourceError(f"arXiv devolvió HTTP {response.status_code}: {response.text[:300]}")

        papers = parse_atom_feed(response.text)
        if days_back > 0:
            cutoff = date.today() - timedelta(days=days_back)
            papers = [p for p in papers if p.published_date is None or p.published_date >= cutoff]
        return papers
