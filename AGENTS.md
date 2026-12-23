# AGENTS.md — Contexto del proyecto `Paper Today`

Este archivo resume el diseño, las decisiones técnicas, el estado actual y la hoja de ruta para que cualquier asistente de IA (u otra sesión en otra computadora) pueda retomar el desarrollo sin perder contexto.

## 1. Propósito y contexto del usuario
* El usuario es becario doctoral en un grupo de **RMN (Resonancia Magnética Nuclear)** en un instituto de Física en Argentina.
* Objetivo: suplantar el seguimiento manual en LinkedIn con una herramienta local de búsqueda y descubrimiento que monitoree revistas, preprints y autores, filtre por palabras clave (en inglés y español), evite la fatiga de lectura tipo Feedly y ayude a **no llegar tarde** a ideas/publicaciones de otros grupos.
* Temas semilla iniciales: `porous media` / `medios porosos`, `single-sided NMR`, `oil reservoirs` / `reservorios de petroleo`, `time domain NMR` / `TD-NMR` / `RMN de dominio temporal`.
* Autores semilla validados en OpenAlex:
  * Tito José Bonagamba (`A5003046925`, ORCID `0000-0001-8894-9170`, USP, BR).
  * Ilya Kuprov (`A5035851986`, ORCID `0000-0003-0430-2682`, Univ. of Southampton, GB).
* Perfil técnico del usuario: conoce Python básico y Godot, entiende mejor **programación orientada a objetos (OOP)**. Prioriza entender de dónde vienen los datos y cómo funcionan los algoritmos de filtrado/recomendación. Responder en **español**.

## 2. Principios no negociables
1. **Local-first:** corre en la PC del usuario (app web local en `127.0.0.1:8000` con SQLite). Compartirlo con colegas = compartir el repo para correr local.
2. **Cero APIs pagas:** no depender de LLMs pagos ni servicios con tarjeta. Todo debe funcionar con APIs abiertas y algoritmos determinísticos/transparentes.
3. **Copyright estricto:** almacenar solo metadata, enlaces oficiales y abstracts públicos; nunca descargar ni redistribuir PDFs protegidos.
4. **Simplicidad de stack:** 100% Python (`FastAPI` + `Jinja2` + `SQLite`) con CSS y JS mínimo **local** (sin Node.js, sin React, sin CDN obligatorios).
5. **Explicabilidad y anti-fatiga:** cada tarjeta muestra *por qué* apareció (`match_reasons`), prioriza autores seguidos sobre keywords y permite triage rápido en 1 clic (`saved` / `dismissed`).

## 3. Entorno y comandos
* Python fijado a **3.11** (`.python-version`) gestionado con **`uv`**.
* Instalar/sincronizar dependencias: `uv sync --extra dev`
* Tests offline (siempre correr antes de dar por terminado un cambio): `uv run pytest -v` (100% offline).
* Levantar la app web local: `uv run python scripts/run_app.py` (o `iniciar.bat` en Windows).
* Sync por consola: `uv run python scripts/sync_hito1.py` (`--days N`, `--rescore-only`).
* Laboratorio de fuentes: `uv run python scripts/lab_hito0.py`.

## 4. Arquitectura actual (`src/paper_today/`)

