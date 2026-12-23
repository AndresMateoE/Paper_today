# Paper Today · RMN

Buscador y muro científico local orientado a investigación en **Resonancia Magnética Nuclear (RMN)**.
Combina **OpenAlex**, **feeds RSS oficiales (*Articles in Press*)**, **Europe PMC** y **arXiv**, elimina duplicados entre fuentes, explica por qué aparece cada paper y corre 100% en tu PC **sin APIs pagas**.

> **Respeta copyright:** almacena metadata, enlaces oficiales y abstracts públicos disponibles (cuando la editorial no libera abstract, redirige al DOI oficial).

---

## Instalación rápida (para probar en tu PC)

### 1. Instalar `uv` (opcional en Windows — `iniciar.bat` lo detecta)

En **Windows**, `iniciar.bat` detecta automáticamente si te falta `uv`, te avisa qué es y **te ofrece instalarlo en un paso**.
Si preferís instalarlo manualmente o usás Linux/macOS:

En **Windows (PowerShell)**:
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```
En **Linux / macOS**:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```
*(Cerrá y volvé a abrir la terminal después de instalar `uv`.)*

### 2. Descargar el proyecto

Podés hacer `git clone` desde GitHub o tocar **Code → Download ZIP** y descomprimirlo en una carpeta.

### 3. Mini-tutorial: cargar tu API key **gratuita** de OpenAlex

OpenAlex mantiene sus datos abiertos y **100% gratis** (no pide tarjeta). Cada usuario tiene un cupo gratuito de **\$1.00/día en créditos virtuales** que se resetea todos los días:
* **10.000** consultas filtradas (autores/revistas) o **1.000** búsquedas por texto por día.
* Una sincronización completa de *Paper Today* gasta alrededor de **\$0.002** (0,2% del cupo diario).

*(Sin key también anda, pero compartís un cupo chico de \$0.10/día con toda tu IP y suele devolver error 429 si estás en una red universitaria.)*

**Pasos:**
1. Entrá a https://openalex.org/signup y creá tu cuenta gratuita.
2. Copiá tu key desde https://openalex.org/settings/api-key.
3. **Opción más fácil (recomendada):** abrí la app, andá a **Configuración → Conexión OpenAlex**, pegá tu key y tocá **Guardar conexión** (la app crea/actualiza `.env` por vos).
4. **Opción manual:** copiá `.env.example` a `.env` (`Copy-Item .env.example .env` en PowerShell o `cp .env.example .env` en Linux/macOS) y completá:
   ```text
   OPENALEX_API_KEY=pega_tu_key_aca
   OPENALEX_EMAIL=tu-email@institucion.edu.ar
   ```
5. **No compartas ni subas `.env` a GitHub** (ya está protegido en `.gitignore`).

### 4. Abrir la aplicación

* **Windows:** doble clic en **`iniciar.bat`** (la primera vez descarga automáticamente Python 3.11 y las dependencias).
* **Desde terminal (cualquier SO):**
  ```powershell
  uv run python scripts/run_app.py
  ```
Se abre automáticamente `http://127.0.0.1:8000` en tu navegador. La primera vez, hacé clic en **↻ Actualizar** arriba a la derecha para traer los últimos papers.

---

## Cómo usar el muro

* **Muro (`/`):** papers sin revisar ordenados por relevancia explicable (autores seguidos `+100`, revistas RMN `+25`, reglas temáticas bilingües y bonus por revista general). Podés filtrar por texto, fechas, solo autores seguidos o preprints, y hacer triage en 1 clic (**★ Guardar** / **✓ Descartar**).
* **Guardados (`/saved`):** tu lista curada organizada en **carpetas / etiquetas con nombre y color** personalizables (cada paper puede tener múltiples tags a la vez). Podés crear/quitar carpetas, filtrar por carpeta o *Sin etiqueta*, y guardar notas breves.
* **Descartados (`/dismissed`):** permite restaurar al muro cualquier paper descartado por error.
* **Red (`/network`):** mapa interactivo de burbujas de coautoría (estilo Obsidian, `<canvas>` local sin librerías externas) para explorar con quién publica cada investigador, ver clústeres entre coautores, filtrar megapapers, ver papers compartidos y seguir autores en 1 clic. También accesible haciendo clic en cualquier autor con perfil en OpenAlex desde las tarjetas del Muro o desde Configuración.
* **Descubrir (`/discover`):** motor determinístico de recomendaciones explicables (cero IA paga) de **autores** y **revistas**. Cruza coautoría, papers guardados, citas y keywords, y genera una oración explicativa factual por sugerencia (con institución/país y paper destacado) más botones `+ Seguir` y `Descartar`.
* **Configuración (`/config`):** carga tu API key de OpenAlex sin editar archivos, **exportá/importá tu perfil en `.json`** para compartir autores, revistas (+ RSS), reglas y carpetas con colegas, buscá investigadores/revistas en vivo en OpenAlex, editá feeds RSS y reglas de palabras clave bilingües.
* **Guía rápida (`? Guía`):** botón arriba a la derecha que resume en 1 pantalla cómo arrancar y qué hace cada pestaña.
* **Apagar limpiamente (`⏻ Apagar`):** botón en el pie de página que cierra el servidor local y la terminal sin usar `Ctrl+C`. Además, si volvés a abrir `iniciar.bat` cuando la app ya está corriendo, abre una pestaña nueva sin error.

