"""Tests unitarios offline para `RecommenderEngine` y caché/descartes en SQLite."""

from __future__ import annotations

from datetime import date

from paper_today.engine import RecommenderEngine
from paper_today.models import AuthorRef, FollowedAuthor, FollowedJournal, Paper, StoredPaper
from paper_today.storage import PaperRepository


def _base_setup():
    followed_authors = [
        FollowedAuthor(id=1, display_name="Tito Bonagamba", openalex_id="A1", role_filter="any"),
        FollowedAuthor(id=2, display_name="B. Blümich", openalex_id="A2", role_filter="any"),
    ]
    followed_journals = [
        FollowedJournal(id=1, name="Journal of Magnetic Resonance", kind="rmn"),
    ]
    tito = AuthorRef(name="Tito Bonagamba", openalex_id="A1", institution="USP", country_code="BR")
    blumich = AuthorRef(name="B. Blümich", openalex_id="A2", institution="RWTH", country_code="DE")
    federico = AuthorRef(
        name="Federico Casanova", openalex_id="A10", institution="RWTH Aachen", country_code="DE", position="last"
    )
    ilya = AuthorRef(
        name="Ilya Kuprov", openalex_id="A20", institution="Univ. of Southampton", country_code="GB", position="last"
    )
    mega_author = AuthorRef(name="Noise Author", openalex_id="A99", institution="Big", country_code="US")

    cached_networks = {
        "A1": [
            Paper(
                title="Porous media relaxometry 1",
                source_name="openalex",
                source_id="W1",
                url="https://doi.org/10.1000/1",
                published_date=date(2026, 2, 1),
                authors=[tito, federico],
                journal="Magnetic Resonance in Chemistry",
            ),
            Paper(
                title="Giant consortium paper",
                source_name="openalex",
                source_id="WMEGA",
                url="https://doi.org/10.1000/mega",
                published_date=date(2026, 3, 1),
                authors=[tito, mega_author] + [AuthorRef(name=f"M{i}", openalex_id=f"A9{i:02d}") for i in range(25)],
                journal="Nature",
            ),
        ],
        "A2": [
            Paper(
                title="Single-sided NMR collaboration",
                source_name="openalex",
                source_id="W2",
                url="https://doi.org/10.1000/2",
                published_date=date(2026, 4, 1),
                authors=[blumich, federico],
                journal="Magnetic Resonance in Chemistry",
            ),
            Paper(
                title="Preprint only entry",
                source_name="openalex",
                source_id="WPRE",
                url="https://arxiv.org/abs/2604.00001",
                published_date=date(2026, 4, 2),
                authors=[blumich],
                journal="arXiv (preprint)",
            ),
        ],
    }

    stored_papers = [
        StoredPaper(
            id=1,
            paper=Paper(
                title="Fast TD-NMR in oil reservoirs",
                source_name="openalex",
                source_id="WS1",
                url="https://doi.org/10.1000/s1",
                published_date=date(2026, 6, 1),
                authors=[AuthorRef(name="Student", position="first"), ilya],
                journal="Journal of Magnetic Resonance",
                cited_by_count=12,
            ),
            sources=["openalex"],
            status="saved",
            relevance_score=60.0,
            match_reasons=["Keyword: Oil Reservoirs (título)"],
        ),
        StoredPaper(
            id=2,
            paper=Paper(
                title="Magnetic resonance in tight rocks",
                source_name="openalex",
                source_id="WS2",
                url="https://doi.org/10.1000/s2",
                published_date=date(2026, 8, 1),
                authors=[federico],
                journal="Magnetic Resonance in Chemistry",
            ),
            sources=["openalex"],
            status="inbox",
            relevance_score=30.0,
            match_reasons=["Keyword: Medios porosos (abstract)"],
        ),
    ]

    signature_papers = {
        "A20": {
            "title": "Spinach - A fast spin dynamics simulation library for magnetic resonance",
            "year": 2011,
            "journal": "Journal of Magnetic Resonance",
            "url": "https://doi.org/10.1016/j.jmr.2010.11.011",
            "cited_by_count": 1200,
        }
    }
    cited_authors = [
        {
            "openalex_id": "A20",
            "name": "Ilya Kuprov",
            "orcid": "0000-0003-0430-2682",
            "institution": "Univ. of Southampton",
            "country_code": "GB",
            "citing_saved_titles": ["Fast TD-NMR in oil reservoirs"],
        }
    ]
    return followed_authors, followed_journals, stored_papers, cached_networks, signature_papers, cited_authors


