"""Laboratorio del Hito 0: prueba real de OpenAlex y arXiv para RMN.

Ejecución:
    uv run python scripts/lab_hito0.py

Este script hace un número acotado de consultas reales (~7 requests en total)
para validar calidad de datos, cobertura de abstracts, DOIs, Open Access y
perfiles de autores antes de construir la base de datos y la interfaz web.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from paper_today.config import (
    DEFAULT_TEST_AUTHORS,
    DEFAULT_TEST_JOURNALS,
    AppConfig,
)
from paper_today.models import AuthorProfile, Paper
from paper_today.sources import ArxivSource, OpenAlexSource, SourceError


def _truncate(text: str | None, max_len: int = 62) -> str:
    if not text:
        return "—"
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def _format_stats_row(label: str, papers: Sequence[Paper]) -> tuple[str, str, str, str, str, str]:
    total = len(papers)
    if total == 0:
        return (label, "0", "—", "—", "—", "—")

    with_abs = sum(1 for p in papers if p.has_abstract)
    with_doi = sum(1 for p in papers if p.doi)
    with_oa = sum(1 for p in papers if p.oa_url)
    dates = [p.published_date for p in papers if p.published_date is not None]
    newest = max(dates).isoformat() if dates else "—"

    return (
        label,
        str(total),
        f"{with_abs}/{total} ({with_abs * 100 // total}%)",
        f"{with_doi}/{total} ({with_doi * 100 // total}%)",
        f"{with_oa}/{total} ({with_oa * 100 // total}%)",
        newest,
    )


def _render_papers_table(console: Console, title: str, papers: Sequence[Paper], max_rows: int = 6) -> None:
    table = Table(title=title, box=box.SIMPLE_HEAD, show_lines=False)
    table.add_column("Fecha", style="cyan", no_wrap=True)
    table.add_column("Título", style="white")
    table.add_column("Revista / Fuente", style="magenta")
    table.add_column("1er / Último autor", style="green")
    table.add_column("Abs", justify="center", no_wrap=True)
    table.add_column("OA", justify="center", no_wrap=True)

    if not papers:
        console.print(f"[yellow]Sin resultados para: {title}[/yellow]\n")
        return

    for paper in papers[:max_rows]:
        date_str = paper.published_date.isoformat() if paper.published_date else "—"
        authors_str = paper.first_author
        if paper.last_author != paper.first_author:
            authors_str = f"{_truncate(paper.first_author, 20)} / {_truncate(paper.last_author, 20)}"
        else:
            authors_str = _truncate(authors_str, 26)
        abs_mark = "[green]SÍ[/green]" if paper.has_abstract else "[red]NO[/red]"
        oa_mark = "[green]SÍ[/green]" if paper.oa_url else "[dim]no[/dim]"
        table.add_row(
            date_str,
            _truncate(paper.title, 66),
            _truncate(paper.journal or paper.source_name, 26),
            authors_str,
            abs_mark,
            oa_mark,
        )

    console.print(table)
    console.print()


def _render_author_profiles(console: Console, query: str, profiles: Sequence[AuthorProfile]) -> None:
    table = Table(title=f"Perfiles encontrados en OpenAlex: '{query}'", box=box.SIMPLE_HEAD)
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Nombre", style="white")
    table.add_column("Institución", style="magenta")
    table.add_column("País", justify="center", no_wrap=True)
    table.add_column("ORCID", style="dim", no_wrap=True)
    table.add_column("Papers", justify="right")
    table.add_column("Citas", justify="right")

    for profile in profiles:
        table.add_row(
            profile.openalex_id,
            profile.display_name,
            _truncate(profile.institution, 38),
            profile.country_code or "—",
            profile.orcid or "—",
            str(profile.works_count),
            str(profile.cited_by_count),
        )
    console.print(table)
    console.print()


def main() -> int:
    # Asegurar salida UTF-8 en consolas Windows (PowerShell 5.1)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    console = Console()
    config = AppConfig.from_env()

    key_status = (
        "[green]Configurada[/green]"
        if config.openalex_api_key
        else "[yellow]No configurada (usando cuota gratuita compartida por IP)[/yellow]"
    )
    console.print(
        Panel(
            f"[bold]Paper Today — Hito 0: Laboratorio de Fuentes[/bold]\n"
            f"API key OpenAlex: {key_status}\n"
            f"Contacto User-Agent: [cyan]{config.openalex_email}[/cyan]",
            box=box.ROUNDED,
        )
    )
    console.print()

    summary_rows: list[tuple[str, str, str, str, str, str]] = []
    errors: list[str] = []

    with OpenAlexSource(config) as openalex, ArxivSource(config) as arxiv:
        # 1) Búsqueda de autores y sus últimos papers
        console.rule("[bold cyan]1. Prueba de autores en OpenAlex[/bold cyan]")
        author_papers_all: list[Paper] = []
        for author_name in DEFAULT_TEST_AUTHORS:
            try:
                profiles = openalex.search_authors(author_name, limit=3)
                if not profiles:
                    console.print(f"[yellow]No se encontraron perfiles para {author_name}[/yellow]\n")
                    continue
                _render_author_profiles(console, author_name, profiles)

                top_profile = profiles[0]
                recent = openalex.fetch_by_author_id(top_profile.openalex_id, limit=3)
                author_papers_all.extend(recent)
                _render_papers_table(
                    console,
                    f"Últimos papers de {top_profile.display_name} ({top_profile.openalex_id})",
                    recent,
                    max_rows=3,
                )
            except SourceError as exc:
                errors.append(f"Autor '{author_name}': {exc}")
                console.print(f"[red]Error:[/red] {exc}\n")

        if author_papers_all:
            summary_rows.append(_format_stats_row("OpenAlex · Autores", author_papers_all))

        # 2) Revistas puras de RMN (sin filtro extra para medir abstracts reales)
        console.rule("[bold cyan]2. Prueba de revistas en OpenAlex[/bold cyan]")
        rmn_issns = [j["issn"] for j in DEFAULT_TEST_JOURNALS if j["kind"] == "rmn"]
        try:
            rmn_papers = openalex.fetch_by_journals(issns=rmn_issns, days_back=180, limit=10)
            summary_rows.append(_format_stats_row("OpenAlex · Revistas RMN", rmn_papers))
            _render_papers_table(
                console,
                "J. Magn. Reson. + Solid State NMR (últimos 180 días)",
                rmn_papers,
                max_rows=6,
            )
        except SourceError as exc:
            errors.append(f"Revistas RMN: {exc}")
            console.print(f"[red]Error:[/red] {exc}\n")

        # 3) Revistas generales filtradas por NMR
        general_issns = [j["issn"] for j in DEFAULT_TEST_JOURNALS if j["kind"] == "general"]
        try:
            gen_papers = openalex.fetch_by_journals(
                issns=general_issns,
                search_query="NMR OR \"magnetic resonance\"",
                days_back=180,
                limit=10,
            )
            summary_rows.append(_format_stats_row("OpenAlex · Rev. gen.+NMR", gen_papers))
            _render_papers_table(
                console,
                "Phys. Rev. B + J. Chem. Phys. + JACS filtradas por NMR",
                gen_papers,
                max_rows=6,
            )
        except SourceError as exc:
            errors.append(f"Revistas generales: {exc}")
            console.print(f"[red]Error:[/red] {exc}\n")

        # 4) Keywords de doctorado en OpenAlex
        console.rule("[bold cyan]3. Prueba de keywords de tu doctorado en OpenAlex[/bold cyan]")
        oa_query = (
            '("porous media" OR "single-sided NMR" OR "oil reservoirs" '
            'OR "time domain NMR" OR "TD-NMR") AND (NMR OR "magnetic resonance")'
        )
        try:
            kw_papers = openalex.fetch_by_keywords(query=oa_query, days_back=365, limit=12)
            summary_rows.append(_format_stats_row("OpenAlex · Keywords RMN", kw_papers))
            _render_papers_table(
                console,
                "Keywords (porous media, single-sided, oil reservoirs, TD-NMR)",
                kw_papers,
                max_rows=6,
            )
        except SourceError as exc:
            errors.append(f"Keywords OpenAlex: {exc}")
            console.print(f"[red]Error:[/red] {exc}\n")

        # 5) Preprints en arXiv con tus keywords
        console.rule("[bold cyan]4. Prueba de preprints en arXiv[/bold cyan]")
        arxiv_query = (
            '(all:"porous media" OR all:"single-sided NMR" OR all:"oil reservoirs" '
            'OR all:"time domain NMR" OR all:"TD-NMR") '
            'AND (all:NMR OR all:"nuclear magnetic resonance")'
        )
        try:
            arxiv_papers = arxiv.fetch_by_keywords(query=arxiv_query, days_back=730, limit=10)
            summary_rows.append(_format_stats_row("arXiv · Preprints RMN", arxiv_papers))
            _render_papers_table(
                console,
                "arXiv · Preprints recientes (últimos 2 años)",
                arxiv_papers,
                max_rows=6,
            )
        except SourceError as exc:
            errors.append(f"arXiv: {exc}")
            console.print(f"[red]Error:[/red] {exc}\n")

        if openalex.last_notice:
            console.print(f"[dim]Aviso OpenAlex: {openalex.last_notice}[/dim]\n")

    # Tabla final de diagnóstico de calidad de datos
    console.rule("[bold green]Resumen de calidad de datos (Hito 0)[/bold green]")
    stats_table = Table(box=box.ROUNDED)
    stats_table.add_column("Consulta / Fuente", style="bold")
    stats_table.add_column("Papers", justify="right")
    stats_table.add_column("Con Abstract", justify="right")
    stats_table.add_column("Con DOI", justify="right")
    stats_table.add_column("Con Open Access", justify="right")
    stats_table.add_column("Más reciente", justify="center")

    for row in summary_rows:
        stats_table.add_row(*row)
    console.print(stats_table)

    if errors:
        console.print("\n[red]Errores encontrados durante la prueba:[/red]")
        for err in errors:
            console.print(f"  - {err}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
