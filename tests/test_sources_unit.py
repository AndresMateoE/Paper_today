"""Tests unitarios offline para los parseadores de OpenAlex y arXiv."""

from __future__ import annotations

from datetime import date

from paper_today.sources.arxiv import parse_atom_feed
from paper_today.sources.openalex import OpenAlexSource, reconstruct_abstract


def test_reconstruct_abstract_basic_and_repeated_words() -> None:
    inverted = {
        "NMR": [0, 4],
        "in": [1],
        "porous": [2],
        "media": [3],
        "relaxometry.": [5],
    }
    assert reconstruct_abstract(inverted) == "NMR in porous media NMR relaxometry."


def test_reconstruct_abstract_empty_or_none() -> None:
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None


def test_openalex_parse_work_complete() -> None:
    sample = {
        "id": "https://openalex.org/W4390000001",
        "doi": "https://doi.org/10.1016/j.jmr.2026.107001",
        "title": "Single-sided   NMR\nin porous media",
        "publication_date": "2026-10-15",
        "type": "article",
        "cited_by_count": 4,
        "primary_location": {
            "source": {"display_name": "Journal of Magnetic Resonance"},
            "landing_page_url": "https://example.org/paper",
        },
        "open_access": {"oa_url": "https://example.org/paper.pdf"},
        "abstract_inverted_index": {
            "We": [0],
            "study": [1],
            "TD-NMR.": [2],
        },
        "authorships": [
            {
                "author_position": "first",
                "author": {
                    "id": "https://openalex.org/A111",
                    "display_name": "Ana Pérez",
                    "orcid": "https://orcid.org/0000-0001-2345-6789",
                },
                "institutions": [{"display_name": "IFEG", "country_code": "AR"}],
            },
            {
                "author_position": "last",
                "author": {
                    "id": "https://openalex.org/A222",
                    "display_name": "Tito Bonagamba",
                    "orcid": None,
                },
                "institutions": [{"display_name": "USP", "country_code": "BR"}],
            },
        ],
        "topics": [
            {"display_name": "Nuclear Magnetic Resonance"},
            {"display_name": "Porous Media"},
        ],
    }

    with OpenAlexSource() as source:
        paper = source._parse_work(sample)

    assert paper.source_name == "openalex"
    assert paper.source_id == "W4390000001"
    assert paper.doi == "10.1016/j.jmr.2026.107001"
    assert paper.url == "https://doi.org/10.1016/j.jmr.2026.107001"
    assert paper.title == "Single-sided NMR in porous media"
    assert paper.published_date == date(2026, 10, 15)
    assert paper.journal == "Journal of Magnetic Resonance"
    assert paper.abstract == "We study TD-NMR."
    assert paper.has_abstract is True
    assert paper.oa_url == "https://example.org/paper.pdf"
    assert paper.first_author == "Ana Pérez"
    assert paper.last_author == "Tito Bonagamba"
    assert paper.authors[0].orcid == "0000-0001-2345-6789"
    assert paper.authors[0].country_code == "AR"
    assert paper.topics == ["Nuclear Magnetic Resonance", "Porous Media"]
    assert paper.is_preprint is False


def test_openalex_parse_work_without_abstract_or_institution() -> None:
    sample = {
        "id": "https://openalex.org/W4390000002",
        "doi": None,
        "title": "Closed access NMR note",
        "publication_date": "2026-09-01",
        "type": "preprint",
        "primary_location": {"source": None, "landing_page_url": "https://example.org/landing"},
        "open_access": {},
        "abstract_inverted_index": None,
        "authorships": [
            {
                "author_position": "first",
                "author": {"id": "https://openalex.org/A999", "display_name": "Ilya Kuprov"},
                "institutions": [],
            }
        ],
    }

    with OpenAlexSource() as source:
        paper = source._parse_work(sample)

    assert paper.has_abstract is False
    assert paper.abstract is None
    assert paper.url == "https://example.org/landing"
    assert paper.is_preprint is True
    assert paper.authors[0].institution is None
    assert paper.first_author == "Ilya Kuprov"
    assert paper.last_author == "Ilya Kuprov"


def test_arxiv_parse_atom_feed() -> None:
    xml_sample = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry>
        <id>http://arxiv.org/abs/2611.12345v1</id>
        <published>2026-11-10T12:34:56Z</published>
        <title>Fast spin dynamics
          in porous media</title>
        <summary>We apply time-domain NMR
          to oil reservoir rocks.</summary>
        <author>
          <name>Juan Gómez</name>
          <arxiv:affiliation>CONICET</arxiv:affiliation>
        </author>
        <author>
          <name>Ilya Kuprov</name>
        </author>
        <arxiv:doi>10.1103/PhysRevB.110.012345</arxiv:doi>
        <arxiv:journal_ref>Phys. Rev. B 110, 012345 (2026)</arxiv:journal_ref>
        <link href="http://arxiv.org/abs/2611.12345v1" rel="alternate" type="text/html"/>
        <link title="pdf" href="http://arxiv.org/pdf/2611.12345v1" rel="related" type="application/pdf"/>
        <category term="cond-mat.soft" scheme="http://arxiv.org/schemas/atom"/>
        <category term="physics.chem-ph" scheme="http://arxiv.org/schemas/atom"/>
      </entry>
    </feed>
    """

    papers = parse_atom_feed(xml_sample)
    assert len(papers) == 1

    paper = papers[0]
    assert paper.source_name == "arxiv"
    assert paper.arxiv_id == "2611.12345v1"
    assert paper.title == "Fast spin dynamics in porous media"
    assert paper.abstract == "We apply time-domain NMR to oil reservoir rocks."
    assert paper.published_date == date(2026, 11, 10)
    assert paper.doi == "10.1103/PhysRevB.110.012345"
    assert paper.journal == "Phys. Rev. B 110, 012345 (2026)"
    assert paper.oa_url == "http://arxiv.org/pdf/2611.12345v1"
    assert paper.first_author == "Juan Gómez"
    assert paper.last_author == "Ilya Kuprov"
    assert paper.authors[0].institution == "CONICET"
    assert paper.topics == ["cond-mat.soft", "physics.chem-ph"]
    assert paper.is_preprint is True
