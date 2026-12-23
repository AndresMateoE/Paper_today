"""Adaptador para la API REST pública y gratuita de Europe PMC.

Europe PMC indexa artículos de revistas (incl. ACS, Elsevier, Wiley, etc.) y preprints
(`source == "PPR"`), devolviendo con frecuencia abstracts completos y enlaces Open Access
sin requerir API key.
"""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Any

import httpx

from paper_today.config import AppConfig
from paper_today.models import AuthorRef, Paper
from paper_today.sources.base import SourceAdapter, SourceError

EUROPEPMC_SEARCH_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTISPACE_RE = re.compile(r"\s+")


def _clean_html(raw: str | None) -> str | None:
    if not raw:
        return None
    text = html.unescape(raw)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _MULTISPACE_RE.sub(" ", text).strip()
    return text or None


def _parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def parse_europepmc_response(payload: dict[str, Any]) -> list[Paper]:
    """Convierte la respuesta JSON de Europe PMC en una lista de `Paper`.

    Es una función pura (sin red) para facilitar tests unitarios offline.
    """
    result_list = (payload.get("resultList") or {}).get("result") or []
    papers: list[Paper] = []

    for item in result_list:
        if not isinstance(item, dict):
            continue
        title = _clean_html(item.get("title"))
        if not title:
            continue

        epmc_source = str(item.get("source") or "MED").strip()
        epmc_id = str(item.get("id") or "").strip()
        if not epmc_id:
            continue

        doi_raw = str(item.get("doi") or "").strip().lower() or None
        is_preprint = epmc_source.upper() == "PPR"
        abstract = _clean_html(item.get("abstractText"))

        journal_info = (item.get("journalInfo") or {}).get("journal") or {}
        journal_name = journal_info.get("title") or (
            "Europe PMC (preprint)" if is_preprint else item.get("bookOrReportDetails", {}).get("publisher")
        )

        pmcid = str(item.get("pmcid") or "").strip() or None
        is_oa = str(item.get("isOpenAccess") or "").upper() == "Y"
        oa_url: str | None = None
        if pmcid:
            oa_url = f"https://europepmc.org/article/PMC/{pmcid}"
        elif is_oa and doi_raw:
            oa_url = f"https://doi.org/{doi_raw}"

        url = f"https://doi.org/{doi_raw}" if doi_raw else f"https://europepmc.org/article/{epmc_source}/{epmc_id}"

        author_entries = (item.get("authorList") or {}).get("author") or []
        total_authors = len(author_entries)
        authors: list[AuthorRef] = []
        for idx, author_raw in enumerate(author_entries):
            if not isinstance(author_raw, dict):
                continue
            name = (
                author_raw.get("fullName")
                or author_raw.get("collectiveName")
                or "Autor desconocido"
            )
            orcid: str | None = None
            author_id = author_raw.get("authorId") or {}
            if isinstance(author_id, dict) and str(author_id.get("type") or "").upper() == "ORCID":
                orcid = str(author_id.get("value") or "").strip() or None

            aff_list = (author_raw.get("authorAffiliationDetailsList") or {}).get("authorAffiliation") or []
            institution = None
            if aff_list and isinstance(aff_list[0], dict):
                institution = aff_list[0].get("affiliation")

            if total_authors == 1 or idx == 0:
                position = "first"
            elif idx == total_authors - 1:
                position = "last"
            else:
                position = "middle"

            authors.append(
                AuthorRef(
                    name=str(name).strip(),
                    orcid=orcid,
                    position=position,
                    institution=str(institution).strip() if institution else None,
                )
            )

        published_date = _parse_iso_date(item.get("firstPublicationDate") or item.get("electronicPublicationDate"))
        cited_by_raw = item.get("citedByCount")
        cited_by = int(cited_by_raw) if cited_by_raw is not None else None

        papers.append(
            Paper(
                title=title,
                source_name="europepmc",
                source_id=f"{epmc_source}:{epmc_id}",
                url=url,
                published_date=published_date,
                authors=authors,
                journal=str(journal_name).strip() if journal_name else None,
                abstract=abstract,
                doi=doi_raw,
                oa_url=oa_url,
                cited_by_count=cited_by,
                is_preprint=is_preprint,
            )
        )

    return papers


class EuropePmcSource(SourceAdapter):
    """Consulta artículos recientes y preprints en Europe PMC (sin API key)."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.from_env()
        self._client = httpx.Client(
            timeout=self.config.request_timeout,
            headers={
                "User-Agent": f"PaperToday/0.3 (mailto:{self.config.openalex_email})",
                "Accept": "application/json",
            },
        )

    @property
    def name(self) -> str:
        return "europepmc"

    def close(self) -> None:
        self._client.close()

    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 180,
        limit: int = 25,
    ) -> list[Paper]:
        clean_query = query.strip()
        if not clean_query:
            return []

        full_query = clean_query
        if days_back > 0:
            today = date.today()
            start = today - timedelta(days=days_back)
            # Incluir +60 días para artículos ahead-of-print con fecha futura
            end = today + timedelta(days=60)
            full_query = f"({clean_query}) AND FIRST_PDATE:[{start.isoformat()} TO {end.isoformat()}]"

        try:
            response = self._client.get(
                EUROPEPMC_SEARCH_URL,
                params={
                    "query": full_query,
                    "format": "json",
                    "resultType": "core",
                    "pageSize": min(max(limit, 1), 50),
                    "sort": "P_PDATE_D desc",
                },
            )
        except httpx.HTTPError as exc:
            raise SourceError(f"Error de red al consultar Europe PMC: {exc}") from exc

        if response.status_code >= 400:
            raise SourceError(
                f"Europe PMC devolvió HTTP {response.status_code}: {response.text[:250]}"
            )

        return parse_europepmc_response(response.json())
