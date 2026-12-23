"""Adaptador para la API abierta de OpenAlex (https://api.openalex.org)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx

from paper_today.config import AppConfig
from paper_today.models import AuthorProfile, AuthorRef, JournalProfile, Paper
from paper_today.sources.base import SourceAdapter, SourceError

OPENALEX_BASE_URL = "https://api.openalex.org"


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """Reconstruye el abstract a partir del formato `abstract_inverted_index` de OpenAlex.

    OpenAlex no guarda el texto corrido por razones de licencia, sino un diccionario
    donde cada clave es una palabra y su valor es la lista de posiciones donde aparece.
    """
    if not inverted_index:
        return None

    positions: list[tuple[int, str]] = []
    for word, indices in inverted_index.items():
        if not isinstance(indices, list):
            continue
        for pos in indices:
            positions.append((pos, word))

    if not positions:
        return None

    positions.sort(key=lambda item: item[0])
    text = " ".join(word for _, word in positions).strip()
    return text or None


def _normalize_doi(raw_doi: str | None) -> str | None:
    """Quita el prefijo https://doi.org/ para guardar el DOI limpio."""
    if not raw_doi:
        return None
    doi = raw_doi.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.lower().startswith(prefix):
            doi = doi[len(prefix) :].strip()
    return doi or None


def _short_openalex_id(full_id: str | None) -> str | None:
    """Convierte 'https://openalex.org/A12345' en 'A12345'."""
    if not full_id:
        return None
    return full_id.rstrip("/").split("/")[-1] or None


def _parse_iso_date(raw_date: str | None) -> date | None:
    if not raw_date:
        return None
    try:
        return date.fromisoformat(raw_date[:10])
    except ValueError:
        return None


def _sanitize_filter_value(value: str) -> str:
    """Evita comas sueltas que OpenAlex interpreta como separador de filtros."""
    return " ".join(value.replace(",", " ").split()).strip()


