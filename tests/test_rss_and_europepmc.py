"""Tests unitarios offline para `RssSource` (RSS 2.0 / RDF / Atom) y `EuropePmcSource`."""

from __future__ import annotations

from datetime import date

from paper_today.sources import parse_europepmc_response, parse_rss_feed


def test_parse_sciencedirect_rss2_articles_in_press() -> None:
    xml_sample = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
      <channel>
        <title><![CDATA[ScienceDirect Publication: Journal of Magnetic Resonance]]></title>
        <item>
          <title><![CDATA[Low-field NMR relaxometry in carbonate cores]]></title>
          <description><![CDATA[<p>Publication date: February 2027</p><p><b>Source:</b> Journal of Magnetic Resonance, Volume 395</p><p>Author(s): Ana Pérez, Tito Bonagamba</p>]]></description>
          <link>https://www.sciencedirect.com/science/article/pii/S1090780726009999?dgcid=rss_sd_all</link>
          <guid isPermaLink="false">https://www.sciencedirect.com/science/article/pii/S1090780726009999</guid>
        </item>
      </channel>
    </rss>
    """
    papers = parse_rss_feed(xml_sample, journal_name="Journal of Magnetic Resonance")
    assert len(papers) == 1
    p = papers[0]
    assert p.source_name == "rss"
    assert p.title == "Low-field NMR relaxometry in carbonate cores"
    assert p.journal == "Journal of Magnetic Resonance"
    assert p.published_date == date(2027, 2, 1)
    assert p.abstract is None  # No guardar la metadata de ScienceDirect como abstract
    assert p.url == "https://www.sciencedirect.com/science/article/pii/S1090780726009999"
    assert p.source_id == "https://www.sciencedirect.com/science/article/pii/S1090780726009999"
    assert [a.name for a in p.authors] == ["Ana Pérez", "Tito Bonagamba"]
    assert p.authors[0].position == "first"
    assert p.authors[1].position == "last"


def test_parse_aps_rdf_rss1_extracts_doi_and_clean_abstract() -> None:
    xml_sample = """<?xml version="1.0" encoding="UTF-8"?>
    <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
             xmlns:dc="http://purl.org/dc/elements/1.1/"
             xmlns="http://purl.org/rss/1.0/">
      <channel rdf:about="http://journals.aps.org/prb/">
        <title>Recent Articles in Phys. Rev. B</title>
      </channel>
      <item rdf:about="http://link.aps.org/doi/10.1103/PhysRevB.114.012345">
        <title>Spin relaxation in porous media</title>
        <link>http://link.aps.org/doi/10.1103/PhysRevB.114.012345</link>
        <description>Author(s): Carlos Ruiz and Ilya Kuprov&lt;br/&gt;&lt;p&gt;We study time-domain NMR relaxation in &lt;math&gt;&lt;mi&gt;H&lt;/mi&gt;&lt;/math&gt; porous rocks under low magnetic fields with high accuracy.&lt;/p&gt;[Phys. Rev. B 114, 012345] Published Wed Dec 23, 2026</description>
      </item>
    </rdf:RDF>
    """
    papers = parse_rss_feed(xml_sample, journal_name="Physical Review B")
    assert len(papers) == 1
    p = papers[0]
    assert p.source_name == "rss"
    assert p.doi == "10.1103/physrevb.114.012345"
    assert p.url == "https://doi.org/10.1103/physrevb.114.012345"
    assert p.published_date == date(2026, 12, 23)
    assert [a.name for a in p.authors] == ["Carlos Ruiz", "Ilya Kuprov"]
    assert p.has_abstract is True
    assert "time-domain NMR relaxation" in (p.abstract or "")
    assert "Published Wed" not in (p.abstract or "")
    assert "<math>" not in (p.abstract or "")


def test_parse_generic_atom_feed() -> None:
    atom_sample = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>Magnetic Resonance Letters</title>
      <entry>
        <id>tag:mrl,2026:1</id>
        <title>Single-sided NMR progress</title>
        <link rel="alternate" href="https://example.org/mrl/1"/>
        <published>2026-12-20T08:00:00Z</published>
        <author><name>Laura Gómez</name></author>
        <summary>Overview of unilateral NMR sensors applied to oil reservoirs and porous media rocks.</summary>
      </entry>
    </feed>
    """
    papers = parse_rss_feed(atom_sample)
    assert len(papers) == 1
    assert papers[0].journal == "Magnetic Resonance Letters"
    assert papers[0].published_date == date(2026, 12, 20)
    assert papers[0].authors[0].name == "Laura Gómez"
    assert papers[0].has_abstract is True


def test_parse_europepmc_response_journal_and_preprint() -> None:
    payload = {
        "resultList": {
            "result": [
                {
                    "id": "43145715",
                    "source": "MED",
                    "pmcid": "PMC13842263",
                    "doi": "10.1021/acsami.6c16040",
                    "title": "Porous media NMR <i>relaxometry</i>",
                    "abstractText": "<h4>Background</h4>We measure water mobility in porous media using TD-NMR.",
                    "firstPublicationDate": "2026-11-01",
                    "isOpenAccess": "Y",
                    "citedByCount": 2,
                    "journalInfo": {"journal": {"title": "ACS Applied Materials & Interfaces"}},
                    "authorList": {
                        "author": [
                            {
                                "fullName": "Pérez A",
                                "authorId": {"type": "ORCID", "value": "0000-0001-1111-2222"},
                                "authorAffiliationDetailsList": {
                                    "authorAffiliation": [{"affiliation": "CONICET, AR"}]
                                },
                            },
                            {"fullName": "Bonagamba T"},
                        ]
                    },
                },
                {
                    "id": "PPR99999",
                    "source": "PPR",
                    "title": "New single-sided NMR magnet",
                    "abstractText": "Compact unilateral NMR prototype.",
                    "firstPublicationDate": "2026-12-15",
                    "isOpenAccess": "N",
                },
            ]
        }
    }

    papers = parse_europepmc_response(payload)
    assert len(papers) == 2

    art, pre = papers
    assert art.source_name == "europepmc"
    assert art.doi == "10.1021/acsami.6c16040"
    assert art.title == "Porous media NMR relaxometry"
    assert art.abstract == "Background We measure water mobility in porous media using TD-NMR."
    assert art.oa_url == "https://europepmc.org/article/PMC/PMC13842263"
    assert art.authors[0].orcid == "0000-0001-1111-2222"
    assert art.authors[0].institution == "CONICET, AR"
    assert art.is_preprint is False
    assert art.cited_by_count == 2

    assert pre.is_preprint is True
    assert pre.journal == "Europe PMC (preprint)"
    assert pre.url == "https://europepmc.org/article/PPR/PPR99999"
