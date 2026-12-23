(() => {
  const toast = document.getElementById("toast");

  function showToast(message, kind = "ok") {
    if (!toast) return;
    toast.textContent = message;
    toast.className = `toast ${kind}`;
    window.clearTimeout(showToast._timer);
    showToast._timer = window.setTimeout(() => {
      toast.classList.add("hidden");
    }, 6000);
  }

  function updateCounters(stats) {
    if (!stats) return;
    const inboxEl = document.getElementById("count-inbox");
    const savedEl = document.getElementById("count-saved");
    const savedAllEl = document.getElementById("count-saved-all");
    const dismissedEl = document.getElementById("count-dismissed");
    if (inboxEl) inboxEl.textContent = stats.inbox;
    if (savedEl) savedEl.textContent = stats.saved;
    if (savedAllEl) savedAllEl.textContent = stats.saved;
    if (dismissedEl) dismissedEl.textContent = stats.dismissed;
  }

  function updateTagCounts(tagCounts) {
    if (!tagCounts) return;
    document.querySelectorAll("[data-tag-count]").forEach((el) => {
      const key = el.dataset.tagCount;
      el.textContent = tagCounts[key] !== undefined ? tagCounts[key] : 0;
    });
  }

  function updateVisibleCount() {
    const visibleEl = document.getElementById("visible-count");
    if (!visibleEl) return;
    const cards = document.querySelectorAll(".paper-card:not(.removing)");
    visibleEl.textContent = cards.length;
  }

  // Expandir / colapsar abstracts largos
  document.addEventListener("click", (ev) => {
    const toggleBtn = ev.target.closest(".toggle-abstract");
    if (!toggleBtn) return;
    const p = toggleBtn.previousElementSibling;
    if (!p) return;
    const isCollapsed = p.classList.toggle("collapsed");
    toggleBtn.textContent = isCollapsed ? "Ver completo" : "Ver menos";
  });

  // Triage en 1 clic (Guardar / Descartar / Restaurar)
  document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-action='status']");
    if (!btn) return;
    const card = btn.closest(".paper-card");
    if (!card) return;
    const paperId = card.dataset.paperId;
    const targetStatus = btn.dataset.status;

    btn.disabled = true;
    try {
      const resp = await fetch(`/api/papers/${paperId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: targetStatus }),
      });
      if (!resp.ok) throw new Error("No se pudo actualizar el estado.");
      const data = await resp.json();
      updateCounters(data.stats);
      updateTagCounts(data.tag_counts);

      card.classList.add("removing");
      updateVisibleCount();
      window.setTimeout(() => card.remove(), 220);

      const labels = {
        saved: "Paper guardado en tu lista.",
        dismissed: "Paper descartado del muro.",
        inbox: "Paper restaurado al muro.",
      };
      showToast(labels[targetStatus] || "Estado actualizado.", "ok");
    } catch (err) {
      btn.disabled = false;
      showToast(err.message || "Error al actualizar.", "err");
    }
  });

  // Etiquetas rápidas y notas en la vista Guardados
  async function persistSavedMeta(panel, feedbackText) {
    const paperId = panel.dataset.paperId;
    const activeTags = Array.from(panel.querySelectorAll(".tag-toggle.active")).map(
      (el) => el.dataset.tag
    );
    const notesInput = panel.querySelector(".notes-input");
    const feedback = panel.querySelector(".notes-feedback");
    const resp = await fetch(`/api/papers/${paperId}/status`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        status: "saved",
        tags: activeTags,
        notes: notesInput ? notesInput.value : "",
      }),
    });
    if (!resp.ok) throw new Error("No se pudo guardar.");
    const data = await resp.json();
    updateTagCounts(data.tag_counts);
    if (feedback) {
      feedback.textContent = feedbackText;
      window.setTimeout(() => { feedback.textContent = ""; }, 2500);
    }
  }

  document.addEventListener("click", async (ev) => {
    const tagBtn = ev.target.closest(".tag-toggle");
    if (tagBtn) {
      const panel = tagBtn.closest(".saved-panel");
      if (!panel) return;
      tagBtn.classList.toggle("active");
      try {
        await persistSavedMeta(panel, "Etiquetas actualizadas ✓");
      } catch {
        tagBtn.classList.toggle("active");
        showToast("Error guardando etiquetas.", "err");
      }
      return;
    }

    const saveNotesBtn = ev.target.closest(".btn-save-notes");
    if (saveNotesBtn) {
      const panel = saveNotesBtn.closest(".saved-panel");
      if (!panel) return;
      saveNotesBtn.disabled = true;
      try {
        await persistSavedMeta(panel, "Nota guardada ✓");
      } catch {
        showToast("Error guardando la nota.", "err");
      } finally {
        saveNotesBtn.disabled = false;
      }
    }
  });

  // Drawers de carpetas / tags en Guardados
  const btnNewFolder = document.getElementById("btn-toggle-new-folder");
  const btnManageFolders = document.getElementById("btn-toggle-manage-folders");
  const drawerNewFolder = document.getElementById("drawer-new-folder");
  const drawerManageFolders = document.getElementById("drawer-manage-folders");

  if (btnNewFolder && drawerNewFolder) {
    btnNewFolder.addEventListener("click", () => {
      drawerNewFolder.classList.toggle("hidden");
      if (drawerManageFolders) drawerManageFolders.classList.add("hidden");
    });
  }
  if (btnManageFolders && drawerManageFolders) {
    btnManageFolders.addEventListener("click", () => {
      drawerManageFolders.classList.toggle("hidden");
      if (drawerNewFolder) drawerNewFolder.classList.add("hidden");
    });
  }

  // Selector visual de color para nueva carpeta/etiqueta
  const colorPicker = document.getElementById("new-folder-color");
  document.querySelectorAll(".color-swatch").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".color-swatch").forEach((b) => b.classList.remove("selected"));
      btn.classList.add("selected");
      if (colorPicker) colorPicker.value = btn.dataset.color;
    });
  });
  if (colorPicker) {
    colorPicker.addEventListener("input", () => {
      document.querySelectorAll(".color-swatch").forEach((b) => b.classList.remove("selected"));
    });
  }

  // Botón global "Actualizar" (sync multi-fuente)
  const syncBtn = document.getElementById("btn-sync");
  if (syncBtn) {
    syncBtn.addEventListener("click", async () => {
      const icon = syncBtn.querySelector(".sync-icon");
      const label = syncBtn.querySelector(".sync-label");
      const days = syncBtn.dataset.days || "180";
      syncBtn.disabled = true;
      if (icon) icon.classList.add("spinning");
      if (label) label.textContent = "Actualizando…";
      showToast("Consultando OpenAlex, RSS, Europe PMC y arXiv…", "ok");

      try {
        const resp = await fetch(`/api/sync?days_back=${encodeURIComponent(days)}`, {
          method: "POST",
        });
        if (!resp.ok) throw new Error(`Error HTTP ${resp.status}`);
        const data = await resp.json();
        updateCounters(data.stats);

        const summary = `Listo: +${data.inserted_count} nuevos, ${data.merged_count} fusionados, ${data.skipped_count} sin cambios.`;
        if (data.errors && data.errors.length > 0) {
          showToast(`${summary} Avisos: ${data.errors.join(" | ")}`, "warn");
        } else {
          showToast(summary, "ok");
        }
        if (data.inserted_count > 0 || data.merged_count > 0) {
          window.setTimeout(() => window.location.reload(), 1200);
        }
      } catch (err) {
        showToast(`Error al sincronizar: ${err.message}`, "err");
      } finally {
        syncBtn.disabled = false;
        if (icon) icon.classList.remove("spinning");
        if (label) label.textContent = "Actualizar";
      }
    });
  }

  // Botón "Recalcular puntajes" en /config
  const rescoreBtn = document.getElementById("btn-rescore");
  if (rescoreBtn) {
    rescoreBtn.addEventListener("click", async () => {
      rescoreBtn.disabled = true;
      try {
        const resp = await fetch("/api/rescore", { method: "POST" });
        if (!resp.ok) throw new Error("Falló el recálculo.");
        const data = await resp.json();
        showToast(`Puntajes recalculados para ${data.updated} papers.`, "ok");
      } catch (err) {
        showToast(err.message, "err");
      } finally {
        rescoreBtn.disabled = false;
      }
    });
  }

  // Pestaña Descubrir: refrescar desde OpenAlex, seguir y descartar recomendaciones
  const discoverRefreshBtn = document.getElementById("btn-discover-refresh");
  if (discoverRefreshBtn) {
    discoverRefreshBtn.addEventListener("click", async () => {
      discoverRefreshBtn.disabled = true;
      discoverRefreshBtn.textContent = "Analizando red…";
      showToast("Actualizando redes de coautoría, citas de guardados y papers destacados…", "ok");
      try {
        const resp = await fetch("/api/discover/refresh", { method: "POST" });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        const summary = `Listo: ${data.networks_cached} redes nuevas cacheadas, ${data.signatures_fetched} papers destacados, ${data.cited_authors_found} autores citados.`;
        if (data.errors && data.errors.length > 0) {
          showToast(`${summary} Avisos: ${data.errors.join(" | ")}`, "warn");
        } else {
          showToast(summary, "ok");
        }
        window.setTimeout(() => window.location.reload(), 900);
      } catch (err) {
        showToast(`Error actualizando descubrimientos: ${err.message}`, "err");
        discoverRefreshBtn.disabled = false;
        discoverRefreshBtn.textContent = "↻ Actualizar descubrimientos";
      }
    });
  }

  document.addEventListener("click", async (ev) => {
    const followAuthorBtn = ev.target.closest("[data-discover-follow-author]");
    if (followAuthorBtn) {
      const card = followAuthorBtn.closest("[data-rec-card]");
      followAuthorBtn.disabled = true;
      try {
        const resp = await fetch("/api/authors/follow", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            display_name: followAuthorBtn.dataset.name,
            openalex_id: followAuthorBtn.dataset.openalexId || null,
            orcid: followAuthorBtn.dataset.orcid || null,
            institution: followAuthorBtn.dataset.institution || null,
            country_code: followAuthorBtn.dataset.countryCode || null,
            role_filter: "any",
          }),
        });
        if (!resp.ok) throw new Error("No se pudo seguir al autor.");
        showToast(`Ahora seguís a ${followAuthorBtn.dataset.name}.`, "ok");
        if (card) {
          card.classList.add("removing");
          window.setTimeout(() => card.remove(), 220);
        }
      } catch (err) {
        followAuthorBtn.disabled = false;
        showToast(err.message, "err");
      }
      return;
    }

    const followJournalBtn = ev.target.closest("[data-discover-follow-journal]");
    if (followJournalBtn) {
      const card = followJournalBtn.closest("[data-rec-card]");
      const kindSelect = card ? card.querySelector(".discover-journal-kind") : null;
      followJournalBtn.disabled = true;
      try {
        const resp = await fetch("/api/journals/follow", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: followJournalBtn.dataset.name,
            kind: kindSelect ? kindSelect.value : "rmn",
          }),
        });
        if (!resp.ok) throw new Error("No se pudo seguir la revista.");
        showToast(`Ahora seguís ${followJournalBtn.dataset.name}.`, "ok");
        if (card) {
          card.classList.add("removing");
          window.setTimeout(() => card.remove(), 220);
        }
      } catch (err) {
        followJournalBtn.disabled = false;
        showToast(err.message, "err");
      }
      return;
    }

    const dismissBtn = ev.target.closest("[data-discover-dismiss]");
    if (dismissBtn) {
      const card = dismissBtn.closest("[data-rec-card]");
      dismissBtn.disabled = true;
      try {
        const resp = await fetch("/api/discover/dismiss", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            kind: dismissBtn.dataset.kind,
            item_key: dismissBtn.dataset.key,
            display_name: dismissBtn.dataset.name || "",
          }),
        });
        if (!resp.ok) throw new Error("No se pudo descartar.");
        showToast(`Sugerencia oculta: ${dismissBtn.dataset.name}.`, "ok");
        if (card) {
          card.classList.add("removing");
          window.setTimeout(() => card.remove(), 220);
        }
      } catch (err) {
        dismissBtn.disabled = false;
        showToast(err.message, "err");
      }
    }
  });

  // Guía rápida (modal de bienvenida la primera vez + botón ? Guía)
  const GUIDE_STORAGE_KEY = "paper_today_guide_seen";
  const guideModal = document.getElementById("guide-modal");
  const btnOpenGuide = document.getElementById("btn-open-guide");

  function openGuideModal() {
    if (guideModal) guideModal.classList.remove("hidden");
  }

  function closeGuideModal(markSeen = true) {
    if (guideModal) guideModal.classList.add("hidden");
    if (markSeen) {
      try {
        window.localStorage.setItem(GUIDE_STORAGE_KEY, "1");
      } catch {
        // Ignorar si el navegador restringe localStorage
      }
    }
  }

  if (guideModal) {
    try {
      if (!window.localStorage.getItem(GUIDE_STORAGE_KEY)) {
        openGuideModal();
      }
    } catch {
      // No bloquear la app si localStorage no está disponible
    }

    if (btnOpenGuide) {
      btnOpenGuide.addEventListener("click", openGuideModal);
    }
    guideModal.querySelectorAll("[data-guide-close]").forEach((el) => {
      el.addEventListener("click", () => closeGuideModal(true));
    });
    guideModal.addEventListener("click", (ev) => {
      if (ev.target === guideModal) closeGuideModal(true);
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !guideModal.classList.contains("hidden")) {
        closeGuideModal(true);
      }
    });
  }

  // Botón discreto "Apagar" servidor local en el pie de página
  const shutdownBtn = document.getElementById("btn-shutdown");
  if (shutdownBtn) {
    shutdownBtn.addEventListener("click", async () => {
      if (!window.confirm("¿Apagar el servidor local de Paper Today?")) return;
      shutdownBtn.disabled = true;
      try {
        await fetch("/api/shutdown", { method: "POST" });
        const mainEl = document.querySelector("main.main-content");
        if (mainEl) {
          mainEl.innerHTML =
            '<div class="empty-state"><h2>Paper Today se apagó correctamente</h2><p>Ya podés cerrar esta pestaña del navegador. Para volver a usarlo, abrí <code>iniciar.bat</code>.</p></div>';
        }
      } catch {
        shutdownBtn.disabled = false;
        showToast("No se pudo enviar la señal de apagado.", "err");
      }
    });
  }

  // Buscadores en vivo de autores y revistas en OpenAlex (/config y /network)
  document.querySelectorAll(".search-box").forEach((form) => {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const url = form.dataset.searchUrl;
      const targetId = form.dataset.target;
      const target = document.getElementById(targetId);
      const qInput = form.querySelector("input[name='q']");
      if (!url || !target || !qInput) return;

      const q = qInput.value.trim();
      if (q.length < 2) {
        target.innerHTML = '<p class="small muted">Escribí al menos 2 caracteres.</p>';
        return;
      }
      target.innerHTML = '<p class="small muted">Buscando en OpenAlex…</p>';
      try {
        const resp = await fetch(`${url}?q=${encodeURIComponent(q)}`);
        target.innerHTML = await resp.text();
      } catch {
        target.innerHTML = '<div class="alert alert-err small">Error consultando OpenAlex.</div>';
      }
    });
  });
})();
