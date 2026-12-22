"""Tests offline para el motor de relevancia explicable (`RelevanceEngine`)."""

from __future__ import annotations

from datetime import date

from paper_today.engine import RelevanceEngine
from paper_today.models import (
    AuthorRef,
    FollowedAuthor,
    FollowedJournal,
    KeywordRule,
    Paper,
)


def _sample_engine() -> RelevanceEngine:
    return RelevanceEngine(
        followed_authors=[
            FollowedAuthor(
                id=1,
                display_name="Tito José Bonagamba",
                openalex_id="A5003046925",
                role_filter="any",
            ),
            FollowedAuthor(
                id=2,
                display_name="Ilya Kuprov",
                openalex_id="A5035851986",
                role_filter="last",
            ),
        ],
        followed_journals=[
            FollowedJournal(id=1, name="Journal of Magnetic Resonance", kind="rmn"),
            FollowedJournal(id=2, name="Physical Review B", kind="general"),
        ],
        keyword_rules=[
            KeywordRule(
                id=1,
                name="Medios porosos",
                terms=["porous media", "medios porosos"],
                require_any=["nmr", "rmn", "relaxometry"],
                exclude=["bone graft"],
                weight=30.0,
            ),
            KeywordRule(
                id=2,
                name="RMN de dominio temporal",
                terms=["td-nmr", "time-domain nmr", "rmn de dominio temporal"],
                require_any=[],
                exclude=[],
                weight=35.0,
            ),
        ],
    )


def test_followed_author_priority_and_role_filter() -> None:
    engine = _sample_engine()

    # Tito como último autor (PI) -> +100
    paper_tito = Paper(
        title="Relaxation model in sandstones",
        source_name="openalex",
        source_id="W1",
        url="https://example.org/1",
        published_date=date(2026, 10, 1),
        authors=[
            AuthorRef(name="Student A", position="first"),
            AuthorRef(name="Tito Bonagamba", openalex_id="A5003046925", position="last"),
        ],
        journal="Journal of Magnetic Resonance",
    )
    res_tito = engine.evaluate(paper_tito)
    assert res_tito.matched_author is True
    assert res_tito.score == 125.0  # 100 autor + 25 revista RMN
    assert any("PI" in r for r in res_tito.match_reasons)

    # Ilya tiene role_filter="last"; si aparece primero no debe disparar match de autor
    paper_kuprov_first = Paper(
        title="Spin dynamics note",
        source_name="openalex",
        source_id="W2",
        url="https://example.org/2",
        published_date=date(2026, 10, 2),
        authors=[
            AuthorRef(name="Ilya Kuprov", openalex_id="A5035851986", position="first"),
            AuthorRef(name="Other PI", openalex_id="A999", position="last"),
        ],
    )
    res_kuprov = engine.evaluate(paper_kuprov_first)
    assert res_kuprov.matched_author is False
    assert res_kuprov.score == 0.0


def test_keywords_require_any_exclude_and_general_journal_guard() -> None:
    engine = _sample_engine()

    # 1. Paper en revista general sin NMR ni keywords -> 0 puntos (no mete ruido)
    irrelevant_prb = Paper(
        title="Dirac cones on a kagome lattice",
        source_name="openalex",
        source_id="W10",
        url="https://example.org/10",
        published_date=date(2026, 12, 1),
        journal="Physical Review B",
        abstract="We compute band structures.",
    )
    assert engine.evaluate(irrelevant_prb).score == 0.0

    # 2. 'porous media' SIN 'nmr' en abstract -> bloqueado por require_any
    no_nmr = Paper(
        title="CO2 injection in porous media",
        source_name="openalex",
        source_id="W11",
        url="https://example.org/11",
        published_date=date(2026, 12, 1),
        journal="Energy Engineering",
        abstract="Reservoir simulation using finite volumes.",
    )
    assert engine.evaluate(no_nmr).score == 0.0

    # 3. Excluido por 'bone graft'
    excluded = Paper(
        title="NMR study of porous media in bone graft scaffolds",
        source_name="openalex",
        source_id="W12",
        url="https://example.org/12",
        published_date=date(2026, 12, 1),
        abstract="Relaxometry results.",
    )
    assert engine.evaluate(excluded).score == 0.0

    # 4. Match bilingüe válido en español en título + revista general (suma bonus +10)
    spanish_match = Paper(
        title="Estudio de medios porosos con RMN de dominio temporal",
        source_name="openalex",
        source_id="W13",
        url="https://example.org/13",
        published_date=date(2026, 12, 1),
        journal="Physical Review B",
        abstract="Aplicaciones a reservorios.",
    )
    res = engine.evaluate(spanish_match)
    assert res.matched_rules == ["Medios porosos", "RMN de dominio temporal"]
    assert res.matched_journal is True
    assert res.score == 75.0  # 30 + 35 + 10 bonus revista general
    assert any("Medios porosos (título)" in r for r in res.match_reasons)
    assert any("RMN de dominio temporal (título)" in r for r in res.match_reasons)