class OpenAlexSource(SourceAdapter):
    """Consulta autores, revistas y trabajos científicos en OpenAlex."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.from_env()
        self._client = httpx.Client(
            base_url=OPENALEX_BASE_URL,
            timeout=self.config.request_timeout,
            headers={
                "User-Agent": f"PaperToday/0.1 (mailto:{self.config.openalex_email})",
                "Accept": "application/json",
            },
        )
        self.last_notice: str | None = None

    @property
    def name(self) -> str:
        return "openalex"

    def close(self) -> None:
        self._client.close()

    def _get_json(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        request_params = dict(params)
        if self.config.openalex_api_key:
            request_params["api_key"] = self.config.openalex_api_key

        try:
            response = self._client.get(path, params=request_params)
        except httpx.HTTPError as exc:
            raise SourceError(f"Error de red al consultar OpenAlex ({path}): {exc}") from exc

        if response.status_code in (403, 429):
            raise SourceError(
                f"OpenAlex devolvió HTTP {response.status_code} (límite de cuota o acceso). "
                "Configurá una API key gratuita en .env como OPENALEX_API_KEY "
                "(https://openalex.org/settings/api) y volvé a intentar."
            )

        if response.status_code >= 400:
            detail = response.text[:300].strip()
            raise SourceError(
                f"OpenAlex devolvió HTTP {response.status_code} en {path}: {detail}"
            )

        data = response.json()
        meta = data.get("meta") if isinstance(data, dict) else None
        if isinstance(meta, dict) and meta.get("notice"):
            self.last_notice = str(meta["notice"])
        return data

    def search_authors(self, name: str, limit: int = 5) -> list[AuthorProfile]:
        """Busca perfiles de investigadores por nombre."""
        data = self._get_json(
            "/authors",
            params={
                "search": name,
                "per-page": limit,
            },
        )
        profiles: list[AuthorProfile] = []
        for raw in data.get("results", []):
            institutions = raw.get("last_known_institutions") or []
            inst = institutions[0] if institutions else None
            if inst is None and isinstance(raw.get("last_known_institution"), dict):
                inst = raw["last_known_institution"]

            orcid_raw = raw.get("orcid")
            orcid = orcid_raw.rstrip("/").split("/")[-1] if orcid_raw else None
            profiles.append(
                AuthorProfile(
                    openalex_id=_short_openalex_id(raw.get("id")) or "",
                    display_name=raw.get("display_name") or "Sin nombre",
                    orcid=orcid,
                    institution=inst.get("display_name") if isinstance(inst, dict) else None,
                    country_code=inst.get("country_code") if isinstance(inst, dict) else None,
                    works_count=int(raw.get("works_count") or 0),
                    cited_by_count=int(raw.get("cited_by_count") or 0),
                )
            )
        return profiles

    def search_journals(self, name: str, limit: int = 5) -> list[JournalProfile]:
        """Busca revistas científicas por nombre en OpenAlex (`/sources`)."""
        data = self._get_json(
            "/sources",
            params={
                "search": name,
                "per-page": limit,
            },
        )
        profiles: list[JournalProfile] = []
        for raw in data.get("results", []):
            issn = raw.get("issn_l")
            if not issn:
                issn_list = raw.get("issn") or []
                issn = issn_list[0] if issn_list else None
            profiles.append(
                JournalProfile(
                    name=raw.get("display_name") or "Sin nombre",
                    issn=issn,
                    openalex_id=_short_openalex_id(raw.get("id")),
                    publisher=raw.get("host_organization_name"),
                )
            )
        return profiles

    def fetch_by_author_id(self, author_id: str, limit: int = 5) -> list[Paper]:
        """Trae los papers más recientes de un autor usando su ID de OpenAlex."""
        short_id = _short_openalex_id(author_id) or author_id
        data = self._get_json(
            "/works",
            params={
                "filter": f"authorships.author.id:{short_id}",
                "sort": "publication_date:desc",
                "per-page": limit,
            },
        )
        return [self._parse_work(raw) for raw in data.get("results", [])]

    def fetch_by_author_ids(
        self,
        author_ids: list[str],
        days_back: int = 365,
        limit: int = 50,
    ) -> list[Paper]:
        """Trae papers recientes de varios autores en UNA sola llamada (ahorra cuota)."""
        cleaned = [(_short_openalex_id(aid) or "").strip() for aid in author_ids]
        cleaned = [aid for aid in cleaned if aid]
        if not cleaned:
            return []

        from_date = (date.today() - timedelta(days=days_back)).isoformat()
        joined = "|".join(cleaned)
        data = self._get_json(
            "/works",
            params={
                "filter": f"authorships.author.id:{joined},from_publication_date:{from_date}",
                "sort": "publication_date:desc",
                "per-page": min(limit, 100),
            },
        )
        return [self._parse_work(raw) for raw in data.get("results", [])]

    def get_author_profile(self, author_id: str) -> AuthorProfile | None:
        """Obtiene un perfil puntual por ID de OpenAlex (operación gratuita: 0 créditos)."""
        short_id = (_short_openalex_id(author_id) or "").strip()
        if not short_id:
            return None
        try:
            raw = self._get_json(f"/authors/{short_id}", params={})
        except SourceError as exc:
            if "HTTP 404" in str(exc):
                return None
            raise

        institutions = raw.get("last_known_institutions") or []
        inst = institutions[0] if institutions else None
        if inst is None and isinstance(raw.get("last_known_institution"), dict):
            inst = raw["last_known_institution"]

        orcid_raw = raw.get("orcid")
        orcid = orcid_raw.rstrip("/").split("/")[-1] if orcid_raw else None
        return AuthorProfile(
            openalex_id=_short_openalex_id(raw.get("id")) or short_id,
            display_name=raw.get("display_name") or "Sin nombre",
            orcid=orcid,
            institution=inst.get("display_name") if isinstance(inst, dict) else None,
            country_code=inst.get("country_code") if isinstance(inst, dict) else None,
            works_count=int(raw.get("works_count") or 0),
            cited_by_count=int(raw.get("cited_by_count") or 0),
        )

    def fetch_author_works_for_network(self, author_id: str, limit: int = 100) -> list[Paper]:
        """Trae hasta 100 papers livianos de un autor en 1 llamada para armar su red de coautoría."""
        short_id = (_short_openalex_id(author_id) or "").strip()
        if not short_id:
            return []
        data = self._get_json(
            "/works",
            params={
                "filter": f"authorships.author.id:{short_id}",
                "sort": "publication_date:desc",
                "per-page": min(max(limit, 1), 100),
                "select": "id,doi,title,publication_date,cited_by_count,primary_location,authorships,type,ids",
            },
        )
        return [self._parse_work(raw) for raw in data.get("results", [])]

    def fetch_signature_papers_for_authors(
        self,
        author_ids: list[str],
        max_authors_per_paper: int = 25,
    ) -> dict[str, dict[str, Any]]:
        """Obtiene en 1 sola llamada batcheada el paper más citado de cada autor candidato."""
        cleaned = [(_short_openalex_id(aid) or "").strip().upper() for aid in author_ids]
        cleaned = list(dict.fromkeys(aid for aid in cleaned if aid.startswith("A")))[:15]
        if not cleaned:
            return {}

        target_set = set(cleaned)
        joined = "|".join(cleaned)
        data = self._get_json(
            "/works",
            params={
                "filter": f"authorships.author.id:{joined}",
                "sort": "cited_by_count:desc",
                "per-page": 60,
                "select": "id,doi,title,publication_year,cited_by_count,primary_location,authorships",
            },
        )

        best_by_author: dict[str, dict[str, Any]] = {}
        for raw in data.get("results", []):
            authorships = raw.get("authorships") or []
            if max_authors_per_paper > 0 and len(authorships) > max_authors_per_paper:
                continue
            title = " ".join(str(raw.get("title") or "").split()).strip()
            if not title:
                continue
            doi = _normalize_doi(raw.get("doi"))
            primary = raw.get("primary_location") or {}
            source_info = primary.get("source") or {}
            url = (
                f"https://doi.org/{doi}"
                if doi
                else (primary.get("landing_page_url") or raw.get("id") or "")
            )
            cites = int(raw.get("cited_by_count") or 0)
            entry = {
                "title": title,
                "year": raw.get("publication_year"),
                "journal": source_info.get("display_name") or "",
                "url": url,
                "cited_by_count": cites,
            }
            for auth in authorships:
                aid = (_short_openalex_id((auth.get("author") or {}).get("id")) or "").upper()
                if aid not in target_set:
                    continue
                prev = best_by_author.get(aid)
                if prev is None or cites > int(prev.get("cited_by_count") or 0):
                    best_by_author[aid] = entry

        return best_by_author

    def fetch_cited_authors_for_dois(
        self,
        dois: list[str],
        max_refs: int = 35,
        max_authors_per_paper: int = 20,
    ) -> list[dict[str, Any]]:
        """Devuelve autores frecuentemente citados en una lista de DOIs (papers guardados)."""
        cleaned_dois = [_normalize_doi(d) for d in dois]
        cleaned_dois = list(dict.fromkeys(d for d in cleaned_dois if d))[:10]
        if not cleaned_dois:
            return []

        doi_filter = "|".join(cleaned_dois)
        saved_data = self._get_json(
            "/works",
            params={
                "filter": f"doi:{doi_filter}",
                "per-page": len(cleaned_dois),
                "select": "id,doi,title,referenced_works",
            },
        )

        ref_to_citing_titles: dict[str, list[str]] = {}
        for raw in saved_data.get("results", []):
            citing_title = " ".join(str(raw.get("title") or "").split()).strip()
            for ref_url in raw.get("referenced_works") or []:
                ref_id = (_short_openalex_id(ref_url) or "").upper()
                if not ref_id.startswith("W"):
                    continue
                ref_to_citing_titles.setdefault(ref_id, []).append(citing_title)

        if not ref_to_citing_titles:
            return []

        # Priorizar referencias compartidas por más de un paper guardado
        ranked_refs = sorted(
            ref_to_citing_titles.items(),
            key=lambda item: -len(item[1]),
        )[:max_refs]
        ref_ids = [rid for rid, _ in ranked_refs]
        refs_data = self._get_json(
            "/works",
            params={
                "filter": f"openalex:{'|'.join(ref_ids)}",
                "per-page": len(ref_ids),
                "select": "id,title,authorships",
            },
        )

        cited_authors: dict[str, dict[str, Any]] = {}
        for raw in refs_data.get("results", []):
            authorships = raw.get("authorships") or []
            if max_authors_per_paper > 0 and len(authorships) > max_authors_per_paper:
                continue
            ref_id = (_short_openalex_id(raw.get("id")) or "").upper()
            citing_titles = ref_to_citing_titles.get(ref_id, [])
            for auth in authorships:
                a_data = auth.get("author") or {}
                aid = (_short_openalex_id(a_data.get("id")) or "").upper()
                if not aid.startswith("A"):
                    continue
                insts = auth.get("institutions") or []
                inst = insts[0] if insts else None
                orcid_raw = a_data.get("orcid")
                orcid = orcid_raw.rstrip("/").split("/")[-1] if orcid_raw else None
                entry = cited_authors.get(aid)
                if entry is None:
                    entry = {
                        "openalex_id": aid,
                        "name": a_data.get("display_name") or "Autor desconocido",
                        "orcid": orcid,
                        "institution": inst.get("display_name") if isinstance(inst, dict) else None,
                        "country_code": inst.get("country_code") if isinstance(inst, dict) else None,
                        "citing_saved_titles": [],
                    }
                    cited_authors[aid] = entry
                else:
                    if not entry["institution"] and isinstance(inst, dict) and inst.get("display_name"):
                        entry["institution"] = inst.get("display_name")
                    if not entry["country_code"] and isinstance(inst, dict) and inst.get("country_code"):
                        entry["country_code"] = inst.get("country_code")
                    if not entry["orcid"] and orcid:
                        entry["orcid"] = orcid
                for ct in citing_titles:
                    if ct and ct not in entry["citing_saved_titles"]:
                        entry["citing_saved_titles"].append(ct)

        return list(cited_authors.values())

    def fetch_by_journals(
        self,
        issns: list[str],
        search_query: str | None = None,
        title_and_abstract_query: str | None = None,
        days_back: int = 180,
        limit: int = 15,
    ) -> list[Paper]:
        """Trae papers recientes filtrados por una lista de ISSN de revistas."""
        if not issns:
            return []

        from_date = (date.today() - timedelta(days=days_back)).isoformat()
        issn_filter = "|".join(issn.strip() for issn in issns if issn.strip())
        filters = [
            f"primary_location.source.issn:{issn_filter}",
            f"from_publication_date:{from_date}",
        ]
        if title_and_abstract_query and title_and_abstract_query.strip():
            safe_q = _sanitize_filter_value(title_and_abstract_query)
            filters.append(f"title_and_abstract.search:{safe_q}")

        params: dict[str, Any] = {
            "filter": ",".join(filters),
            "sort": "publication_date:desc",
            "per-page": min(limit, 100),
        }
        if search_query and search_query.strip() and not title_and_abstract_query:
            params["search"] = search_query.strip()

        data = self._get_json("/works", params=params)
        return [self._parse_work(raw) for raw in data.get("results", [])]

    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 180,
        limit: int = 15,
        title_and_abstract_only: bool = True,
    ) -> list[Paper]:
        """Busca papers recientes por palabras clave en OpenAlex.

        Por defecto usa `title_and_abstract.search` para evitar menciones incidentales
        en el texto completo o referencias.
        """
        from_date = (date.today() - timedelta(days=days_back)).isoformat()
        params: dict[str, Any]
        if title_and_abstract_only:
            safe_q = _sanitize_filter_value(query)
            params = {
                "filter": f"title_and_abstract.search:{safe_q},from_publication_date:{from_date}",
                "sort": "publication_date:desc",
                "per-page": min(limit, 100),
            }
        else:
            params = {
                "search": query,
                "filter": f"from_publication_date:{from_date}",
                "sort": "publication_date:desc",
                "per-page": min(limit, 100),
            }

        data = self._get_json("/works", params=params)
        return [self._parse_work(raw) for raw in data.get("results", [])]

    def _parse_work(self, raw: dict[str, Any]) -> Paper:
        """Convierte un objeto JSON `work` de OpenAlex en nuestro modelo `Paper`."""
        openalex_id = _short_openalex_id(raw.get("id")) or ""
        doi = _normalize_doi(raw.get("doi"))

        primary_location = raw.get("primary_location") or {}
        source_info = primary_location.get("source") or {}
        journal_name = source_info.get("display_name")

        open_access = raw.get("open_access") or {}
        oa_url = open_access.get("oa_url") or None

        landing_url = primary_location.get("landing_page_url")
        if doi:
            url = f"https://doi.org/{doi}"
        elif landing_url:
            url = landing_url
        else:
            url = raw.get("id") or f"https://openalex.org/{openalex_id}"

        authors: list[AuthorRef] = []
        for authorship in raw.get("authorships") or []:
            author_data = authorship.get("author") or {}
            institutions = authorship.get("institutions") or []
            inst = institutions[0] if institutions else None
            orcid_raw = author_data.get("orcid")
            orcid = orcid_raw.rstrip("/").split("/")[-1] if orcid_raw else None
            authors.append(
                AuthorRef(
                    name=author_data.get("display_name") or "Autor desconocido",
                    openalex_id=_short_openalex_id(author_data.get("id")),
                    orcid=orcid,
                    position=authorship.get("author_position"),
                    institution=inst.get("display_name") if isinstance(inst, dict) else None,
                    country_code=inst.get("country_code") if isinstance(inst, dict) else None,
                )
            )

        topics: list[str] = []
        for topic in raw.get("topics") or []:
            name = topic.get("display_name")
            if name and name not in topics:
                topics.append(name)

        abstract = reconstruct_abstract(raw.get("abstract_inverted_index"))
        work_type = str(raw.get("type") or "").lower()
        is_preprint = work_type == "preprint"

        ids = raw.get("ids") or {}
        arxiv_id: str | None = None
        if isinstance(ids, dict) and ids.get("arxiv"):
            arxiv_id = str(ids["arxiv"]).rstrip("/").split("/")[-1]

        title = " ".join(str(raw.get("title") or raw.get("display_name") or "Sin título").split())

        return Paper(
            title=title,
            source_name=self.name,
            source_id=openalex_id,
            url=url,
            published_date=_parse_iso_date(raw.get("publication_date")),
            authors=authors,
            journal=journal_name,
            abstract=abstract,
            doi=doi,
            arxiv_id=arxiv_id,
            oa_url=oa_url,
            topics=topics[:6],
            cited_by_count=int(raw["cited_by_count"]) if raw.get("cited_by_count") is not None else None,
            is_preprint=is_preprint,
        )
