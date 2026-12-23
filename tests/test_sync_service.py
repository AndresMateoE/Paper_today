"""Tests de integración offline para `SyncService` usando fuentes stub."""

from __future__ import annotations

from datetime import date

from paper_today.models import AuthorRef, Paper
from paper_today.services import SyncService
from paper_today.sources.base import SourceError
from paper_today.storage import PaperRepository


class _StubOpenAlex:
    def __init__(self, author_papers: list[Paper], fail_keywords: bool = False) -> None:
        self._author_papers = author_papers
        self._fail_keywords = fail_keywords

    def fetch_by_author_ids(self, author_ids: list[str], days_back: int = 365, limit: int = 50) -> list[Paper]:
        return list(self._author_papers)

    def fetch_by_journals(
        self,
        issns: list[str],
        search_query: str | None = None,
        title_and_abstract_query: str | None = None,
        days_back: int = 180,
        limit: int = 15,
    ) -> list[Paper]:
        return []

    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 180,
        limit: int = 15,
        title_and_abstract_only: bool = True,
    ) -> list[Paper]:
        if self._fail_keywords:
            raise SourceError("OpenAlex devolvió HTTP 429")
        return []


class _StubArxiv:
    def __init__(self, papers: list[Paper]) -> None:
        self._papers = papers

    def fetch_by_keywords(self, query: str, days_back: int = 365, limit: int = 15) -> list[Paper]:
        return list(self._papers)


def test_sync_merges_sources_tolerates_errors_and_is_idempotent() -> None:
    oa_paper = Paper(
        title="Fast TD-NMR relaxation in oil reservoirs",
        source_name="openalex",
        source_id="W500",
        url="https://doi.org/10.1016/j.jmr.2026.555",
        published_date=date(2026, 11, 2),
        authors=[AuthorRef(name="Tito Bonagamba", openalex_id="A5003046925", position="last")],
        journal="Journal of Magnetic Resonance",
        abstract=None,
        doi="10.1016/j.jmr.2026.555",
        is_preprint=False,
    )
    arxiv_paper = Paper(
        title="Fast TD-NMR relaxation in oil reservoirs",
        source_name="arxiv",
        source_id="2608.55555v1",
        url="https://arxiv.org/abs/2608.55555v1",
        published_date=date(2026, 8, 12),
        authors=[AuthorRef(name="Tito Bonagamba", position="last")],
        journal="arXiv (preprint)",
        abstract="We use time-domain NMR and porous media relaxometry for oil reservoirs.",
        arxiv_id="2608.55555v1",
        is_preprint=True,
    )

    with PaperRepository(":memory:") as repo:
        repo.init_db()
        repo.seed_defaults_if_empty()

        service = SyncService(
            repo=repo,
            openalex=_StubOpenAlex([oa_paper], fail_keywords=True),
            arxiv=_StubArxiv([arxiv_paper]),
        )

        # Primera corrida: inserta 1, fusiona 1, captura error parcial sin abortar
        report1 = service.run_sync(days_back=180)
        assert report1.inserted_count == 1
        assert report1.merged_count == 1
        assert len(report1.errors) == 1
        assert "429" in report1.errors[0]

        papers = repo.list_papers(status="inbox")
        assert len(papers) == 1
        stored = papers[0]
        assert stored.sources == ["openalex", "arxiv"]
        # La evaluación post-merge aprovecha el abstract traído por arXiv
        assert stored.paper.abstract is not None
        assert any("Autor seguido" in r for r in stored.match_reasons)
        assert any("Oil Reservoirs" in r for r in stored.match_reasons)
        assert any("Medios porosos" in r for r in stored.match_reasons)

        # Segunda corrida: idempotente
        report2 = service.run_sync(days_back=180)
        assert report2.inserted_count == 0
        assert report2.skipped_count == 2
        assert repo.get_stats()["total"] == 1


class _StubRss:
    def __init__(self, feeds: dict[str, list[Paper]]) -> None:
        self._feeds = feeds

    def fetch_feed(self, feed_url: str, journal_name: str | None = None, limit: int = 40) -> list[Paper]:
        return list(self._feeds.get(journal_name or "", []))


