"""CLI del Hito 1: sincronización multi-fuente, SQLite, deduplicación y ranking.

Ejemplos:
    uv run python scripts/sync_hito1.py
    uv run python scripts/sync_hito1.py --days 365
    uv run python scripts/sync_hito1.py --rescore-only
"""

from __future__ import annotations

import argparse
import sys

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from paper_today.config import AppConfig
from paper_today.services import SyncService
from paper_today.sources import ArxivSource, EuropePmcSource, OpenAlexSource, RssSource
from paper_today.storage import PaperRepository


def _truncate(text: str | None, max_len: int = 60) -> str:
    if not text:
        return "—"
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sincronización y ranking local (Hito 1).")
    parser.add_argument(
        "--days",
        type=int,
        default=180,
        help="Ventana temporal hacia atrás en días (default: 180).",
    )
    parser.add_argument(
        "--rescore-only",
        action="store_true",
        help="Solo recalcula puntajes locales en SQLite sin consultar APIs externas.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=15,
        help="Cantidad de papers del muro a mostrar (default: 15).",
    )
    return parser.parse_args()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args()
    console = Console()
    config = AppConfig.from_env()

    with PaperRepository(config.db_path) as repo:
        repo.init_db()
        repo.seed_defaults_if_empty()

        key_status = (
            "[green]Configurada[/green]"
            if config.openalex_api_key
            else "[yellow]No configurada (cuota gratuita compartida por IP)[/yellow]"
        )
        console.print(
            Panel(
                f"[bold]Paper Today — Hito 1: SQLite, Deduplicación y Relevancia[/bold]\n"
                f"Base local: [cyan]{config.db_path}[/cyan]\n"
                f"API key OpenAlex: {key_status}",
                box=box.ROUNDED,
            )
        )

        if args.rescore_only:
            service = SyncService(repo=repo)
            updated = service.recalculate_all_scores()
            console.print(f"\n[green]Recálculo offline completado:[/green] {updated} papers re-evaluados.\n")
        else:
            with (
                OpenAlexSource(config) as openalex,
                ArxivSource(config) as arxiv,
                RssSource(config) as rss,
                EuropePmcSource(config) as europepmc,
            ):
                service = SyncService(
                    repo=repo,
                    openalex=openalex,
                    arxiv=arxiv,
                    rss=rss,
                    europepmc=europepmc,
                )
                report = service.run_sync(days_back=args.days)

            console.print()
            sync_table = Table(title="Resumen de sincronización", box=box.SIMPLE_HEAD)
            sync_table.add_column("Métrica", style="bold")
            sync_table.add_column("Valor", justify="right")
            for src_name, count in report.fetched_by_source.items():
                sync_table.add_row(f"Traídos de {src_name}", str(count))
            sync_table.add_row("Nuevos insertados", f"[green]{report.inserted_count}[/green]")
            sync_table.add_row("Duplicados fusionados/actualizados", f"[cyan]{report.merged_count}[/cyan]")
            sync_table.add_row("Sin cambios (idempotentes)", f"[dim]{report.skipped_count}[/dim]")
            console.print(sync_table)

            if report.errors:
                console.print("[yellow]Advertencias / errores parciales (las demás fuentes siguieron):[/yellow]")
                for err in report.errors:
                    console.print(f"  - {err}")
                console.print()

        # Estadísticas locales
        stats = repo.get_stats()
        stats_table = Table(title="Estado de la base local SQLite", box=box.ROUNDED)
        stats_table.add_column("Total", justify="right")
        stats_table.add_column("Inbox", justify="right")
        stats_table.add_column("Guardados", justify="right")
        stats_table.add_column("Descartados", justify="right")
        stats_table.add_column("Multi-fuente", justify="right")
        stats_table.add_column("Con abstract", justify="right")
        stats_table.add_row(
            str(stats["total"]),
            str(stats["inbox"]),
            str(stats["saved"]),
            str(stats["dismissed"]),
            str(stats["multi_source"]),
            f"{stats['with_abstract']}/{stats['total']} ({stats['abstract_pct']}%)",
        )
        console.print(stats_table)
        console.print()

        # Top papers rankeados en el inbox
        top_papers = repo.list_papers(status="inbox", min_score=0.0, limit=args.limit)
        if not top_papers:
            console.print(
                "[yellow]La base local todavía no tiene papers en el inbox. "
                "Si OpenAlex devolvió 429, configurá tu OPENALEX_API_KEY gratuita en .env y reintentá.[/yellow]"
            )
            return 0

        feed_table = Table(title=f"Top {len(top_papers)} papers del muro (inbox)", box=box.SIMPLE_HEAD)
        feed_table.add_column("Score", style="bold yellow", justify="right", no_wrap=True)
        feed_table.add_column("Fecha", style="cyan", no_wrap=True)
        feed_table.add_column("Título", style="white")
        feed_table.add_column("Revista / Fuente", style="magenta")
        feed_table.add_column("Fuentes", style="blue", no_wrap=True)
        feed_table.add_column("Abs", justify="center", no_wrap=True)
        feed_table.add_column("Motivos", style="green")

        for item in top_papers:
            p = item.paper
            date_str = p.published_date.isoformat() if p.published_date else "—"
            abs_mark = "[green]SÍ[/green]" if p.has_abstract else "[red]NO[/red]"
            reasons_str = "; ".join(item.match_reasons) if item.match_reasons else "Sin match directo"
            feed_table.add_row(
                f"{item.relevance_score:.1f}",
                date_str,
                _truncate(p.title, 54),
                _truncate(p.journal or p.source_name, 24),
                ",".join(item.sources),
                abs_mark,
                _truncate(reasons_str, 46),
            )
        console.print(feed_table)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
