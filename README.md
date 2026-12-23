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
3. En la carpeta del proyecto, creá tu archivo `.env` a partir de `.env.example`:
   * En **PowerShell** (recomendado para que no quede como `.env.txt`):
     ```powershell
     Copy-Item .env.example .env
     ```
   * En **Linux / macOS**:
     ```bash
     cp .env.example .env
     ```
4. Abrí `.env` con cualquier editor de texto (ej. Bloc de notas o VS Code), pegá tu key y opcionalmente tu email:
   ```text
   OPENALEX_API_KEY=pega_tu_key_aca
   OPENALEX_EMAIL=tu-email@institucion.edu.ar
   ```
5. Guardá el archivo. **No compartas ni subas `.env` a GitHub** (ya está protegido en `.gitignore`).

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
* **Configuración (`/config`):** buscador en vivo en OpenAlex para seguir nuevos autores (con filtro de rol: cualquier posición, último autor / PI, o 1er autor) y revistas (`RMN` o `General`), editor de URLs **RSS** oficiales por revista, y reglas de palabras clave bilingües. Cada cambio recalcula el ranking automáticamente.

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
* **Próximos hitos:** recomendador explicable de autores y revistas (pestaña *Descubrir*), y exportación/importación de perfiles `.json`.
