"""Motores de deduplicación multi-fuente, relevancia explicable y red de coautoría."""

from .dedup import (
    extract_author_surnames,
    is_probable_duplicate,
    merge_papers,
    normalize_arxiv_id,
    normalize_doi,
    normalize_title,
)
from .filtering import RelevanceEngine
from .network import build_coauthor_graph

__all__ = [
    "RelevanceEngine",
    "build_coauthor_graph",
    "extract_author_surnames",
    "is_probable_duplicate",
    "merge_papers",
    "normalize_arxiv_id",
    "normalize_doi",
    "normalize_title",
]
