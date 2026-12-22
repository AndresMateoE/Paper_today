"""Clase base abstracta para todas las fuentes de datos científicas."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType

from paper_today.models import Paper


class SourceError(RuntimeError):
    """Error legible al consultar una fuente externa."""


class SourceAdapter(ABC):
    """Contrato común para cualquier adaptador de fuente (OpenAlex, arXiv, RSS, etc.).

    Implementar esta interfaz permite agregar, prender o apagar fuentes
    sin tocar el resto de la aplicación.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Identificador corto de la fuente (ej. 'openalex', 'arxiv')."""

    @abstractmethod
    def fetch_by_keywords(
        self,
        query: str,
        days_back: int = 180,
        limit: int = 15,
    ) -> list[Paper]:
        """Busca papers recientes que coincidan con una consulta de texto."""

    def close(self) -> None:
        """Libera recursos HTTP si el adaptador mantiene un cliente abierto."""

    def __enter__(self) -> SourceAdapter:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()
