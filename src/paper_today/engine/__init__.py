"""Motores de deduplicación multi-fuente y relevancia explicable."""

from .dedup import (
    extract_author_surnames,
    is_probable_duplicate,
    merge_papers,
    normalize_arxiv_id,
    normalize_doi,
    normalize_title,
)
from .filtering import RelevanceEngine

__all__ = [
    "RelevanceEngine",
    "extract_author_surnames",
    "is_probable_duplicate",
    "merge_papers",
    "normalize_arxiv_id",
    "normalize_doi",
    "normalize_title",
]
