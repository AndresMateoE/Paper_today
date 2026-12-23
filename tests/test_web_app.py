"""Tests offline de la aplicación web local (FastAPI TestClient + DB temporal)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import TracebackType

from fastapi.testclient import TestClient

from paper_today.config import AppConfig
from paper_today.models import AuthorProfile, AuthorRef, JournalProfile, Paper
from paper_today.web import create_app


class _FakeOpenAlex:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def __enter__(self) -> _FakeOpenAlex:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    def fetch_by_author_ids(self, author_ids: list[str], days_back: int = 365, limit: int = 50) -> list[Paper]:
        return [
            Paper(
                title="Porous media relaxometry by Tito Bonagamba group",
                source_name="openalex",
                source_id="W1001",
                url="https://doi.org/10.1016/j.jmr.2026.1001",
                published_date=date.today(),
                authors=[
                    AuthorRef(name="Student One", position="first"),
                    AuthorRef(name="Tito José Bonagamba", openalex_id="A5003046925", position="last"),
                ],
                journal="Journal of Magnetic Resonance",
                abstract="We apply TD-NMR relaxometry to carbonate porous media.",
                doi="10.1016/j.jmr.2026.1001",
                is_preprint=False,
            )
        ]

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
        return []

    def search_authors(self, name: str, limit: int = 6) -> list[AuthorProfile]:
        return [
            AuthorProfile(
                openalex_id="A999999",
                display_name="Bernhard Blümich",
                orcid="0000-0002-1234-5678",
                institution="RWTH Aachen University",
                country_code="DE",
                works_count=500,
                cited_by_count=20000,
            )
        ]

    def search_journals(self, name: str, limit: int = 6) -> list[JournalProfile]:
        return [
            JournalProfile(
                name="Magnetic Resonance in Chemistry",
                issn="0749-1581",
                openalex_id="S12345",
                publisher="Wiley",
            )
        ]

    def get_author_profile(self, author_id: str) -> AuthorProfile | None:
        return AuthorProfile(
            openalex_id=author_id,
            display_name="Tito José Bonagamba",
            orcid="0000-0001-8894-9170",
            institution="USP",
            country_code="BR",
            works_count=300,
            cited_by_count=5400,
        )

    def fetch_author_works_for_network(self, author_id: str, limit: int = 100) -> list[Paper]:
        tito = AuthorRef(name="Tito José Bonagamba", openalex_id="A5003046925", institution="USP", country_code="BR")
        ana = AuthorRef(name="Ana Pérez", openalex_id="A777777", institution="IFEG", country_code="AR")
        return [
            Paper(
                title="Porous media NMR network paper 1",
                source_name="openalex",
                source_id="WN1",
                url="https://doi.org/10.1000/n1",
                published_date=date(2026, 6, 1),
                authors=[tito, ana],
                journal="JMR",
                cited_by_count=5,
            ),
            Paper(
                title="Porous media NMR network paper 2",
                source_name="openalex",
                source_id="WN2",
                url="https://doi.org/10.1000/n2",
                published_date=date(2026, 10, 1),
                authors=[tito, ana],
                journal="SSNMR",
                cited_by_count=2,
            ),
        ]


class _FakeArxiv:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def __enter__(self) -> _FakeArxiv:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    def fetch_by_keywords(self, query: str, days_back: int = 365, limit: int = 15) -> list[Paper]:
        return [
            Paper(
                title="Single-sided NMR prototype for oil reservoir rocks",
                source_name="arxiv",
                source_id="2612.00099v1",
                url="https://arxiv.org/abs/2612.00099v1",
                published_date=date.today(),
                authors=[AuthorRef(name="Lucía Fernández", position="first")],
                journal="arXiv (preprint)",
                abstract="A low-cost unilateral NMR sensor for porous rocks.",
                arxiv_id="2612.00099v1",
                is_preprint=True,
            )
        ]


class _FakeRss:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def __enter__(self) -> _FakeRss:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    def fetch_feed(self, feed_url: str, journal_name: str | None = None, limit: int = 40) -> list[Paper]:
        return []


class _FakeEuropePmc:
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def __enter__(self) -> _FakeEuropePmc:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    def fetch_by_keywords(self, query: str, days_back: int = 180, limit: int = 25) -> list[Paper]:
        return []


def _make_client(tmp_path: Path) -> TestClient:
    cfg = AppConfig(
        openalex_api_key="test-key",
        openalex_email="test@example.com",
        db_path=tmp_path / "test.db",
    )
    app = create_app(
        config=cfg,
        openalex_factory=_FakeOpenAlex,
        arxiv_factory=_FakeArxiv,
        rss_factory=_FakeRss,
        europepmc_factory=_FakeEuropePmc,
    )
    return TestClient(app)


def test_pages_sync_filters_and_triage(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 1. Vistas iniciales OK
    for route in ("/", "/saved", "/dismissed", "/config", "/static/styles.css", "/static/app.js"):
        assert client.get(route).status_code == 200

    # 2. Sync con fuentes stub
    sync_resp = client.post("/api/sync?days_back=180")
    assert sync_resp.status_code == 200
    payload = sync_resp.json()
    assert payload["inserted_count"] == 2
    assert payload["stats"]["inbox"] == 2

    # 3. Muro muestra ambos papers con motivos
    inbox_html = client.get("/").text
    assert "Porous media relaxometry by Tito Bonagamba group" in inbox_html
    assert "Single-sided NMR prototype for oil reservoir rocks" in inbox_html
    assert "Autor seguido" in inbox_html

    # 4. Filtros: solo autores seguidos y solo preprints
    authors_html = client.get("/?authors_only=1").text
    assert "Tito Bonagamba" in authors_html
    assert "Single-sided NMR prototype" not in authors_html

    preprints_html = client.get("/?preprints_only=1").text
    assert "Single-sided NMR prototype" in preprints_html
    assert "Tito Bonagamba" not in preprints_html

    # 5. Triage: guardar paper 1 con etiquetas y nota
    save_resp = client.post(
        "/api/papers/1/status",
        json={"status": "saved", "tags": ["Competencia", "Idea"], "notes": "Comparar T2"},
    )
    assert save_resp.status_code == 200
    assert save_resp.json()["stats"]["saved"] == 1
    assert save_resp.json()["stats"]["inbox"] == 1

    saved_html = client.get("/saved").text
    assert "Porous media relaxometry" in saved_html
    assert "Comparar T2" in saved_html

    # 6. Descartar paper 2 y restaurarlo
    dismiss_resp = client.post("/api/papers/2/status", json={"status": "dismissed"})
    assert dismiss_resp.status_code == 200
    assert "Single-sided NMR prototype" in client.get("/dismissed").text

    restore_resp = client.post("/api/papers/2/status", json={"status": "inbox"})
    assert restore_resp.status_code == 200
    assert restore_resp.json()["stats"]["inbox"] == 1


def test_config_crud_search_and_rescore(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    client.post("/api/sync?days_back=180")

    # Buscador en vivo de autores y revistas
    author_search = client.get("/api/search/authors?q=Blumich")
    assert author_search.status_code == 200
    assert "Bernhard Blümich" in author_search.text
    assert "+ Seguir" in author_search.text

    journal_search = client.get("/api/search/journals?q=Magnetic")
    assert journal_search.status_code == 200
    assert "Magnetic Resonance in Chemistry" in journal_search.text

    # Agregar autor vía formulario
    add_author = client.post(
        "/config/authors",
        data={
            "display_name": "Bernhard Blümich",
            "openalex_id": "A999999",
            "institution": "RWTH Aachen University",
            "country_code": "DE",
            "role_filter": "last",
        },
        follow_redirects=True,
    )
    assert add_author.status_code == 200
    assert "Bernhard Blümich" in add_author.text

    # Agregar revista vía formulario
    add_journal = client.post(
        "/config/journals",
        data={"name": "Magnetic Resonance in Chemistry", "issn": "0749-1581", "kind": "rmn"},
        follow_redirects=True,
    )
    assert add_journal.status_code == 200
    assert "Magnetic Resonance in Chemistry" in add_journal.text

    # Agregar regla de keyword y verificar recálculo
    add_rule = client.post(
        "/config/rules",
        data={
            "name": "Sensores portátiles",
            "terms": "unilateral nmr sensor, portable nmr",
            "require_any": "",
            "exclude": "",
            "weight": "40",
        },
        follow_redirects=True,
    )
    assert add_rule.status_code == 200
    assert "Sensores portátiles" in add_rule.text

    # Verificar que el paper de arXiv ahora matchea la nueva regla
    inbox_html = client.get("/").text
    assert "Sensores portátiles" in inbox_html

    # Endpoint /api/rescore
    rescore = client.post("/api/rescore")
    assert rescore.status_code == 200
    assert rescore.json()["updated"] == 2

    # Actualizar RSS de una revista en /config
    import re

    cfg_html = client.get("/config").text
    rss_match = re.search(r'action="/config/journals/(\d+)/rss"', cfg_html)
    assert rss_match is not None
    jid = rss_match.group(1)
    bad_rss = client.post(
        f"/config/journals/{jid}/rss",
        data={"rss_url": "ftp://invalido"},
        follow_redirects=True,
    )
    assert "http://" in bad_rss.text
    good_rss = client.post(
        f"/config/journals/{jid}/rss",
        data={"rss_url": "https://example.org/custom-feed.xml"},
        follow_redirects=True,
    )
    assert good_rss.status_code == 200
    assert "https://example.org/custom-feed.xml" in good_rss.text


def test_saved_folders_tags_create_filter_and_delete(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    client.post("/api/sync?days_back=180")

    # Crear carpeta/etiqueta nueva con color
    create_resp = client.post(
        "/saved/tags",
        data={"name": "Tesis", "color": "#be185d"},
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert "Tesis" in create_resp.text

    # Guardar paper 1 con múltiples tags y paper 2 sin tags
    r1 = client.post(
        "/api/papers/1/status",
        json={"status": "saved", "tags": ["Tesis", "Idea"]},
    )
    assert r1.status_code == 200
    assert r1.json()["tag_counts"]["Tesis"] == 1
    assert r1.json()["tag_counts"]["Idea"] == 1

    r2 = client.post("/api/papers/2/status", json={"status": "saved", "tags": []})
    assert r2.status_code == 200
    assert r2.json()["tag_counts"]["__untagged__"] == 1

    # Filtrar por carpeta "Tesis"
    tesis_html = client.get("/saved?tag=Tesis").text
    assert "Porous media relaxometry by Tito Bonagamba group" in tesis_html
    assert "Single-sided NMR prototype" not in tesis_html

    # Filtrar por "Sin etiqueta"
    untagged_html = client.get("/saved?tag=__untagged__").text
    assert "Single-sided NMR prototype" in untagged_html
    assert "Porous media relaxometry by Tito Bonagamba group" not in untagged_html

    # Eliminar carpeta "Tesis" usando el ID encontrado en /saved
    import re

    saved_html = client.get("/saved").text
    match = re.search(r'action="/saved/tags/(\d+)/delete"', saved_html)
    assert match is not None
    # Localizar específicamente el botón de "Tesis" dentro del drawer Administrar
    tesis_match = re.search(
        r'class="manage-tag-item">.*?<span>Tesis</span>.*?action="/saved/tags/(\d+)/delete"',
        saved_html,
        flags=re.DOTALL,
    )
    assert tesis_match is not None
    del_resp = client.post(f"/saved/tags/{tesis_match.group(1)}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert 'data-tag="Tesis"' not in del_resp.text
    assert 'data-tag="Idea"' in del_resp.text


def test_network_page_cache_and_follow_endpoint(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    page = client.get("/network")
    assert page.status_code == 200
    assert "Red de coautoría" in page.text

    # Búsqueda en modo red devuelve link "Ver red"
    search = client.get("/api/search/authors?q=Blumich&mode=network")
    assert search.status_code == 200
    assert "Ver red" in search.text
    assert "/network?author_id=A999999" in search.text

    # Primera llamada carga desde fuente (cached=False)
    r1 = client.get("/api/network/A5003046925?min_shared=2")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["ok"] is True
    assert d1["cached"] is False
    assert d1["graph"]["stats"]["shown_coauthors"] == 1

    # Segunda llamada sirve desde caché SQLite (cached=True)
    r2 = client.get("/api/network/A5003046925?min_shared=2")
    assert r2.status_code == 200
    assert r2.json()["cached"] is True

    # Seguir coautor directo desde el inspector
    follow = client.post(
        "/api/authors/follow",
        json={
            "display_name": "Ana Pérez",
            "openalex_id": "A777777",
            "institution": "IFEG",
            "country_code": "AR",
        },
    )
    assert follow.status_code == 200
    assert follow.json()["ok"] is True

    # El grafo ahora marca al coautor como seguido
    r3 = client.get("/api/network/A5003046925?min_shared=2")
    nodes = {n["id"]: n for n in r3.json()["graph"]["nodes"]}
    assert nodes["A777777"]["is_followed"] is True