class _StubEuropePmc:
    def __init__(self, papers: list[Paper]) -> None:
        self._papers = papers

    def fetch_by_keywords(self, query: str, days_back: int = 180, limit: int = 25) -> list[Paper]:
        return list(self._papers)


def test_sync_with_rss_and_europepmc_prefilters_general_and_enriches_abstract() -> None:
    oa_no_abs = Paper(
        title="Oil reservoir relaxometry with benchtop NMR",
        source_name="openalex",
        source_id="W800",
        url="https://doi.org/10.1016/j.jmr.2026.800",
        published_date=date(2026, 12, 1),
        authors=[AuthorRef(name="María López", position="first")],
        journal="Journal of Magnetic Resonance",
        abstract=None,
        doi="10.1016/j.jmr.2026.800",
        is_preprint=False,
    )
    epmc_same_with_abs = Paper(
        title="Oil reservoir relaxometry with benchtop NMR",
        source_name="europepmc",
        source_id="MED:800",
        url="https://doi.org/10.1016/j.jmr.2026.800",
        published_date=date(2026, 12, 1),
        authors=[AuthorRef(name="María López", position="first")],
        journal="Journal of Magnetic Resonance",
        abstract="We show time-domain NMR relaxometry in porous media oil reservoirs.",
        doi="10.1016/j.jmr.2026.800",
        is_preprint=False,
    )
    prb_irrelevant = Paper(
        title="Superconductivity in twisted bilayer graphene",
        source_name="rss",
        source_id="10.1103/prb.irrelevant",
        url="https://doi.org/10.1103/prb.irrelevant",
        published_date=date(2026, 12, 23),
        authors=[AuthorRef(name="Someone Else")],
        journal="Physical Review B",
        abstract="No magnetic resonance here.",
        doi="10.1103/prb.irrelevant",
    )
    prb_relevant = Paper(
        title="Single-sided NMR measurements of porous rocks",
        source_name="rss",
        source_id="10.1103/prb.relevant",
        url="https://doi.org/10.1103/prb.relevant",
        published_date=date(2026, 12, 23),
        authors=[AuthorRef(name="Juan Pérez")],
        journal="Physical Review B",
        abstract="A unilateral NMR method.",
        doi="10.1103/prb.relevant",
    )
    jmr_asap = Paper(
        title="In-press NMR study from ScienceDirect RSS",
        source_name="rss",
        source_id="https://www.sciencedirect.com/science/article/pii/S1090780726008888",
        url="https://www.sciencedirect.com/science/article/pii/S1090780726008888",
        published_date=date(2027, 2, 1),
        authors=[AuthorRef(name="Ana Silva")],
        journal="Journal of Magnetic Resonance",
        abstract=None,
    )

    with PaperRepository(":memory:") as repo:
        repo.init_db()
        repo.seed_defaults_if_empty()

        service = SyncService(
            repo=repo,
            openalex=_StubOpenAlex([oa_no_abs]),
            rss=_StubRss(
                {
                    "Physical Review B": [prb_irrelevant, prb_relevant],
                    "Journal of Magnetic Resonance": [jmr_asap],
                }
            ),
            europepmc=_StubEuropePmc([epmc_same_with_abs]),
        )
        report = service.run_sync(days_back=180)

        # prb_irrelevant debe haber sido descartado antes de insertar
        assert report.fetched_by_source["rss"] == 2
        assert report.fetched_by_source["europepmc"] == 1
        assert repo.get_stats()["total"] == 3

        papers = repo.list_papers(status="inbox")
        titles = {p.paper.title for p in papers}
        assert "Superconductivity in twisted bilayer graphene" not in titles
        assert "Single-sided NMR measurements of porous rocks" in titles
        assert "In-press NMR study from ScienceDirect RSS" in titles

        # El paper de OpenAlex debe haberse enriquecido con el abstract de Europe PMC
        enriched = next(p for p in papers if "Oil reservoir relaxometry" in p.paper.title)
        assert enriched.sources == ["openalex", "europepmc"]
        assert enriched.paper.abstract is not None
        assert "porous media" in enriched.paper.abstract
