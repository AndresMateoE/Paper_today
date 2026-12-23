"""Configuración general y datos semilla para Paper Today."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


@dataclass(slots=True)
class AppConfig:
    """Configuración cargada desde variables de entorno (`.env`)."""

    openalex_api_key: str | None = None
    openalex_email: str = "paper-today-local@example.com"
    request_timeout: float = 20.0
    db_path: Path = Path("data/papers.db")

    @classmethod
    def from_env(cls) -> AppConfig:
        """Carga `.env` si existe y construye la configuración."""
        load_dotenv()
        api_key = os.getenv("OPENALEX_API_KEY", "").strip() or None
        email = os.getenv("OPENALEX_EMAIL", "").strip() or "paper-today-local@example.com"
        db_raw = os.getenv("PAPER_TODAY_DB_PATH", "").strip()
        db_path = Path(db_raw) if db_raw else Path("data/papers.db")
        return cls(
            openalex_api_key=api_key,
            openalex_email=email,
            db_path=db_path,
        )


# Revistas de prueba (nombre, ISSN-L, tipo: "rmn" especializada o "general" y RSS oficial verificado)
DEFAULT_TEST_JOURNALS: list[dict[str, str | None]] = [
    {
        "name": "Journal of Magnetic Resonance",
        "issn": "1090-7807",
        "kind": "rmn",
        "rss_url": "https://rss.sciencedirect.com/publication/science/10907807",
    },
    {
        "name": "Solid State Nuclear Magnetic Resonance",
        "issn": "0926-2040",
        "kind": "rmn",
        "rss_url": "https://rss.sciencedirect.com/publication/science/09262040",
    },
    {
        "name": "Physical Review B",
        "issn": "2469-9950",
        "kind": "general",
        "rss_url": "https://feeds.aps.org/rss/recent/prb.xml",
    },
    {
        "name": "Journal of Chemical Physics",
        "issn": "0021-9606",
        "kind": "general",
        "rss_url": None,
    },
    {
        "name": "Journal of the American Chemical Society",
        "issn": "0002-7863",
        "kind": "general",
        "rss_url": None,
    },
]

# Autores de prueba (nombres simples para Hito 0)
DEFAULT_TEST_AUTHORS: list[str] = [
    "Tito Bonagamba",
    "Ilya Kuprov",
]

# Perfiles semilla reales validados en Hito 0 (para poblar SQLite en Hito 1)
DEFAULT_SEED_AUTHORS: list[dict[str, Any]] = [
    {
        "display_name": "Tito José Bonagamba",
        "openalex_id": "A5003046925",
        "orcid": "0000-0001-8894-9170",
        "institution": "Universidade de São Paulo",
        "country_code": "BR",
        "role_filter": "any",
    },
    {
        "display_name": "Ilya Kuprov",
        "openalex_id": "A5035851986",
        "orcid": "0000-0003-0430-2682",
        "institution": "University of Southampton",
        "country_code": "GB",
        "role_filter": "any",
    },
]

# Reglas de palabras clave bilingües (compatibles con Hito 0 y Hito 1)
DEFAULT_TEST_KEYWORDS: list[list[str]] = [
    ["porous media", "medios porosos"],
    ["single-sided NMR", "single sided NMR"],
    ["oil reservoirs", "reservorios de petroleo"],
    ["time domain NMR", "time-domain NMR", "TD-NMR", "RMN de dominio temporal"],
]

DEFAULT_SEED_KEYWORD_RULES: list[dict[str, Any]] = [
    {
        "name": "Medios porosos",
        "terms": ["porous media", "porous medium", "medios porosos", "pore size distribution"],
        "require_any": [
            "nmr",
            "rmn",
            "nuclear magnetic resonance",
            "magnetic resonance",
            "relaxometry",
            "relaxation",
            "diffusometry",
        ],
        "exclude": [],
        "weight": 30.0,
    },
    {
        "name": "Single-Sided NMR",
        "terms": [
            "single-sided nmr",
            "single sided nmr",
            "unilateral nmr",
            "nmr-mouse",
            "nmr mouse",
            "rmn unilateral",
        ],
        "require_any": [],
        "exclude": [],
        "weight": 35.0,
    },
    {
        "name": "Oil Reservoirs",
        "terms": [
            "oil reservoir",
            "oil reservoirs",
            "petrophysics",
            "petrophysical",
            "reservorios de petroleo",
            "core plug",
            "shale oil",
            "carbonate rock",
        ],
        "require_any": [
            "nmr",
            "rmn",
            "nuclear magnetic resonance",
            "magnetic resonance",
            "relaxometry",
            "t1-t2",
            "t2",
        ],
        "exclude": [],
        "weight": 30.0,
    },
    {
        "name": "RMN de dominio temporal",
        "terms": [
            "time domain nmr",
            "time-domain nmr",
            "td-nmr",
            "rmn de dominio temporal",
            "low-field nmr",
            "low field nmr",
            "benchtop nmr",
        ],
        "require_any": [],
        "exclude": [],
        "weight": 35.0,
    },
]

# Paleta de colores legibles para carpetas / etiquetas en Guardados
TAG_COLOR_PALETTE: list[str] = [
    "#1d4ed8",  # azul
    "#0f766e",  # verde petróleo
    "#6d28d9",  # violeta
    "#b91c1c",  # rojo
    "#b45309",  # ámbar
    "#0369a1",  # celeste oscuro
    "#4d7c0f",  # oliva
    "#be185d",  # magenta
]

# Carpetas / etiquetas semilla en Guardados
DEFAULT_SAVED_TAGS: list[dict[str, str]] = [
    {"name": "Competencia", "color": "#b91c1c"},
    {"name": "Idea", "color": "#6d28d9"},
    {"name": "Método", "color": "#0f766e"},
    {"name": "Citar", "color": "#b45309"},
]