| Módulo | Responsabilidad |
|---|---|
| `config.py` | `AppConfig` (carga `.env`: `OPENALEX_API_KEY`, `OPENALEX_EMAIL`, `PAPER_TODAY_DB_PATH`) y datos semilla (`DEFAULT_TEST_JOURNALS`, `DEFAULT_SEED_AUTHORS`, `DEFAULT_SEED_KEYWORD_RULES`). |
| `models/domain.py` | Dataclasses OOP: `Paper`, `AuthorRef`, `AuthorProfile`, `JournalProfile`, `FollowedAuthor`, `FollowedJournal`, `KeywordRule`, `EvaluationResult`, `SavedTag`, `StoredPaper`, `SyncReport`. |
| `sources/base.py` | Clase abstracta `SourceAdapter` y excepción `SourceError`. |
| `sources/openalex.py` | `OpenAlexSource`: `search_authors`, `search_journals`, `fetch_by_author_id`, `fetch_by_author_ids` (batcheado), `fetch_by_journals`, `fetch_by_keywords` (usa `title_and_abstract.search` por defecto) y `reconstruct_abstract`. |
| `sources/arxiv.py` | `ArxivSource` y función pura `parse_atom_feed` (Atom XML). |
| `sources/rss.py` | `RssSource` y función pura `parse_rss_feed` (soporta RSS 2.0 ScienceDirect, RSS 1.0/RDF APS y Atom; evita guardar metadata de ScienceDirect como abstract). |
| `sources/europepmc.py` | `EuropePmcSource` y función pura `parse_europepmc_response` (REST JSON gratuito sin API key, buena cobertura de abstracts y preprints `PPR`). |
| `engine/dedup.py` | Normalizadores (`normalize_doi`, `normalize_arxiv_id`, `normalize_title`), `is_probable_duplicate` y `merge_papers` (preserva el abstract más largo, actualiza preprint → versión publicada, une topics y toma la lista de autores más rica). |
| `engine/filtering.py` | `RelevanceEngine`: autores seguidos (`+100`, respeta `any`/`last`/`first`), revistas RMN puras (`+25`), revistas generales (`+10` solo si hay señal extra de autor/keyword), reglas bilingües con `require_any`, `exclude` y límites de palabra. |
| `engine/network.py` | `build_coauthor_graph`: construye el grafo de coautoría estilo Obsidian (nodo central, coautores, aristas entre coautores para clústeres, filtro de megapapers y colores por país). |
| `engine/recommender.py` | `RecommenderEngine`: recomendaciones determinísticas y explicables (cero IA paga) de autores y revistas usando coautoría, guardados, citas y solapamiento de keywords. |
| `storage/repository.py` | `PaperRepository` (SQLite con `WAL`, `check_same_thread=False`, `PRAGMA foreign_keys = ON`, hidratación en lote sin N+1): tablas `papers`, `paper_authors`, `paper_topics`, `paper_sources`, `followed_authors`, `followed_journals`, `keyword_rules`, `saved_tags`, `author_network_cache`, `dismissed_recommendations`, `author_signature_cache`, `sync_runs`. Preserva `status`, `user_tags` y `user_notes` ante re-ingestas/fusiones. |
| `services/sync.py` | `SyncService`: orquesta sync batcheado OpenAlex + RSS (*Articles in Press*, pre-filtrando revistas generales) + Europe PMC + arXiv, tolera fallos parciales (`SourceError`) por fuente, evalúa el puntaje **post-merge** y provee `recalculate_all_scores()`. |
| `services/discover.py` | `DiscoveryService`: arma recomendaciones locales desde SQLite/cachés y refresca bajo demanda redes faltantes, autores citados en *Guardados* y papers representativos batcheados en OpenAlex. |
| `web/app.py` | Factory `create_app(config, openalex_factory, arxiv_factory, rss_factory, europepmc_factory)` con rutas HTML (`/`, `/saved`, `/dismissed`, `/network`, `/discover`, `/config`), carpetas/tags con color en `/saved` (`/saved/tags`, `/saved/tags/{id}/delete`), API JSON/HTML (`/api/papers/{id}/status`, `/api/sync`, `/api/rescore`, `/api/network/{id}`, `/api/authors/follow`, `/api/journals/follow`, `/api/discover/*`, `/api/search/authors`, `/api/search/journals`) y CRUD `/config/*` con recálculo automático. |
| `web/templates/` y `web/static/` | Plantillas Jinja2 (`base.html`, `feed.html`, `network.html`, `discover.html`, `config.html`, `partials/paper_card.html`, `partials/search_results.html`), `styles.css`, `app.js` y `network.js` (canvas HiDPI interactivo local). |
| `scripts/` | `lab_hito0.py`, `sync_hito1.py`, `run_app.py`. |
| `tests/` | `test_sources_unit.py`, `test_rss_and_europepmc.py`, `test_dedup_and_storage.py`, `test_filtering.py`, `test_network.py`, `test_recommender.py`, `test_sync_service.py`, `test_web_app.py`. |

