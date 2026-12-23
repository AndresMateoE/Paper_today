(() => {
  const root = document.getElementById("network-app");
  if (!root) return;

  const canvas = document.getElementById("network-canvas");
  const ctx = canvas.getContext("2d");
  const statusEl = document.getElementById("network-status");
  const inspectorEl = document.getElementById("network-inspector");
  const legendEl = document.getElementById("network-legend");
  const statsEl = document.getElementById("network-stats");

  const ctrlMinShared = document.getElementById("ctrl-min-shared");
  const ctrlMaxCoauthors = document.getElementById("ctrl-max-coauthors");
  const ctrlMaxAuthorsPaper = document.getElementById("ctrl-max-authors-paper");
  const btnRefresh = document.getElementById("btn-network-refresh");

  let currentAuthorId = (root.dataset.initialAuthor || "").trim().toUpperCase();
  let nodes = [];
  let edges = [];
  let nodeById = new Map();
  let adjacency = new Map();
  let selectedId = null;
  let hoveredId = null;
  let draggedNode = null;
  let isPanning = false;
  let pointerMoved = false;
  let lastPointer = { x: 0, y: 0 };

  let cam = { x: 0, y: 0, zoom: 1 };
  let simAlpha = 0;
  let rafId = null;
  let width = 640;
  let height = 520;

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function showStatus(text, isError = false) {
    if (!statusEl) return;
    if (!text) {
      statusEl.classList.add("hidden");
      return;
    }
    statusEl.textContent = text;
    statusEl.className = `network-overlay ${isError ? "error" : ""}`;
  }

  function resizeCanvas() {
    const rect = canvas.parentElement.getBoundingClientRect();
    width = Math.max(300, Math.floor(rect.width));
    height = Math.max(420, Math.floor(rect.height));
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    draw();
  }

  function worldToScreen(wx, wy) {
    return {
      x: (wx + cam.x) * cam.zoom + width / 2,
      y: (wy + cam.y) * cam.zoom + height / 2,
    };
  }

  function screenToWorld(sx, sy) {
    return {
      x: (sx - width / 2) / cam.zoom - cam.x,
      y: (sy - height / 2) / cam.zoom - cam.y,
    };
  }

  function findNodeAt(sx, sy) {
    const w = screenToWorld(sx, sy);
    for (let i = nodes.length - 1; i >= 0; i -= 1) {
      const n = nodes[i];
      const dx = w.x - n.x;
      const dy = w.y - n.y;
      const hitR = n.radius + 5 / cam.zoom;
      if (dx * dx + dy * dy <= hitR * hitR) return n;
    }
    return null;
  }

  function computeNodeRadius(node, maxShared) {
    if (node.is_center) return 26;
    const ratio = maxShared > 1 ? Math.sqrt((node.shared_papers - 1) / (maxShared - 1)) : 0.4;
    return 8 + ratio * 13;
  }

  function setupGraph(graph) {
    const coauthors = graph.nodes.filter((n) => !n.is_center);
    const maxShared = coauthors.reduce((m, n) => Math.max(m, n.shared_papers || 1), 1);

    nodes = graph.nodes.map((n, idx) => {
      let x = 0;
      let y = 0;
      if (!n.is_center) {
        const angle = (idx / Math.max(1, coauthors.length)) * Math.PI * 2;
        const dist = 120 + (1 - (n.shared_papers || 1) / Math.max(1, maxShared)) * 120;
        x = Math.cos(angle) * dist;
        y = Math.sin(angle) * dist;
      }
      return {
        ...n,
        x,
        y,
        vx: 0,
        vy: 0,
        radius: computeNodeRadius(n, maxShared),
      };
    });

    nodeById = new Map(nodes.map((n) => [n.id, n]));
    adjacency = new Map(nodes.map((n) => [n.id, new Set()]));
    edges = graph.edges
      .filter((e) => nodeById.has(e.source) && nodeById.has(e.target))
      .map((e) => {
        adjacency.get(e.source).add(e.target);
        adjacency.get(e.target).add(e.source);
        return {
          ...e,
          src: nodeById.get(e.source),
          tgt: nodeById.get(e.target),
        };
      });

    cam = { x: 0, y: 0, zoom: 1 };
    selectedId = graph.center ? graph.center.id : null;
    hoveredId = null;
    simAlpha = 1.0;

    renderLegend(graph.legend || []);
    if (selectedId && nodeById.has(selectedId)) {
      renderInspector(nodeById.get(selectedId));
    }
    startLoop();
  }

  function renderLegend(legend) {
    if (!legendEl) return;
    if (!legend.length) {
      legendEl.innerHTML = "";
      return;
    }
    legendEl.innerHTML = legend
      .slice(0, 7)
      .map(
        (item) =>
          `<span class="legend-item"><span class="legend-dot" style="background:${escapeHtml(
            item.color
          )}"></span>${escapeHtml(item.code)} (${item.count})</span>`
      )
      .join("");
  }

  function renderInspector(node) {
    if (!inspectorEl || !node) return;
    const loc = [node.institution, node.country_code ? `(${node.country_code})` : ""]
      .filter(Boolean)
      .join(" ");

    const followControl = node.is_followed
      ? `<span class="badge badge-journal">Siguiendo ✓</span>`
      : node.openalex_id
        ? `<button type="button" id="btn-inspector-follow" class="btn btn-save btn-sm">+ Seguir autor</button>`
        : "";

    const exploreControl =
      !node.is_center && node.openalex_id
        ? `<a href="/network?author_id=${encodeURIComponent(
            node.openalex_id
          )}" class="btn btn-primary btn-sm">Explorar su red</a>`
        : "";

    const metaLine = node.is_center
      ? `${node.works_count || 0} papers totales · ${node.cited_by_count || 0} citas`
      : `${node.shared_papers} paper${node.shared_papers === 1 ? "" : "s"} en común${
          node.latest_year ? ` · último en ${node.latest_year}` : ""
        }`;

    const papersHtml = (node.papers || [])
      .map(
        (p) => `
        <li class="inspector-paper">
          <a href="${escapeHtml(p.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(
            p.title
          )}</a>
          <div class="small muted">
            ${p.year ? escapeHtml(p.year) : "—"}${p.journal ? ` · ${escapeHtml(p.journal)}` : ""}${
              p.cited_by_count ? ` · ${p.cited_by_count} citas` : ""
            }
          </div>
        </li>`
      )
      .join("");

    inspectorEl.innerHTML = `
      <div class="inspector-head">
        <span class="legend-dot inspector-dot" style="background:${escapeHtml(node.color)}"></span>
        <div>
          <h3>${escapeHtml(node.name)}</h3>
          <div class="small muted">${escapeHtml(loc || "Institución no informada")}</div>
          ${node.orcid ? `<div class="small muted">ORCID: <code>${escapeHtml(node.orcid)}</code></div>` : ""}
        </div>
      </div>
      <div class="inspector-meta">${escapeHtml(metaLine)}</div>
      <div class="inspector-actions">
        ${followControl}
        ${exploreControl}
      </div>
      <div class="inspector-section-title">
        ${node.is_center ? "Papers recientes (muestra)" : "Papers compartidos"}
      </div>
      <ul class="inspector-papers">
        ${papersHtml || '<li class="small muted">Sin papers listados.</li>'}
      </ul>
    `;

    const followBtn = document.getElementById("btn-inspector-follow");
    if (followBtn) {
      followBtn.addEventListener("click", async () => {
        followBtn.disabled = true;
        try {
          const resp = await fetch("/api/authors/follow", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              display_name: node.name,
              openalex_id: node.openalex_id,
              orcid: node.orcid,
              institution: node.institution,
              country_code: node.country_code,
              role_filter: "any",
            }),
          });
          if (!resp.ok) throw new Error("Error siguiendo al autor.");
          node.is_followed = true;
          renderInspector(node);
          draw();
        } catch {
          followBtn.disabled = false;
        }
      });
    }
  }

  function stepPhysics() {
    if (simAlpha <= 0.008 && !draggedNode) return;

    const repulsion = 2600;
    const damping = 0.84;
    const gravity = 0.018;

    for (let i = 0; i < nodes.length; i += 1) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j += 1) {
        const b = nodes[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let distSq = dx * dx + dy * dy;
        if (distSq < 1) {
          dx = Math.random() - 0.5;
          dy = Math.random() - 0.5;
          distSq = 1;
        }
        const dist = Math.sqrt(distSq);
        const minGap = a.radius + b.radius + 14;
        let force = (repulsion / distSq) * simAlpha;
        if (dist < minGap) {
          force += (minGap - dist) * 0.14;
        }
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        if (!a.is_center && a !== draggedNode) {
          a.vx -= fx;
          a.vy -= fy;
        }
        if (!b.is_center && b !== draggedNode) {
          b.vx += fx;
          b.vy += fy;
        }
      }
    }

    for (const e of edges) {
      const a = e.src;
      const b = e.tgt;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.max(1, Math.sqrt(dx * dx + dy * dy));
      const ideal = e.kind === "center" ? 115 + (1 / Math.sqrt(e.weight || 1)) * 95 : 85;
      const stiffness = e.kind === "center" ? 0.045 : 0.012;
      const f = (dist - ideal) * stiffness * simAlpha;
      const fx = (dx / dist) * f;
      const fy = (dy / dist) * f;
      if (!a.is_center && a !== draggedNode) {
        a.vx += fx;
        a.vy += fy;
      }
      if (!b.is_center && b !== draggedNode) {
        b.vx -= fx;
        b.vy -= fy;
      }
    }

    for (const n of nodes) {
      if (n.is_center) {
        n.x *= 0.85;
        n.y *= 0.85;
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      if (n === draggedNode) {
        n.vx = 0;
        n.vy = 0;
        continue;
      }
      n.vx -= n.x * gravity * simAlpha;
      n.vy -= n.y * gravity * simAlpha;
      n.vx *= damping;
      n.vy *= damping;
      n.x += n.vx;
      n.y += n.vy;
    }

    simAlpha *= 0.985;
  }

  function draw() {
    ctx.clearRect(0, 0, width, height);
    const focusId = hoveredId || null;
    const focusNeighbors = focusId ? adjacency.get(focusId) || new Set() : null;

    // Enlaces
    for (const e of edges) {
      const isHighlighted = focusId && (e.source === focusId || e.target === focusId);
      const isDimmed = focusId && !isHighlighted;
      const p1 = worldToScreen(e.src.x, e.src.y);
      const p2 = worldToScreen(e.tgt.x, e.tgt.y);

      ctx.beginPath();
      ctx.moveTo(p1.x, p1.y);
      ctx.lineTo(p2.x, p2.y);

      if (e.kind === "center") {
        ctx.lineWidth = Math.min(3.5, 0.9 + Math.sqrt(e.weight || 1) * 0.5);
        ctx.strokeStyle = isHighlighted
          ? "rgba(56, 189, 248, 0.9)"
          : isDimmed
            ? "rgba(148, 163, 184, 0.08)"
            : "rgba(148, 163, 184, 0.34)";
      } else {
        ctx.lineWidth = Math.min(2.2, 0.6 + (e.weight || 1) * 0.2);
        ctx.strokeStyle = isHighlighted
          ? "rgba(226, 232, 240, 0.68)"
          : isDimmed
            ? "rgba(148, 163, 184, 0.04)"
            : "rgba(148, 163, 184, 0.16)";
      }
      ctx.stroke();
    }

    // Nodos
    for (const n of nodes) {
      const pos = worldToScreen(n.x, n.y);
      const r = n.radius * cam.zoom;
      const isFocused = !focusId || n.id === focusId || focusNeighbors.has(n.id);
      const alpha = isFocused ? 1 : 0.2;

      ctx.save();
      ctx.globalAlpha = alpha;

      // Halo para el nodo central o seleccionado
      if (n.id === selectedId || n.is_center) {
        ctx.beginPath();
        ctx.arc(pos.x, pos.y, r + 5, 0, Math.PI * 2);
        ctx.strokeStyle = n.is_center ? "rgba(56, 189, 248, 0.5)" : "rgba(255, 255, 255, 0.75)";
        ctx.lineWidth = 2;
        ctx.stroke();
      }

      // Anillo dorado si el coautor ya está seguido
      if (!n.is_center && n.is_followed) {
        ctx.beginPath();
        ctx.arc(pos.x, pos.y, r + 3, 0, Math.PI * 2);
        ctx.strokeStyle = "#facc15";
        ctx.lineWidth = 2.2;
        ctx.stroke();
      }

      // Burbuja principal
      ctx.beginPath();
      ctx.arc(pos.x, pos.y, r, 0, Math.PI * 2);
      ctx.fillStyle = n.color;
      ctx.fill();
      ctx.lineWidth = 1.2;
      ctx.strokeStyle = "#0f172a";
      ctx.stroke();

      // Etiqueta de nombre
      const showLabel = n.is_center || n.id === selectedId || n.id === hoveredId || cam.zoom >= 0.7 || n.radius >= 11;
      if (showLabel) {
        const fontSize = Math.max(10, Math.min(14, n.is_center ? 13 : 11 * Math.sqrt(cam.zoom)));
        ctx.font = `${n.is_center ? "600" : "500"} ${fontSize}px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        const label = n.name.length > 26 && !n.is_center && n.id !== hoveredId ? `${n.name.slice(0, 24)}…` : n.name;
        ctx.lineWidth = 3;
        ctx.strokeStyle = "rgba(15, 23, 42, 0.85)";
        ctx.strokeText(label, pos.x, pos.y + r + 4);
        ctx.fillStyle = n.is_center ? "#f8fafc" : "#e2e8f0";
        ctx.fillText(label, pos.x, pos.y + r + 4);
      }

      ctx.restore();
    }
  }

  function startLoop() {
    if (rafId !== null) return;
    const tick = () => {
      stepPhysics();
      draw();
      if (simAlpha > 0.008 || draggedNode) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        rafId = null;
      }
    };
    rafId = window.requestAnimationFrame(tick);
  }

  async function loadNetwork(authorId, forceRefresh = false) {
    if (!authorId) {
      showStatus("Elegí o buscá un investigador arriba para generar su mapa.");
      return;
    }
    currentAuthorId = authorId.trim().toUpperCase();
    const minShared = ctrlMinShared ? ctrlMinShared.value : "2";
    const maxCoauthors = ctrlMaxCoauthors ? ctrlMaxCoauthors.value : "25";
    const maxPerPaper = ctrlMaxAuthorsPaper ? ctrlMaxAuthorsPaper.value : "20";

    showStatus("Cargando red de coautoría…");
    if (btnRefresh) btnRefresh.disabled = true;

    try {
      const qs = new URLSearchParams({
        min_shared: minShared,
        max_coauthors: maxCoauthors,
        max_authors_per_paper: maxPerPaper,
        refresh: forceRefresh ? "1" : "0",
      });
      const resp = await fetch(`/api/network/${encodeURIComponent(currentAuthorId)}?${qs.toString()}`);
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || `Error HTTP ${resp.status}`);
      }
      showStatus("");
      setupGraph(data.graph);

      const st = data.graph.stats;
      if (statsEl) {
        const cacheLabel = data.cached ? "caché local" : "OpenAlex en vivo";
        statsEl.textContent = `${st.works_used}/${st.works_fetched} papers usados (${st.works_skipped_megapaper} megapapers omitidos) · ${st.shown_coauthors}/${st.total_unique_coauthors} coautores · ${cacheLabel}`;
      }
    } catch (err) {
      showStatus(err.message || "No se pudo cargar la red.", true);
    } finally {
      if (btnRefresh) btnRefresh.disabled = false;
    }
  }

  // Eventos de puntero (hover, drag, pan, clic y doble clic)
  canvas.addEventListener("pointerdown", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    const hit = findNodeAt(sx, sy);
    pointerMoved = false;
    lastPointer = { x: sx, y: sy };
    canvas.setPointerCapture(ev.pointerId);

    if (hit) {
      draggedNode = hit;
      simAlpha = Math.max(simAlpha, 0.35);
      startLoop();
    } else {
      isPanning = true;
    }
  });

  canvas.addEventListener("pointermove", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    const dx = sx - lastPointer.x;
    const dy = sy - lastPointer.y;
    if (Math.abs(dx) > 2 || Math.abs(dy) > 2) pointerMoved = true;

    if (draggedNode) {
      const w = screenToWorld(sx, sy);
      draggedNode.x = w.x;
      draggedNode.y = w.y;
      simAlpha = Math.max(simAlpha, 0.25);
      startLoop();
    } else if (isPanning) {
      cam.x += dx / cam.zoom;
      cam.y += dy / cam.zoom;
      draw();
    } else {
      const hit = findNodeAt(sx, sy);
      const nextHover = hit ? hit.id : null;
      if (nextHover !== hoveredId) {
        hoveredId = nextHover;
        canvas.style.cursor = hoveredId ? "pointer" : "grab";
        draw();
      }
    }
    lastPointer = { x: sx, y: sy };
  });

  canvas.addEventListener("pointerup", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const sx = ev.clientX - rect.left;
    const sy = ev.clientY - rect.top;
    if (!pointerMoved) {
      const hit = findNodeAt(sx, sy);
      if (hit) {
        selectedId = hit.id;
        renderInspector(hit);
        draw();
      }
    }
    draggedNode = null;
    isPanning = false;
  });

  canvas.addEventListener("dblclick", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const hit = findNodeAt(ev.clientX - rect.left, ev.clientY - rect.top);
    if (hit && !hit.is_center && hit.openalex_id) {
      window.location.href = `/network?author_id=${encodeURIComponent(hit.openalex_id)}`;
    }
  });

  canvas.addEventListener(
    "wheel",
    (ev) => {
      ev.preventDefault();
      const factor = ev.deltaY < 0 ? 1.12 : 0.89;
      cam.zoom = Math.max(0.35, Math.min(3.0, cam.zoom * factor));
      draw();
    },
    { passive: false }
  );

  // Botones de zoom y controles
  const zoomIn = document.getElementById("btn-zoom-in");
  const zoomOut = document.getElementById("btn-zoom-out");
  const zoomReset = document.getElementById("btn-zoom-reset");
  if (zoomIn) zoomIn.addEventListener("click", () => { cam.zoom = Math.min(3.0, cam.zoom * 1.2); draw(); });
  if (zoomOut) zoomOut.addEventListener("click", () => { cam.zoom = Math.max(0.35, cam.zoom * 0.82); draw(); });
  if (zoomReset) zoomReset.addEventListener("click", () => { cam = { x: 0, y: 0, zoom: 1 }; draw(); });

  [ctrlMinShared, ctrlMaxCoauthors, ctrlMaxAuthorsPaper].forEach((el) => {
    if (el) el.addEventListener("change", () => loadNetwork(currentAuthorId, false));
  });
  if (btnRefresh) btnRefresh.addEventListener("click", () => loadNetwork(currentAuthorId, true));

  window.addEventListener("resize", resizeCanvas);
  resizeCanvas();
  loadNetwork(currentAuthorId, false);
})();
