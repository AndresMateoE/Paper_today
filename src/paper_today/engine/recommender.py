"""Motor determinístico y explicable de recomendaciones de autores y revistas.

No usa APIs pagas ni LLMs: cruza 4 señales reales del grafo académico y tu SQLite local:
1. Coautoría con investigadores que ya seguís (`cached_networks` + papers locales).
2. Autores y revistas presentes en tus papers Guardados (`status='saved'`).
3. Autores frecuentemente citados en tus papers Guardados (`cited_authors_from_saved`).
4. Solapamiento temático con tus reglas de palabras clave de RMN.

Cada recomendación genera **una oración explicativa factual en español**.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from paper_today.engine.dedup import normalize_journal_name, normalize_title
from paper_today.models import (
    AuthorRecommendation,
    AuthorRef,
    FollowedAuthor,
    FollowedJournal,
    JournalRecommendation,
    Paper,
    StoredPaper,
)

_PREPRINT_OR_REPO_KEYWORDS: tuple[str, ...] = (
    "arxiv",
    "biorxiv",
    "medrxiv",
    "chemrxiv",
    "zenodo",
    "ssrn",
    "open archive",
    "preprint",
    "repository",
    "research square",
    "osf",
    "hal ",
    "hal-",
    "figshare",
    "ecs meeting abstracts",
    "universidade de",
)

_RMN_JOURNAL_KEYWORDS: tuple[str, ...] = (
    "magnetic resonance",
    "nmr",
    "spectroscop",
    "spin",
    "epr",
    "esr",
)


def _author_key(author: AuthorRef) -> str | None:
    if author.openalex_id and author.openalex_id.strip():
        return author.openalex_id.strip().rstrip("/").split("/")[-1].upper()
    norm = normalize_title(author.name)
    if not norm:
        return None
    return f"name:{norm}"


def _is_openalex_id(key: str) -> bool:
    return key.startswith("A") and key[1:].isdigit()


def _format_list_es(items: list[str], max_items: int = 3) -> str:
    unique = list(dict.fromkeys(x for x in items if x))
    if not unique:
        return ""
    if len(unique) <= max_items:
        if len(unique) == 1:
            return unique[0]
        return ", ".join(unique[:-1]) + " y " + unique[-1]
    shown = ", ".join(unique[:max_items])
    rest = len(unique) - max_items
    return f"{shown} y {rest} más"


def _is_excluded_venue(name: str) -> bool:
    low = f" {name.strip().lower()} "
    if len(name.strip()) < 4:
        return True
    return any(kw in low for kw in _PREPRINT_OR_REPO_KEYWORDS)


def _suggest_journal_kind(name: str) -> str:
    low = name.lower()
    return "rmn" if any(kw in low for kw in _RMN_JOURNAL_KEYWORDS) else "general"


def _extract_rule_names(match_reasons: list[str]) -> list[str]:
    names: list[str] = []
    for reason in match_reasons:
        if reason.startswith("Keyword:"):
            raw = reason[len("Keyword:") :].strip()
            rule_name = raw.split("(", 1)[0].strip()
            if rule_name and rule_name not in names:
                names.append(rule_name)
    return names


def _short_title(title: str, max_len: int = 92) -> str:
    clean = " ".join(title.split()).strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


class RecommenderEngine:
    """Genera sugerencias explicables de autores y revistas sin IA paga."""

    def __init__(
        self,
        followed_authors: list[FollowedAuthor],
        followed_journals: list[FollowedJournal],
        stored_papers: list[StoredPaper],
        cached_networks: dict[str, list[Paper]] | None = None,
        signature_papers: dict[str, dict[str, Any]] | None = None,
        cited_authors_from_saved: list[dict[str, Any]] | None = None,
        dismissed_authors: set[str] | None = None,
        dismissed_journals: set[str] | None = None,
        max_authors_per_paper: int = 20,
    ) -> None:
        self.followed_authors = [a for a in followed_authors if a.enabled]
        self.followed_journals = [j for j in followed_journals if j.enabled]
        self.stored_papers = stored_papers
        self.cached_networks = cached_networks or {}
        self.signature_papers = {
            k.upper(): v for k, v in (signature_papers or {}).items()
        }
        self.cited_authors_from_saved = cited_authors_from_saved or []
        self.dismissed_authors = {k.strip() for k in (dismissed_authors or set())}
        self.dismissed_journals = {k.strip() for k in (dismissed_journals or set())}
        self.max_authors_per_paper = max_authors_per_paper

        # Índices rápidos de exclusión
        self._followed_author_ids: set[str] = {
            a.openalex_id.strip().upper()
            for a in self.followed_authors
            if a.openalex_id
        }
        self._followed_author_orcids: set[str] = {
            a.orcid.strip().lower().rstrip("/").split("/")[-1]
            for a in self.followed_authors
            if a.orcid
        }
        self._followed_author_names: set[str] = {
            normalize_title(a.display_name)
            for a in self.followed_authors
            if a.display_name
        }
        self._followed_id_to_name: dict[str, str] = {
            a.openalex_id.strip().upper(): a.display_name
            for a in self.followed_authors
            if a.openalex_id
        }
        self._followed_journal_norms: set[str] = {
            normalize_journal_name(j.name) for j in self.followed_journals if j.name
        }

    def _is_followed_author(self, key: str, author: AuthorRef) -> bool:
        if key in self._followed_author_ids:
            return True
        if author.orcid:
            orc = author.orcid.strip().lower().rstrip("/").split("/")[-1]
            if orc in self._followed_author_orcids:
                return True
        norm_name = normalize_title(author.name)
        if norm_name and norm_name in self._followed_author_names:
            return True
        return False

    def _is_dismissed_author(self, key: str, name: str) -> bool:
        return key in self.dismissed_authors or f"name:{normalize_title(name)}" in self.dismissed_authors

    def recommend_authors(self, limit: int = 15) -> list[AuthorRecommendation]:
        """Devuelve autores sugeridos rankeados con una oración explicativa factual."""
        candidates: dict[str, dict[str, Any]] = {}

        def _ensure(key: str, author: AuthorRef) -> dict[str, Any]:
            entry = candidates.get(key)
            if entry is None:
                entry = {
                    "key": key,
                    "openalex_id": key if _is_openalex_id(key) else None,
                    "name": author.name,
                    "orcid": author.orcid,
                    "institution": author.institution,
                    "country_code": author.country_code,
                    "coauthor_with": set(),
                    "coauthor_papers": 0,
                    "saved_papers": 0,
                    "saved_as_pi": 0,
                    "cited_by_saved": [],
                    "keyword_papers": 0,
                    "keyword_as_pi": 0,
                    "matched_rules": Counter(),
                    "best_local_paper": None,
                }
                candidates[key] = entry
            else:
                if not entry["orcid"] and author.orcid:
                    entry["orcid"] = author.orcid
                if not entry["institution"] and author.institution:
                    entry["institution"] = author.institution
                if not entry["country_code"] and author.country_code:
                    entry["country_code"] = author.country_code
            return entry

        # Evitar doble conteo de un mismo paper entre caché de red y SQLite
        seen_coauthor_paper_keys: set[tuple[str, str, str]] = set()

        def _record_coauthor_paper(followed_name: str, paper: Paper) -> None:
            if self.max_authors_per_paper > 0 and len(paper.authors) > self.max_authors_per_paper:
                return
            p_sig = normalize_title(paper.title)[:60]
            if not p_sig:
                return
            for author in paper.authors:
                key = _author_key(author)
                if not key or self._is_followed_author(key, author):
                    continue
                if self._is_dismissed_author(key, author.name):
                    continue
                dedup_k = (key, followed_name, p_sig)
                if dedup_k in seen_coauthor_paper_keys:
                    continue
                seen_coauthor_paper_keys.add(dedup_k)
                entry = _ensure(key, author)
                entry["coauthor_with"].add(followed_name)
                entry["coauthor_papers"] += 1
                self._update_local_paper(entry, paper)

        # 1. Señal de coautoría desde author_network_cache
        for followed_id, works in self.cached_networks.items():
            followed_name = self._followed_id_to_name.get(followed_id.upper())
            if not followed_name:
                continue
            for paper in works:
                _record_coauthor_paper(followed_name, paper)

        # 2 y 4. Señales desde papers almacenados localmente (coautoría, guardados y keywords)
        for stored in self.stored_papers:
            if stored.status == "dismissed":
                continue
            paper = stored.paper
            if self.max_authors_per_paper > 0 and len(paper.authors) > self.max_authors_per_paper:
                continue

            # Detectar qué autores seguidos están en este paper local
            followed_present: list[str] = []
            for author in paper.authors:
                akey = _author_key(author)
                if akey and self._is_followed_author(akey, author):
                    followed_present.append(self._followed_id_to_name.get(akey, author.name))

            for fname in followed_present:
                _record_coauthor_paper(fname, paper)

            rule_names = _extract_rule_names(stored.match_reasons)
            is_saved = stored.status == "saved"
            if not is_saved and not rule_names:
                continue

            for author in paper.authors:
                key = _author_key(author)
                if not key or self._is_followed_author(key, author):
                    continue
                if self._is_dismissed_author(key, author.name):
                    continue
                entry = _ensure(key, author)
                self._update_local_paper(entry, paper)
                if is_saved:
                    entry["saved_papers"] += 1
                    if author.position == "last":
                        entry["saved_as_pi"] += 1
                if rule_names:
                    entry["keyword_papers"] += 1
                    if author.position == "last":
                        entry["keyword_as_pi"] += 1
                    for rn in rule_names:
                        entry["matched_rules"][rn] += 1

        # 3. Señal de autores citados en papers guardados
        for cited in self.cited_authors_from_saved:
            aid = str(cited.get("openalex_id") or "").strip().upper()
            name = str(cited.get("name") or "").strip()
            if not aid or not name:
                continue
            ref = AuthorRef(
                name=name,
                openalex_id=aid,
                orcid=cited.get("orcid"),
                institution=cited.get("institution"),
                country_code=cited.get("country_code"),
            )
            if self._is_followed_author(aid, ref) or self._is_dismissed_author(aid, name):
                continue
            entry = _ensure(aid, ref)
            for ct in cited.get("citing_saved_titles") or []:
                if ct not in entry["cited_by_saved"]:
                    entry["cited_by_saved"].append(ct)

        # Calcular puntaje y construir explicación factual en 1 oración
        recs: list[AuthorRecommendation] = []
        for entry in candidates.values():
            co_authors_count = len(entry["coauthor_with"])
            co_papers = entry["coauthor_papers"]
            saved_n = entry["saved_papers"]
            cited_n = len(entry["cited_by_saved"])
            kw_n = entry["keyword_papers"]

            score = (
                co_authors_count * 25.0
                + min(co_papers * 3.5, 35.0)
                + saved_n * 35.0
                + entry["saved_as_pi"] * 10.0
                + cited_n * 22.0
                + kw_n * 14.0
                + entry["keyword_as_pi"] * 5.0
            )
            if score < 14.0:
                continue

            signals: list[str] = []
            clauses: list[str] = []

            if co_authors_count > 0:
                signals.append("Coautoría")
                names_txt = _format_list_es(sorted(entry["coauthor_with"]), max_items=2)
                clauses.append(
                    f"coautor de {names_txt} en {co_papers} paper{'s' if co_papers != 1 else ''}"
                )
            if saved_n > 0:
                signals.append("Guardados")
                clauses.append(
                    f"aparece en {saved_n} paper{'s' if saved_n != 1 else ''} que guardaste"
                )
            if cited_n > 0:
                signals.append("Citado")
                clauses.append(
                    f"citado en {cited_n} paper{'s' if cited_n != 1 else ''} que guardaste"
                )
            if kw_n > 0:
                signals.append("Keywords")
                top_rules = [rn for rn, _ in entry["matched_rules"].most_common(2)]
                rules_txt = _format_list_es(top_rules, max_items=2)
                if rules_txt:
                    clauses.append(
                        f"publicó {kw_n} trabajo{'s' if kw_n != 1 else ''} sobre {rules_txt}"
                    )

            # Paper representativo: priorizar signature_papers de OpenAlex; fallback local
            sig = self.signature_papers.get(entry["key"]) if entry["openalex_id"] else None
            if sig is None and entry["best_local_paper"] is not None:
                sig = entry["best_local_paper"]

            loc_parts = [p for p in (entry["institution"], entry["country_code"]) if p]
            loc_txt = f" ({', '.join(loc_parts)})" if loc_parts else ""

            reason_txt = "; ".join(clauses[:2]) if clauses else "relevante en tu red de RMN"
            explanation = f"{entry['name']}{loc_txt}: {reason_txt}"
            if sig and sig.get("title"):
                short = _short_title(str(sig["title"]))
                cites = int(sig.get("cited_by_count") or 0)
                if cites > 0:
                    explanation += f" — autor de «{short}» ({cites} citas)."
                else:
                    explanation += f" — autor de «{short}»."
            else:
                explanation += "."

            recs.append(
                AuthorRecommendation(
                    key=entry["key"],
                    display_name=entry["name"],
                    openalex_id=entry["openalex_id"],
                    orcid=entry["orcid"],
                    institution=entry["institution"],
                    country_code=entry["country_code"],
                    score=round(score, 1),
                    explanation=explanation,
                    signals=signals,
                    signature_paper_title=str(sig["title"]) if sig and sig.get("title") else None,
                    signature_paper_url=str(sig["url"]) if sig and sig.get("url") else None,
                    signature_paper_year=sig.get("year") if sig else None,
                    signature_paper_citations=sig.get("cited_by_count") if sig else None,
                )
            )

        recs.sort(key=lambda r: (-r.score, -(r.signature_paper_citations or 0), r.display_name.lower()))
        return recs[:limit]

    def _update_local_paper(self, entry: dict[str, Any], paper: Paper) -> None:
        if not paper.title:
            return
        cites = int(paper.cited_by_count or 0)
        prev = entry["best_local_paper"]
        if prev is None or cites > int(prev.get("cited_by_count") or 0):
            entry["best_local_paper"] = {
                "title": paper.title,
                "year": paper.published_date.year if paper.published_date else None,
                "journal": paper.journal or "",
                "url": paper.url,
                "cited_by_count": cites,
            }

    def recommend_journals(self, limit: int = 10) -> list[JournalRecommendation]:
        """Devuelve revistas sugeridas rankeadas con una oración explicativa factual."""
        venues: dict[str, dict[str, Any]] = {}
        seen_venue_papers: set[tuple[str, str]] = set()

        def _ensure(name: str) -> dict[str, Any] | None:
            clean = " ".join(name.split()).strip()
            if not clean or _is_excluded_venue(clean):
                return None
            norm = normalize_journal_name(clean)
            if not norm or norm in self._followed_journal_norms or norm in self.dismissed_journals:
                return None
            entry = venues.get(norm)
            if entry is None:
                entry = {
                    "key": norm,
                    "name": clean,
                    "followed_authors": set(),
                    "author_papers": 0,
                    "saved_papers": 0,
                    "keyword_papers": 0,
                    "matched_rules": Counter(),
                }
                venues[norm] = entry
            return entry

        # 1. Desde author_network_cache
        for followed_id, works in self.cached_networks.items():
            followed_name = self._followed_id_to_name.get(followed_id.upper())
            if not followed_name:
                continue
            for paper in works:
                if not paper.journal:
                    continue
                if self.max_authors_per_paper > 0 and len(paper.authors) > self.max_authors_per_paper:
                    continue
                entry = _ensure(paper.journal)
                if entry is None:
                    continue
                sig = (entry["key"], normalize_title(paper.title)[:60])
                entry["followed_authors"].add(followed_name)
                if sig not in seen_venue_papers:
                    seen_venue_papers.add(sig)
                    entry["author_papers"] += 1

        # 2. Desde papers almacenados localmente
        for stored in self.stored_papers:
            if stored.status == "dismissed" or not stored.paper.journal:
                continue
            if self.max_authors_per_paper > 0 and len(stored.paper.authors) > self.max_authors_per_paper:
                continue
            entry = _ensure(stored.paper.journal)
            if entry is None:
                continue
            sig = (entry["key"], normalize_title(stored.paper.title)[:60])
            for author in stored.paper.authors:
                akey = _author_key(author)
                if akey and self._is_followed_author(akey, author):
                    fname = self._followed_id_to_name.get(akey, author.name)
                    entry["followed_authors"].add(fname)
                    if sig not in seen_venue_papers:
                        seen_venue_papers.add(sig)
                        entry["author_papers"] += 1
            if stored.status == "saved":
                entry["saved_papers"] += 1
            rule_names = _extract_rule_names(stored.match_reasons)
            if rule_names:
                entry["keyword_papers"] += 1
                for rn in rule_names:
                    entry["matched_rules"][rn] += 1

        recs: list[JournalRecommendation] = []
        for entry in venues.values():
            fa_count = len(entry["followed_authors"])
            score = (
                fa_count * 28.0
                + min(entry["author_papers"] * 2.0, 20.0)
                + entry["saved_papers"] * 25.0
                + entry["keyword_papers"] * 12.0
            )
            if score < 20.0:
                continue

            signals: list[str] = []
            clauses: list[str] = []
            sample_authors = sorted(entry["followed_authors"])

            if fa_count > 0:
                signals.append("Autores seguidos")
                names_txt = _format_list_es(sample_authors, max_items=3)
                clauses.append(
                    f"publicaron {fa_count} autor{'es' if fa_count != 1 else ''} que seguís ({names_txt})"
                )
            if entry["saved_papers"] > 0:
                signals.append("Guardados")
                clauses.append(
                    f"contiene {entry['saved_papers']} paper{'s' if entry['saved_papers'] != 1 else ''} que guardaste"
                )
            if entry["keyword_papers"] > 0:
                signals.append("Keywords")
                top_rules = [rn for rn, _ in entry["matched_rules"].most_common(2)]
                rules_txt = _format_list_es(top_rules, max_items=2)
                clauses.append(
                    f"apareció en {entry['keyword_papers']} paper{'s' if entry['keyword_papers'] != 1 else ''} sobre {rules_txt}"
                )

            if clauses:
                raw_exp = "; ".join(clauses[:2])
                explanation = raw_exp[0].upper() + raw_exp[1:] + "."
            else:
                explanation = "Frecuente en tu área."
            recs.append(
                JournalRecommendation(
                    key=entry["key"],
                    name=entry["name"],
                    score=round(score, 1),
                    explanation=explanation,
                    signals=signals,
                    suggested_kind=_suggest_journal_kind(entry["name"]),
                    sample_authors=sample_authors[:4],
                )
            )

        recs.sort(key=lambda r: (-r.score, r.name.lower()))
        return recs[:limit]
