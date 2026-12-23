"""Motores de deduplicación multi-fuente, relevancia explicable, red y recomendaciones."""

from .dedup import (
    extract_author_surnames,
    is_probable_duplicate,
    merge_papers,
    normalize_arxiv_id,
    normalize_doi,
    normalize_journal_name,
    normalize_title,
)
from .filtering import RelevanceEngine
from .network import build_coauthor_graph
from .recommender import RecommenderEngine

__all__ = [
    "RecommenderEngine",
    "RelevanceEngine",
    "build_coauthor_graph",
    "extract_author_surnames",
    "is_probable_duplicate",
    "merge_papers",
    "normalize_arxiv_id",
    "normalize_doi",
    "normalize_journal_name",
    "normalize_title",
]
