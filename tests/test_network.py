"""Tests unitarios offline para el motor de grafo de coautoría y caché SQLite."""

from __future__ import annotations

from datetime import date

from paper_today.engine import build_coauthor_graph
from paper_today.models import AuthorProfile, AuthorRef, Paper
from paper_today.storage import PaperRepository


def _sample_works() -> list[Paper]:
    tito = AuthorRef(name="Tito Bonagamba", openalex_id="A5003046925", institution="USP", country_code="BR")
    ana = AuthorRef(name="Ana Pérez", openalex_id="A100", institution="IFEG", country_code="AR")
    carlos = AuthorRef(name="Carlos Silva", openalex_id="A200", institution="USP", country_code="BR")
    solo_co = AuthorRef(name="Dario Solo", openalex_id="A300", institution="MIT", country_code="US")
    mega_authors = [tito] + [AuthorRef(name=f"Member {i}", openalex_id=f"A90{i}") for i in range(25)]

    return [
        Paper(
            title="NMR in porous media 1",
            source_name="openalex",
            source_id="W1",
            url="https://doi.org/10.1000/1",
            published_date=date(2026, 5, 1),
            authors=[tito, ana, carlos],
            journal="JMR",
            cited_by_count=10,
        ),
        Paper(
            title="NMR in porous media 2",
            source_name="openalex",
            source_id="W2",
            url="https://doi.org/10.1000/2",
            published_date=date(2026, 9, 1),
            authors=[tito, ana, carlos],
            journal="SSNMR",
            cited_by_count=4,
        ),
        Paper(
            title="Single-sided NMR collaboration",
            source_name="openalex",
            source_id="W3",
            url="https://doi.org/10.1000/3",
            published_date=date(2025, 3, 1),
            authors=[tito, solo_co],
            journal="PRB",
            cited_by_count=7,
        ),
        Paper(
            title="Giant consortium review",
            source_name="openalex",
            source_id="W4",
            url="https://doi.org/10.1000/4",
            published_date=date(2026, 1, 1),
            authors=mega_authors,
            journal="Nature",
            cited_by_count=100,
        ),
    ]


def test_build_coauthor_graph_filters_megapapers_and_builds_clusters() -> None:
    profile = AuthorProfile(
        openalex_id="A5003046925",
        display_name="Tito José Bonagamba",
        institution="USP",
        country_code="BR",
        works_count=300,
        cited_by_count=5400,
    )
    graph = build_coauthor_graph(
        center_id="A5003046925",
        works=_sample_works(),
        center_profile=profile,
        followed_author_ids={"A100"},
        min_shared_papers=2,
        max_coauthors=10,
        max_authors_per_paper=20,
    )

    assert graph["stats"]["works_fetched"] == 4
    assert graph["stats"]["works_used"] == 3
    assert graph["stats"]["works_skipped_megapaper"] == 1
    assert graph["stats"]["shown_coauthors"] == 2  # Ana y Carlos (Dario solo tiene 1)

    nodes_by_id = {n["id"]: n for n in graph["nodes"]}
    assert "A5003046925" in nodes_by_id
    assert nodes_by_id["A100"]["is_followed"] is True
    assert nodes_by_id["A100"]["shared_papers"] == 2
    assert nodes_by_id["A200"]["shared_papers"] == 2
    assert "A300" not in nodes_by_id

    # Aristas: 2 al centro + 1 entre coautores (Ana <-> Carlos)
    coauthor_edges = [e for e in graph["edges"] if e["kind"] == "coauthor"]
    assert len(coauthor_edges) == 1
    assert coauthor_edges[0]["weight"] == 2


def test_author_network_cache_roundtrip() -> None:
    profile = AuthorProfile(
        openalex_id="A5003046925",
        display_name="Tito José Bonagamba",
        orcid="0000-0001-8894-9170",
        institution="USP",
        country_code="BR",
        works_count=300,
        cited_by_count=5400,
    )
    works = _sample_works()[:2]
    with PaperRepository(":memory:") as repo:
        repo.init_db()
        assert repo.get_cached_author_network("A5003046925") is None

        repo.save_cached_author_network("A5003046925", profile, works)
        cached = repo.get_cached_author_network("A5003046925", max_age_days=7)
        assert cached is not None
        c_profile, c_works, fetched_at = cached
        assert c_profile is not None
        assert c_profile.display_name == "Tito José Bonagamba"
        assert len(c_works) == 2
        assert c_works[0].authors[1].openalex_id == "A100"
        assert fetched_at