---

## Comandos útiles (desarrollo y pruebas)

```powershell
# Instalar / sincronizar dependencias de desarrollo
uv sync --extra dev

# Correr tests offline
uv run pytest -v

# Sincronizar por consola (sin abrir el navegador)
uv run python scripts/sync_hito1.py

# Recalcular puntajes localmente sin consultar APIs
uv run python scripts/sync_hito1.py --rescore-only

# Laboratorio diagnóstico de fuentes (Hito 0)
uv run python scripts/lab_hito0.py
```

---

## Crear versión portable (`.exe` para Windows)

Si querés compartir *Paper Today* con colegas **sin que tengan que instalar `uv` ni Python**, podés empaquetarlo como una carpeta portable con `PaperToday.exe` (usando PyInstaller):

### 1. Generar el `.exe` (solo en tu PC de desarrollo)

Abrí una terminal dentro de `Paper_today` y corré estos dos comandos:

```powershell
# Instala PyInstaller (solo la primera vez; --all-extras evita bloqueos en OneDrive)
uv sync --all-extras

# Compila preservando/copiando tu base actual data/papers.db (no copia .env por seguridad)
uv run python scripts/build_exe.py

# Opcional: copiar también tu .env (solo para uso personal, NO compartir ese .zip)
uv run python scripts/build_exe.py --include-env

# Opcional: generar una carpeta limpia SIN data/ ni .env para compartir con colegas
uv run python scripts/build_exe.py --for-sharing
```

### 2. Qué se genera y cómo compartirlo

* El script crea la carpeta **`dist/PaperToday/`** con `PaperToday.exe`, `.env.example` y `README.md`.
* Por defecto **conserva** tu `dist/PaperToday/data/papers.db` si ya existía (o copia tu `data/papers.db` actual usando backup seguro de SQLite), y **no** copia tu `.env` salvo que uses `--include-env`.
* Para compartir con colegas, compilá con **`--for-sharing`**, comprimí `dist/PaperToday/` en un `.zip` y pasáselo directamente (va sin tus papers ni tu API key).
* *Nota:* usamos el modo carpeta (`--onedir`) en vez de un único archivo porque arranca mucho más rápido (~1 s) y genera menos falsos positivos en antivirus.

### 3. Cómo lo usa un colega

1. Descomprime el `.zip` en cualquier carpeta (por ejemplo `Documentos\PaperToday\`).
2. Hace doble clic en **`PaperToday.exe`** *(la primera vez Windows puede mostrar el cartel azul de SmartScreen por no estar firmado comercialmente: tocar **Más información → Ejecutar de todas formas**)*.
3. Se abre automáticamente `http://127.0.0.1:8000` en su navegador junto con la **Guía rápida**.
4. Va a **Configuración → Conexión OpenAlex** y pega su API key gratuita (sin editar archivos a mano).
5. *(Opcional)* En **Configuración → Compartir perfil**, importa tu archivo `.json` con autores, revistas (+ RSS), reglas y carpetas de RMN.
6. Para cerrar limpio, toca **`⏻ Apagar`** abajo a la derecha.

### 4. Cómo actualizar sin perder datos

Tanto la base de datos (**`data/papers.db`**) como la configuración (**`.env`**) se guardan **afuera del ejecutable**, dentro de la misma carpeta. Al pasar una versión nueva, solo hay que reemplazar los archivos del programa conservando `data/` y `.env`.

---

## Trabajar desde otra computadora

1. Hacé `git clone <url-del-repo>` (o `git pull` si ya está clonado).
2. Copiá tu archivo `.env` manualmente (no viaja por Git por seguridad).
3. Ejecutá `uv sync --extra dev` y luego `uv run python scripts/run_app.py`.
4. Si trabajás con un asistente de IA, pedile que lea **`AGENTS.md`**: ahí está resumida la arquitectura, el estado actual y la hoja de ruta.

---

## Estado del proyecto

* **Hito 0 (listo):** adaptadores de OpenAlex y arXiv + laboratorio diagnóstico.
* **Hito 1 (listo):** SQLite local (`data/papers.db`), deduplicación/fusión multi-fuente y `RelevanceEngine` explicable.
* **Hito 2 (listo):** Muro Web Local MVP (FastAPI + Jinja2 + CSS/JS local, detección guiada de `uv` y carpetas/tags con color en *Guardados*).
* **Hito 3 (listo):** feeds RSS oficiales (*Articles in Press / ASAP*: ScienceDirect *JMR*/*SSNMR* y APS *PRB*) + **Europe PMC** gratuito (excelente cobertura de abstracts y preprints).
* **Hito 3.5 (listo):** mapa interactivo de burbujas de coautoría estilo Obsidian (`/network`), con caché local en SQLite y filtro contra megapapers.
* **Hito 4 (listo):** motor de recomendaciones explicables (`RecommenderEngine`) y pestaña **Descubrir** (`/discover`) con sugerencias de autores y revistas sin IA paga.
* **Hito 5 (listo):** arranque inteligente sin errores de puerto, botón **`⏻ Apagar`**, **guía rápida (`? Guía`)**, carga de API key desde `/config`, **exportar/importar perfiles `.json`**, deduplicación de ediciones gemelas, normalización `"The "` en revistas y empaquetador `.exe` portable (`scripts/build_exe.py`).
