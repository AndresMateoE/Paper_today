"""Tests offline para deduplicación, fusión multi-fuente y persistencia SQLite."""

from __future__ import annotations

from datetime import date

from paper_today.engine import (
    is_probable_duplicate,
    merge_papers,
    normalize_arxiv_id,
    normalize_doi,
    normalize_title,
)
from paper_today.models import AuthorRef, Paper
from paper_today.storage import PaperRepository


def test_normalizers() -> None:
    assert normalize_doi("https://doi.org/10.1016/J.JMR.2026.107001") == "10.1016/j.jmr.2026.107001"
    assert normalize_doi("doi:10.1103/PhysRevB.1.2") == "10.1103/physrevb.1.2"
    assert normalize_doi("   ") is None

    assert normalize_arxiv_id("https://arxiv.org/abs/2606.12345v2") == "2606.12345"
    assert normalize_arxiv_id("http://arxiv.org/pdf/2606.12345v1.pdf") == "2606.12345"
    assert normalize_arxiv_id("") is None

    assert normalize_title("<sup>1</sup>H NMR in <i>Porous</i> Médïa!") == "1 h nmr in porous media"


def test_merge_arxiv_preprint_with_openalex_published_without_abstract() -> None:
    arxiv_paper = Paper(
        title="Time-domain NMR relaxometry in carbonate porous media",
        source_name="arxiv",
        source_id="2605.00042v1",
        url="https://arxiv.org/abs/2605.00042v1",
        published_date=date(2026, 5, 10),
        authors=[AuthorRef(name="Ana Pérez", position="first"), AuthorRef(name="Tito Bonagamba", position="last")],
        journal="arXiv (preprint)",
        abstract="We present a comprehensive TD-NMR relaxometry method for carbonate oil reservoir rocks.",
        doi=None,
        arxiv_id="2605.00042v1",
        oa_url="https://arxiv.org/pdf/2605.00042v1",
        topics=["cond-mat.soft"],
        is_preprint=True,
    )
    oa_paper = Paper(
        title="Time-domain NMR relaxometry in carbonate porous media",
        source_name="openalex",
        source_id="W9990001",
        url="https://doi.org/10.1016/j.jmr.2026.107999",
        published_date=date(2026, 10, 1),
        authors=[
            AuthorRef(name="Ana Pérez", openalex_id="A1", position="first", institution="IFEG", country_code="AR"),
            AuthorRef(
                name="Tito José Bonagamba",
                openalex_id="A5003046925",
                orcid="0000-0001-8894-9170",
                position="last",
                institution="USP",
                country_code="BR",
            ),
        ],
        journal="Journal of Magnetic Resonance",
        abstract=None,  # Elsevier sin abstract público en OpenAlex
        doi="10.1016/j.jmr.2026.107999",
        oa_url=None,
        topics=["Nuclear Magnetic Resonance", "Porous Media"],
        cited_by_count=3,
        is_preprint=False,
    )

    assert is_probable_duplicate(arxiv_paper, oa_paper) is True
    merged = merge_papers(arxiv_paper, oa_paper)

    assert merged.abstract == arxiv_paper.abstract
    assert merged.doi == "10.1016/j.jmr.2026.107999"
    assert merged.journal == "Journal of Magnetic Resonance"
    assert merged.arxiv_id == "2605.00042"
    assert merged.oa_url == "https://arxiv.org/pdf/2605.00042v1"
    assert merged.is_preprint is False
    assert merged.cited_by_count == 3
    assert merged.authors[1].openalex_id == "A5003046925"
    assert "cond-mat.soft" in merged.topics and "Porous Media" in merged.topics


