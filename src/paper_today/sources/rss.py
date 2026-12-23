"""Adaptador para feeds RSS/RDF/Atom oficiales de revistas científicas.

Soporta los tres formatos reales más frecuentes en editoriales:
- RSS 2.0 (ej. ScienceDirect / Elsevier *Articles in Press*).
- RSS 1.0 / RDF (ej. APS *Physical Review B*, con DOI y abstract completo).
- Atom genérico.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlunsplit

import httpx

from paper_today.config import AppConfig
from paper_today.models import AuthorRef, Paper
from paper_today.sources.base import SourceAdapter, SourceError

_RSS1_NS = "http://purl.org/rss/1.0/"
_RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_ATOM_NS = "http://www.w3.org/2005/Atom"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_PRISM_NS = "http://prismstandard.org/namespaces/basic/2.0/"
_CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"

_DOI_RE = re.compile(r"(10\.\d{4,9}/[^\s&?#<>\"']+)", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MULTISPACE_RE = re.compile(r"\s+")
_SD_PUBDATE_RE = re.compile(r"Publication\s+date:\s*([A-Za-z]+\s+\d{4}|\d{1,2}\s+[A-Za-z]+\s+\d{4})", re.IGNORECASE)
_SD_AUTHORS_RE = re.compile(r"Author\(s\):\s*([^<\n]+)", re.IGNORECASE)
_APS_PUBLISHED_RE = re.compile(
    r"Published\s+(?:[A-Za-z]{3,9}\s+)?([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})",
    re.IGNORECASE,
)
_APS_FOOTER_RE = re.compile(r"\[[^\]]+\]\s*Published\s+.+$", re.IGNORECASE)
_EMAIL_LIKE_RE = re.compile(r"\S+@\S+")


def _strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = _HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return _MULTISPACE_RE.sub(" ", text).strip()


def _clean_url_tracking(url: str | None) -> str:
    if not url:
        return ""
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return url.strip()
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _find_child_text(element: ET.Element, names: tuple[str, ...]) -> str | None:
    """Busca texto en hijos directos por nombre exacto (con namespace o local)."""
    for child in element:
        if child.tag in names or _local_name(child.tag) in names:
            if child.text and child.text.strip():
                return child.text.strip()
    return None


def _find_all_children_text(element: ET.Element, names: tuple[str, ...]) -> list[str]:
    values: list[str] = []
    for child in element:
        if child.tag in names or _local_name(child.tag) in names:
            if child.text and child.text.strip():
                values.append(child.text.strip())
    return values


def _extract_doi(candidates: list[str | None]) -> str | None:
    for raw in candidates:
        if not raw:
            continue
        match = _DOI_RE.search(raw)
        if match:
            doi = match.group(1).rstrip(".,;)]}")
            return doi.lower()
    return None


def _parse_date(raw_values: list[str | None], description_text: str) -> date | None:
    for raw in raw_values:
        if not raw:
            continue
        value = raw.strip()
        # 1. ISO date (YYYY-MM-DD...)
        if len(value) >= 10 and value[4] == "-" and value[7] == "-":
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                pass
        # 2. RFC 2822 (RSS pubDate)
        try:
            return parsedate_to_datetime(value).date()
        except (TypeError, ValueError):
            pass

    # 3. ScienceDirect: "Publication date: February 2027"
    sd_match = _SD_PUBDATE_RE.search(description_text)
    if sd_match:
        token = sd_match.group(1).strip()
        for fmt in ("%B %Y", "%b %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(token, fmt).date()
            except ValueError:
                continue

    # 4. APS: "[Phys. Rev. B ...] Published Wed Dec 23, 2026"
    aps_match = _APS_PUBLISHED_RE.search(description_text)
    if aps_match:
        token = aps_match.group(1).replace(",", "").strip()
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return datetime.strptime(token, fmt).date()
            except ValueError:
                continue

    return None


def _split_author_string(raw_authors: str) -> list[str]:
    text = raw_authors.replace(" and ", ", ").replace(";", ",")
    names: list[str] = []
    for part in text.split(","):
        cleaned = _MULTISPACE_RE.sub(" ", part).strip(" .")
        if cleaned and not _EMAIL_LIKE_RE.search(cleaned):
            names.append(cleaned)
    return names


def _build_author_refs(names: list[str]) -> list[AuthorRef]:
    total = len(names)
    refs: list[AuthorRef] = []
    for idx, name in enumerate(names):
        if total == 1 or idx == 0:
            position = "first"
        elif idx == total - 1:
            position = "last"
        else:
            position = "middle"
        refs.append(AuthorRef(name=name, position=position))
    return refs


def _extract_authors(entry: ET.Element, description_raw: str) -> list[AuthorRef]:
    # Atom <author><name>
    atom_names: list[str] = []
    for author_el in entry.findall(f"{{{_ATOM_NS}}}author"):
        name = author_el.findtext(f"{{{_ATOM_NS}}}name")
        if name and name.strip():
            atom_names.append(name.strip())
    if atom_names:
        return _build_author_refs(atom_names)

    # Dublin Core <dc:creator> (puede venir repetido o como lista separada por comas)
    creators = _find_all_children_text(entry, (f"{{{_DC_NS}}}creator", "creator", "author"))
    parsed_names: list[str] = []
    for creator in creators:
        cleaned = _strip_html(creator)
        if not cleaned or _EMAIL_LIKE_RE.search(cleaned):
            continue
        if "," in cleaned or " and " in cleaned:
            parsed_names.extend(_split_author_string(cleaned))
        else:
            parsed_names.append(cleaned)
    if parsed_names:
        return _build_author_refs(parsed_names)

    # ScienceDirect / APS: "Author(s): ..." dentro de <description>
    desc_unescaped = html.unescape(description_raw)
    match = _SD_AUTHORS_RE.search(desc_unescaped)
    if match:
        return _build_author_refs(_split_author_string(_strip_html(match.group(1))))

    return []


def _extract_abstract(description_raw: str, content_raw: str) -> str | None:
    """Extrae un abstract limpio evitando guardar metadata de ScienceDirect."""
    desc_unescaped = html.unescape(description_raw or "")
    content_unescaped = html.unescape(content_raw or "")

    # ScienceDirect solo incluye <p>Publication date: ...</p><p><b>Source:</b> ...</p><p>Author(s): ...</p>
    sd_plain = _strip_html(desc_unescaped)
    if sd_plain.lower().startswith("publication date:") and "source:" in sd_plain.lower():
        return None

    candidate = desc_unescaped if desc_unescaped.strip() else content_unescaped
    plain = _strip_html(candidate)
    if not plain:
        return None

    # Quitar encabezado "Author(s): ..." si está seguido de un párrafo o texto
    if re.search(r"Author\(s\):", candidate, re.IGNORECASE):
        # Si hay etiquetas <p>...</p>, tomar el contenido de párrafos que no sean metadata
        paragraphs = re.findall(r"<p[^>]*>(.*?)</p>", candidate, flags=re.IGNORECASE | re.DOTALL)
        kept: list[str] = []
        for para in paragraphs:
            para_plain = _strip_html(para)
            low = para_plain.lower()
            if not para_plain:
                continue
            if low.startswith("author(s):") or low.startswith("publication date:") or low.startswith("source:"):
                continue
            kept.append(para_plain)
        plain = " ".join(kept).strip()

    # Quitar footer típico de APS "[Phys. Rev. B ...] Published ..."
    plain = _APS_FOOTER_RE.sub("", plain).strip()
    if len(plain) < 40:
        return None
    return plain


def _extract_atom_link(entry: ET.Element) -> str:
    for link in entry.findall(f"{{{_ATOM_NS}}}link"):
        rel = (link.attrib.get("rel") or "alternate").lower()
        href = link.attrib.get("href")
        if rel == "alternate" and href:
            return href.strip()
    for link in entry.findall(f"{{{_ATOM_NS}}}link"):
        href = link.attrib.get("href")
        if href:
            return href.strip()
    return ""


def parse_rss_feed(
    xml_text: str,
    journal_name: str | None = None,
    feed_url: str = "",
) -> list[Paper]:
    """Convierte un feed RSS 2.0, RSS 1.0/RDF o Atom en una lista de `Paper`.

    Es una función pura (sin red) para facilitar tests unitarios offline.
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise SourceError(f"No se pudo parsear el XML del feed RSS ({feed_url}): {exc}") from exc

    root_name = _local_name(root.tag).lower()

    # Detectar elementos de artículo según formato
    entries: list[ET.Element]
    detected_journal = journal_name
    if root_name == "feed":
        entries = root.findall(f"{{{_ATOM_NS}}}entry")
        if not detected_journal:
            detected_journal = _find_child_text(root, (f"{{{_ATOM_NS}}}title", "title"))
    elif root_name == "rdf":
        entries = [el for el in root if _local_name(el.tag).lower() == "item"]
        if not detected_journal:
            channel = next((el for el in root if _local_name(el.tag).lower() == "channel"), None)
            if channel is not None:
                detected_journal = _find_child_text(channel, (f"{{{_RSS1_NS}}}title", "title"))
    else:
        channel = root.find("channel")
        if channel is not None:
            entries = channel.findall("item")
            if not detected_journal:
                detected_journal = _find_child_text(channel, ("title",))
        else:
            entries = [el for el in root.iter() if _local_name(el.tag).lower() == "item"]

    if detected_journal:
        detected_journal = re.sub(
            r"^(ScienceDirect Publication:\s*|Recent Articles in\s*)",
            "",
            _strip_html(detected_journal),
            flags=re.IGNORECASE,
        ).strip()

    papers: list[Paper] = []
    for entry in entries:
        raw_title = _find_child_text(entry, ("title", f"{{{_RSS1_NS}}}title", f"{{{_ATOM_NS}}}title"))
        title = _strip_html(raw_title)
        if not title:
            continue

        rdf_about = entry.attrib.get(f"{{{_RDF_NS}}}about")
        raw_link = (
            _find_child_text(entry, ("link", f"{{{_RSS1_NS}}}link"))
            or _extract_atom_link(entry)
            or rdf_about
            or ""
        )
        clean_link = _clean_url_tracking(raw_link)
        guid = _find_child_text(entry, ("guid", "id", f"{{{_ATOM_NS}}}id"))
        prism_doi = _find_child_text(entry, (f"{{{_PRISM_NS}}}doi", "doi"))
        dc_id = _find_child_text(entry, (f"{{{_DC_NS}}}identifier", "identifier"))

        doi = _extract_doi([prism_doi, dc_id, rdf_about, raw_link, guid])
        url = f"https://doi.org/{doi}" if doi else (clean_link or _clean_url_tracking(guid) or feed_url)
        source_id = doi or _clean_url_tracking(guid) or clean_link or title[:80]

        desc_raw = (
            _find_child_text(
                entry,
                ("description", f"{{{_RSS1_NS}}}description", f"{{{_ATOM_NS}}}summary"),
            )
            or ""
        )
        content_raw = (
            _find_child_text(
                entry,
                (f"{{{_CONTENT_NS}}}encoded", "encoded", f"{{{_ATOM_NS}}}content"),
            )
            or ""
        )
        desc_plain = _strip_html(desc_raw)

        published_date = _parse_date(
            [
                _find_child_text(entry, (f"{{{_DC_NS}}}date", "date")),
                _find_child_text(entry, (f"{{{_PRISM_NS}}}publicationDate", f"{{{_PRISM_NS}}}coverDate")),
                _find_child_text(entry, ("pubDate", f"{{{_ATOM_NS}}}published", f"{{{_ATOM_NS}}}updated")),
            ],
            description_text=desc_plain,
        )

        authors = _extract_authors(entry, desc_raw)
        abstract = _extract_abstract(desc_raw, content_raw)

        papers.append(
            Paper(
                title=title,
                source_name="rss",
                source_id=source_id,
                url=url,
                published_date=published_date,
                authors=authors,
                journal=detected_journal or None,
                abstract=abstract,
                doi=doi,
                is_preprint=False,
            )
        )

    return papers


