"""Servicio de descubrimiento que alimenta la pestaña Descubrir (Hito 4)."""

from __future__ import annotations

from typing import Any

from paper_today.engine import RecommenderEngine
from paper_today.models import AuthorRecommendation, JournalRecommendation
from paper_today.sources.base import SourceError
from paper_today.storage import PaperRepository


class DiscoveryService:
    """Combina datos locales SQLite + cachés OpenAlex para recomendar autores y revistas."""

    def __init__(self, repo: PaperRepository) -> None:
        self.repo = repo

    def build_recommendations(
        self,
        limit_authors: int = 15,
        limit_journals: int = 10,
        cited_authors_from_saved: list[dict[str, Any]] | None = None,
    ) -> tuple[list[AuthorRecommendation], list[JournalRecommendation]]:
        """Genera recomendaciones de forma instantánea leyendo solo datos locales."""
        followed_authors = self.repo.list_followed_authors(enabled_only=True)
        followed_journals = self.repo.list_followed_journals(enabled_only=True)
        stored_papers = self.repo.list_papers(status=None, min_score=0.0, limit=1000)
        cached_networks = self.repo.list_all_cached_author_networks(max_age_days=14)
        dismissed_authors = self.repo.list_dismissed_recommendations("author")
        dismissed_journals = self.repo.list_dismissed_recommendations("journal")

        # Primera pasada para saber qué autores necesitan signature papers cacheados
        base_engine = RecommenderEngine(
            followed_authors=followed_authors,
            followed_journals=followed_journals,
            stored_papers=stored_papers,
            cached_networks=cached_networks,
            cited_authors_from_saved=cited_authors_from_saved,
            dismissed_authors=dismissed_authors,
            dismissed_journals=dismissed_journals,
        )
        prelim_authors = base_engine.recommend_authors(limit=max(limit_authors, 20))
        candidate_ids = [a.openalex_id for a in prelim_authors if a.openalex_id]
        signature_papers = self.repo.get_author_signature_papers(candidate_ids, max_age_days=30)

        engine = RecommenderEngine(
            followed_authors=followed_authors,
            followed_journals=followed_journals,
            stored_papers=stored_papers,
            cached_networks=cached_networks,
            signature_papers=signature_papers,
            cited_authors_from_saved=cited_authors_from_saved,
            dismissed_authors=dismissed_authors,
            dismissed_journals=dismissed_journals,
        )
        return (
            engine.recommend_authors(limit=limit_authors),
            engine.recommend_journals(limit=limit_journals),
        )

    def refresh_from_openalex(
        self,
        openalex: Any,
        max_authors_to_cache: int = 6,
    ) -> dict[str, Any]:
        """Enriquece redes de coautoría faltantes, citas de guardados y papers representativos."""
        errors: list[str] = []
        networks_cached = 0
        cited_authors: list[dict[str, Any]] = []
        signatures_fetched = 0

        followed_authors = [
            a
            for a in self.repo.list_followed_authors(enabled_only=True)
            if a.openalex_id
        ]

        # 1. Cachear redes de coautoría para autores seguidos que aún no estén en caché
        existing_networks = self.repo.list_all_cached_author_networks(max_age_days=7)
        for author in followed_authors:
            if networks_cached >= max_authors_to_cache:
                break
            aid = (author.openalex_id or "").upper()
            if not aid or aid in existing_networks:
                continue
            try:
                profile = openalex.get_author_profile(aid)
                works = openalex.fetch_author_works_for_network(aid, limit=100)
                self.repo.save_cached_author_network(aid, profile, works)
                networks_cached += 1
            except SourceError as exc:
                errors.append(f"Red de {author.display_name}: {exc}")

        # 2. Extraer autores citados en papers Guardados con DOI
        saved_papers = self.repo.list_papers(status="saved", min_score=0.0, limit=30)
        saved_dois = [p.paper.doi for p in saved_papers if p.paper.doi][:10]
        if saved_dois:
            try:
                cited_authors = openalex.fetch_cited_authors_for_dois(saved_dois)
            except SourceError as exc:
                errors.append(f"Referencias de guardados: {exc}")

        # 3. Buscar en 1 llamada batcheada el paper más citado de los Top 15 candidatos
        prelim_authors, _ = self.build_recommendations(
            limit_authors=15,
            limit_journals=10,
            cited_authors_from_saved=cited_authors,
        )
        candidate_ids = [a.openalex_id for a in prelim_authors if a.openalex_id]
        already_cached_sigs = self.repo.get_author_signature_papers(candidate_ids, max_age_days=30)
        missing_sig_ids = [aid for aid in candidate_ids if aid not in already_cached_sigs][:15]
        if missing_sig_ids:
            try:
                fetched = openalex.fetch_signature_papers_for_authors(missing_sig_ids)
                self.repo.save_author_signature_papers(fetched)
                signatures_fetched = len(fetched)
            except SourceError as exc:
                errors.append(f"Papers representativos: {exc}")

        return {
            "networks_cached": networks_cached,
            "cited_authors_found": len(cited_authors),
            "signatures_fetched": signatures_fetched,
            "errors": errors,
        }