## 5. Estado actual de hitos
* **Hito 0 — Completo:** validación real de OpenAlex y arXiv.
* **Hito 1 — Completo:** SQLite local, deduplicación/fusión multi-fuente, `RelevanceEngine` explicable, `SyncService` y CLI.
* **Hito 2 — Completo:** Muro Web Local MVP probado por el usuario y colegas (`data/papers.db`). Incluye detección/instalación guiada de `uv` en `iniciar.bat`, hidratación SQLite en lote (sin N+1) y carpetas/tags personalizables con color (múltiples por paper) en *Guardados*.
* **Hito 3 — Completo:** Feeds RSS oficiales (*Articles in Press*: ScienceDirect *JMR*/*SSNMR* y APS *PRB*) editables por revista en `/config`, más **Europe PMC** gratuito sin API key. Todos integrados en `SyncService` y la deduplicación existente.
* **Hito 3.5 — Completo:** Mapa interactivo de burbujas de coautoría estilo Obsidian (`/network`), con `<canvas>` HiDPI local, filtro de megapapers, aristas entre coautores, caché SQLite de 7 días y botón `+ Seguir` desde el inspector.
* **Hito 4 — Completo:** Motor de recomendaciones explicables (`RecommenderEngine` + `DiscoveryService`) y pestaña **Descubrir** (`/discover`) con sugerencias de autores y revistas, oraciones explicativas factuales, descartes persistentes y botones `Seguir` / `Ver red` / `Descartar`.

* **Hito 5 — Completo:** Arranque inteligente (`/api/health` reutiliza servidor abierto o elige puerto libre), botón `⏻ Apagar` (`/api/shutdown`), guía rápida modal (`? Guía`), gestión de `OPENALEX_API_KEY` desde `/config`, exportar/importar perfil `.json` (`/config/export`, `/config/import`), deduplicación de ediciones gemelas (*Angewandte Chemie*), normalización `"The "` en revistas, preservación de mayúsculas en explicaciones de revistas y soporte PyInstaller (`scripts/build_exe.py`, `uv sync --extra build`).

## 6. Estado del roadmap
Todos los hitos planificados (0 a 5) están completos. Futuras iteraciones se guiarán por feedback real del usuario y su grupo de RMN (ej. ventana nativa con `pywebview`, nuevos feeds RSS, o pesos ajustables del recomendador).

## 7. Hallazgos reales y pitfalls conocidos
* **OpenAlex (créditos virtuales gratuitos):** sin key comparte `$0.10/día` por IP (propenso a HTTP 429 en redes universitarias). Con key gratuita en `.env` da `$1.00/día` (`$0.0001` por lista filtrada batcheada, `$0.001` por búsqueda, gratis por entidad individual).
* **OpenAlex `title_and_abstract.search`:** el separador de filtros en `filter=` es la coma `,`, por eso `_sanitize_filter_value()` limpia comas antes de enviar la query.
* **Abstracts faltantes en Elsevier:** en pruebas reales de *J. Magn. Reson.* y *Solid State NMR*, ~70% de los registros en OpenAlex llegaron sin abstract. La fusión multi-fuente compensa esto conservando el abstract más largo (ej. desde preprint o futuro RSS).
* **Ediciones gemelas con dos DOIs distintos:** en pruebas reales apareció *Hyperpolarization of Molecular Deuterium* duplicado entre *Angewandte Chemie* (edición alemana) y *Angewandte Chemie International Edition* (Wiley) con dos DOIs distintos. Queda anotado como posible regla opcional de deduplicación.
* **Seguridad / Git:** nunca commitear `.env` ni `data/papers.db` (protegidos por `.gitignore`). Cada PC mantiene su propio `.env` y su propia base SQLite.
* **Windows + OneDrive + `uv sync`:** si `uv sync` reinstala el paquete editable y da `os error 5: Acceso denegado` en `.dist-info`, es bloqueo transitorio de OneDrive; reintentar el comando resuelve.
* **PowerShell 5.1:** no soporta `&&`; usar `;` y verificar `$LASTEXITCODE`.
