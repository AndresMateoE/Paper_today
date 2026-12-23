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


def test_saved_tags_crud_counts_and_filtering() -> None:
    with PaperRepository(":memory:") as repo:
        repo.init_db()
        repo.seed_defaults_if_empty()

        # Defaults creados
        initial_tags = {t.name for t in repo.list_tags()}
        assert {"Competencia", "Idea", "Método", "Citar"}.issubset(initial_tags)

        # Crear tag personalizado con color
        tid = repo.add_tag("Tesis cap. 2", "#be185d")
        assert any(t.name == "Tesis cap. 2" and t.color == "#be185d" for t in repo.list_tags())

        # Color inválido cae al default seguro
        repo.add_tag("Revision", "no-es-color")
        rev = next(t for t in repo.list_tags() if t.name == "Revision")
        assert rev.color.startswith("#") and len(rev.color) == 7

        # Insertar 2 papers guardados (uno multi-tag, otro sin tag)
        p1 = Paper(
            title="Paper A on porous media NMR",
            source_name="openalex",
            source_id="WA",
            url="https://example.org/a",
            published_date=date(2026, 12, 1),
            authors=[AuthorRef(name="Autor A")],
        )
        p2 = Paper(
            title="Paper B on TD-NMR",
            source_name="openalex",
            source_id="WB",
            url="https://example.org/b",
            published_date=date(2026, 12, 2),
            authors=[AuthorRef(name="Autor B")],
        )
        id1, _ = repo.upsert_paper(p1)
        id2, _ = repo.upsert_paper(p2)
        repo.update_paper_status(id1, status="saved", tags=["Tesis cap. 2", "Idea"])
        repo.update_paper_status(id2, status="saved", tags=[])

        counts = repo.get_saved_tag_counts()
        assert counts["Tesis cap. 2"] == 1
        assert counts["Idea"] == 1
        assert counts["__untagged__"] == 1

        # Filtrar por tag y por __untagged__
        by_tesis = repo.list_papers(status="saved", tag="Tesis cap. 2")
        assert [x.id for x in by_tesis] == [id1]
        untagged = repo.list_papers(status="saved", tag="__untagged__")
        assert [x.id for x in untagged] == [id2]

        # Renombrar propaga a papers.user_tags_json
        repo.update_tag(tid, "Tesis Cap 2", "#0369a1")
        p1_reloaded = repo.get_paper(id1)
        assert p1_reloaded is not None
        assert "Tesis Cap 2" in p1_reloaded.user_tags
        assert "Tesis cap. 2" not in p1_reloaded.user_tags

        # Borrar quita el tag de saved_tags y de los papers
        repo.delete_tag(tid)
        p1_after = repo.get_paper(id1)
        assert p1_after is not None
        assert p1_after.user_tags == ["Idea"]
        assert all(t.id != tid for t in repo.list_tags())


def test_seed_migrates_existing_user_tags_into_saved_tags() -> None:
    with PaperRepository(":memory:") as repo:
        repo.init_db()
        p = Paper(
            title="Legacy tagged paper in RMN",
            source_name="openalex",
            source_id="WLEG",
            url="https://example.org/leg",
            published_date=date(2026, 11, 1),
            authors=[AuthorRef(name="Autor L")],
        )
        pid, _ = repo.upsert_paper(p)
        repo.update_paper_status(pid, status="saved", tags=["CarpetaVieja"])
        repo.seed_defaults_if_empty()

        names = {t.name for t in repo.list_tags()}
        assert "CarpetaVieja" in names
        assert "Competencia" in names


def test_twin_journal_editions_merge_preferring_international() -> None:
    german = Paper(
        title="Hyperpolarization of Molecular Deuterium in Solution",
        source_name="openalex",
        source_id="WDE",
        url="https://doi.org/10.1002/ange.202600001",
        published_date=date(2026, 3, 9),
        authors=[AuthorRef(name="Ilya Kuprov", openalex_id="A5035851986")],
        journal="Angewandte Chemie",
        doi="10.1002/ange.202600001",
        is_preprint=False,
    )
    intl = Paper(
        title="Hyperpolarization of Molecular Deuterium in Solution",
        source_name="openalex",
        source_id="WINT",
        url="https://doi.org/10.1002/anie.202600001",
        published_date=date(2026, 3, 8),
        authors=[AuthorRef(name="Ilya Kuprov", openalex_id="A5035851986")],
        journal="Angewandte Chemie International Edition",
        doi="10.1002/anie.202600001",
        is_preprint=False,
    )
    assert is_probable_duplicate(german, intl) is True
    merged = merge_papers(german, intl)
    assert merged.journal == "Angewandte Chemie International Edition"
    assert merged.doi == "10.1002/anie.202600001"


def test_export_and_import_profile_roundtrip_and_idempotency() -> None:
    with PaperRepository(":memory:") as src_repo:
        src_repo.init_db()
        src_repo.seed_defaults_if_empty()
        src_repo.add_tag("Tesis RMN", "#be185d")
        exported = src_repo.export_profile()

        assert exported["schema_version"] == 1
        assert "papers" not in exported
        assert "api_key" not in str(exported).lower()
        assert len(exported["authors"]) >= 2
        assert len(exported["journals"]) >= 5
        assert len(exported["keyword_rules"]) >= 4
        assert any(t["name"] == "Tesis RMN" for t in exported["saved_tags"])

    with PaperRepository(":memory:") as dst_repo:
        dst_repo.init_db()
        counts1 = dst_repo.import_profile(exported)
        assert counts1["authors"] == len(exported["authors"])
        assert counts1["tags"] == len(exported["saved_tags"])

        # Re-importar debe ser idempotente (sin duplicar filas)
        dst_repo.import_profile(exported)
        assert len(dst_repo.list_followed_authors()) == len(exported["authors"])
        assert len(dst_repo.list_followed_journals()) == len(exported["journals"])
        assert len(dst_repo.list_keyword_rules()) == len(exported["keyword_rules"])
        assert any(t.name == "Tesis RMN" and t.color == "#be185d" for t in dst_repo.list_tags())
