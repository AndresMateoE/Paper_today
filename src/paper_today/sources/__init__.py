"""Adaptadores de fuentes científicas (OpenAlex, arXiv, y RSS en hitos futuros)."""

from .arxiv import ArxivSource
from .base import SourceAdapter, SourceError
from .openalex import OpenAlexSource, reconstruct_abstract

__all__ = [
    "ArxivSource",
    "OpenAlexSource",
    "SourceAdapter",
    "SourceError",
    "reconstruct_abstract",
]
