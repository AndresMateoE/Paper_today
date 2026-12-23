"""Servicio de sincronización multi-fuente (OpenAlex + RSS + Europe PMC + arXiv -> SQLite)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol

from paper_today.engine import RelevanceEngine
from paper_today.models import KeywordRule, Paper, SyncReport
from paper_today.sources.base import SourceError
from paper_today.storage import PaperRepository


class OpenAlexLike(Protocol):
    def fetch_by_author_ids(
        self, author_ids: list[str], days_back: int = 365, limit: int = 50
    ) -> list[Paper]: ...

    def fetch_by_journals(
        self,
        issns: list[str],
        search_query: str | None = None,
        title_and_abstract_query: str | None = None,
        days_back: int = 180,
        limit: int = 15,
    ) -> list[Paper]: ...

    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 180,
        limit: int = 15,
        title_and_abstract_only: bool = True,
    ) -> list[Paper]: ...


class ArxivLike(Protocol):
    def fetch_by_keywords(
        self, query: str, days_back: int = 365, limit: int = 15
    ) -> list[Paper]: ...


class RssLike(Protocol):
    def fetch_feed(
        self, feed_url: str, journal_name: str | None = None, limit: int = 40
    ) -> list[Paper]: ...


class EuropePmcLike(Protocol):
    def fetch_by_keywords(
        self, query: str, days_back: int = 180, limit: int = 25
    ) -> list[Paper]: ...


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _build_openalex_keyword_query(rules: list[KeywordRule]) -> str:
    """Construye una consulta booleana compacta para `title_and_abstract.search`."""
    terms: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if not rule.enabled:
            continue
        for term in rule.terms[:3]:
            cleaned = term.strip()
            key = cleaned.lower()
            if cleaned and key not in seen:
                seen.add(key)
                terms.append(f'"{cleaned}"' if " " in cleaned else cleaned)
    if not terms:
        return ""
    joined = " OR ".join(terms)
    return f'({joined}) AND (NMR OR "magnetic resonance")'


def _build_arxiv_keyword_query(rules: list[KeywordRule]) -> str:
    """Construye una consulta concisa para arXiv (evita exceso de términos que devuelven 0)."""
    core_terms: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if not rule.enabled:
            continue
        for term in rule.terms[:2]:
            cleaned = term.strip()
            low = cleaned.lower()
            if not cleaned or not cleaned.isascii() or low in seen:
                continue
            if len(core_terms) >= 6:
                break
            seen.add(low)
            core_terms.append(f'all:"{cleaned}"' if " " in cleaned else f"all:{cleaned}")
        if len(core_terms) >= 6:
            break
    if not core_terms:
        return ""
    joined = " OR ".join(core_terms)
    return f'({joined}) AND (all:NMR OR all:"magnetic resonance")'


def _build_europepmc_keyword_query(rules: list[KeywordRule]) -> str:
    """Construye una consulta precisa sobre título y abstract para Europe PMC."""
    clauses: list[str] = []
    seen: set[str] = set()
    for rule in rules:
        if not rule.enabled:
            continue
        for term in rule.terms[:2]:
            cleaned = term.strip()
            low = cleaned.lower()
            if not cleaned or not cleaned.isascii() or low in seen:
                continue
            if len(clauses) >= 6:
                break
            seen.add(low)
            quoted = f'"{cleaned}"' if " " in cleaned else cleaned
            clauses.append(f"TITLE:{quoted} OR ABSTRACT:{quoted}")
        if len(clauses) >= 6:
            break
    if not clauses:
        return ""
    joined = " OR ".join(clauses)
    return f'({joined}) AND (TITLE:NMR OR ABSTRACT:NMR OR TITLE:"magnetic resonance" OR ABSTRACT:"magnetic resonance")'


class SyncService:
    """Orquesta la ingesta multi-fuente, deduplicación, fusión y scoring explicable."""

    def __init__(
        self,
        repo: PaperRepository,
        openalex: OpenAlexLike | None = None,
        arxiv: ArxivLike | None = None,
        rss: RssLike | None = None,
        europepmc: EuropePmcLike | None = None,
    ) -> None:
        self.repo = repo
        self.openalex = openalex
        self.arxiv = arxiv
        self.rss = rss
        self.europepmc = europepmc

    def build_engine(self) -> RelevanceEngine:
        return RelevanceEngine(
            followed_authors=self.repo.list_followed_authors(enabled_only=True),
            followed_journals=self.repo.list_followed_journals(enabled_only=True),
            keyword_rules=self.repo.list_keyword_rules(enabled_only=True),
        )

    def recalculate_all_scores(self) -> int:
        """Recalcula `relevance_score` y `match_reasons` de toda la base sin usar red."""
        engine = self.build_engine()
        papers = self.repo.list_papers(status=None, min_score=-1.0, limit=100_000)
        for stored in papers:
            evaluation = engine.evaluate(stored.paper)
            self.repo.update_evaluation(stored.id, evaluation)
        return len(papers)

    def run_sync(self, days_back: int = 180) -> SyncReport:
        """Ejecuta una sincronización completa tolerante a fallos por fuente."""
        started_at = _utc_now_iso()
        fetched_by_source: dict[str, int] = {}
        errors: list[str] = []
        collected: list[Paper] = []

        authors = self.repo.list_followed_authors(enabled_only=True)
        journals = self.repo.list_followed_journals(enabled_only=True)
        rules = self.repo.list_keyword_rules(enabled_only=True)
        engine = self.build_engine()

        # 1. OpenAlex (consultas batcheadas para cuidar el cupo gratuito diario)
        if self.openalex is not None:
            oa_total = 0

            author_ids = [a.openalex_id for a in authors if a.openalex_id]
            if author_ids:
                try:
                    batch = self.openalex.fetch_by_author_ids(
                        author_ids=author_ids,
                        days_back=max(days_back, 365),
                        limit=50,
                    )
                    collected.extend(batch)
                    oa_total += len(batch)
                except SourceError as exc:
                    errors.append(f"OpenAlex autores: {exc}")

            rmn_issns = [j.issn for j in journals if j.kind == "rmn" and j.issn]
            if rmn_issns:
                try:
                    batch = self.openalex.fetch_by_journals(
                        issns=rmn_issns,
                        days_back=days_back,
                        limit=40,
                    )
                    collected.extend(batch)
                    oa_total += len(batch)
                except SourceError as exc:
                    errors.append(f"OpenAlex revistas RMN: {exc}")

            general_issns = [j.issn for j in journals if j.kind == "general" and j.issn]
            if general_issns:
                try:
                    batch = self.openalex.fetch_by_journals(
                        issns=general_issns,
                        title_and_abstract_query='NMR OR "magnetic resonance"',
                        days_back=days_back,
                        limit=30,
                    )
                    collected.extend(batch)
                    oa_total += len(batch)
                except SourceError as exc:
                    errors.append(f"OpenAlex revistas generales: {exc}")

            oa_kw_query = _build_openalex_keyword_query(rules)
            if oa_kw_query:
                try:
                    batch = self.openalex.fetch_by_keywords(
                        query=oa_kw_query,
                        days_back=days_back,
                        limit=30,
                        title_and_abstract_only=True,
                    )
                    collected.extend(batch)
                    oa_total += len(batch)
                except SourceError as exc:
                    errors.append(f"OpenAlex keywords: {exc}")

            fetched_by_source["openalex"] = oa_total

        # 2. Feeds RSS oficiales (*Articles in Press / ASAP*)
        if self.rss is not None:
            rss_kept = 0
            for journal in journals:
                if not journal.rss_url:
                    continue
                try:
                    batch = self.rss.fetch_feed(
                        feed_url=journal.rss_url,
                        journal_name=journal.name,
                        limit=40,
                    )
                    if journal.kind == "general":
                        # Pre-filtrar revistas generales para no inundar SQLite con papers fuera de RMN
                        batch = [p for p in batch if engine.evaluate(p).score > 0]
                    collected.extend(batch)
                    rss_kept += len(batch)
                except SourceError as exc:
                    errors.append(f"RSS {journal.name}: {exc}")
            fetched_by_source["rss"] = rss_kept

        # 3. Europe PMC (revistas y preprints con excelente cobertura de abstracts)
        if self.europepmc is not None:
            epmc_query = _build_europepmc_keyword_query(rules)
            epmc_total = 0
            if epmc_query:
                try:
                    batch = self.europepmc.fetch_by_keywords(
                        query=epmc_query,
                        days_back=days_back,
                        limit=25,
                    )
                    collected.extend(batch)
                    epmc_total = len(batch)
                except SourceError as exc:
                    errors.append(f"Europe PMC: {exc}")
            fetched_by_source["europepmc"] = epmc_total

        # 4. arXiv (preprints)
        if self.arxiv is not None:
            arxiv_query = _build_arxiv_keyword_query(rules)
            arxiv_total = 0
            if arxiv_query:
                try:
                    batch = self.arxiv.fetch_by_keywords(
                        query=arxiv_query,
                        days_back=max(days_back, 730),
                        limit=25,
                    )
                    collected.extend(batch)
                    arxiv_total = len(batch)
                except SourceError as exc:
                    errors.append(f"arXiv preprints: {exc}")
            fetched_by_source["arxiv"] = arxiv_total

        # 5. Deduplicación, fusión y evaluación sobre la versión ya fusionada
        inserted = 0
        merged = 0
        skipped = 0

        for paper in collected:
            paper_id, action = self.repo.upsert_paper(paper)
            stored = self.repo.get_paper(paper_id)
            if stored is not None:
                evaluation = engine.evaluate(stored.paper)
                self.repo.update_evaluation(paper_id, evaluation)

            if action == "inserted":
                inserted += 1
            elif action == "merged":
                merged += 1
            else:
                skipped += 1

        report = SyncReport(
            started_at=started_at,
            finished_at=_utc_now_iso(),
            fetched_by_source=fetched_by_source,
            inserted_count=inserted,
            merged_count=merged,
            skipped_count=skipped,
            errors=errors,
        )
        self.repo.record_sync_run(report)
        return report