def test_recommender_authors_explanations_and_filters() -> None:
    fa, fj, sp, nets, sigs, cited = _base_setup()
    engine = RecommenderEngine(
        followed_authors=fa,
        followed_journals=fj,
        stored_papers=sp,
        cached_networks=nets,
        signature_papers=sigs,
        cited_authors_from_saved=cited,
    )
    recs = engine.recommend_authors(limit=10)
    by_id = {r.openalex_id: r for r in recs}

    # Excluye autores seguidos y megapaper
    assert "A1" not in by_id
    assert "A2" not in by_id
    assert "A99" not in by_id

    # Federico es coautor de Tito y Blümich + keyword local
    assert "A10" in by_id
    fed = by_id["A10"]
    assert "Coautoría" in fed.signals
    assert "Keywords" in fed.signals
    assert "RWTH Aachen, DE" in fed.explanation
    assert "B. Blümich" in fed.explanation and "Tito Bonagamba" in fed.explanation

    # Ilya aparece en Guardados y citado + signature paper Spinach
    assert "A20" in by_id
    ilya = by_id["A20"]
    assert "Guardados" in ilya.signals and "Citado" in ilya.signals
    assert "Spinach" in ilya.explanation
    assert "1200 citas" in ilya.explanation

    # Descarte excluye candidato
    engine_dismissed = RecommenderEngine(
        followed_authors=fa,
        followed_journals=fj,
        stored_papers=sp,
        cached_networks=nets,
        dismissed_authors={"A10"},
    )
    assert all(r.openalex_id != "A10" for r in engine_dismissed.recommend_authors())


def test_recommender_journals_excludes_followed_and_preprints() -> None:
    fa, fj, sp, nets, sigs, cited = _base_setup()
    engine = RecommenderEngine(
        followed_authors=fa,
        followed_journals=fj,
        stored_papers=sp,
        cached_networks=nets,
        signature_papers=sigs,
        cited_authors_from_saved=cited,
    )
    jrecs = engine.recommend_journals(limit=10)
    names = {r.name for r in jrecs}

    assert "Journal of Magnetic Resonance" not in names  # ya seguida
    assert "arXiv (preprint)" not in names  # preprint server excluido
    assert "Nature" not in names  # megapaper (>20 autores) ignorado
    assert "Magnetic Resonance in Chemistry" in names

    mrc = next(r for r in jrecs if r.name == "Magnetic Resonance in Chemistry")
    assert mrc.suggested_kind == "rmn"
    assert "Autores seguidos" in mrc.signals
    assert "Keywords" in mrc.signals
    assert mrc.explanation.endswith(".")
    # Preservar mayúsculas de nombres propios en la explicación
    assert "B. Blümich" in mrc.explanation
    assert "Tito Bonagamba" in mrc.explanation


def test_recommender_journals_normalizes_leading_the() -> None:
    fa, fj, sp, nets, sigs, cited = _base_setup()
    fj.append(FollowedJournal(id=2, name="Journal of Chemical Physics", kind="general"))
    nets["A1"].append(
        Paper(
            title="Relaxation dynamics in confined water",
            source_name="openalex",
            source_id="WJCP1",
            url="https://doi.org/10.1000/jcp1",
            published_date=date(2026, 5, 1),
            authors=[AuthorRef(name="Tito Bonagamba", openalex_id="A1")],
            journal="The Journal of Chemical Physics",
        )
    )
    engine = RecommenderEngine(
        followed_authors=fa,
        followed_journals=fj,
        stored_papers=sp,
        cached_networks=nets,
    )
    names = {r.name for r in engine.recommend_journals(limit=10)}
    assert "The Journal of Chemical Physics" not in names


def test_repository_dismissed_and_signature_cache() -> None:
    with PaperRepository(":memory:") as repo:
        repo.init_db()
        repo.dismiss_recommendation("author", "A10", "Federico Casanova")
        assert "A10" in repo.list_dismissed_recommendations("author")
        assert repo.count_dismissed_recommendations() == 1
        repo.clear_dismissed_recommendations()
        assert repo.count_dismissed_recommendations() == 0

        repo.save_author_signature_papers(
            {
                "A20": {
                    "title": "Spinach library",
                    "year": 2011,
                    "journal": "JMR",
                    "url": "https://doi.org/10.1016/j.jmr.2010.11.011",
                    "cited_by_count": 1200,
                }
            }
        )
        got = repo.get_author_signature_papers(["A20"], max_age_days=30)
        assert got["A20"]["title"] == "Spinach library"
        assert got["A20"]["cited_by_count"] == 1200