class RssSource(SourceAdapter):
    """Consulta feeds RSS oficiales (*Articles in Press / ASAP*) de revistas."""

    def __init__(self, config: AppConfig | None = None) -> None:
        self.config = config or AppConfig.from_env()
        self._client = httpx.Client(
            timeout=self.config.request_timeout,
            follow_redirects=True,
            headers={
                "User-Agent": f"PaperToday/0.3 (mailto:{self.config.openalex_email})",
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.5",
            },
        )

    @property
    def name(self) -> str:
        return "rss"

    def close(self) -> None:
        self._client.close()

    def fetch_feed(
        self,
        feed_url: str,
        journal_name: str | None = None,
        limit: int = 40,
    ) -> list[Paper]:
        url = feed_url.strip()
        if not url:
            return []
        try:
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            raise SourceError(f"Error de red al consultar RSS ({url}): {exc}") from exc

        if response.status_code >= 400:
            raise SourceError(f"Feed RSS devolvió HTTP {response.status_code} ({url})")

        papers = parse_rss_feed(response.text, journal_name=journal_name, feed_url=url)
        return papers[:limit] if limit > 0 else papers

    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 180,
        limit: int = 15,
    ) -> list[Paper]:
        """Los feeds RSS son por revista; usar `fetch_feed(url, journal_name)`."""
        return []
