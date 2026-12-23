"""Motor puro para construir grafos de coautoría estilo Obsidian.

Toma el perfil y los papers recientes de un investigador (1 llamada a OpenAlex)
y arma:
- Nodos (el autor central + sus coautores más frecuentes).
- Enlaces al centro y enlaces **entre coautores** que publicaron juntos (clústeres).
- Filtro contra megapapers (ej. consorcios de >20 autores).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from paper_today.engine.dedup import normalize_title
from paper_today.models import AuthorProfile, AuthorRef, Paper

CENTER_COLOR = "#38bdf8"  # celeste brillante sobre fondo oscuro
_COUNTRY_PALETTE: list[str] = [
    "#34d399",  # verde esmeralda
    "#a78bfa",  # violeta claro
    "#fbbf24",  # ámbar
    "#fb7185",  # coral / rosa
    "#2dd4bf",  # turquesa
    "#f97316",  # naranja
    "#60a5fa",  # azul
    "#e879f9",  # magenta suave
    "#a3e635",  # lima
]
_UNKNOWN_COUNTRY_COLOR = "#94a3b8"


def _author_key(author: AuthorRef) -> str | None:
    if author.openalex_id and author.openalex_id.strip():
        return author.openalex_id.strip().rstrip("/").split("/")[-1].upper()
    norm = normalize_title(author.name)
    if not norm:
        return None
    return f"name:{norm}"


def _is_openalex_id(key: str) -> bool:
    return key.startswith("A") and key[1:].isdigit()


def _paper_summary(paper: Paper) -> dict[str, Any]:
    return {
        "title": paper.title,
        "year": paper.published_date.year if paper.published_date else None,
        "date": paper.published_date.isoformat() if paper.published_date else None,
        "journal": paper.journal or "",
        "url": paper.url,
        "cited_by_count": paper.cited_by_count,
    }


def build_coauthor_graph(
    center_id: str,
    works: list[Paper],
    center_profile: AuthorProfile | None = None,
    followed_author_ids: set[str] | None = None,
    min_shared_papers: int = 1,
    max_coauthors: int = 25,
    max_authors_per_paper: int = 20,
) -> dict[str, Any]:
    """Construye un grafo de coautoría listo para serializar como JSON hacia el canvas."""
    norm_center_id = center_id.strip().rstrip("/").split("/")[-1].upper()
    followed_set = {aid.strip().upper() for aid in (followed_author_ids or set()) if aid}

    # Estadísticas y acumuladores
    coauthors: dict[str, dict[str, Any]] = {}
    pair_weights: Counter[tuple[str, str]] = Counter()
    inferred_center: dict[str, Any] = {
        "name": center_profile.display_name if center_profile else norm_center_id,
        "institution": center_profile.institution if center_profile else None,
        "country_code": center_profile.country_code if center_profile else None,
        "orcid": center_profile.orcid if center_profile else None,
        "works_count": center_profile.works_count if center_profile else len(works),
        "cited_by_count": center_profile.cited_by_count if center_profile else 0,
    }

    works_used = 0
    works_skipped_megapaper = 0
    center_papers_summary: list[dict[str, Any]] = []

    for paper in works:
        if max_authors_per_paper > 0 and len(paper.authors) > max_authors_per_paper:
            works_skipped_megapaper += 1
            continue

        works_used += 1
        p_year = paper.published_date.year if paper.published_date else None
        p_sum = _paper_summary(paper)
        if len(center_papers_summary) < 10:
            center_papers_summary.append(p_sum)

        present_coauthor_keys: list[str] = []
        seen_in_paper: set[str] = set()

        for author in paper.authors:
            key = _author_key(author)
            if not key or key in seen_in_paper:
                continue
            seen_in_paper.add(key)

            if key == norm_center_id:
                # Completar datos del centro si faltaba perfil
                if center_profile is None and inferred_center["name"] == norm_center_id:
                    inferred_center["name"] = author.name
                if not inferred_center["institution"] and author.institution:
                    inferred_center["institution"] = author.institution
                if not inferred_center["country_code"] and author.country_code:
                    inferred_center["country_code"] = author.country_code
                if not inferred_center["orcid"] and author.orcid:
                    inferred_center["orcid"] = author.orcid
                continue

            entry = coauthors.get(key)
            if entry is None:
                entry = {
                    "id": key,
                    "openalex_id": key if _is_openalex_id(key) else None,
                    "name": author.name,
                    "institution": author.institution,
                    "country_code": author.country_code,
                    "orcid": author.orcid,
                    "shared_papers": 0,
                    "latest_year": p_year,
                    "papers": [],
                }
                coauthors[key] = entry
            else:
                if not entry["institution"] and author.institution:
                    entry["institution"] = author.institution
                if not entry["country_code"] and author.country_code:
                    entry["country_code"] = author.country_code
                if not entry["orcid"] and author.orcid:
                    entry["orcid"] = author.orcid
                if p_year and (entry["latest_year"] is None or p_year > entry["latest_year"]):
                    entry["latest_year"] = p_year

            entry["shared_papers"] += 1
            entry["papers"].append(p_sum)
            present_coauthor_keys.append(key)

        # Registrar pares entre coautores del mismo paper (para detectar clústeres)
        present_coauthor_keys.sort()
        n = len(present_coauthor_keys)
        for i in range(n):
            for j in range(i + 1, n):
                pair_weights[(present_coauthor_keys[i], present_coauthor_keys[j])] += 1

    # Filtrar y ordenar coautores
    min_shared = max(1, int(min_shared_papers))
    max_nodes = max(1, int(max_coauthors))
    filtered = [c for c in coauthors.values() if c["shared_papers"] >= min_shared]
    filtered.sort(
        key=lambda c: (-c["shared_papers"], -(c["latest_year"] or 0), c["name"].lower())
    )
    selected = filtered[:max_nodes]
    selected_ids = {c["id"] for c in selected}

    # Asignar colores consistentes por país (más frecuentes primero)
    country_counts: Counter[str] = Counter()
    for c in selected:
        code = (c.get("country_code") or "").upper()
        country_counts[code or "—"] += 1

    country_colors: dict[str, str] = {}
    color_idx = 0
    for code, _ in country_counts.most_common():
        if code == "—":
            country_colors[code] = _UNKNOWN_COUNTRY_COLOR
        else:
            country_colors[code] = _COUNTRY_PALETTE[color_idx % len(_COUNTRY_PALETTE)]
            color_idx += 1

    center_node: dict[str, Any] = {
        "id": norm_center_id,
        "openalex_id": norm_center_id if _is_openalex_id(norm_center_id) else None,
        "name": inferred_center["name"],
        "institution": inferred_center["institution"],
        "country_code": inferred_center["country_code"],
        "orcid": inferred_center["orcid"],
        "works_count": inferred_center["works_count"],
        "cited_by_count": inferred_center["cited_by_count"],
        "is_center": True,
        "is_followed": norm_center_id in followed_set,
        "shared_papers": works_used,
        "latest_year": max((p["year"] for p in center_papers_summary if p["year"]), default=None),
        "color": CENTER_COLOR,
        "papers": center_papers_summary[:8],
    }

    nodes: list[dict[str, Any]] = [center_node]
    edges: list[dict[str, Any]] = []

    for c in selected:
        code = (c.get("country_code") or "").upper() or "—"
        papers_sorted = sorted(
            c["papers"],
            key=lambda p: (p["date"] or "", p["cited_by_count"] or 0),
            reverse=True,
        )
        nodes.append(
            {
                "id": c["id"],
                "openalex_id": c["openalex_id"],
                "name": c["name"],
                "institution": c["institution"],
                "country_code": c["country_code"],
                "orcid": c["orcid"],
                "is_center": False,
                "is_followed": c["id"] in followed_set,
                "shared_papers": c["shared_papers"],
                "latest_year": c["latest_year"],
                "color": country_colors.get(code, _UNKNOWN_COUNTRY_COLOR),
                "papers": papers_sorted[:8],
            }
        )
        edges.append(
            {
                "source": norm_center_id,
                "target": c["id"],
                "weight": c["shared_papers"],
                "kind": "center",
            }
        )

    # Añadir aristas entre coautores visibles (clústeres / subgrupos)
    for (a_id, b_id), weight in pair_weights.items():
        if a_id in selected_ids and b_id in selected_ids:
            edges.append(
                {
                    "source": a_id,
                    "target": b_id,
                    "weight": weight,
                    "kind": "coauthor",
                }
            )

    legend = [
        {"code": code, "color": country_colors[code], "count": count}
        for code, count in country_counts.most_common()
    ]

    # Mapa de conexiones para referencia rápida en UI/tests
    stats = {
        "works_fetched": len(works),
        "works_used": works_used,
        "works_skipped_megapaper": works_skipped_megapaper,
        "total_unique_coauthors": len(coauthors),
        "shown_coauthors": len(selected),
        "edges_count": len(edges),
    }

    return {
        "center": center_node,
        "nodes": nodes,
        "edges": edges,
        "legend": legend,
        "stats": stats,
    }
