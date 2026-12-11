/* ==========================================================================
   Orquestador Políglota Multi-Agente — Lógica Cliente (5 Motores + QoL)
   ========================================================================== */

(() => {
  "use strict";

  const state = {
    activeRunId: null,
    activeRunData: null,
    pollTimer: null,
    detectTimer: null,
    currentFilename: "script_manual.sql",
    detectedLanguage: "",
    detectedCategory: "",
    diffMode: "split", // "split" | "unified"
    diffOnlyChanges: false,
    lastCopyMsg: "",
  };

  // --- Referencias DOM ---
  const form = document.getElementById("pipeline-form");
  const sqlEditor = document.getElementById("sql-editor");
  const sqlEditorError = document.getElementById("sql-editor-error");
  const editorStatsEl = document.getElementById("editor-stats");
  const liveLangBadge = document.getElementById("live-lang-badge");
  const registrosInput = document.getElementById("registros-input");
  const registrosError = document.getElementById("registros-error");
  const volumeGroup = document.getElementById("volume-group");
  const fileInput = document.getElementById("sql-file-input");
  const exampleSelect = document.getElementById("example-select");
  const btnRefreshExamples = document.getElementById("btn-refresh-examples");
  const btnClearSql = document.getElementById("btn-clear-sql");
  const currentFilenameEl = document.getElementById("current-filename");
  const btnRunFull = document.getElementById("btn-run-full");
  const btnRunLabel = document.getElementById("btn-run-label");

  const phaseOptions = Array.from(document.querySelectorAll(".phase-option"));
  const phaseCheckboxes = Array.from(document.querySelectorAll('.phase-option input[name="fases"]'));
  const presetButtons = Array.from(document.querySelectorAll(".btn-preset"));
  const nosqlSqlTargetBox = document.getElementById("nosql-sql-target");
  const destinoSqlSelect = document.getElementById("destino-sql-select");

  const statusBadge = document.getElementById("run-status-badge");
  const activeAgentLabel = document.getElementById("active-agent-label");
  const progressPctLabel = document.getElementById("progress-pct-label");
  const progressBar = document.getElementById("pipeline-progress");
  const globalErrorBox = document.getElementById("global-error-box");
  const exportActions = document.getElementById("export-actions");
  const btnDownloadSql = document.getElementById("btn-download-sql");
  const btnExportAudit = document.getElementById("btn-export-audit");
  const activeRunLabel = document.getElementById("active-run-label");

  const consoleOutput = document.getElementById("console-output");
  const dialectAuditEl = document.getElementById("dialect-audit-content");
  const schemaAuditEl = document.getElementById("schema-audit-content");
  const diffSummaryEl = document.getElementById("diff-summary");
  const diffTableContainer = document.getElementById("diff-table-container");
  const sqlCorrectedRaw = document.getElementById("sql-corrected-raw");
  const btnDiffSplit = document.getElementById("btn-diff-split");
  const btnDiffUnified = document.getElementById("btn-diff-unified");
  const chkDiffOnlyChanges = document.getElementById("chk-diff-only-changes");

  const sqlCountsEl = document.getElementById("sql-counts-content");
  const sqlQueriesEl = document.getElementById("sql-queries-content");
  const mongoEl = document.getElementById("mongo-content");
  const cassandraEl = document.getElementById("cassandra-content");
  const neo4jEl = document.getElementById("neo4j-content");

  const historyList = document.getElementById("history-list");
  const historyCount = document.getElementById("history-count");
  const btnRefreshHealth = document.getElementById("btn-refresh-health");
  const btnThemeToggle = document.getElementById("btn-theme-toggle");
  const toastRegion = document.getElementById("toast-region");
  const srAnnouncer = document.getElementById("sr-announcer");

  // --- Utilidades ---
  function getCsrfToken() {
    const input = form.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : "";
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function setFilename(name) {
    state.currentFilename = name || "script_manual.sql";
    currentFilenameEl.textContent = state.currentFilename;
  }

  function showGlobalError(message) {
    if (!message) {
      globalErrorBox.hidden = true;
      globalErrorBox.textContent = "";
      return;
    }
    globalErrorBox.hidden = false;
    globalErrorBox.textContent = message;
  }

  // --- Notificaciones Toast Accesibles (Modern Web Guidance) ---
  function announceSR(message) {
    if (typeof document.ariaNotify === "function") {
      try {
        document.ariaNotify(message);
        return;
      } catch {}
    }
    if (srAnnouncer) {
      srAnnouncer.textContent = "";
      requestAnimationFrame(() => {
        srAnnouncer.textContent = message;
      });
    }
  }

  function showToast(message, variant = "info", durationMs = 3600) {
    if (!toastRegion) return;
    const item = document.createElement("div");
    item.className = "toast-item";
    item.dataset.variant = variant;

    const textSpan = document.createElement("span");
    textSpan.textContent = message;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.setAttribute("aria-label", "Cerrar notificación");
    closeBtn.textContent = "×";

    item.append(textSpan, closeBtn);
    toastRegion.append(item);
    announceSR(message);

    let timer = null;
    const removeToast = () => {
      clearTimeout(timer);
      item.remove();
    };
    const scheduleRemove = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!item.contains(document.activeElement)) removeToast();
      }, durationMs);
    };

    closeBtn.addEventListener("click", removeToast);
    item.addEventListener("focusin", () => clearTimeout(timer));
    item.addEventListener("focusout", scheduleRemove);
    item.addEventListener("pointerenter", () => clearTimeout(timer));
    item.addEventListener("pointerleave", scheduleRemove);
    scheduleRemove();
  }

  // --- Toggle de Tema Claro / Oscuro (Two-State per dark-mode-toggle guide) ---
  const colorSchemeMeta = document.querySelector('meta[name="color-scheme"]');

  function getSystemScheme() {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function getStoredScheme() {
    try {
      const val = localStorage.getItem("color-scheme");
      return val === "light" || val === "dark" ? val : null;
    } catch {
      return null;
    }
  }

  function applySchemeMeta(schemeOrNull) {
    if (colorSchemeMeta) {
      colorSchemeMeta.content = schemeOrNull ?? "light dark";
    }
  }

  if (btnThemeToggle) {
    btnThemeToggle.addEventListener("click", () => {
      const currentRendered = getStoredScheme() ?? getSystemScheme();
      const target = currentRendered === "dark" ? "light" : "dark";
      const system = getSystemScheme();
      try {
        if (target === system) {
          localStorage.removeItem("color-scheme");
          applySchemeMeta(null);
        } else {
          localStorage.setItem("color-scheme", target);
          applySchemeMeta(target);
        }
      } catch {
        applySchemeMeta(target);
      }
    });

    window.addEventListener("storage", (event) => {
      if (event.key === "color-scheme") {
        applySchemeMeta(getStoredScheme());
      }
    });
  }

  // --- Selector de Fases Pre-Ejecución (Fase 1 siempre obligatoria) ---
  function getPhaseCheckbox(phaseNum) {
    return phaseCheckboxes.find((cb) => Number(cb.value) === phaseNum);
  }

  function getSelectedPhases() {
    const selected = [1];
    phaseCheckboxes.forEach((cb) => {
      const num = Number(cb.value);
      if (num !== 1 && cb.checked) selected.push(num);
    });
    return selected.sort((a, b) => a - b);
  }

  function updateRunButtonSummary() {
    const phases = getSelectedPhases();
    const hasPhase3 = phases.includes(3);
    if (volumeGroup) volumeGroup.classList.toggle("is-dimmed", !hasPhase3);
    if (phases.length === 1) {
      btnRunLabel.textContent = "Ejecutar Pipeline (Solo Fase 1)";
    } else if (phases.length === 6) {
      btnRunLabel.textContent = "Ejecutar Pipeline Completo (6 fases)";
    } else {
      btnRunLabel.textContent = `Ejecutar Pipeline (${phases.length} fases)`;
    }
  }

  // Dependencias inteligentes entre fases al marcar/desmarcar
  phaseCheckboxes.forEach((cb) => {
    const num = Number(cb.value);
    if (num === 1) return;
    cb.addEventListener("change", () => {
      const cb2 = getPhaseCheckbox(2);
      if (cb.checked) {
        if ((num === 3 || num === 4 || num === 5 || num === 6) && cb2) {
          cb2.checked = true;
        }
      } else if (num === 2) {
        [3, 4, 5, 6].forEach((dep) => {
          const depCb = getPhaseCheckbox(dep);
          if (depCb) depCb.checked = false;
        });
      }
      updateRunButtonSummary();
    });
  });

  presetButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = btn.dataset.preset;
      const targetSet =
        preset === "fix-only"
          ? new Set([1])
          : preset === "origin-only"
            ? new Set([1, 2, 3])
            : new Set([1, 2, 3, 4, 5, 6]);
      phaseCheckboxes.forEach((cb) => {
        const num = Number(cb.value);
        if (num !== 1) cb.checked = targetSet.has(num);
      });
      updateRunButtonSummary();
    });
  });

  // --- Estadísticas del Editor + Detección Preliminar en Vivo ---
  function updateEditorStats() {
    const val = sqlEditor.value;
    const lines = val ? val.split(/\r?\n/).length : 0;
    editorStatsEl.textContent = `${lines} ${lines === 1 ? "línea" : "líneas"} · ${val.length} car.`;
  }

  function updateLiveLanguageBadge(lenguaje, categoria, puntos = null) {
    state.detectedLanguage = lenguaje || "";
    state.detectedCategory = categoria || "";
    if (!lenguaje) {
      liveLangBadge.className = "lang-pill lang-unknown";
      liveLangBadge.textContent = "Sin detectar";
      if (nosqlSqlTargetBox) nosqlSqlTargetBox.hidden = true;
      return;
    }
    const isSql = categoria === "sql";
    liveLangBadge.className = `lang-pill ${isSql ? "lang-sql" : "lang-nosql"}`;
    const ptsText = puntos !== null ? ` · ${puntos} pts` : "";
    liveLangBadge.textContent = `${lenguaje.toUpperCase()} (${isSql ? "SQL" : "NoSQL"}${ptsText})`;
    if (nosqlSqlTargetBox) {
      nosqlSqlTargetBox.hidden = isSql;
    }
  }

  async function detectLanguageLive() {
    const codigo = sqlEditor.value.trim();
    if (!codigo) {
      updateLiveLanguageBadge("", "");
      return;
    }
    try {
      const resp = await fetch("/api/detect/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({ codigo }),
      });
      if (!resp.ok) return;
      const data = await resp.json();
      const lang = data.lenguaje || "";
      const pts = data.detalles?.puntajes?.[lang] ?? null;
      updateLiveLanguageBadge(lang, data.categoria || "", pts);
    } catch {
      // Silencioso en previsualización en vivo
    }
  }

  function scheduleLiveDetect() {
    updateEditorStats();
    clearTimeout(state.detectTimer);
    state.detectTimer = setTimeout(detectLanguageLive, 380);
  }

  sqlEditor.addEventListener("input", scheduleLiveDetect);

  // Atajo de teclado QoL: Ctrl+Enter / Cmd+Enter lanza el pipeline
  sqlEditor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      if (!btnRunFull.disabled) form.requestSubmit();
    }
  });

  // --- Validación tras interacción ---
  function validateSql() {
    const ok = sqlEditor.value.trim().length > 0;
    sqlEditorError.textContent = ok ? "" : "Debes cargar o pegar un script antes de ejecutar.";
    sqlEditor.setAttribute("aria-invalid", ok ? "false" : "true");
    return ok;
  }

  function validateRegistros() {
    const val = Number(registrosInput.value);
    const min = Number(registrosInput.min || 1);
    const max = Number(registrosInput.max || 50);
    const ok = Number.isInteger(val) && val >= min && val <= max;
    registrosError.textContent = ok
      ? ""
      : `Ingresa un entero entre ${min} y ${max} registros.`;
    registrosInput.setAttribute("aria-invalid", ok ? "false" : "true");
    return ok;
  }

  sqlEditor.addEventListener("blur", validateSql);
  registrosInput.addEventListener("blur", validateRegistros);
  registrosInput.addEventListener("input", () => {
    if (registrosError.textContent) validateRegistros();
  });

  // --- Tabs Accesibles (Modern Web Guidance) ---
  const tablist = document.querySelector("#audit-tabs [role='tablist']");
  const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('#audit-tabs [role="tabpanel"]'));

  function selectTab(selectedTab, moveFocus = false) {
    tabs.forEach((tab, idx) => {
      const isSelected = tab === selectedTab;
      tab.setAttribute("aria-selected", String(isSelected));
      tab.tabIndex = isSelected ? 0 : -1;
      const panel = panels[idx];
      if (isSelected) {
        panel.removeAttribute("hidden");
        panel.tabIndex = 0;
      } else {
        panel.hidden = "until-found";
        panel.removeAttribute("tabindex");
      }
    });
    selectedTab.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (moveFocus) selectedTab.focus();
  }

  tabs.forEach((tab, idx) => {
    tab.addEventListener("click", () => selectTab(tab));
    tab.addEventListener("keydown", (event) => {
      let targetIdx = null;
      if (event.key === "ArrowRight") targetIdx = (idx + 1) % tabs.length;
      else if (event.key === "ArrowLeft") targetIdx = (idx - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") targetIdx = 0;
      else if (event.key === "End") targetIdx = tabs.length - 1;
      if (targetIdx !== null) {
        event.preventDefault();
        selectTab(tabs[targetIdx], true);
      }
    });
    panels[idx].addEventListener("beforematch", () => selectTab(tab));
  });

  if (!CSS.supports("animation-timeline", "scroll()") && tablist.firstElementChild) {
    const first = tablist.firstElementChild;
    const last = tablist.lastElementChild;
    const tabObserver = new IntersectionObserver(
      (entries) => {
        for (const { target, intersectionRatio } of entries) {
          tablist.classList.toggle(
            target === first ? "more-start" : "more-end",
            intersectionRatio < 1
          );
        }
      },
      { root: tablist, threshold: 1, rootMargin: "1px" }
    );
    tabObserver.observe(first);
    tabObserver.observe(last);
  }

  // --- Botones de Copiado con Invoker Commands + Fallback ---
  const copyTimers = new WeakMap();

  function reportCopy(button, ok) {
    const tip = button.nextElementSibling;
    clearTimeout(copyTimers.get(button));
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    let msg = ok ? "Copiado" : "Error al copiar";
    if (msg === state.lastCopyMsg) msg += "\u00A0";
    state.lastCopyMsg = msg;
    if (tip) tip.textContent = "";
    void button.offsetWidth;
    button.setAttribute(ok ? "data-copied" : "data-failed", "");
    requestAnimationFrame(() => {
      if (tip) tip.textContent = msg;
    });
    copyTimers.set(
      button,
      setTimeout(() => {
        button.removeAttribute("data-copied");
        button.removeAttribute("data-failed");
        if (tip) tip.textContent = "";
      }, 2000)
    );
  }

  async function executeCopy(button, target) {
    const text = target.matches("input, textarea") ? target.value : target.innerText.trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      reportCopy(button, true);
    } catch {
      reportCopy(button, false);
    }
  }

  document.addEventListener(
    "command",
    (event) => {
      if (event.command && event.command.startsWith("--copy")) {
        executeCopy(event.source, event.target);
      }
    },
    true
  );

  if (!("CommandEvent" in window)) {
    document.addEventListener("click", (event) => {
      if (event.defaultPrevented) return;
      const button = event.target.closest('button[command^="--copy"]');
      if (!button) return;
      const target = document.getElementById(button.getAttribute("commandfor"));
      if (target) executeCopy(button, target);
    });
  }

  // --- Tooltips Accesibles en Hover y Foco (Popover API + WCAG 1.4.13) ---
  const tooltipEl = document.getElementById("ui-tooltip");
  const tooltipInner = tooltipEl ? tooltipEl.querySelector(".ui-tooltip-inner") : null;
  const supportsPopover = tooltipEl && Object.hasOwn(HTMLElement.prototype, "popover");

  if (supportsPopover && tooltipEl.popover !== "hint") {
    tooltipEl.setAttribute("popover", "manual");
  }

  let activeTooltipTrigger = null;
  let tooltipShowTimer = null;
  let tooltipHideTimer = null;
  let tooltipVisible = false;

  function isTooltipOpen() {
    if (!tooltipEl) return false;
    return supportsPopover ? tooltipEl.matches(":popover-open") : tooltipEl.classList.contains(":popover-open");
  }

  function positionTooltip(trigger) {
    if (!tooltipEl || !trigger) return;
    const rect = trigger.getBoundingClientRect();
    const gap = 10;
    const margin = 8;
    const tipRect = tooltipEl.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;

    let placement = "top";
    let top = rect.top - tipRect.height - gap;
    if (top < margin && rect.bottom + gap + tipRect.height <= vh - margin) {
      placement = "bottom";
      top = rect.bottom + gap;
    } else if (top < margin) {
      placement = rect.bottom < vh / 2 ? "bottom" : "top";
      top = Math.max(margin, Math.min(vh - tipRect.height - margin, rect.bottom + gap));
    }

    const triggerCenterX = rect.left + rect.width / 2;
    let left = triggerCenterX - tipRect.width / 2;
    left = Math.max(margin, Math.min(vw - tipRect.width - margin, left));
    const arrowX = Math.max(14, Math.min(tipRect.width - 14, triggerCenterX - left));

    tooltipEl.dataset.placement = placement;
    tooltipEl.style.left = `${Math.round(left)}px`;
    tooltipEl.style.top = `${Math.round(top)}px`;
    tooltipEl.style.setProperty("--arrow-x", `${Math.round(arrowX)}px`);
  }

  function openTooltip(trigger) {
    if (!tooltipEl || !tooltipInner || !trigger) return;
    const text = (trigger.getAttribute("data-tooltip") || "").trim();
    if (!text) return;

    clearTimeout(tooltipHideTimer);
    activeTooltipTrigger = trigger;
    tooltipInner.textContent = text;

    if (supportsPopover) {
      try {
        if (!tooltipEl.matches(":popover-open")) tooltipEl.showPopover();
      } catch {
        tooltipEl.classList.add(":popover-open");
      }
    } else {
      tooltipEl.classList.add(":popover-open");
    }

    tooltipVisible = true;
    positionTooltip(trigger);
    trigger.setAttribute("aria-describedby", "ui-tooltip");
  }

  function closeTooltip(immediate = false) {
    clearTimeout(tooltipShowTimer);
    clearTimeout(tooltipHideTimer);
    const hideNow = () => {
      if (activeTooltipTrigger && activeTooltipTrigger.getAttribute("aria-describedby") === "ui-tooltip") {
        activeTooltipTrigger.removeAttribute("aria-describedby");
      }
      activeTooltipTrigger = null;
      tooltipVisible = false;
      if (!tooltipEl) return;
      if (supportsPopover) {
        try {
          if (tooltipEl.matches(":popover-open")) tooltipEl.hidePopover();
        } catch {
          tooltipEl.classList.remove(":popover-open");
        }
      } else {
        tooltipEl.classList.remove(":popover-open");
      }
    };
    if (immediate) hideNow();
    else tooltipHideTimer = setTimeout(hideNow, 130);
  }

  function scheduleTooltipOpen(trigger, immediate = false) {
    clearTimeout(tooltipHideTimer);
    clearTimeout(tooltipShowTimer);
    const delay = immediate || tooltipVisible ? 0 : 220;
    if (delay === 0) openTooltip(trigger);
    else tooltipShowTimer = setTimeout(() => openTooltip(trigger), delay);
  }

  if (tooltipEl) {
    document.addEventListener(
      "pointerover",
      (event) => {
        if (event.pointerType === "touch") return;
        if (event.target === tooltipEl || tooltipEl.contains(event.target)) {
          clearTimeout(tooltipHideTimer);
          return;
        }
        const trigger = event.target.closest?.("[data-tooltip]");
        if (trigger && trigger !== activeTooltipTrigger) {
          scheduleTooltipOpen(trigger);
        }
      },
      true
    );

    document.addEventListener(
      "pointerout",
      (event) => {
        if (event.pointerType === "touch") return;
        const leavingTrigger = event.target.closest?.("[data-tooltip]");
        const entering = event.relatedTarget;
        if (leavingTrigger && leavingTrigger === activeTooltipTrigger) {
          if (entering && (entering === tooltipEl || tooltipEl.contains(entering) || leavingTrigger.contains(entering))) {
            return;
          }
          closeTooltip(false);
        }
      },
      true
    );

    tooltipEl.addEventListener("pointerenter", () => clearTimeout(tooltipHideTimer));
    tooltipEl.addEventListener("pointerleave", () => closeTooltip(false));

    document.addEventListener("focusin", (event) => {
      const trigger = event.target.closest?.("[data-tooltip]");
      if (trigger && trigger.matches(":focus-visible")) {
        scheduleTooltipOpen(trigger, true);
      }
    });

    document.addEventListener("focusout", (event) => {
      if (activeTooltipTrigger && event.target.closest?.("[data-tooltip]") === activeTooltipTrigger) {
        closeTooltip(true);
      }
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && isTooltipOpen()) closeTooltip(true);
    });

    window.addEventListener(
      "scroll",
      () => {
        if (isTooltipOpen()) closeTooltip(true);
      },
      { passive: true, capture: true }
    );

    window.addEventListener("resize", () => {
      if (isTooltipOpen() && activeTooltipTrigger) positionTooltip(activeTooltipTrigger);
    });
  }

  // --- Healthcheck de los 5 contenedores Docker + Gemini ---
  async function refreshHealth(notify = false) {
    btnRefreshHealth.disabled = true;
    try {
      const resp = await fetch("/api/health/");
      const data = await resp.json();
      const servicios = data.servicios || {};
      let okCount = 0;
      const total = Object.keys(servicios).length;
      Object.entries(servicios).forEach(([key, info]) => {
        const pill = document.querySelector(`.health-pill[data-service="${key}"]`);
        if (!pill) return;
        const isOk = Boolean(info.ok);
        if (isOk) okCount += 1;
        pill.setAttribute("data-ok", String(isOk));
        const detail = pill.querySelector(".health-detail");
        if (detail) detail.textContent = info.detalle || (isOk ? "Activo" : "Sin conexión");
      });
      if (notify) {
        showToast(
          `Verificación completada: ${okCount}/${total} servicios activos.`,
          okCount === total ? "ok" : "err"
        );
      }
    } catch (err) {
      console.error("Error consultando health:", err);
    } finally {
      btnRefreshHealth.disabled = false;
    }
  }

  btnRefreshHealth.addEventListener("click", () => refreshHealth(true));

  // --- Carga de archivo local, drag & drop y ejemplos_sql/ ---
  fileInput.addEventListener("change", async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    sqlEditor.value = await file.text();
    setFilename(file.name);
    validateSql();
    updateEditorStats();
    await detectLanguageLive();
    showToast(`Archivo cargado: ${file.name}`, "ok");
  });

  sqlEditor.addEventListener("dragover", (event) => {
    event.preventDefault();
    sqlEditor.classList.add("drag-over");
  });

  sqlEditor.addEventListener("dragleave", () => sqlEditor.classList.remove("drag-over"));

  sqlEditor.addEventListener("drop", async (event) => {
    event.preventDefault();
    sqlEditor.classList.remove("drag-over");
    const file = event.dataTransfer?.files?.[0];
    if (!file) return;
    sqlEditor.value = await file.text();
    setFilename(file.name);
    validateSql();
    updateEditorStats();
    await detectLanguageLive();
    showToast(`Archivo soltado en el editor: ${file.name}`, "ok");
  });

  async function refreshExamples(notify = false) {
    try {
      const resp = await fetch("/api/examples/");
      const data = await resp.json();
      const ejemplos = data.ejemplos || [];
      exampleSelect.innerHTML = `<option value="">ejemplos_sql/ (${ejemplos.length})</option>`;
      ejemplos.forEach((ej) => {
        const opt = document.createElement("option");
        opt.value = ej.nombre;
        opt.textContent = ej.nombre;
        exampleSelect.appendChild(opt);
      });
      if (notify) showToast(`Detectados ${ejemplos.length} script(s) en ejemplos_sql/.`);
    } catch (err) {
      console.error("Error cargando lista de ejemplos:", err);
    }
  }

  btnRefreshExamples.addEventListener("click", () => refreshExamples(true));

  exampleSelect.addEventListener("change", async () => {
    const filename = exampleSelect.value;
    if (!filename) return;
    try {
      const resp = await fetch(`/api/examples/${encodeURIComponent(filename)}/`);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "No se pudo leer el archivo.");
      sqlEditor.value = data.contenido;
      setFilename(data.nombre);
      validateSql();
      updateEditorStats();
      await detectLanguageLive();
      showToast(`Script cargado desde ejemplos_sql/: ${data.nombre}`, "ok");
    } catch (err) {
      showGlobalError(err.message);
    }
  });

  btnClearSql.addEventListener("click", () => {
    sqlEditor.value = "";
    exampleSelect.value = "";
    setFilename("script_manual.sql");
    sqlEditorError.textContent = "";
    showGlobalError("");
    updateEditorStats();
    updateLiveLanguageBadge("", "");
  });

  // --- Controles QoL del Diff (Lado a lado / Unificado + Solo cambios) ---
  function setDiffMode(mode) {
    state.diffMode = mode;
    if (btnDiffSplit) btnDiffSplit.setAttribute("aria-pressed", String(mode === "split"));
    if (btnDiffUnified) btnDiffUnified.setAttribute("aria-pressed", String(mode === "unified"));
    if (state.activeRunData) renderDiff(state.activeRunData);
  }

  if (btnDiffSplit) btnDiffSplit.addEventListener("click", () => setDiffMode("split"));
  if (btnDiffUnified) btnDiffUnified.addEventListener("click", () => setDiffMode("unified"));
  if (chkDiffOnlyChanges) {
    chkDiffOnlyChanges.addEventListener("change", () => {
      state.diffOnlyChanges = chkDiffOnlyChanges.checked;
      if (state.activeRunData) renderDiff(state.activeRunData);
    });
  }

  // --- Renderizado de Tablas y Resultados ---
  function renderRowsTable(rows, caption = "") {
    if (!Array.isArray(rows) || rows.length === 0) {
      return '<p class="empty-state">La consulta no devolvió filas.</p>';
    }
    const cols = Array.from(
      rows.reduce((set, r) => {
        if (r && typeof r === "object") Object.keys(r).forEach((k) => set.add(k));
        return set;
      }, new Set())
    );
    if (cols.length === 0) {
      return `<pre class="code-block">${escapeHtml(JSON.stringify(rows, null, 2))}</pre>`;
    }

    const head = cols.map((c) => `<th scope="col">${escapeHtml(c)}</th>`).join("");
    const body = rows
      .map((row) => {
        const cells = cols
          .map((c, idx) => {
            const v = row[c];
            const txt = typeof v === "object" && v !== null ? JSON.stringify(v) : String(v ?? "NULL");
            if (idx === 0) return `<th scope="row">${escapeHtml(txt)}</th>`;
            return `<td data-label="${escapeHtml(c)}">${escapeHtml(txt)}</td>`;
          })
          .join("");
        return `<tr>${cells}</tr>`;
      })
      .join("");

    return `
      <div tabindex="0" role="region" aria-label="${escapeHtml(caption || "Resultados de consulta")}" class="table-wrapper">
        <table class="data-table">
          ${caption ? `<caption>${escapeHtml(caption)}</caption>` : ""}
          <thead><tr>${head}</tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    `;
  }

  function renderDialectAudit(detalles) {
    const lang = detalles?.lenguaje || detalles?.dialecto;
    if (!detalles || !lang) {
      dialectAuditEl.innerHTML =
        '<p class="empty-state">Ejecuta el pipeline para inspeccionar los patrones ponderados y puntajes de los 5 motores.</p>';
      return;
    }

    const puntajes = detalles.puntajes || {
      mysql: detalles.puntos_mysql ?? 0,
      postgres: detalles.puntos_postgres ?? 0,
      mongodb: detalles.puntos_mongodb ?? 0,
      cassandra: detalles.puntos_cassandra ?? 0,
      neo4j: detalles.puntos_neo4j ?? 0,
    };
    const hallazgos = detalles.hallazgos || {
      mysql: detalles.hallazgos_mysql || [],
      postgres: detalles.hallazgos_postgres || [],
      mongodb: detalles.hallazgos_mongodb || [],
      cassandra: detalles.hallazgos_cassandra || [],
      neo4j: detalles.hallazgos_neo4j || [],
    };

    const motores = [
      ["mysql", "MySQL"],
      ["postgres", "PostgreSQL"],
      ["mongodb", "MongoDB"],
      ["cassandra", "Cassandra"],
      ["neo4j", "Neo4j"],
    ];

    const scoreCards = motores
      .map(
        ([k, label]) => `
        <div class="score-card ${k === lang ? "is-winner" : ""}">
          <span>${label}</span>
          <strong class="tabular-num">${escapeHtml(puntajes[k] ?? 0)} pts</strong>
        </div>
      `
      )
      .join("");

    const findingsHtml = motores
      .filter(([k]) => (hallazgos[k] || []).length > 0)
      .map(
        ([k, label]) => `
        <p style="margin:0.35rem 0"><strong>${label}:</strong> ${(hallazgos[k] || [])
          .map((it) => `<code>${escapeHtml(it.patron)} (+${escapeHtml(it.peso)})</code>`)
          .join(" ")}</p>
      `
      )
      .join("");

    const cat = (detalles.categoria || (lang === "mysql" || lang === "postgres" ? "sql" : "nosql")).toUpperCase();

    dialectAuditEl.innerHTML = `
      <div class="kpi-row">
        <span class="kpi-chip">Lenguaje detectado: <strong>${escapeHtml(lang.toUpperCase())}</strong></span>
        <span class="kpi-chip">Categoría: <strong>${escapeHtml(cat)}</strong></span>
      </div>
      <div class="score-bars">${scoreCards}</div>
      ${findingsHtml || '<p class="muted-text">Sin patrones específicos; validado como SQL estándar.</p>'}
    `;
  }

  function renderSchemaAudit(esquema) {
    if (!esquema || !esquema.tablas || Object.keys(esquema.tablas).length === 0) {
      schemaAuditEl.innerHTML =
        '<p class="empty-state">Selecciona y ejecuta la Fase 2 para auditar tablas/colecciones/etiquetas, PKs, FKs y orden topológico.</p>';
      return;
    }
    const tablasRows = Object.entries(esquema.tablas).map(([nombre, meta]) => ({
      Entidad: nombre,
      "Campos / Columnas": (meta.columnas || []).map((c) => `${c.nombre} (${c.tipo})`).join(", "),
      PK: (meta.pk || []).join(", ") || "—",
      Unique: (meta.unique || []).join(", ") || "—",
    }));

    const fkRows = (esquema.relaciones || []).map((r) => ({
      Origen: `${r.desde_tabla}.${r.desde_columna}`,
      Referencia: `${r.hacia_tabla}.${r.hacia_columna}`,
    }));

    const rutinas = (esquema.procedimientos || [])
      .map((p) => `<code>${escapeHtml(p.tipo)}: ${escapeHtml(p.nombre)}</code>`)
      .join(" ");

    const vistas = (esquema.vistas || [])
      .map((v) => `<code>${escapeHtml(v)}</code>`)
      .join(" ");

    const orden = (esquema.orden_topologico || []).map((t) => `<code>${escapeHtml(t)}</code>`).join(" &rarr; ");

    schemaAuditEl.innerHTML = `
      <div class="kpi-row">
        <span class="kpi-chip">Entidades/Tablas: <strong>${Object.keys(esquema.tablas).length}</strong></span>
        <span class="kpi-chip">Relaciones/FKs: <strong>${fkRows.length}</strong></span>
        <span class="kpi-chip">Rutinas: <strong>${(esquema.procedimientos || []).length}</strong></span>
      </div>
      <p><strong>Orden de carga:</strong> ${orden || "—"}</p>
      ${rutinas ? `<p><strong>Rutinas almacenadas:</strong> ${rutinas}</p>` : ""}
      ${vistas ? `<p><strong>Vistas (excluidas de INSERT):</strong> ${vistas}</p>` : ""}
      ${renderRowsTable(tablasRows, "Entidades y claves verificadas")}
      ${fkRows.length ? `<div style="margin-top:0.75rem">${renderRowsTable(fkRows, "Relaciones verificadas")}</div>` : ""}
    `;
  }

  function renderDiff(run) {
    const corr = run.correccion_auditoria || {};
    const diff = corr.diff || null;
    sqlCorrectedRaw.textContent = run.sql_corregido || "";

    if (!diff || !Array.isArray(diff.filas)) {
      diffSummaryEl.innerHTML = "";
      diffTableContainer.innerHTML =
        '<p class="empty-state">Ejecuta el pipeline para visualizar el diff y el script validado.</p>';
      return;
    }

    const errores = (corr.errores_detectados || [])
      .map((e) => `<li><code>${escapeHtml(e)}</code></li>`)
      .join("");
    const reglasLocales = (corr.correcciones_deterministas || [])
      .map((c) => `<li>${escapeHtml(c)}</li>`)
      .join("");
    const modoCorreccion = !corr.hubo_errores
      ? "Sin errores (válido en Docker)"
      : corr.resuelto_determinista
        ? "Nivel 1: Determinista (0 llamadas IA)"
        : `Nivel 2: Gemini (${String(corr.categoria_error || "general").toUpperCase()})`;

    diffSummaryEl.innerHTML = `
      <div class="kpi-row">
        <span class="kpi-chip">Resolución: <strong>${escapeHtml(modoCorreccion)}</strong></span>
        <span class="kpi-chip">Intentos IA: <strong class="tabular-num">${escapeHtml(corr.intentos ?? 0)}</strong></span>
        <span class="kpi-chip">Líneas modificadas: <strong class="tabular-num">${escapeHtml(diff.lineas_modificadas ?? 0)}</strong></span>
      </div>
      ${reglasLocales ? `<details class="raw-details" open><summary>Correcciones deterministas previas (${corr.correcciones_deterministas.length})</summary><ul>${reglasLocales}</ul></details>` : ""}
      ${errores ? `<details class="raw-details"><summary>Errores detectados durante la validación (${corr.errores_detectados.length})</summary><ul>${errores}</ul></details>` : ""}
    `;

    if (state.diffMode === "unified") {
      const unifiedText = diff.unified || "(Sin diferencias: el script original ya era completamente válido)";
      diffTableContainer.innerHTML = `<pre class="code-block" tabindex="0">${escapeHtml(unifiedText)}</pre>`;
      return;
    }

    const filasFiltradas = state.diffOnlyChanges
      ? diff.filas.filter((f) => f.tipo !== "equal")
      : diff.filas;

    if (!filasFiltradas.length) {
      diffTableContainer.innerHTML =
        '<p class="empty-state">No hubo líneas modificadas entre el script original y el validado.</p>';
      return;
    }

    const rowsHtml = filasFiltradas
      .map(
        (f) => `
        <tr class="diff-row-${escapeHtml(f.tipo)}">
          <td class="line-num">${f.orig_num ?? ""}</td>
          <td class="line-code">${escapeHtml(f.orig_txt)}</td>
          <td class="line-num">${f.corr_num ?? ""}</td>
          <td class="line-code">${escapeHtml(f.corr_txt)}</td>
        </tr>
      `
      )
      .join("");

    diffTableContainer.innerHTML = `
      <div tabindex="0" role="region" aria-label="Comparación lado a lado del script original frente al corregido" class="diff-scroll-box">
        <table class="diff-table">
          <thead>
            <tr>
              <th class="col-num">#</th>
              <th>Script Original</th>
              <th class="col-num">#</th>
              <th>Script Corregido y Verificado en Docker</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    `;
  }

  function renderSqlPhase(run) {
    const conteos = run.conteos_sql || {};
    const entries = Object.entries(conteos);
    if (!entries.length) {
      sqlCountsEl.innerHTML =
        '<p class="empty-state">Selecciona la Fase 3 para poblar el motor y verificar integridad referencial.</p>';
    } else {
      sqlCountsEl.innerHTML = `
        <div class="kpi-row">
          ${entries
            .map(
              ([tabla, cnt]) =>
                `<span class="kpi-chip"><code>${escapeHtml(tabla)}</code>: <strong class="tabular-num">${escapeHtml(cnt)} reg.</strong></span>`
            )
            .join("")}
        </div>
      `;
    }

    const queries = run.resultados_sql || [];
    if (!queries.length) {
      sqlQueriesEl.innerHTML =
        '<p class="empty-state">Los resultados aparecerán aquí al finalizar la Fase 3.</p>';
      return;
    }

    sqlQueriesEl.innerHTML = queries
      .map(
        (q, idx) => `
        <div class="query-card" style="margin-bottom:0.75rem">
          <span class="query-label">Consulta #${idx + 1}</span>
          <pre class="code-block">${escapeHtml(q.consulta)}</pre>
          ${
            q.error
              ? `<div class="alert-box alert-error">${escapeHtml(q.error)}</div>`
              : renderRowsTable(q.filas, `Resultado en ${String(run.dialecto || "Motor").toUpperCase()}`)
          }
        </div>
      `
      )
      .join("");
  }

  function renderFullScriptSubpanel({ motor, ext, heading, elementId, scriptText }) {
    const cleanScript = String(scriptText || "").trim();
    if (!cleanScript) {
      return "";
    }
    const downloadBtn = state.activeRunId
      ? `<a class="btn btn-outline btn-sm" href="/runs/${state.activeRunId}/download-target/${encodeURIComponent(motor)}/" download data-tooltip="Descarga el script completo ejecutable en formato ${escapeHtml(ext)}.">Descargar ${escapeHtml(ext)}</a>`
      : "";
    return `
      <div class="subpanel">
        <div class="subpanel-header">
          <h3>${escapeHtml(heading)}</h3>
          <div class="script-toolbar">
            <span class="copy">
              <button type="button" class="btn btn-outline btn-sm copy-button" command="--copy" commandfor="${escapeHtml(elementId)}" data-tooltip="Copia el script completo traducido (${escapeHtml(ext)}) al portapapeles.">Copiar código completo</button>
              <span class="tip" role="status"></span>
            </span>
            ${downloadBtn}
          </div>
        </div>
        <pre id="${escapeHtml(elementId)}" class="code-block code-block-tall" tabindex="0">${escapeHtml(cleanScript)}</pre>
      </div>
    `;
  }

  function renderDmlSubpanel({ items, codeKey, title, commentPrefix }) {
    if (!Array.isArray(items) || items.length === 0) {
      return "";
    }
    const cardsHtml = items
      .map((item, idx) => {
        const origen = item.origen || "(Operación de actualización / eliminación del script origen)";
        const code = item[codeKey] || "";
        let pillHtml = '<span class="dml-pill dml-pill-info">Incluida en script</span>';
        if (item.ok === true) {
          pillHtml = '<span class="dml-pill dml-pill-ok">Ejecutada y verificada en Docker</span>';
        } else if (item.ok === false || item.error) {
          pillHtml = '<span class="dml-pill dml-pill-err">Error al ejecutar</span>';
        }
        return `
          <div class="query-card">
            <div class="query-card-head">
              <span class="query-label">Operación DML #${idx + 1}</span>
              ${pillHtml}
            </div>
            <pre class="code-block" tabindex="0">${escapeHtml(commentPrefix)} Origen:\n${escapeHtml(origen)}\n\n${escapeHtml(commentPrefix)} Traducción:\n${escapeHtml(code)}</pre>
            ${item.nota ? `<p class="dml-card-note">${escapeHtml(item.nota)}</p>` : ""}
            ${item.error ? `<div class="alert-box alert-error">${escapeHtml(item.error)}</div>` : ""}
          </div>
        `;
      })
      .join("");
    return `
      <div class="subpanel">
        <h3>${escapeHtml(title)} (${items.length})</h3>
        <div style="display:flex;flex-direction:column;gap:0.75rem">${cardsHtml}</div>
      </div>
    `;
  }

  function renderMongo(mongo) {
    if (!mongo || !mongo.colecciones) {
      mongoEl.innerHTML =
        '<p class="empty-state">Selecciona la Fase 4 para visualizar la justificación documental, código completo en mongosh, DML, muestras y pipelines equivalentes en MongoDB.</p>';
      return;
    }
    const colsHtml = Object.entries(mongo.colecciones)
      .map(
        ([name, count]) =>
          `<span class="kpi-chip"><code>${escapeHtml(name)}</code>: <strong class="tabular-num">${escapeHtml(count)} docs</strong></span>`
      )
      .join("");
    const dmlList = mongo.operaciones_dml || [];

    const muestrasHtml = Object.entries(mongo.muestras || {})
      .map(
        ([col, docs]) => `
        <details class="raw-details">
          <summary>Muestra real en MongoDB: <code>${escapeHtml(col)}</code> (${docs.length} docs)</summary>
          <pre class="code-block" tabindex="0">${escapeHtml(JSON.stringify(docs, null, 2))}</pre>
        </details>
      `
      )
      .join("");

    const queriesHtml = (mongo.consultas || [])
      .map(
        (q, idx) => `
        <div class="query-card">
          <span class="query-label">Consulta Equivalente MongoDB #${idx + 1}</span>
          <pre class="code-block" tabindex="0">// Origen:\n${escapeHtml(q.sql_original)}\n\n// Pipeline MongoDB:\n${escapeHtml(q.consulta_mongo)}</pre>
          ${
            q.error
              ? `<div class="alert-box alert-error">${escapeHtml(q.error)}</div>`
              : `<pre class="code-block" tabindex="0">${escapeHtml(JSON.stringify(q.resultados, null, 2))}</pre>`
          }
        </div>
      `
      )
      .join("");

    const fullScriptHtml = renderFullScriptSubpanel({
      motor: "mongodb",
      ext: ".js",
      heading: "Código Completo Traducido en MongoDB (mongosh .js)",
      elementId: "mongo-full-script",
      scriptText: mongo.script_completo,
    });
    const dmlHtml = renderDmlSubpanel({
      items: dmlList,
      codeKey: "operacion_mongo",
      title: "Actualizaciones y Eliminaciones Traducidas (updateMany / deleteMany)",
      commentPrefix: "//",
    });

    mongoEl.innerHTML = `
      <div class="subpanel">
        <h3>Justificación de Modelado Documental (MongoDB &mdash; BD <code>${escapeHtml(mongo.base_datos || "")}</code>)</h3>
        <div class="justification-box">${escapeHtml(mongo.justificacion || "Sin justificación registrada.")}</div>
        <div class="kpi-row">
          ${colsHtml}
          <span class="kpi-chip">DML (UPDATE/DELETE): <strong class="tabular-num">${dmlList.length}</strong></span>
          <span class="kpi-chip">Consultas: <strong class="tabular-num">${(mongo.consultas || []).length}</strong></span>
        </div>
        ${muestrasHtml}
      </div>
      ${fullScriptHtml}
      ${dmlHtml}
      <div class="subpanel">
        <h3>Pipelines de Agregación Equivalentes y Resultados Reales</h3>
        <div style="display:flex;flex-direction:column;gap:0.75rem">${queriesHtml || '<p class="empty-state">Sin consultas ejecutadas.</p>'}</div>
      </div>
    `;
  }

  function renderCassandra(cass) {
    if (!cass || !cass.tablas) {
      cassandraEl.innerHTML =
        '<p class="empty-state">Selecciona la Fase 5 para visualizar la justificación columnar, código CQL completo (DDL + INSERT + UPDATE/DELETE + SELECT) y salidas reales de cqlsh.</p>';
      return;
    }

    const dmlList = cass.operaciones_dml || [];
    const queriesHtml = (cass.consultas || [])
      .map(
        (q, idx) => `
        <div class="query-card">
          <span class="query-label">Consulta CQL Equivalente #${idx + 1}</span>
          <pre class="code-block" tabindex="0">-- Origen:\n${escapeHtml(q.sql_original)}\n\n-- CQL 3:\n${escapeHtml(q.cql)}</pre>
          ${
            q.error
              ? `<div class="alert-box alert-error">${escapeHtml(q.error)}</div>`
              : `<pre class="code-block" tabindex="0">${escapeHtml(q.salida_cqlsh || "(sin salida)")}</pre>`
          }
        </div>
      `
      )
      .join("");

    const fullScriptHtml = renderFullScriptSubpanel({
      motor: "cassandra",
      ext: ".cql",
      heading: "Código Completo Traducido en Cassandra (CQL 3 .cql)",
      elementId: "cassandra-full-script",
      scriptText: cass.script_completo,
    });
    const dmlHtml = renderDmlSubpanel({
      items: dmlList,
      codeKey: "cql",
      title: "Actualizaciones y Eliminaciones Traducidas (UPDATE / DELETE en CQL 3)",
      commentPrefix: "--",
    });

    cassandraEl.innerHTML = `
      <div class="subpanel">
        <h3>Justificación de Modelado Columnar (Cassandra &mdash; Keyspace <code>${escapeHtml(cass.keyspace || "")}</code>)</h3>
        <div class="justification-box">${escapeHtml(cass.justificacion || "Sin justificación registrada.")}</div>
        <div class="kpi-row">
          <span class="kpi-chip">Tablas CQL: <strong class="tabular-num">${(cass.tablas || []).length}</strong></span>
          <span class="kpi-chip">Sentencias INSERT: <strong class="tabular-num">${escapeHtml(cass.total_inserts ?? 0)}</strong></span>
          <span class="kpi-chip">DML (UPDATE/DELETE): <strong class="tabular-num">${dmlList.length}</strong></span>
          <span class="kpi-chip">Consultas CQL: <strong class="tabular-num">${(cass.consultas || []).length}</strong></span>
        </div>
        <details class="raw-details"${fullScriptHtml ? "" : " open"}>
          <summary>Solo DDL CQL ejecutado en Cassandra (${(cass.tablas || []).length} tablas)</summary>
          <pre class="code-block" tabindex="0">${escapeHtml((cass.tablas || []).join("\n\n"))}</pre>
        </details>
      </div>
      ${fullScriptHtml}
      ${dmlHtml}
      <div class="subpanel">
        <h3>Consultas CQL Equivalentes y Salida Real de <code>cqlsh</code></h3>
        <div style="display:flex;flex-direction:column;gap:0.75rem">${queriesHtml || '<p class="empty-state">Sin consultas ejecutadas.</p>'}</div>
      </div>
    `;
  }

  function renderNeo4j(neo) {
    if (!neo || neo.nodos === undefined) {
      neo4jEl.innerHTML =
        '<p class="empty-state">Selecciona la Fase 6 para visualizar la justificación de grafos, código Cypher completo (CREATE + SET/DELETE + MATCH), etiquetas y consultas en Neo4j.</p>';
      return;
    }

    const dmlList = neo.operaciones_dml || [];
    const etiquetasChips = (neo.etiquetas || [])
      .map((e) => `<span class="kpi-chip"><code>:${escapeHtml(e.etiqueta)}</code> &rarr; <strong class="tabular-num">${escapeHtml(e.cantidad)}</strong></span>`)
      .join("");

    const relChips = (neo.tipos_relacion || [])
      .map((r) => `<span class="kpi-chip"><code>[:${escapeHtml(r.tipo)}]</code> &rarr; <strong class="tabular-num">${escapeHtml(r.cantidad)}</strong></span>`)
      .join("");

    const queriesHtml = (neo.consultas || [])
      .map(
        (q, idx) => `
        <div class="query-card">
          <span class="query-label">Consulta Cypher Equivalente #${idx + 1}</span>
          <pre class="code-block" tabindex="0">// Origen:\n${escapeHtml(q.sql_original)}\n\n// Cypher:\n${escapeHtml(q.cypher)}</pre>
          ${
            q.error
              ? `<div class="alert-box alert-error">${escapeHtml(q.error)}</div>`
              : renderRowsTable(q.resultados, "Resultado real en Neo4j")
          }
        </div>
      `
      )
      .join("");

    const fullScriptHtml = renderFullScriptSubpanel({
      motor: "neo4j",
      ext: ".cypher",
      heading: "Código Completo Traducido en Neo4j (Cypher .cypher)",
      elementId: "neo4j-full-script",
      scriptText: neo.script_completo,
    });
    const dmlHtml = renderDmlSubpanel({
      items: dmlList,
      codeKey: "cypher",
      title: "Actualizaciones y Eliminaciones Traducidas (SET / DETACH DELETE en Cypher)",
      commentPrefix: "//",
    });

    neo4jEl.innerHTML = `
      <div class="subpanel">
        <h3>Justificación de Modelado de Grafos (Neo4j)</h3>
        <div class="justification-box">${escapeHtml(neo.justificacion || "Sin justificación registrada.")}</div>
        <div class="kpi-row">
          <span class="kpi-chip">Nodos verificados: <strong class="tabular-num">${escapeHtml(neo.nodos)}</strong></span>
          <span class="kpi-chip">Relaciones dirigidas: <strong class="tabular-num">${escapeHtml(neo.relaciones)}</strong></span>
          <span class="kpi-chip">DML (SET/DELETE): <strong class="tabular-num">${dmlList.length}</strong></span>
          <span class="kpi-chip">Consultas Cypher: <strong class="tabular-num">${(neo.consultas || []).length}</strong></span>
        </div>
        ${etiquetasChips ? `<p><strong>Etiquetas de nodos:</strong></p><div class="kpi-row">${etiquetasChips}</div>` : ""}
        ${relChips ? `<p><strong>Tipos de relación:</strong></p><div class="kpi-row">${relChips}</div>` : ""}
      </div>
      ${fullScriptHtml}
      ${dmlHtml}
      <div class="subpanel">
        <h3>Consultas Cypher Equivalentes y Resultados Reales</h3>
        <div style="display:flex;flex-direction:column;gap:0.75rem">${queriesHtml || '<p class="empty-state">Sin consultas ejecutadas.</p>'}</div>
      </div>
    `;
  }

  function updateControlsLocked(isRunning) {
    btnRunFull.disabled = isRunning;
    phaseCheckboxes.forEach((cb) => {
      if (Number(cb.value) !== 1) cb.disabled = isRunning;
    });
    presetButtons.forEach((b) => {
      b.disabled = isRunning;
    });
  }

  function renderRun(run, syncEditor = false) {
    state.activeRunId = run.id;
    state.activeRunData = run;
    activeRunLabel.textContent = `Ejecución #${run.id} · ${run.nombre_script}`;

    if (syncEditor && run.sql_original) {
      sqlEditor.value = run.sql_original;
      registrosInput.value = run.registros_por_tabla;
      setFilename(run.nombre_script);
      updateEditorStats();
      if (run.dialecto) {
        const cat = run.detalles_dialecto?.categoria || (run.dialecto === "mysql" || run.dialecto === "postgres" ? "sql" : "nosql");
        updateLiveLanguageBadge(run.dialecto, cat);
      }
      if (Array.isArray(run.fases_planificadas) && run.fases_planificadas.length) {
        const planSet = new Set(run.fases_planificadas);
        phaseCheckboxes.forEach((cb) => {
          const n = Number(cb.value);
          if (n !== 1) cb.checked = planSet.has(n);
        });
        updateRunButtonSummary();
      }
    }

    const statusLabels = {
      idle: "En espera",
      running: "Ejecutando...",
      completed: "Completado",
      error: "Error",
    };
    statusBadge.className = `status-badge status-${run.estado}`;
    statusBadge.textContent = statusLabels[run.estado] || run.estado;
    activeAgentLabel.textContent = run.fase_actual_nombre || "Listo";
    progressPctLabel.textContent = `${run.progreso_pct ?? 0}%`;
    progressBar.value = run.progreso_pct ?? 0;

    showGlobalError(run.estado === "error" ? run.error_mensaje : "");

    const doneSet = new Set(run.fases_completadas || []);
    phaseOptions.forEach((opt) => {
      const p = Number(opt.dataset.phase);
      opt.classList.toggle("phase-done", doneSet.has(p));
      opt.classList.toggle("phase-active", run.estado === "running" && run.fase_actual === p);
    });

    exportActions.hidden = false;
    btnDownloadSql.href = `/runs/${run.id}/download-sql/`;
    btnExportAudit.href = `/runs/${run.id}/export-audit/`;

    const logText = (run.logs || []).join("\n") || "Sin eventos todavía.";
    consoleOutput.textContent = logText;
    consoleOutput.scrollTop = consoleOutput.scrollHeight;

    renderDialectAudit(run.detalles_dialecto);
    renderSchemaAudit(run.esquema);
    renderDiff(run);
    renderSqlPhase(run);
    renderMongo(run.mongodb);
    renderCassandra(run.cassandra);
    renderNeo4j(run.neo4j);

    updateControlsLocked(run.estado === "running");

    document.querySelectorAll(".history-item").forEach((el) => {
      el.setAttribute("aria-current", String(Number(el.dataset.runId) === run.id));
    });
  }

  // --- Historial ---
  async function refreshHistory() {
    try {
      const resp = await fetch("/api/runs/");
      const data = await resp.json();
      const runs = data.runs || [];
      historyCount.textContent = `${runs.length} registradas`;
      if (!runs.length) {
        historyList.innerHTML = '<li class="empty-hint">Aún no hay ejecuciones guardadas.</li>';
        return;
      }
      historyList.innerHTML = runs
        .map(
          (item) => `
          <li>
            <button type="button" class="history-item" data-run-id="${item.id}" aria-current="${item.id === state.activeRunId}" data-tooltip="Carga en el visor todos los resultados, logs y diff guardados de la ejecución #${item.id}.">
              <div class="history-top">
                <strong>#${item.id} &middot; ${escapeHtml(item.nombre_script)}</strong>
                <span class="mini-badge mini-${escapeHtml(item.estado)}">${escapeHtml(item.estado)}</span>
              </div>
              <div class="history-meta">
                <span class="lang-tag">${escapeHtml((item.dialecto || "sin detectar").toUpperCase())}</span>
                <span>${escapeHtml(item.registros_por_tabla)} reg</span>
                <span class="tabular-num">${escapeHtml(item.progreso_pct)}%</span>
              </div>
            </button>
          </li>
        `
        )
        .join("");
    } catch (err) {
      console.error("Error actualizando historial:", err);
    }
  }

  historyList.addEventListener("click", async (event) => {
    const btn = event.target.closest(".history-item");
    if (!btn) return;
    await loadRun(Number(btn.dataset.runId), true);
  });

  // --- Polling en tiempo real ---
  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  async function loadRun(runId, syncEditor = false) {
    try {
      const resp = await fetch(`/api/runs/${runId}/`);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "No se pudo consultar la ejecución.");
      renderRun(data.run, syncEditor);
      if (data.run.estado === "running") {
        startPolling(runId);
      } else {
        stopPolling();
        refreshHistory();
      }
    } catch (err) {
      stopPolling();
      showGlobalError(err.message);
    }
  }

  function startPolling(runId) {
    stopPolling();
    state.pollTimer = setInterval(async () => {
      try {
        const resp = await fetch(`/api/runs/${runId}/`);
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error || "Error consultando progreso.");
        renderRun(data.run, false);
        if (data.run.estado !== "running") {
          stopPolling();
          refreshHistory();
          if (data.run.estado === "completed") {
            showToast(
              `Ejecución #${data.run.id} finalizada (${String(data.run.dialecto || "").toUpperCase()}).`,
              "ok"
            );
          } else if (data.run.estado === "error") {
            showToast(`Ejecución #${data.run.id} finalizó con error.`, "err");
          }
        }
      } catch (err) {
        stopPolling();
        showGlobalError(err.message);
      }
    }, 1100);
  }

  // --- Lanzar Pipeline con las Fases Seleccionadas (Fase 1 siempre obligatoria) ---
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showGlobalError("");
    const okSql = validateSql();
    const okReg = validateRegistros();
    if (!okSql || !okReg) return;

    const fasesSeleccionadas = getSelectedPhases();
    const destinoSql = destinoSqlSelect && !nosqlSqlTargetBox.hidden ? destinoSqlSelect.value : "";

    updateControlsLocked(true);
    selectTab(tabs[0]);

    try {
      const resp = await fetch("/api/runs/start/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({
          sql_original: sqlEditor.value,
          registros_por_tabla: Number(registrosInput.value),
          nombre_script: state.currentFilename,
          fases_seleccionadas: fasesSeleccionadas,
          destino_sql: destinoSql,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Error al iniciar el pipeline.");
      renderRun(data.run, false);
      refreshHistory();
      startPolling(data.run.id);
    } catch (err) {
      updateControlsLocked(false);
      showGlobalError(err.message);
    }
  });

  // Inicialización
  updateEditorStats();
  updateRunButtonSummary();
  refreshHealth(false);
})();
