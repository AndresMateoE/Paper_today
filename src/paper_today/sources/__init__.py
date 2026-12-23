"""Adaptadores de fuentes científicas (OpenAlex, arXiv, RSS y Europe PMC)."""

from .arxiv import ArxivSource
from .base import SourceAdapter, SourceError
from .europepmc import EuropePmcSource, parse_europepmc_response
from .openalex import OpenAlexSource, reconstruct_abstract
from .rss import RssSource, parse_rss_feed

__all__ = [
    "ArxivSource",
    "EuropePmcSource",
    "OpenAlexSource",
    "RssSource",
    "SourceAdapter",
    "SourceError",
    "parse_europepmc_response",
    "parse_rss_feed",
    "reconstruct_abstract",
]
