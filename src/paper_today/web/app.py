"""Rutas y configuración de la aplicación web local (FastAPI + Jinja2)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Generator
from typing import Any
from urllib.parse import quote_plus

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from paper_today.config import TAG_COLOR_PALETTE, AppConfig, get_web_assets_dir, save_env_settings
from paper_today.engine import build_coauthor_graph
from paper_today.models import FollowedAuthor, FollowedJournal, KeywordRule
from paper_today.services import DiscoveryService, SyncService
from paper_today.sources import ArxivSource, EuropePmcSource, OpenAlexSource, RssSource, SourceError
from paper_today.storage import PaperRepository

WEB_DIR = get_web_assets_dir()
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

_MAX_IMPORT_BYTES = 2 * 1024 * 1024  # 2 MB


def _split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _parse_days(raw: str | None) -> int | None:
    if not raw or raw.lower() == "all":
        return None
    try:
        value = int(raw)
        return value if value > 0 else None
    except ValueError:
        return None


def _base_context(request: Request, repo: PaperRepository, active_tab: str) -> dict[str, Any]:
    saved_tags = repo.list_tags()
    return {
        "request": request,
        "active_tab": active_tab,
        "stats": repo.get_stats(),
        "last_sync": repo.get_last_sync_run(),
        "saved_tags": saved_tags,
        "tag_colors": {t.name: t.color for t in saved_tags},
        "color_palette": TAG_COLOR_PALETTE,
    }


def create_app(
    config: AppConfig | None = None,
    openalex_factory: Callable[[AppConfig], Any] | None = None,
    arxiv_factory: Callable[[AppConfig], Any] | None = None,
    rss_factory: Callable[[AppConfig], Any] | None = None,
    europepmc_factory: Callable[[AppConfig], Any] | None = None,
    shutdown_callback: Callable[[], None] | None = None,
) -> FastAPI:
    """Construye la aplicación FastAPI lista para correr localmente o testear."""
    cfg = config or AppConfig.from_env()
    oa_factory = openalex_factory or OpenAlexSource
    ax_factory = arxiv_factory or ArxivSource
    rs_factory = rss_factory or RssSource
    ep_factory = europepmc_factory or EuropePmcSource

    # Asegurar esquema inicial y datos semilla antes del primer request
    with PaperRepository(cfg.db_path) as init_repo:
        init_repo.init_db()
        init_repo.seed_defaults_if_empty()

    app = FastAPI(title="Paper Today · RMN", version="0.5.0")
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def get_repo() -> Generator[PaperRepository, None, None]:
        repo = PaperRepository(cfg.db_path)
        try:
            yield repo
        finally:
            repo.close()

    # ------------------------------------------------------------------
    # Vistas HTML principales
    # ------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def view_inbox(
        request: Request,
        q: str = Query(default=""),
        days: str = Query(default="all"),
        authors_only: str | None = Query(default=None),
        preprints_only: str | None = Query(default=None),
        relevant_only: str | None = Query(default=None),
        min_score: float = Query(default=0.0),
        repo: PaperRepository = Depends(get_repo),
    ) -> HTMLResponse:
        days_int = _parse_days(days)
        only_authors = bool(authors_only)
        only_preprints = bool(preprints_only)
        effective_min_score = max(min_score, 1.0) if relevant_only else min_score

        papers = repo.list_papers(
            status="inbox",
            min_score=effective_min_score,
            limit=200,
            query=q or None,
            days_back=days_int,
            only_followed_authors=only_authors,
            only_preprints=only_preprints,
        )
        ctx = _base_context(request, repo, active_tab="inbox")
        ctx.update(
            {
                "page_title": "Muro de novedades",
                "page_subtitle": "Papers sin revisar ordenados por relevancia explicable.",
                "view_status": "inbox",
                "papers": papers,
                "filters": {
                    "q": q,
                    "days": days,
                    "authors_only": only_authors,
                    "preprints_only": only_preprints,
                    "relevant_only": bool(relevant_only),
                },
            }
        )
        return templates.TemplateResponse(request, "feed.html", ctx)

    @app.get("/saved", response_class=HTMLResponse)
    def view_saved(
        request: Request,
        q: str = Query(default=""),
        tag: str = Query(default=""),
        msg: str | None = Query(default=None),
        err: str | None = Query(default=None),
        repo: PaperRepository = Depends(get_repo),
    ) -> HTMLResponse:
        papers = repo.list_papers(
            status="saved",
            min_score=0.0,
            limit=300,
            query=q or None,
            tag=tag or None,
        )
        ctx = _base_context(request, repo, active_tab="saved")
        ctx.update(
            {
                "page_title": "Guardados",
                "page_subtitle": "Tu selección curada organizada por carpetas / etiquetas de color.",
                "view_status": "saved",
                "papers": papers,
                "active_tag": tag,
                "tag_counts": repo.get_saved_tag_counts(),
                "msg": msg,
                "err": err,
                "filters": {
                    "q": q,
                    "days": "all",
                    "authors_only": False,
                    "preprints_only": False,
                    "relevant_only": False,
                },
            }
        )
        return templates.TemplateResponse(request, "feed.html", ctx)

    @app.post("/saved/tags")
    def saved_add_tag(
        name: str = Form(...),
        color: str = Form(default="#1d4ed8"),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        try:
            repo.add_tag(name=name, color=color)
        except ValueError as exc:
            return RedirectResponse(f"/saved?err={quote_plus(str(exc))}", status_code=303)
        return RedirectResponse(
            f"/saved?msg={quote_plus('Carpeta/etiqueta guardada')}", status_code=303
        )

    @app.post("/saved/tags/{tag_id}/delete")
    def saved_delete_tag(
        tag_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.delete_tag(tag_id)
        return RedirectResponse(
            f"/saved?msg={quote_plus('Carpeta/etiqueta eliminada')}", status_code=303
        )

    @app.get("/dismissed", response_class=HTMLResponse)
    def view_dismissed(
        request: Request,
        q: str = Query(default=""),
        repo: PaperRepository = Depends(get_repo),
    ) -> HTMLResponse:
        papers = repo.list_papers(status="dismissed", min_score=0.0, limit=200, query=q or None)
        ctx = _base_context(request, repo, active_tab="dismissed")
        ctx.update(
            {
                "page_title": "Descartados",
                "page_subtitle": "Papers ocultos del muro. Podés restaurarlos en cualquier momento.",
                "view_status": "dismissed",
                "papers": papers,
                "filters": {
                    "q": q,
                    "days": "all",
                    "authors_only": False,
                    "preprints_only": False,
                    "relevant_only": False,
                },
            }
        )
        return templates.TemplateResponse(request, "feed.html", ctx)

    @app.get("/discover", response_class=HTMLResponse)
    def view_discover(
        request: Request,
        msg: str | None = Query(default=None),
        repo: PaperRepository = Depends(get_repo),
    ) -> HTMLResponse:
        service = DiscoveryService(repo)
        author_recs, journal_recs = service.build_recommendations(
            limit_authors=15, limit_journals=10
        )
        cached_networks_count = len(repo.list_all_cached_author_networks(max_age_days=14))
        followed_authors_count = len(repo.list_followed_authors(enabled_only=True))
        ctx = _base_context(request, repo, active_tab="discover")
        ctx.update(
            {
                "author_recs": author_recs,
                "journal_recs": journal_recs,
                "dismissed_count": repo.count_dismissed_recommendations(),
                "cached_networks_count": cached_networks_count,
                "followed_authors_count": followed_authors_count,
                "has_openalex_key": bool(cfg.openalex_api_key),
                "msg": msg,
            }
        )
        return templates.TemplateResponse(request, "discover.html", ctx)

    @app.get("/config", response_class=HTMLResponse)
    def view_config(
        request: Request,
        msg: str | None = Query(default=None),
        err: str | None = Query(default=None),
        repo: PaperRepository = Depends(get_repo),
    ) -> HTMLResponse:
        ctx = _base_context(request, repo, active_tab="config")
        ctx.update(
            {
                "authors": repo.list_followed_authors(enabled_only=False),
                "journals": repo.list_followed_journals(enabled_only=False),
                "rules": repo.list_keyword_rules(enabled_only=False),
                "has_openalex_key": bool(cfg.openalex_api_key),
                "openalex_key_len": len(cfg.openalex_api_key) if cfg.openalex_api_key else 0,
                "openalex_email": cfg.openalex_email,
                "msg": msg,
                "err": err,
            }
        )
        return templates.TemplateResponse(request, "config.html", ctx)

    @app.get("/network", response_class=HTMLResponse)
    def view_network(
        request: Request,
        author_id: str = Query(default=""),
        repo: PaperRepository = Depends(get_repo),
    ) -> HTMLResponse:
        authors = repo.list_followed_authors(enabled_only=False)
        authors_with_id = [a for a in authors if a.openalex_id]
        initial_author_id = author_id.strip().upper()
        if not initial_author_id and authors_with_id:
            initial_author_id = (authors_with_id[0].openalex_id or "").upper()
        ctx = _base_context(request, repo, active_tab="network")
        ctx.update(
            {
                "followed_authors": authors_with_id,
                "initial_author_id": initial_author_id,
                "has_openalex_key": bool(cfg.openalex_api_key),
            }
        )
        return templates.TemplateResponse(request, "network.html", ctx)

    # ------------------------------------------------------------------
    # API interna (triage, sync, recálculo y buscadores en vivo)
    # ------------------------------------------------------------------

    @app.get("/api/health")
    def api_health() -> JSONResponse:
        return JSONResponse({"ok": True, "app": "paper-today", "version": "0.5.0"})

    @app.post("/api/shutdown")
    def api_shutdown() -> JSONResponse:
        if shutdown_callback is not None:
            timer = threading.Timer(0.25, shutdown_callback)
            timer.daemon = True
            timer.start()
        return JSONResponse({"ok": True, "message": "Apagando Paper Today..."})

    @app.post("/config/settings")
    def config_save_settings(
        openalex_api_key: str = Form(default=""),
        openalex_email: str = Form(default=""),
        clear_api_key: str | None = Form(default=None),
    ) -> RedirectResponse:
        should_clear = bool(clear_api_key)
        clean_key = openalex_api_key.strip()
        clean_email = openalex_email.strip()
        save_env_settings(
            cfg.env_path,
            openalex_api_key=clean_key if clean_key else None,
            openalex_email=clean_email if clean_email else None,
            clear_api_key=should_clear,
        )
        if should_clear:
            cfg.openalex_api_key = None
        elif clean_key:
            cfg.openalex_api_key = clean_key
        if clean_email:
            cfg.openalex_email = clean_email
        return RedirectResponse(
            f"/config?msg={quote_plus('Configuración de OpenAlex guardada en .env')}",
            status_code=303,
        )

    @app.get("/config/export")
    def config_export_profile(repo: PaperRepository = Depends(get_repo)) -> JSONResponse:
        profile = repo.export_profile()
        return JSONResponse(
            content=profile,
            headers={"Content-Disposition": 'attachment; filename="paper-today-perfil.json"'},
        )

    @app.post("/config/import")
    async def config_import_profile(
        file: UploadFile = File(...),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        raw = await file.read()
        if len(raw) > _MAX_IMPORT_BYTES:
            return RedirectResponse(
                f"/config?err={quote_plus('El archivo supera el límite de 2 MB.')}",
                status_code=303,
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
            counts = repo.import_profile(payload)
            SyncService(repo=repo).recalculate_all_scores()
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            return RedirectResponse(
                f"/config?err={quote_plus(f'No se pudo importar el JSON: {exc}')}",
                status_code=303,
            )
        msg = (
            f"Perfil importado: {counts['authors']} autores, {counts['journals']} revistas, "
            f"{counts['rules']} reglas y {counts['tags']} carpetas/tags."
        )
        return RedirectResponse(f"/config?msg={quote_plus(msg)}", status_code=303)

    @app.post("/api/papers/{paper_id}/status")
    async def api_update_paper_status(
        paper_id: int,
        request: Request,
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        stored = repo.get_paper(paper_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="Paper no encontrado")

        content_type = request.headers.get("content-type", "")
        tags: list[str] | None = None
        notes: str | None = None
        if "application/json" in content_type:
            payload = await request.json()
            status = str(payload.get("status") or stored.status)
            if "tags" in payload and isinstance(payload["tags"], list):
                tags = [str(t).strip() for t in payload["tags"] if str(t).strip()]
            if "notes" in payload and payload["notes"] is not None:
                notes = str(payload["notes"])
        else:
            form = await request.form()
            status = str(form.get("status") or stored.status)
            if "tags" in form:
                tags = _split_csv(str(form.get("tags")))
            if "notes" in form:
                notes = str(form.get("notes"))

        try:
            repo.update_paper_status(paper_id, status=status, tags=tags, notes=notes)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return JSONResponse(
            {
                "ok": True,
                "paper_id": paper_id,
                "status": status,
                "tags": tags if tags is not None else stored.user_tags,
                "notes": notes if notes is not None else stored.user_notes,
                "stats": repo.get_stats(),
                "tag_counts": repo.get_saved_tag_counts(),
            }
        )

    @app.post("/api/sync")
    def api_sync(
        days_back: int = Query(default=180, ge=1, le=1825),
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        with (
            oa_factory(cfg) as openalex,
            ax_factory(cfg) as arxiv,
            rs_factory(cfg) as rss,
            ep_factory(cfg) as europepmc,
        ):
            service = SyncService(
                repo=repo,
                openalex=openalex,
                arxiv=arxiv,
                rss=rss,
                europepmc=europepmc,
            )
            report = service.run_sync(days_back=days_back)

        return JSONResponse(
            {
                "ok": True,
                "fetched_by_source": report.fetched_by_source,
                "inserted_count": report.inserted_count,
                "merged_count": report.merged_count,
                "skipped_count": report.skipped_count,
                "errors": report.errors,
                "stats": repo.get_stats(),
            }
        )

    @app.post("/api/rescore")
    def api_rescore(repo: PaperRepository = Depends(get_repo)) -> JSONResponse:
        updated = SyncService(repo=repo).recalculate_all_scores()
        return JSONResponse({"ok": True, "updated": updated, "stats": repo.get_stats()})

    @app.get("/api/network/{author_id}")
    def api_author_network(
        author_id: str,
        min_shared: int = Query(default=1, ge=1, le=20),
        max_coauthors: int = Query(default=25, ge=5, le=60),
        max_authors_per_paper: int = Query(default=20, ge=2, le=100),
        refresh: bool = Query(default=False),
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        norm_id = author_id.strip().rstrip("/").split("/")[-1].upper()
        if not norm_id:
            return JSONResponse({"ok": False, "error": "ID de autor inválido."}, status_code=400)

        cached_hit = None if refresh else repo.get_cached_author_network(norm_id, max_age_days=7)
        if cached_hit is not None:
            profile, works, fetched_at = cached_hit
            is_cached = True
        else:
            try:
                with oa_factory(cfg) as openalex:
                    profile = openalex.get_author_profile(norm_id)
                    works = openalex.fetch_author_works_for_network(norm_id, limit=100)
            except SourceError as exc:
                return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)
            repo.save_cached_author_network(norm_id, profile, works)
            fetched_at = (repo.get_cached_author_network(norm_id, max_age_days=7) or (None, [], ""))[2]
            is_cached = False

        followed_ids = {
            (a.openalex_id or "").upper()
            for a in repo.list_followed_authors(enabled_only=True)
            if a.openalex_id
        }
        graph = build_coauthor_graph(
            center_id=norm_id,
            works=works,
            center_profile=profile,
            followed_author_ids=followed_ids,
            min_shared_papers=min_shared,
            max_coauthors=max_coauthors,
            max_authors_per_paper=max_authors_per_paper,
        )
        return JSONResponse(
            {
                "ok": True,
                "cached": is_cached,
                "fetched_at": fetched_at,
                "graph": graph,
            }
        )

    @app.post("/api/authors/follow")
    async def api_follow_author(
        request: Request,
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        payload = await request.json()
        display_name = str(payload.get("display_name") or "").strip()
        if not display_name:
            raise HTTPException(status_code=400, detail="Falta display_name")
        role_filter = str(payload.get("role_filter") or "any")
        if role_filter not in ("any", "last", "first"):
            role_filter = "any"
        author_id = repo.add_followed_author(
            FollowedAuthor(
                id=None,
                display_name=display_name,
                openalex_id=(str(payload.get("openalex_id") or "").strip().upper() or None),
                orcid=(str(payload.get("orcid") or "").strip() or None),
                institution=(str(payload.get("institution") or "").strip() or None),
                country_code=(str(payload.get("country_code") or "").strip().upper() or None),
                role_filter=role_filter,
            )
        )
        SyncService(repo=repo).recalculate_all_scores()
        return JSONResponse({"ok": True, "author_id": author_id})

    @app.post("/api/journals/follow")
    async def api_follow_journal(
        request: Request,
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        payload = await request.json()
        name = str(payload.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Falta name")
        kind = str(payload.get("kind") or "rmn")
        if kind not in ("rmn", "general"):
            kind = "rmn"
        journal_id = repo.add_followed_journal(
            FollowedJournal(
                id=None,
                name=name,
                issn=(str(payload.get("issn") or "").strip() or None),
                kind=kind,
            )
        )
        SyncService(repo=repo).recalculate_all_scores()
        return JSONResponse({"ok": True, "journal_id": journal_id})

    @app.post("/api/discover/refresh")
    def api_discover_refresh(
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        with oa_factory(cfg) as openalex:
            result = DiscoveryService(repo).refresh_from_openalex(openalex)
        return JSONResponse({"ok": True, **result})

    @app.post("/api/discover/dismiss")
    async def api_discover_dismiss(
        request: Request,
        repo: PaperRepository = Depends(get_repo),
    ) -> JSONResponse:
        payload = await request.json()
        kind = str(payload.get("kind") or "")
        item_key = str(payload.get("item_key") or "").strip()
        display_name = str(payload.get("display_name") or "").strip()
        if kind not in ("author", "journal") or not item_key:
            raise HTTPException(status_code=400, detail="Datos inválidos")
        repo.dismiss_recommendation(kind=kind, item_key=item_key, display_name=display_name)
        return JSONResponse(
            {"ok": True, "dismissed_count": repo.count_dismissed_recommendations()}
        )

    @app.post("/api/discover/reset-dismissed")
    def api_discover_reset_dismissed(
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.clear_dismissed_recommendations()
        return RedirectResponse(
            f"/discover?msg={quote_plus('Se restauraron las recomendaciones descartadas')}",
            status_code=303,
        )

    @app.get("/api/search/authors", response_class=HTMLResponse)
    def api_search_authors(
        request: Request,
        q: str = Query(default=""),
        mode: str = Query(default="config"),
    ) -> HTMLResponse:
        query = q.strip()
        if len(query) < 2:
            return templates.TemplateResponse(
                request,
                "partials/search_results.html",
                {"kind": "authors", "mode": mode, "results": [], "error": None, "query": query},
            )
        error: str | None = None
        results: list[Any] = []
        try:
            with oa_factory(cfg) as openalex:
                results = openalex.search_authors(query, limit=6)
        except SourceError as exc:
            error = str(exc)
        return templates.TemplateResponse(
            request,
            "partials/search_results.html",
            {"kind": "authors", "mode": mode, "results": results, "error": error, "query": query},
        )

    @app.get("/api/search/journals", response_class=HTMLResponse)
    def api_search_journals(
        request: Request,
        q: str = Query(default=""),
    ) -> HTMLResponse:
        query = q.strip()
        if len(query) < 2:
            return templates.TemplateResponse(
                request,
                "partials/search_results.html",
                {"kind": "journals", "results": [], "error": None, "query": query},
            )
        error: str | None = None
        results: list[Any] = []
        try:
            with oa_factory(cfg) as openalex:
                results = openalex.search_journals(query, limit=6)
        except SourceError as exc:
            error = str(exc)
        return templates.TemplateResponse(
            request,
            "partials/search_results.html",
            {"kind": "journals", "results": results, "error": error, "query": query},
        )

    # ------------------------------------------------------------------
    # Acciones de formulario en /config (con recálculo automático)
    # ------------------------------------------------------------------

    @app.post("/config/authors")
    def config_add_author(
        display_name: str = Form(...),
        openalex_id: str = Form(default=""),
        orcid: str = Form(default=""),
        institution: str = Form(default=""),
        country_code: str = Form(default=""),
        role_filter: str = Form(default="any"),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        try:
            repo.add_followed_author(
                FollowedAuthor(
                    id=None,
                    display_name=display_name,
                    openalex_id=openalex_id.strip() or None,
                    orcid=orcid.strip() or None,
                    institution=institution.strip() or None,
                    country_code=country_code.strip() or None,
                    role_filter=role_filter if role_filter in ("any", "last", "first") else "any",
                )
            )
            SyncService(repo=repo).recalculate_all_scores()
        except ValueError as exc:
            return RedirectResponse(f"/config?err={exc}", status_code=303)
        return RedirectResponse("/config?msg=Autor+agregado+y+puntajes+recalculados", status_code=303)

    @app.post("/config/authors/{author_id}/toggle")
    def config_toggle_author(
        author_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.toggle_followed_author(author_id)
        SyncService(repo=repo).recalculate_all_scores()
        return RedirectResponse("/config?msg=Estado+de+autor+actualizado", status_code=303)

    @app.post("/config/authors/{author_id}/role")
    def config_role_author(
        author_id: int,
        role_filter: str = Form(...),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        try:
            repo.update_followed_author_role(author_id, role_filter)
            SyncService(repo=repo).recalculate_all_scores()
        except ValueError as exc:
            return RedirectResponse(f"/config?err={exc}", status_code=303)
        return RedirectResponse("/config?msg=Filtro+de+rol+actualizado", status_code=303)

    @app.post("/config/authors/{author_id}/delete")
    def config_delete_author(
        author_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.delete_followed_author(author_id)
        SyncService(repo=repo).recalculate_all_scores()
        return RedirectResponse("/config?msg=Autor+eliminado", status_code=303)

    @app.post("/config/journals")
    def config_add_journal(
        name: str = Form(...),
        issn: str = Form(default=""),
        openalex_id: str = Form(default=""),
        kind: str = Form(default="rmn"),
        rss_url: str = Form(default=""),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        try:
            clean_rss = rss_url.strip() or None
            if clean_rss and not clean_rss.lower().startswith(("http://", "https://")):
                raise ValueError("La URL del feed RSS debe comenzar con http:// o https://")
            repo.add_followed_journal(
                FollowedJournal(
                    id=None,
                    name=name,
                    issn=issn.strip() or None,
                    openalex_id=openalex_id.strip() or None,
                    kind=kind if kind in ("rmn", "general") else "rmn",
                    rss_url=clean_rss,
                )
            )
            SyncService(repo=repo).recalculate_all_scores()
        except ValueError as exc:
            return RedirectResponse(f"/config?err={quote_plus(str(exc))}", status_code=303)
        return RedirectResponse("/config?msg=Revista+agregada+y+puntajes+recalculados", status_code=303)

    @app.post("/config/journals/{journal_id}/rss")
    def config_update_journal_rss(
        journal_id: int,
        rss_url: str = Form(default=""),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        try:
            repo.update_followed_journal_rss(journal_id, rss_url)
        except ValueError as exc:
            return RedirectResponse(f"/config?err={quote_plus(str(exc))}", status_code=303)
        return RedirectResponse(f"/config?msg={quote_plus('Feed RSS actualizado')}", status_code=303)

    @app.post("/config/journals/{journal_id}/toggle")
    def config_toggle_journal(
        journal_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.toggle_followed_journal(journal_id)
        SyncService(repo=repo).recalculate_all_scores()
        return RedirectResponse("/config?msg=Estado+de+revista+actualizado", status_code=303)

    @app.post("/config/journals/{journal_id}/delete")
    def config_delete_journal(
        journal_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.delete_followed_journal(journal_id)
        SyncService(repo=repo).recalculate_all_scores()
        return RedirectResponse("/config?msg=Revista+eliminada", status_code=303)

    @app.post("/config/rules")
    def config_add_rule(
        name: str = Form(...),
        terms: str = Form(...),
        require_any: str = Form(default=""),
        exclude: str = Form(default=""),
        weight: float = Form(default=30.0),
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        try:
            repo.add_keyword_rule(
                KeywordRule(
                    id=None,
                    name=name,
                    terms=_split_csv(terms),
                    require_any=_split_csv(require_any),
                    exclude=_split_csv(exclude),
                    weight=max(1.0, min(weight, 100.0)),
                )
            )
            SyncService(repo=repo).recalculate_all_scores()
        except ValueError as exc:
            return RedirectResponse(f"/config?err={exc}", status_code=303)
        return RedirectResponse("/config?msg=Regla+guardada+y+puntajes+recalculados", status_code=303)

    @app.post("/config/rules/{rule_id}/toggle")
    def config_toggle_rule(
        rule_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.toggle_keyword_rule(rule_id)
        SyncService(repo=repo).recalculate_all_scores()
        return RedirectResponse("/config?msg=Estado+de+regla+actualizado", status_code=303)

    @app.post("/config/rules/{rule_id}/delete")
    def config_delete_rule(
        rule_id: int,
        repo: PaperRepository = Depends(get_repo),
    ) -> RedirectResponse:
        repo.delete_keyword_rule(rule_id)
        SyncService(repo=repo).recalculate_all_scores()
        return RedirectResponse("/config?msg=Regla+eliminada", status_code=303)

    return app