def test_duplicate_detection_kuprov_arxiv_and_zenodo_style() -> None:
    arxiv_ver = Paper(
        title="Quantum optimal control of steady orbits",
        source_name="openalex",
        source_id="W111",
        url="https://arxiv.org/abs/2606.99999",
        published_date=date(2026, 6, 13),
        authors=[AuthorRef(name="Shebha Anandhi Jegadeesan"), AuthorRef(name="Ilya Kuprov")],
        journal="arXiv",
        abstract="Detailed preprint abstract about steady orbits.",
        doi="10.48550/arxiv.2606.99999",
        is_preprint=True,
    )
    zenodo_ver = Paper(
        title="Quantum optimal control of steady orbits",
        source_name="openalex",
        source_id="W222",
        url="https://doi.org/10.5281/zenodo.1234567",
        published_date=date(2026, 12, 20),
        authors=[AuthorRef(name="Shebha Anandhi Jegadeesan"), AuthorRef(name="Ilya Kuprov")],
        journal="Zenodo (CERN European Organization for Nuclear Research)",
        abstract="Detailed preprint abstract about steady orbits.",
        doi="10.5281/zenodo.1234567",
        is_preprint=True,
    )
    assert is_probable_duplicate(arxiv_ver, zenodo_ver) is True


def test_do_not_merge_distinct_published_dois() -> None:
    p1 = Paper(
        title="Nuclear magnetic resonance study of porous media relaxation",
        source_name="openalex",
        source_id="W1",
        url="https://doi.org/10.1000/paper1",
        published_date=date(2026, 1, 10),
        authors=[AuthorRef(name="Jane Doe")],
        doi="10.1000/paper1",
        is_preprint=False,
    )
    p2 = Paper(
        title="Nuclear magnetic resonance study of porous media relaxation",
        source_name="openalex",
        source_id="W2",
        url="https://doi.org/10.1000/paper2",
        published_date=date(2026, 2, 10),
        authors=[AuthorRef(name="Jane Doe")],
        doi="10.1000/paper2",
        is_preprint=False,
    )
    assert is_probable_duplicate(p1, p2) is False


def test_repository_preserves_user_status_and_tracks_multi_source() -> None:
    with PaperRepository(":memory:") as repo:
        repo.init_db()

        p_arxiv = Paper(
            title="Single-sided NMR profiling of oil reservoir cores",
            source_name="arxiv",
            source_id="2607.11111v1",
            url="https://arxiv.org/abs/2607.11111v1",
            published_date=date(2026, 7, 1),
            authors=[AuthorRef(name="Carlos Ruiz", position="first")],
            journal="arXiv (preprint)",
            abstract="Full abstract preserved from arXiv.",
            arxiv_id="2607.11111v1",
            is_preprint=True,
        )
        pid1, action1 = repo.upsert_paper(p_arxiv)
        assert action1 == "inserted"

        repo.update_paper_status(pid1, status="saved", tags=["Competencia", "Leer"], notes="Revisar método T2")

        p_oa = Paper(
            title="Single-sided NMR profiling of oil reservoir cores",
            source_name="openalex",
            source_id="W777",
            url="https://doi.org/10.1016/j.ssnmr.2026.101999",
            published_date=date(2026, 11, 15),
            authors=[AuthorRef(name="Carlos Ruiz", openalex_id="A77", position="first")],
            journal="Solid State Nuclear Magnetic Resonance",
            abstract=None,
            doi="10.1016/j.ssnmr.2026.101999",
            is_preprint=False,
        )
        pid2, action2 = repo.upsert_paper(p_oa)
        assert pid2 == pid1
        assert action2 == "merged"

        stored = repo.get_paper(pid1)
        assert stored is not None
        assert stored.status == "saved"
        assert stored.user_tags == ["Competencia", "Leer"]
        assert stored.user_notes == "Revisar método T2"
        assert stored.sources == ["arxiv", "openalex"]
        assert stored.paper.abstract == "Full abstract preserved from arXiv."
        assert stored.paper.doi == "10.1016/j.ssnmr.2026.101999"
        assert stored.paper.is_preprint is False

        stats = repo.get_stats()
        assert stats["total"] == 1
        assert stats["saved"] == 1
        assert stats["multi_source"] == 1
        assert stats["with_abstract"] == 1
