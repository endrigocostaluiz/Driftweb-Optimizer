(() => {
  const tokenMeta = document.querySelector('meta[name="opt-token"]');
  const AUTH_TOKEN = tokenMeta ? tokenMeta.getAttribute("content") || "" : "";

  const CATEGORY_KEYS = {
    "Limpeza": "limpeza",
    "Rede": "rede",
    "Sistema e Disco": "sistema",
    "Desenvolvedor": "dev",
    "Saúde do PC": "saude",
  };

  const HEALTH_CATEGORY = "Saúde do PC";
  // Read-only reports: they have nothing to switch on, so they are not tasks
  const HEALTH_ITEMS = [
    {
      id: "disk_health",
      title: "Saúde do SSD e HD",
      desc: "Mostra o estado que o Windows informa para cada disco.",
      path: "/api/health/disks",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>`,
    },
    {
      id: "boot_time",
      title: "Tempo de Inicialização",
      desc: "Mostra quanto o Windows demora a ligar e o que mais atrasa.",
      path: "/api/health/boot",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
    },
  ];
  // Why a module has nothing to do on this PC: [text, css class]
  const MISSING_NOTES = {
    windows_old: ["✓ Sem instalação antiga", "is-ok"],
    reduce_hibernation: ["Hibernação desligada"],
    old_drivers: ["✓ Nenhum driver antigo", "is-ok"],
    npm_cache: ["npm não encontrado"],
    pip_cache: ["pip não encontrado"],
    nuget_cache: ["NuGet não encontrado"],
    gradle_cache: ["Gradle não encontrado"],
  };
  const COUNT_UNITS = {
    registry_cleanup: { found: "entradas órfãs", clean: "✓ Nenhum erro", plural: "entradas", done: "removidas" },
    windows_suggestions: { found: "ajustes ligados", one: "ajuste ligado", clean: "✓ Já desligadas", plural: "ajustes", done: "desligados" },
  };

  const SCAN_SEARCH_ICON = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>`;

  const ICONS = {
    nvidia_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>`,
    directx_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>`,
    windows_temp: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>`,
    user_temp: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/><line x1="9" y1="14" x2="15" y2="14"/></svg>`,
    crash_reports: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="12" x2="12" y2="15"/><line x1="12" y1="18" x2="12.01" y2="18"/></svg>`,
    windows_update_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
    recycle_bin: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>`,
    browser_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="4"/><line x1="21.17" y1="8" x2="12" y2="8"/><line x1="3.95" y1="6.06" x2="8.54" y2="14"/><line x1="10.88" y1="21.94" x2="15.46" y2="14"/></svg>`,
    delivery_thumb_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>`,
    flush_dns: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
    arp_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="2" width="20" height="8" rx="2" ry="2"/><rect x="2" y="14" width="20" height="8" rx="2" ry="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/></svg>`,
    renew_ip: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg>`,
    winsock_reset: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/></svg>`,
    dism_component_cleanup: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>`,
    dism_restore: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>`,
    sfc_scan: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>`,
    defrag_optimize: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>`,
    registry_cleanup: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/><circle cx="12" cy="12" r="4"/></svg>`,
    app_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>`,
    windows_old: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/></svg>`,
    reduce_hibernation: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>`,
    old_drivers: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0z"/><line x1="12" y1="18" x2="12" y2="22"/></svg>`,
    windows_suggestions: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M13.7 21a2 2 0 0 1-3.4 0"/><path d="M18.6 13A17 17 0 0 1 18 8M6.3 6.3A6 6 0 0 0 6 8c0 7-3 9-3 9h14M18 8a6 6 0 0 0-9.3-5"/><line x1="2" y1="2" x2="22" y2="22"/></svg>`,
    npm_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>`,
    pip_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>`,
    nuget_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 8v13H3V8"/><rect x="1" y="3" width="22" height="5"/><line x1="10" y1="12" x2="14" y2="12"/></svg>`,
    gradle_cache: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-3-3z"/></svg>`,
  };

  const state = {
    isAdmin: false,
    busyMode: "idle",
    progress: 0,
    statusMessage: "Pronto.",
    activeFilter: "ALL",
    tasks: [],
    snapshot: null,
    lastCleanAt: "",
    lastFreedFmt: "",
    logs: [],
    consoleOpen: false,
    hasScannedOnce: false,
    displayedScore: 0,
    liveScanTotals: null,
    activeTask: null,
    heartbeatTimer: null,
    update: null,
    updateHideTimer: null,
    powerPlan: null,
    comparison: null,
    expanded: new Set(),
  };

  const CATEGORY_INFO = {
    limpeza: {
      hint: "Libera espaço apagando arquivos descartáveis",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>`,
    },
    rede: {
      hint: "Resolve problemas de conexão com a internet",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
    },
    sistema: {
      hint: "Repara o Windows e cuida do disco",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>`,
    },
    dev: {
      hint: "Caches de ferramentas de programação detectadas",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>`,
    },
    saude: {
      hint: "Só consulta, não altera nada",
      icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>`,
    },
  };

  // Badges that carry no decision for the user stay out of the card
  const NOISE_BADGES = new Set(["Seguro", "Rápido", "Libera espaço", "Espaço em C:"]);
  const VISIBLE_STATUSES = new Set(["running", "scanning", "error", "cancelled", "skipped", "requires_admin"]);
  const SLOW_TASKS = new Set(["dism_component_cleanup", "dism_restore", "sfc_scan", "defrag_optimize"]);

  const el = {
    appVersion: document.getElementById("appVersion"),
    gaugeCard: document.getElementById("gaugeCard"),
    gaugeArc: document.getElementById("gaugeArc"),
    gaugeStop1: document.getElementById("gaugeStop1"),
    gaugeStop2: document.getElementById("gaugeStop2"),
    healthScore: document.getElementById("healthScore"),
    healthLabel: document.getElementById("healthLabel"),
    gaugeCaption: document.getElementById("gaugeCaption"),
    btnScan: document.getElementById("btnScan"),
    btnScanIcon: document.getElementById("btnScanIcon"),
    btnScanLabel: document.getElementById("btnScanLabel"),
    btnRun: document.getElementById("btnRun"),
    btnRunLabel: document.getElementById("btnRunLabel"),
    btnRunCount: document.getElementById("btnRunCount"),
    reclaimBytes: document.getElementById("reclaimBytes"),
    reclaimFiles: document.getElementById("reclaimFiles"),
    diskPct: document.getElementById("diskPct"),
    diskText: document.getElementById("diskText"),
    diskBar: document.getElementById("diskBar"),
    ramStatCard: document.getElementById("ramStatCard"),
    ramPct: document.getElementById("ramPct"),
    ramText: document.getElementById("ramText"),
    ramBar: document.getElementById("ramBar"),
    lastCleanText: document.getElementById("lastCleanText"),
    powerPlanLabel: document.getElementById("powerPlanLabel"),
    powerPills: document.getElementById("powerPills"),
    filterTabs: document.getElementById("filterTabs"),
    tabGlider: document.getElementById("tabGlider"),
    activeSummary: document.getElementById("activeSummary"),
    adminBadge: document.getElementById("adminBadge"),
    adminBadgeText: document.getElementById("adminBadgeText"),
    btnStartupManager: document.getElementById("btnStartupManager"),
    btnCheckUpdate: document.getElementById("btnCheckUpdate"),
    btnCheckUpdateLabel: document.getElementById("btnCheckUpdateLabel"),
    btnElevate: document.getElementById("btnElevate"),
    insightBanner: document.getElementById("insightBanner"),
    insightIcon: document.getElementById("insightIcon"),
    insightText: document.getElementById("insightText"),
    updateBanner: document.getElementById("updateBanner"),
    updateText: document.getElementById("updateText"),
    updateProgressWrap: document.getElementById("updateProgressWrap"),
    updateProgressFill: document.getElementById("updateProgressFill"),
    updateProgressPct: document.getElementById("updateProgressPct"),
    updateInstallBtn: document.getElementById("updateInstallBtn"),
    updateLinkBtn: document.getElementById("updateLinkBtn"),
    modulesList: document.getElementById("modulesList"),
    globalProgress: document.getElementById("globalProgress"),
    progressPct: document.getElementById("progressPct"),
    statusPulse: document.getElementById("statusPulse"),
    statusText: document.getElementById("statusText"),
    progressRow: document.getElementById("progressRow"),
    taskElapsed: document.getElementById("taskElapsed"),
    btnToggleConsole: document.getElementById("btnToggleConsole"),
    consoleCount: document.getElementById("consoleCount"),
    consoleDrawer: document.getElementById("consoleDrawer"),
    btnSkipTask: document.getElementById("btnSkipTask"),
    consoleOutput: document.getElementById("consoleOutput"),
    btnCopyLog: document.getElementById("btnCopyLog"),
    btnClearLog: document.getElementById("btnClearLog"),
    btnComparison: document.getElementById("btnComparison"),
    startupSummary: document.getElementById("startupSummary"),
    modalBackdrop: document.getElementById("modalBackdrop"),
    modalCard: document.querySelector(".modal-card"),
    modalIcon: document.getElementById("modalIcon"),
    modalTitle: document.getElementById("modalTitle"),
    modalSubtitle: document.getElementById("modalSubtitle"),
    modalBody: document.getElementById("modalBody"),
    modalActions: document.getElementById("modalActions"),
  };

  async function api(path, method = "GET", body = null) {
    const opts = {
      method,
      headers: { "X-Auth-Token": AUTH_TOKEN },
    };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(path, opts);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function positionTabGlider() {
    const activeTab = el.filterTabs.querySelector(".tab-pill.is-active");
    if (!activeTab || !el.tabGlider) return;
    const x = activeTab.offsetLeft - 4;
    const cat = activeTab.getAttribute("data-cat") || "all";
    el.tabGlider.setAttribute("data-cat", cat);
    el.tabGlider.style.width = `${activeTab.offsetWidth}px`;
    el.tabGlider.style.transform = `translateX(${x}px)`;
  }

  function animateScoreTo(target) {
    const start = state.displayedScore;
    if (start === target) {
      el.healthScore.textContent = String(target);
      return;
    }
    const duration = 520;
    const t0 = performance.now();
    function step(now) {
      if (!state.hasScannedOnce) return;
      const p = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const cur = Math.round(start + (target - start) * eased);
      el.healthScore.textContent = String(cur);
      if (p < 1) {
        requestAnimationFrame(step);
      } else {
        state.displayedScore = target;
      }
    }
    requestAnimationFrame(step);
  }

  function formatElapsed(totalSeconds) {
    const secs = Math.max(0, Math.floor(totalSeconds));
    const h = Math.floor(secs / 3600);
    const m = Math.floor((secs % 3600) / 60);
    const s = secs % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }

  function formatCmdBar(pct, elapsedSec, suffix = "") {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    const totalBlocks = 24;
    const filled = Math.round((clamped / 100) * totalBlocks);
    const bar = "\u2588".repeat(filled) + "\u2591".repeat(totalBlocks - filled);
    const pctStr = `${String(Math.round(clamped)).padStart(3, " ")}%`;
    const tail = suffix ? `  ${suffix}` : "";
    return `  [${bar}] ${pctStr}  \u2022 ${formatElapsed(elapsedSec)}${tail}`;
  }

  function ensureActiveCmdBar() {
    const act = state.activeTask;
    if (!act || state.busyMode !== "running" || !el.consoleOutput) return null;
    let node = el.consoleOutput.querySelector(`[data-cmdbar-for="${act.id}"]`);
    if (!node) {
      el.consoleOutput.querySelectorAll("[data-cmdbar-for]").forEach((old) => {
        old.removeAttribute("data-cmdbar-for");
      });
      node = document.createElement("div");
      node.className = "log-line log-line--cmdbar";
      node.setAttribute("data-cmdbar-for", act.id);
      el.consoleOutput.appendChild(node);
    }
    return node;
  }

  function updateActiveCmdBar() {
    const act = state.activeTask;
    if (!act || state.busyMode !== "running" || !el.consoleOutput) return;
    const node = ensureActiveCmdBar();
    if (!node) return;
    const nowSec = Date.now() / 1000;
    const elapsed = act.started_at ? nowSec - act.started_at : 0;
    const pct = typeof act.progress === "number" ? act.progress : 0;
    const nearBottom =
      el.consoleOutput.scrollHeight - el.consoleOutput.scrollTop - el.consoleOutput.clientHeight < 36;
    node.textContent = formatCmdBar(pct, elapsed);
    el.taskElapsed.textContent = SLOW_TASKS.has(act.id)
      ? `${formatElapsed(elapsed)} • o Windows pode levar vários minutos aqui`
      : formatElapsed(elapsed);
    if (nearBottom) {
      el.consoleOutput.scrollTop = el.consoleOutput.scrollHeight;
    }
  }

  function finalizeCmdBar(taskId, pct, statusKey, suffix) {
    if (!el.consoleOutput) return;
    const node = el.consoleOutput.querySelector(`[data-cmdbar-for="${taskId}"]`);
    if (!node) return;
    const act = state.activeTask && state.activeTask.id === taskId ? state.activeTask : null;
    const elapsed = act && act.started_at ? Date.now() / 1000 - act.started_at : 0;
    const finalPct = statusKey === "done" ? 100 : typeof pct === "number" ? pct : 0;
    node.textContent = formatCmdBar(finalPct, elapsed, suffix);
    if (statusKey === "done") node.classList.add("is-done");
    else if (statusKey === "error") node.classList.add("is-error");
    else node.classList.add("is-cancelled");
    node.removeAttribute("data-cmdbar-for");
  }

  function renderActiveTaskUI() {
    const act = state.activeTask;
    const running = Boolean(act && state.busyMode === "running");
    el.taskElapsed.hidden = !running;
    if (el.btnSkipTask) {
      el.btnSkipTask.hidden = !running;
      if (running && el.btnSkipTask.dataset.skippingFor !== act.id) {
        el.btnSkipTask.disabled = false;
        el.btnSkipTask.textContent = "Pular etapa";
        delete el.btnSkipTask.dataset.skippingFor;
      }
    }
    if (running) {
      updateActiveCmdBar();
    }
  }

  function syncActiveTaskTicker() {
    if (state.busyMode === "running" && state.activeTask) {
      if (!state.heartbeatTimer) {
        state.heartbeatTimer = setInterval(updateActiveCmdBar, 1000);
      }
    } else if (state.heartbeatTimer) {
      clearInterval(state.heartbeatTimer);
      state.heartbeatTimer = null;
    }
  }

  function renderUpdateBanner(upd) {
    state.update = upd || state.update;
    if (!el.updateBanner || !state.update) return;
    const stage = state.update.stage || "idle";
    const isManual = Boolean(state.update.manual);

    if (el.btnCheckUpdate && el.btnCheckUpdateLabel) {
      const checkingNow = stage === "checking";
      el.btnCheckUpdate.disabled = checkingNow;
      el.btnCheckUpdate.classList.toggle("is-checking", checkingNow);
      el.btnCheckUpdateLabel.textContent = checkingNow ? "Verificando..." : "Atualizações";
    }

    if (state.updateHideTimer) {
      clearTimeout(state.updateHideTimer);
      state.updateHideTimer = null;
    }

    const showChecking = stage === "checking" && isManual;
    const showManualResult = (stage === "up_to_date" || stage === "error") && isManual;
    const showActive = ["available", "downloading", "restarting"].includes(stage);
    if (!showChecking && !showManualResult && !showActive) {
      el.updateBanner.hidden = true;
      return;
    }

    el.updateBanner.hidden = false;
    el.updateBanner.classList.toggle("is-ok", stage === "up_to_date");
    el.updateBanner.classList.toggle("is-error", stage === "error");
    el.updateText.textContent =
      state.update.message || `Atualização v${state.update.version}`;

    const showProg = stage === "downloading" || stage === "restarting";
    el.updateProgressWrap.hidden = !showProg;
    if (showProg) {
      const pct = Math.max(0, Math.min(100, Number(state.update.progress) || 0));
      el.updateProgressFill.style.width = `${pct}%`;
      el.updateProgressPct.textContent = `${Math.round(pct)}%`;
    }

    const showInstall = stage === "available" && Boolean(state.update.can_install);
    if (el.updateInstallBtn) {
      el.updateInstallBtn.hidden = !showInstall;
      el.updateInstallBtn.disabled = false;
    }

    const showLink = stage === "available" && Boolean(state.update.url);
    el.updateLinkBtn.hidden = !showLink;
    if (showLink) {
      el.updateLinkBtn.href = state.update.url;
    }

    if (showManualResult) {
      state.updateHideTimer = setTimeout(() => {
        if (el.updateBanner) el.updateBanner.hidden = true;
      }, 5000);
    }
  }

  function renderPowerPlan(plan) {
    if (!plan) return;
    state.powerPlan = plan;
    if (el.powerPlanLabel) {
      el.powerPlanLabel.textContent = plan.active_label || plan.active_name || "--";
    }
    if (el.powerPills) {
      el.powerPills.querySelectorAll(".power-pill").forEach((btn) => {
        const mode = btn.getAttribute("data-power-mode");
        btn.classList.toggle("is-active", mode === plan.active_mode);
      });
    }
  }

  function renderAll() {
    renderHeaderAndBusy();
    renderTelemetry();
    renderPowerPlan(state.powerPlan);
    renderInsight();
    renderUpdateBanner(state.update);
    renderModules();
    renderActiveTaskUI();
    syncActiveTaskTicker();
    renderLogs();
    requestAnimationFrame(positionTabGlider);
  }

  function applyLiveProgress(rawPct) {
    state.progress = rawPct;
    const busy = state.busyMode !== "idle";
    const pct = Math.max(0, Math.min(100, Number(rawPct) || 0));
    const visualPct = busy ? Math.max(6, pct) : pct;
    el.progressRow.hidden = !busy;
    el.globalProgress.style.width = `${visualPct}%`;
    el.globalProgress.classList.toggle("is-busy", busy);
    el.progressPct.textContent = `${Math.round(pct)}%`;
    el.progressPct.classList.toggle("is-busy", busy);
    el.progressPct.classList.toggle("is-complete", !busy && pct >= 100);
  }

  function renderHeaderAndBusy() {
    const busy = state.busyMode !== "idle";
    const isRunning = state.busyMode === "running";
    const isScanning = state.busyMode === "scanning";

    el.adminBadge.classList.toggle("is-admin", state.isAdmin);
    el.adminBadgeText.textContent = "Administrador";
    el.adminBadge.hidden = !state.isAdmin;
    el.btnElevate.hidden = state.isAdmin;

    el.gaugeCard.classList.toggle("is-scanning", isScanning);

    if (isScanning) {
      el.btnScan.className = "btn btn-scanning btn-lg";
      el.btnScan.disabled = false;
      el.btnScanIcon.innerHTML = `<span class="spinner-btn"></span>`;
      el.btnScanLabel.textContent = "Cancelar Análise";
    } else {
      el.btnScan.className = "btn btn-glass btn-lg";
      el.btnScan.disabled = busy;
      el.btnScanIcon.innerHTML = SCAN_SEARCH_ICON;
      el.btnScanLabel.textContent = "Analisar Sistema";
    }

    document.querySelectorAll(".preset-chip").forEach((b) => {
      b.disabled = busy;
    });

    if (isRunning) {
      el.btnRun.className = "btn btn-danger btn-lg";
      el.btnRun.disabled = false;
      el.btnRunLabel.textContent = "Parar Execução";
    } else {
      el.btnRun.className = "btn btn-primary btn-lg";
      el.btnRun.disabled = busy;
      el.btnRunLabel.textContent = "Otimizar Agora";
    }

    const enabledCount = state.tasks.filter((t) => t.enabled).length;
    el.btnRunCount.textContent = String(enabledCount);
    el.activeSummary.textContent = `${enabledCount} de ${state.tasks.length} ligadas`;

    applyLiveProgress(state.progress);
    el.statusPulse.classList.toggle("is-busy", busy);
    el.statusText.textContent = state.statusMessage;
  }

  function renderTelemetry() {
    const snap = state.snapshot;
    if (!snap) return;

    const circumference = 2 * Math.PI * 64;
    const isScanning = state.busyMode === "scanning";

    if (isScanning || !state.hasScannedOnce) {
      el.gaugeArc.style.strokeDashoffset = String(circumference * 0.72);
      el.healthScore.textContent = "--";
      el.healthLabel.textContent = isScanning ? "Analisando..." : "Aguardando";
      el.healthLabel.style.color = "#38BDF8";
      el.gaugeStop1.setAttribute("stop-color", "#38BDF8");
      el.gaugeStop2.setAttribute("stop-color", "#34D399");
      el.gaugeCaption.textContent = isScanning
        ? state.statusMessage
        : "Clique em Analisar Sistema";
    } else {
      const offset = circumference * (1 - snap.health_score / 100);
      el.gaugeArc.style.strokeDashoffset = String(offset);
      animateScoreTo(snap.health_score);
      el.healthLabel.textContent = snap.health_label;
      el.healthLabel.style.color = snap.health_color || "#34D399";
      el.gaugeStop1.setAttribute("stop-color", snap.health_color || "#34D399");
      el.gaugeStop2.setAttribute(
        "stop-color",
        snap.health_score >= 85 ? "#38BDF8" : (snap.health_color || "#38BDF8")
      );
      const factors = Array.isArray(snap.health_factors) ? snap.health_factors : [];
      el.gaugeCaption.textContent =
        factors.length > 0 ? factors.join(" • ") : "Sistema otimizado";
    }

    if (isScanning && state.liveScanTotals) {
      el.reclaimBytes.textContent = state.liveScanTotals.fmt;
      el.reclaimFiles.textContent = `${state.liveScanTotals.files} arqs`;
    } else if (state.hasScannedOnce) {
      el.reclaimBytes.textContent = snap.reclaimable_fmt || "0 B";
      el.reclaimFiles.textContent =
        snap.total_reclaimable_bytes === 0 && snap.in_use_bytes > 0
          ? `${snap.in_use_fmt || "0 B"} em uso`
          : `${snap.total_reclaimable_files} arqs`;
    } else {
      el.reclaimBytes.textContent = isScanning ? "Calculando..." : "Não analisado";
      el.reclaimFiles.textContent = "--";
    }

    el.diskPct.textContent = `${Math.round(snap.disk_percent)}%`;
    el.diskText.textContent = snap.disk_total ? `${snap.disk_used_fmt} / ${snap.disk_total_fmt}` : "Indisponível";
    el.diskBar.style.width = `${snap.disk_percent}%`;

    el.ramPct.textContent = `${Math.round(snap.ram_percent)}%`;
    el.ramText.textContent = snap.ram_total ? `${snap.ram_used_fmt} / ${snap.ram_total_fmt}` : "Indisponível";
    el.ramBar.style.width = `${snap.ram_percent}%`;

    el.lastCleanText.textContent = state.lastCleanAt
      ? `${state.lastCleanAt} • ${state.lastFreedFmt || "0 B"}`
      : "Ainda não executada";
    el.btnComparison.hidden = !state.comparison;
  }

  function renderInsight() {
    const snap = state.snapshot;
    if (!snap || !state.hasScannedOnce || state.busyMode === "scanning") {
      el.insightBanner.hidden = true;
      return;
    }

    if (snap.pending_reboot) {
      el.insightBanner.hidden = false;
      el.insightBanner.classList.add("is-warn");
      el.insightIcon.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`;
      el.insightText.innerHTML = `<strong>Reinício pendente detectado:</strong> o Windows aguarda reinicialização para concluir atualizações ou ajustes de rede.`;
      return;
    }

    el.insightBanner.hidden = true;
  }

  function formatScanMetric(task) {
    const note = (sub, cls = "is-muted") => ({ value: "", sub, cls });
    if (task.live_progress) return note(task.live_progress, "");
    if (task.detail) {
      const cls =
        task.status_key === "error"
          ? "is-err"
          : task.status_key === "requires_admin"
            ? "is-warn"
            : task.status_key === "done"
              ? "is-ok"
              : "is-muted";
      return note(task.detail, cls);
    }
    if (!task.is_analyzable) {
      return note(task.scan ? "Pronto para executar" : "Executa na hora da otimização");
    }
    if (!task.scan) return note("Aguardando análise");
    if (!task.scan.exists) return note(...(MISSING_NOTES[task.id] || ["Não existe neste PC"]));
    const counted = COUNT_UNITS[task.id];
    if (counted) {
      return task.scan.file_count === 0
        ? note(counted.clean, "is-ok")
        : {
            value: String(task.scan.file_count),
            sub: task.scan.file_count === 1 && counted.one ? counted.one : counted.found,
            cls: "is-warn",
          };
    }
    if (task.id === "reduce_hibernation") {
      return task.scan.file_count === 0
        ? note("✓ Já reduzido", "is-ok")
        : { value: `~${task.scan.total_fmt}`, sub: "estimativa", cls: "is-warn" };
    }
    if (task.scan.file_count === 0) {
      return note(task.id === "recycle_bin" ? "✓ Lixeira vazia" : "✓ Já está limpo", "is-ok");
    }
    const large = task.scan.total_bytes > 100 * 1024 * 1024;
    const unit = task.id === "recycle_bin" ? "itens" : task.id === "old_drivers" ? "pacotes" : "arquivos";
    return {
      value: task.scan.total_fmt,
      sub: `${task.scan.file_count} ${unit}`,
      cls: large ? "is-warn" : "",
    };
  }

  function buildCardHtml(t, busy) {
    const metric = formatScanMetric(t);
    const catKey = CATEGORY_KEYS[t.category] || "sistema";
    const isSpinning = t.status_key === "running" || t.status_key === "scanning";
    const expanded = state.expanded.has(t.id);
    const tags = [];
    if (!NOISE_BADGES.has(t.badge_text)) {
      tags.push(`<span class="badge badge--${escapeHtml(t.badge_tone)}">${escapeHtml(t.badge_text)}</span>`);
    }
    if (t.requires_admin && !state.isAdmin && t.status_key !== "requires_admin") {
      tags.push(`<span class="badge badge--muted" title="Precisa executar como Administrador">Admin</span>`);
    }
    const status = VISIBLE_STATUSES.has(t.status_key)
      ? `<span class="status-pill status-pill--${t.status_key}">${isSpinning ? `<span class="spinner-dot"></span>` : ""}<span>${escapeHtml(t.status)}</span></span>`
      : "";
    return `
      <article class="module-card ${t.enabled ? "is-enabled" : "is-disabled"} ${t.status_key === "running" ? "is-running" : ""}" data-task-id="${t.id}">
        <div class="module-head">
          <div class="module-icon">${ICONS[t.id] || ICONS.defrag_optimize}</div>
          <div class="module-title-block">
            <div class="module-title-row"><span class="module-title">${escapeHtml(t.title)}</span>${tags.join("")}</div>
            <p class="module-desc">${escapeHtml(t.benefit || t.description)}</p>
          </div>
          <div class="module-side">
            ${status}
            <div class="module-metric ${metric.cls}" data-metric-for="${t.id}">${
              metric.value ? `<strong>${escapeHtml(metric.value)}</strong>` : ""
            }<span>${escapeHtml(metric.sub)}</span></div>
            ${
              t.scan?.can_revert
                ? `<button class="btn-mini" type="button" data-revert-id="${t.id}" ${busy ? "disabled" : ""}>Desfazer</button>`
                : ""
            }
          </div>
          <button class="btn-details" type="button" data-details-id="${t.id}" aria-expanded="${expanded}" title="Detalhes" aria-label="Detalhes de ${escapeHtml(t.title)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg></button>
          <label class="switch-wrap" title="${t.enabled ? "Ligado" : "Desligado"}">
            <input class="switch-input" type="checkbox" aria-label="${escapeHtml(t.title)}" data-toggle-id="${t.id}" ${t.enabled ? "checked" : ""} ${busy ? "disabled" : ""} />
            <span class="switch-track"><span class="switch-thumb"></span></span>
          </label>
        </div>
        ${
          expanded
            ? `<div class="module-details"><p>${escapeHtml(t.description)}</p><code class="cmd-chip">${escapeHtml(t.command_hint)}</code></div>`
            : ""
        }
      </article>
    `;
  }

  function buildHealthGroupHtml() {
    const info = CATEGORY_INFO.saude;
    const rows = HEALTH_ITEMS.map(
      (item) => `<article class="module-card">
        <div class="module-head">
          <div class="module-icon">${item.icon}</div>
          <div class="module-title-block">
            <div class="module-title-row"><span class="module-title">${item.title}</span></div>
            <p class="module-desc">${item.desc}</p>
          </div>
          <button class="btn-mini btn-mini--accent" type="button" data-health-id="${item.id}">Verificar</button>
        </div>
      </article>`
    );
    return `<section class="group" data-cat="saude">
      <header class="group-head"><span class="group-icon">${info.icon}</span><h2 class="group-name">${HEALTH_CATEGORY}</h2><span class="group-hint">${info.hint}</span></header>
      ${rows.join("")}
    </section>`;
  }

  function categoryTotal(category) {
    const bytes = state.tasks
      .filter((t) => t.category === category && !COUNT_UNITS[t.id] && t.scan)
      .reduce((sum, t) => sum + (t.scan.total_bytes || 0), 0);
    return bytes > 0 ? formatBytes(bytes) : "";
  }

  function formatBytes(bytes) {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let value = Math.max(0, bytes);
    let idx = 0;
    while (value >= 1024 && idx < units.length - 1) {
      value /= 1024;
      idx += 1;
    }
    if (idx === 0) return `${Math.round(value)} B`;
    return `${value.toFixed(idx >= 3 ? 2 : 1).replace(".", ",")} ${units[idx]}`;
  }

  function renderModules() {
    const countOf = (category) => state.tasks.filter((t) => t.category === category).length;
    document.getElementById("countAll").textContent = String(state.tasks.length);
    document.getElementById("countLimpeza").textContent = String(countOf("Limpeza"));
    document.getElementById("countRede").textContent = String(countOf("Rede"));
    document.getElementById("countSistema").textContent = String(countOf("Sistema e Disco"));
    document.getElementById("countDev").textContent = String(countOf("Desenvolvedor"));
    document.getElementById("countSaude").textContent = String(HEALTH_ITEMS.length);

    const visible = state.tasks.filter(
      (t) => state.activeFilter === "ALL" || t.category === state.activeFilter
    );

    const busy = state.busyMode !== "idle";
    const categories = [...new Set(visible.map((t) => t.category))];
    const groups = categories.map((category) => {
      const catKey = CATEGORY_KEYS[category] || "sistema";
      const info = CATEGORY_INFO[catKey];
      const total = categoryTotal(category);
      const rows = visible.filter((t) => t.category === category).map((t) => buildCardHtml(t, busy));
      return `<section class="group" data-cat="${catKey}">
          <header class="group-head"><span class="group-icon">${info.icon}</span><h2 class="group-name">${escapeHtml(category)}</h2><span class="group-hint">${info.hint}</span>${
            total ? `<span class="group-total">${total} para liberar</span>` : ""
          }</header>
          ${rows.join("")}
        </section>`;
    });
    if (state.activeFilter === "ALL" || state.activeFilter === HEALTH_CATEGORY) {
      groups.push(buildHealthGroupHtml());
    }
    el.modulesList.innerHTML = groups.join("");
    requestAnimationFrame(positionTabGlider);
  }

  function renderLogs() {
    el.consoleCount.textContent = String(state.logs.length);
    el.consoleOutput.innerHTML = state.logs
      .map(
        (l) =>
          `<div class="log-line log-line--${escapeHtml(l.level || "info")}"><span class="log-time">[${escapeHtml(l.time)}]</span>${escapeHtml(l.text)}</div>`
      )
      .join("");
    if (state.busyMode === "running" && state.activeTask) {
      updateActiveCmdBar();
    }
    el.consoleOutput.scrollTop = el.consoleOutput.scrollHeight;
  }

  function appendLogEntry(entry) {
    state.logs.push(entry);
    if (state.logs.length > 600) state.logs = state.logs.slice(-600);
    el.consoleCount.textContent = String(state.logs.length);
    const div = document.createElement("div");
    div.className = `log-line log-line--${entry.level || "info"}`;
    div.innerHTML = `<span class="log-time">[${escapeHtml(entry.time)}]</span>${escapeHtml(entry.text)}`;
    const activeBar =
      state.busyMode === "running" && state.activeTask
        ? el.consoleOutput.querySelector(`[data-cmdbar-for="${state.activeTask.id}"]`)
        : null;
    if (activeBar) {
      el.consoleOutput.insertBefore(div, activeBar);
    } else {
      el.consoleOutput.appendChild(div);
    }
    el.consoleOutput.scrollTop = el.consoleOutput.scrollHeight;
  }

  function showModal({ title, subtitle, bodyHtml, tone = "info", actions = [], wide = false }) {
    el.modalCard.classList.toggle("is-wide", wide);
    el.modalTitle.textContent = title;
    el.modalSubtitle.textContent = subtitle || "";
    el.modalBody.innerHTML = bodyHtml;
    el.modalIcon.className = `modal-icon ${tone === "warn" ? "is-warn" : tone === "ok" ? "is-ok" : ""}`;
    el.modalIcon.innerHTML =
      tone === "ok"
        ? `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>`
        : `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>`;

    el.modalActions.innerHTML = "";
    actions.forEach((act) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `btn ${act.variant || "btn-secondary"}`;
      btn.textContent = act.label;
      btn.addEventListener("click", () => {
        closeModal();
        if (act.onClick) act.onClick();
      });
      el.modalActions.appendChild(btn);
    });
    el.modalBackdrop.hidden = false;
  }

  function closeModal() {
    el.modalBackdrop.hidden = true;
  }

  function comparisonStat(label, before, after, delta, good) {
    return `<div class="cmp-stat">
      <span class="cmp-stat-label">${label}</span>
      <div class="cmp-stat-pair">
        <div><small>Antes</small><span>${before}</span></div>
        <span class="cmp-arrow">→</span>
        <div><small>Depois</small><strong>${after}</strong></div>
      </div>
      <span class="cmp-delta ${good ? "is-good" : ""}">${delta}</span>
    </div>`;
  }

  function comparisonRow(item) {
    const catKey = CATEGORY_KEYS[item.category] || "sistema";
    const name = `<th scope="row" data-cat="${catKey}" title="${escapeHtml(item.detail || item.status)}">${escapeHtml(item.title)}</th>`;
    if (item.count_only) {
      const unit = COUNT_UNITS[item.id] || COUNT_UNITS.registry_cleanup;
      const removed = item.before_files - item.after_files;
      return `<tr>${name}<td>${item.before_files} ${unit.plural}</td><td>${item.after_files} ${unit.plural}</td><td class="${removed > 0 ? "is-good" : ""}">${removed > 0 ? `${removed} ${unit.done}` : "—"}</td></tr>`;
    }
    const freed = item.before_bytes - item.after_bytes;
    return `<tr>${name}<td>${escapeHtml(item.before_fmt)}</td><td>${escapeHtml(item.after_fmt)}</td><td class="${freed > 0 ? "is-good" : ""}">${freed > 0 ? formatBytes(freed) : "—"}</td></tr>`;
  }

  function buildComparisonHtml(cmp) {
    const { reclaimable, disk_free: disk, health } = cmp;
    const oneMb = 1024 * 1024;
    const healthDelta = health.after - health.before;
    const measured = cmp.items
      .filter((i) => i.measurable)
      .sort((a, b) => b.before_bytes - a.before_bytes);
    const others = cmp.items.filter((i) => !i.measurable);

    let hero = "";
    if (measured.some((i) => !i.count_only)) {
      const max = Math.max(1, reclaimable.before_bytes, reclaimable.after_bytes);
      const bar = (label, bytes, text, cls) => `<div class="cmp-hero-row">
          <span class="cmp-hero-label">${label}</span>
          <span class="cmp-hero-track"><span class="cmp-hero-bar ${cls}" style="width:${bytes > 0 ? Math.max(1.5, (bytes / max) * 100) : 0}%"></span></span>
          <strong>${escapeHtml(text)}</strong>
        </div>`;
      hero = `<div class="cmp-hero">
        <div class="cmp-hero-title">${
          reclaimable.delta_bytes < 0
            ? `Você liberou <strong>${escapeHtml(reclaimable.delta_fmt)}</strong>`
            : "Não houve espaço a liberar"
        }</div>
        <div class="cmp-hero-sub">Espaço ocupado pelos módulos executados</div>
        ${bar("Antes", reclaimable.before_bytes, reclaimable.before_fmt, "is-before")}
        ${bar("Depois", reclaimable.after_bytes, reclaimable.after_fmt, "is-after")}
      </div>`;
    }

    const stats = `<div class="cmp-stats">
      ${comparisonStat(
        "Espaço livre no disco C:",
        escapeHtml(disk.before_fmt),
        escapeHtml(disk.after_fmt),
        Math.abs(disk.delta_bytes) < oneMb
          ? "sem mudança"
          : `${disk.delta_bytes > 0 ? "+" : "−"}${escapeHtml(disk.delta_fmt)}`,
        disk.delta_bytes >= oneMb
      )}
      ${comparisonStat(
        "Saúde do PC (0 a 100)",
        String(health.before),
        String(health.after),
        healthDelta === 0 ? "sem mudança" : `${healthDelta > 0 ? "+" : ""}${healthDelta} pontos`,
        healthDelta > 0
      )}
    </div>`;

    const table = measured.length
      ? `<table class="cmp-table">
           <thead><tr><th scope="col">Módulo</th><th scope="col">Antes</th><th scope="col">Depois</th><th scope="col">Liberado</th></tr></thead>
           <tbody>${measured.map(comparisonRow).join("")}</tbody>
         </table>
         ${measured.some((i) => i.after_bytes > 0) ? `<p class="cmp-note">O que sobrou em "Depois" costuma estar em uso por programas abertos.</p>` : ""}`
      : "";

    const extra = others.length
      ? `<div class="cmp-section">Ajustes sem tamanho a medir</div>
         <div class="cmp-others">${others
           .map(
             (i) =>
               `<span class="status-pill status-pill--${i.status_key}" title="${escapeHtml(i.detail)}">${escapeHtml(i.title)}: ${escapeHtml(i.status)}</span>`
           )
           .join("")}</div>`
      : "";

    return `${hero}${stats}${table}${extra}`;
  }

  function openComparisonModal(summary = null) {
    const cmp = state.comparison;
    const rebootNote = summary?.needs_reboot
      ? summary.skipped_count > 0
        ? `<div class="modal-list"><strong>Aviso:</strong> etapas de reparo do Windows foram adiadas por reinício pendente e as demais seguiram normalmente. Reinicie o computador para concluir.</div>`
        : `<div class="modal-list"><strong>Aviso:</strong> ajustes de sistema/rede exigem reinicialização. Reinicie o computador para concluir.</div>`
      : "";
    showModal({
      title: summary ? "Otimização concluída" : "Antes e depois",
      subtitle: cmp ? `Última execução em ${cmp.finished_at}` : "Resumo da execução",
      tone: summary && summary.err_count > 0 ? "warn" : "ok",
      bodyHtml: `${summary ? `<p>${escapeHtml(summary.text)}</p>` : ""}${rebootNote}${cmp ? buildComparisonHtml(cmp) : ""}`,
      actions: [{ label: "Fechar", variant: "btn-primary" }],
      wide: Boolean(cmp),
    });
  }

  function handleScanClick() {
    if (state.busyMode === "scanning") {
      el.btnScan.disabled = true;
      el.btnScanLabel.textContent = "Cancelando...";
      api("/api/cancel", "POST").catch(() => {});
      return;
    }
    if (state.busyMode !== "idle") return;

    // Instant optimistic feedback so rapid double-clicks are prevented immediately
    state.busyMode = "scanning";
    state.liveScanTotals = { fmt: "Calculando...", files: 0 };
    state.statusMessage = "Iniciando análise do sistema...";
    state.progress = 10;
    state.tasks.forEach((t) => {
      t.live_progress = "";
      if (t.is_analyzable) {
        t.status = "Analisando...";
        t.status_key = "scanning";
      }
    });
    renderAll();

    api("/api/scan", "POST").catch(() => {
      state.busyMode = "idle";
      renderAll();
    });
  }

  function handleRunClick() {
    if (state.busyMode === "running") {
      api("/api/cancel", "POST").catch(() => {});
      return;
    }
    if (state.busyMode !== "idle") return;

    const selected = state.tasks.filter((t) => t.enabled);
    if (selected.length === 0) {
      showModal({
        title: "Nenhum módulo ligado",
        subtitle: "Selecione ao menos uma tarefa para continuar.",
        bodyHtml: "<p>Ative uma ou mais chaves <strong>Liga/Desliga</strong> ou escolha um dos perfis rápidos na barra lateral.</p>",
        actions: [{ label: "Entendi", variant: "btn-primary" }],
      });
      return;
    }

    const adminNeeded = selected.filter((t) => t.requires_admin);
    if (adminNeeded.length > 0 && !state.isAdmin) {
      const listHtml = adminNeeded.map((t) => `<div>• ${escapeHtml(t.title)}</div>`).join("");
      showModal({
        title: "Permissão de Administrador",
        subtitle: "Algumas opções marcadas precisam de acesso elevado.",
        tone: "warn",
        bodyHtml: `<p>Os módulos abaixo exigem execução como Administrador:</p><div class="modal-list">${listHtml}</div>`,
        actions: [
          { label: "Cancelar", variant: "btn-secondary" },
          {
            label: "Executar só padrão",
            variant: "btn-secondary",
            onClick: () => checkDisruptiveAndStart(true),
          },
          {
            label: "Reiniciar como Admin",
            variant: "btn-primary",
            onClick: () => triggerElevate(),
          },
        ],
      });
      return;
    }

    checkDisruptiveAndStart(false);
  }

  function checkDisruptiveAndStart(skipAdmin) {
    const toRun = state.tasks.filter(
      (t) => t.enabled && (!skipAdmin || !t.requires_admin || state.isAdmin)
    );
    if (toRun.length === 0) {
      showModal({
        title: "Nenhuma opção padrão disponível",
        subtitle: "Todas as opções selecionadas exigem Administrador.",
        tone: "warn",
        bodyHtml: "<p>Reinicie como Administrador ou ative módulos padrão como <strong>Cache NVIDIA</strong>, <strong>Temp do Usuário</strong> ou <strong>Limpar DNS</strong>.</p>",
        actions: [
          { label: "Fechar", variant: "btn-secondary" },
          { label: "Reiniciar como Admin", variant: "btn-primary", onClick: () => triggerElevate() },
        ],
      });
      return;
    }

    const disruptive = toRun.filter((t) => t.is_disruptive);
    if (disruptive.length > 0) {
      const listHtml = disruptive
        .map((t) => `<div>• <strong>${escapeHtml(t.title)}</strong> (${escapeHtml(t.badge_text)})</div>`)
        .join("");
      showModal({
        title: "Confirmar operações avançadas",
        subtitle: "Módulos selecionados podem reiniciar a rede ou levar vários minutos.",
        tone: "warn",
        bodyHtml: `<div class="modal-list">${listHtml}</div>`,
        actions: [
          { label: "Cancelar", variant: "btn-secondary" },
          {
            label: "Iniciar Otimização",
            variant: "btn-primary",
            onClick: () => executeRun(skipAdmin),
          },
        ],
      });
      return;
    }

    executeRun(skipAdmin);
  }

  async function executeRun(skipAdmin) {
    const selected = state.tasks.filter(
      (t) => t.enabled && (!skipAdmin || !t.requires_admin || state.isAdmin)
    );
    if (selected.some((t) => !t.is_analyzable) && !state.consoleOpen) {
      setConsoleOpen(true);
    }
    await api("/api/run", "POST", { skip_admin: skipAdmin });
  }

  async function triggerElevate() {
    try {
      const res = await api("/api/elevate", "POST");
      if (!res.elevated) {
        showModal({
          title: "Elevação cancelada",
          subtitle: "Não foi possível obter permissão de Administrador.",
          tone: "warn",
          bodyHtml: "<p>O prompt UAC do Windows foi cancelado ou bloqueado.</p>",
          actions: [{ label: "OK", variant: "btn-secondary" }],
        });
      }
    } catch {
      // Server shuts down when elevated instance launches
    }
  }

  function setConsoleOpen(open) {
    state.consoleOpen = open;
    el.consoleDrawer.hidden = !open;
  }

  function healthBody(id, data) {
    if (!data.ok) return `<p>${escapeHtml(data.message)}</p>`;
    const row = (name, sub, value, cls = "") =>
      `<div class="ram-proc-row"><div><span class="ram-proc-name">${escapeHtml(name)}</span><span class="ram-proc-sub">${escapeHtml(sub)}</span></div><span class="ram-proc-mem ${cls}">${escapeHtml(value)}</span></div>`;
    if (id === "disk_health") {
      return `<div class="ram-proc-list">${data.disks
        .map((d) => row(d.name, `${d.media} • ${d.size}`, d.status, `is-${d.tone}`))
        .join("")}</div>`;
    }
    const boots = data.boots.map((b) => row(b.date, "", `${b.seconds} s`)).join("");
    const delays = data.delays.length
      ? `<div class="cmp-section">O que mais atrasou</div><div class="ram-proc-list">${data.delays
          .map((d) => row(d.name, d.kind, `+${String(d.seconds).replace(".", ",")} s`))
          .join("")}</div>`
      : "";
    return `<div class="cmp-section">Últimas inicializações</div><div class="ram-proc-list">${boots}</div>${delays}`;
  }

  async function openHealthModal(id) {
    const item = HEALTH_ITEMS.find((h) => h.id === id);
    if (!item) return;
    showModal({
      title: item.title,
      subtitle: item.desc,
      bodyHtml: "<p>Consultando o Windows...</p>",
      actions: [{ label: "Fechar", variant: "btn-primary" }],
    });
    try {
      el.modalBody.innerHTML = healthBody(id, await api(item.path));
    } catch (err) {
      el.modalBody.innerHTML = `<p>Erro ao consultar: ${escapeHtml(err.message)}</p>`;
    }
  }

  async function revertTask(id, button) {
    button.disabled = true;
    const res = await api("/api/revert", "POST", { task_id: id }).catch(() => ({ ok: false }));
    if (res.ok) return;
    button.disabled = false;
    showModal({
      title: "Não foi possível desfazer",
      subtitle: "",
      tone: "warn",
      bodyHtml: `<p>${
        res.reason === "requires_admin"
          ? "Execute como Administrador para desfazer este ajuste."
          : "Veja o Console para detalhes."
      }</p>`,
      actions: [{ label: "OK", variant: "btn-secondary" }],
    });
  }

  // Cursor spotlight across module rows
  el.modulesList.addEventListener("mousemove", (ev) => {
    const row = ev.target instanceof Element ? ev.target.closest(".module-card") : null;
    if (!(row instanceof HTMLElement)) return;
    const rect = row.getBoundingClientRect();
    row.style.setProperty("--mx", `${ev.clientX - rect.left}px`);
    row.style.setProperty("--my", `${ev.clientY - rect.top}px`);
  });

  async function openTopRamModal() {
    showModal({
      title: "Top 5 consumidores de RAM",
      subtitle: "Processos ativos usando mais memória neste momento",
      tone: "info",
      bodyHtml: `<div class="ram-proc-list"><div class="ram-proc-row"><span class="ram-proc-name">Consultando processos...</span></div></div>`,
      actions: [{ label: "Fechar", variant: "btn-secondary" }],
    });

    async function refreshList() {
      try {
        const data = await api("/api/processes/top");
        const list = Array.isArray(data.processes) ? data.processes : [];
        el.modalBody.innerHTML = list.length
          ? `<div class="ram-proc-list">${list
              .map(
                (p) =>
                  `<div class="ram-proc-row"><div><span class="ram-proc-name">${escapeHtml(p.name)}</span>${
                    p.count > 1 ? `<span class="ram-proc-sub">(${p.count} processos)</span>` : ""
                  }</div><span class="ram-proc-mem">${escapeHtml(p.fmt)}</span></div>`
              )
              .join("")}</div>`
          : `<p>Nenhum processo retornado.</p>`;
      } catch (err) {
        el.modalBody.innerHTML = `<p>Erro ao consultar processos: ${escapeHtml(err.message)}</p>`;
      }
    }

    el.modalActions.innerHTML = "";
    const btnRef = document.createElement("button");
    btnRef.type = "button";
    btnRef.className = "btn btn-secondary";
    btnRef.textContent = "Atualizar";
    btnRef.addEventListener("click", refreshList);
    const btnClose = document.createElement("button");
    btnClose.type = "button";
    btnClose.className = "btn btn-primary";
    btnClose.textContent = "Fechar";
    btnClose.addEventListener("click", closeModal);
    el.modalActions.appendChild(btnRef);
    el.modalActions.appendChild(btnClose);
    await refreshList();
  }

  async function openStartupManagerModal() {
    showModal({
      title: "Aplicativos na Inicialização",
      subtitle: "Ative ou pause programas do usuário sem apagá-los (HKCU\\Run)",
      tone: "info",
      bodyHtml: `<div class="startup-list"><div class="startup-row"><span class="startup-name">Carregando...</span></div></div>`,
      actions: [{ label: "Fechar", variant: "btn-primary" }],
    });

    function paintStartupApps(apps) {
      renderStartupSummary(apps);
      if (!apps.length) {
        el.modalBody.innerHTML = `<p>Nenhum aplicativo configurado em HKCU\\Run para este usuário.</p>`;
        return;
      }
      el.modalBody.innerHTML = `<div class="startup-list">${apps
        .map(
          (app) => `<div class="startup-row">
            <div class="startup-info">
              <div class="startup-name">${escapeHtml(app.name)}</div>
              <div class="startup-cmd" title="${escapeHtml(app.command)}">${escapeHtml(app.command)}</div>
            </div>
            <label class="switch-wrap ${app.enabled ? "is-on" : ""}" title="${app.enabled ? "Ligado" : "Pausado"}">
              <input class="switch-input" type="checkbox" data-startup-name="${escapeHtml(app.name)}" ${app.enabled ? "checked" : ""} />
              <span class="switch-track"><span class="switch-thumb"></span></span>
            </label>
          </div>`
        )
        .join("")}</div>`;

      el.modalBody.querySelectorAll("[data-startup-name]").forEach((inp) => {
        inp.addEventListener("change", async () => {
          const name = inp.getAttribute("data-startup-name");
          if (!name) return;
          inp.disabled = true;
          try {
            const res = await api("/api/startup/toggle", "POST", { name, enabled: inp.checked });
            paintStartupApps(res.apps || []);
          } catch {
            inp.checked = !inp.checked;
            inp.disabled = false;
          }
        });
      });
    }

    try {
      const data = await api("/api/startup");
      paintStartupApps(Array.isArray(data.apps) ? data.apps : []);
    } catch (err) {
      el.modalBody.innerHTML = `<p>Erro ao ler aplicativos de inicialização: ${escapeHtml(err.message)}</p>`;
    }
  }

  function renderStartupSummary(apps) {
    const active = apps.filter((a) => a.enabled).length;
    el.startupSummary.textContent = apps.length
      ? `${active} de ${apps.length} programas ativos`
      : "Nenhum programa configurado";
  }

  // Event Bindings
  el.btnScan.addEventListener("click", handleScanClick);
  el.btnComparison.addEventListener("click", () => openComparisonModal());
  el.modulesList.addEventListener("click", (ev) => {
    const target = ev.target instanceof Element ? ev.target : null;
    const health = target?.closest("[data-health-id]");
    if (health) {
      openHealthModal(health.getAttribute("data-health-id"));
      return;
    }
    const revert = target?.closest("[data-revert-id]");
    if (revert) {
      revertTask(revert.getAttribute("data-revert-id"), revert);
      return;
    }
    const btn = target?.closest("[data-details-id]");
    if (!btn) return;
    const id = btn.getAttribute("data-details-id");
    if (!state.expanded.delete(id)) state.expanded.add(id);
    renderModules();
  });
  el.btnRun.addEventListener("click", handleRunClick);
  if (el.ramStatCard) {
    el.ramStatCard.addEventListener("click", openTopRamModal);
    el.ramStatCard.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openTopRamModal();
      }
    });
  }
  if (el.btnStartupManager) {
    el.btnStartupManager.addEventListener("click", openStartupManagerModal);
  }
  if (el.powerPills) {
    el.powerPills.querySelectorAll(".power-pill").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const mode = btn.getAttribute("data-power-mode");
        if (!mode) return;
        el.powerPills.querySelectorAll(".power-pill").forEach((b) => { b.disabled = true; });
        try {
          const info = await api("/api/power", "POST", { mode });
          renderPowerPlan(info);
          if (info.switched === false && info.error) {
            showModal({
              title: "Plano de energia",
              subtitle: "Não foi possível alterar automaticamente",
              tone: "warn",
              bodyHtml: `<p>${escapeHtml(info.error)}</p>`,
              actions: [{ label: "OK", variant: "btn-secondary" }],
            });
          }
        } catch (err) {
          el.statusText.textContent = `Erro ao alterar plano: ${err.message}`;
        } finally {
          el.powerPills.querySelectorAll(".power-pill").forEach((b) => { b.disabled = false; });
        }
      });
    });
  }
  if (el.btnCheckUpdate) {
    el.btnCheckUpdate.addEventListener("click", () => {
      renderUpdateBanner({
        stage: "checking",
        message: "Verificando atualizações no GitHub...",
        progress: 0,
        manual: true,
      });
      api("/api/update/check", "POST").catch(() => {
        renderUpdateBanner({
          stage: "error",
          message: "Falha ao solicitar verificação de atualização.",
          progress: 0,
          manual: true,
        });
      });
    });
  }
  if (el.updateInstallBtn) {
    el.updateInstallBtn.addEventListener("click", () => {
      el.updateInstallBtn.disabled = true;
      renderUpdateBanner({
        stage: "downloading",
        version: state.update?.version || "",
        progress: 0,
        message: "Preparando download do instalador...",
        url: state.update?.url || "",
        manual: true,
        can_install: true,
      });
      api("/api/update/install", "POST").then((res) => {
        if (!res || !res.started) {
          renderUpdateBanner({
            stage: "available",
            version: state.update?.version || "",
            progress: 0,
            message: res && res.reason === "busy_running"
              ? "Finalize a otimização antes de instalar a atualização."
              : "Não foi possível iniciar o instalador automático; abra a Release.",
            url: state.update?.url || "",
            manual: true,
            can_install: true,
          });
        }
      }).catch(() => {
        renderUpdateBanner({
          stage: "error",
          message: "Falha ao iniciar instalação da atualização.",
          progress: 0,
          manual: true,
        });
      });
    });
  }
  el.btnElevate.addEventListener("click", triggerElevate);
  el.btnToggleConsole.addEventListener("click", () => setConsoleOpen(!state.consoleOpen));
  if (el.btnSkipTask) {
    el.btnSkipTask.addEventListener("click", () => {
      if (!state.activeTask) return;
      el.btnSkipTask.disabled = true;
      el.btnSkipTask.textContent = "Pulando...";
      el.btnSkipTask.dataset.skippingFor = state.activeTask.id;
      api("/api/skip", "POST").catch(() => {
        el.btnSkipTask.disabled = false;
        el.btnSkipTask.textContent = "Pular etapa";
      });
    });
  }
  el.btnClearLog.addEventListener("click", () => api("/api/logs/clear", "POST").catch(() => {}));
  el.btnCopyLog.addEventListener("click", () => {
    const txt = state.logs.map((l) => `[${l.time}] ${l.text}`).join("\n");
    navigator.clipboard?.writeText(txt).catch(() => {});
  });

  document.querySelectorAll(".tab-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-pill").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      state.activeFilter = btn.getAttribute("data-filter") || "ALL";
      el.modulesList.scrollTop = 0;
      renderModules();
    });
  });

  window.addEventListener("resize", positionTabGlider);

  document.querySelectorAll(".preset-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const preset = btn.getAttribute("data-preset");
      if (preset) api("/api/preset", "POST", { preset }).catch(() => {});
    });
  });

  el.modulesList.addEventListener("change", (ev) => {
    const input = ev.target;
    if (!(input instanceof HTMLInputElement)) return;
    const taskId = input.getAttribute("data-toggle-id");
    if (!taskId) return;
    api("/api/toggle", "POST", { task_id: taskId, enabled: input.checked }).catch(() => {});
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !el.modalBackdrop.hidden) closeModal();
  });

  window.addEventListener("pagehide", () => {
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`/api/shutdown?t=${encodeURIComponent(AUTH_TOKEN)}`);
    }
  });

  function connectSSE() {
    const es = new EventSource(`/api/events?t=${encodeURIComponent(AUTH_TOKEN)}`);

    es.addEventListener("state", (ev) => {
      const data = JSON.parse(ev.data);
      if (data.busy_mode) state.busyMode = data.busy_mode;
      if (typeof data.progress === "number") state.progress = data.progress;
      if (data.status_message) state.statusMessage = data.status_message;
      if ("active_task" in data) state.activeTask = data.active_task;
      if (data.task_statuses) {
        state.tasks.forEach((t) => {
          const st = data.task_statuses[t.id];
          if (st) {
            t.status = st.status;
            t.status_key = st.status_key;
            t.detail = st.detail || "";
            t.progress = typeof st.progress === "number" ? st.progress : null;
            t.live_progress = "";
          }
        });
      }
      renderHeaderAndBusy();
      renderTelemetry();
      renderModules();
      renderActiveTaskUI();
      syncActiveTaskTicker();
    });

    es.addEventListener("toggles", (ev) => {
      const data = JSON.parse(ev.data);
      if (data.toggles) {
        state.tasks.forEach((t) => {
          if (typeof data.toggles[t.id] === "boolean") t.enabled = data.toggles[t.id];
        });
      }
      if (data.status_message) state.statusMessage = data.status_message;
      renderHeaderAndBusy();
      renderModules();
    });

    es.addEventListener("task_scan_start", (ev) => {
      const data = JSON.parse(ev.data);
      const task = state.tasks.find((t) => t.id === data.task_id);
      if (task) {
        task.status = data.status;
        task.status_key = data.status_key;
        task.live_progress = "Varrendo pasta...";
      }
      if (data.status_message) state.statusMessage = data.status_message;
      if (typeof data.progress === "number") state.progress = data.progress;
      renderHeaderAndBusy();
      renderTelemetry();
      renderModules();
    });

    es.addEventListener("task_scan_progress", (ev) => {
      const data = JSON.parse(ev.data);
      const task = state.tasks.find((t) => t.id === data.task_id);
      const liveText = `${data.total_fmt} • ${data.file_count} arquivos...`;
      if (task) task.live_progress = liveText;
      const metricNode = document.querySelector(`[data-metric-for="${data.task_id}"]`);
      if (metricNode) metricNode.textContent = liveText;

      state.liveScanTotals = {
        fmt: data.running_reclaimable_fmt || data.total_fmt,
        files: data.running_reclaimable_files ?? data.file_count,
      };
      if (data.status_message) {
        state.statusMessage = data.status_message;
        el.statusText.textContent = data.status_message;
        el.gaugeCaption.textContent = data.status_message;
      }
      el.reclaimBytes.textContent = state.liveScanTotals.fmt;
      el.reclaimFiles.textContent = `${state.liveScanTotals.files} arqs`;
      if (typeof data.progress === "number") {
        applyLiveProgress(data.progress);
      }
    });

    es.addEventListener("task_scan", (ev) => {
      const data = JSON.parse(ev.data);
      const task = state.tasks.find((t) => t.id === data.task_id);
      if (task) {
        task.scan = data.scan;
        task.status = data.status;
        task.status_key = data.status_key;
        task.live_progress = "";
        if ("detail" in data) task.detail = data.detail;
      }
      if (typeof data.progress === "number") state.progress = data.progress;
      renderHeaderAndBusy();
      renderModules();
    });

    es.addEventListener("scan_cancelled", (ev) => {
      const data = JSON.parse(ev.data);
      state.busyMode = "idle";
      state.liveScanTotals = null;
      state.progress = data.progress ?? 0;
      state.statusMessage = data.status_message || "Análise cancelada.";
      if (data.task_statuses) {
        state.tasks.forEach((t) => {
          t.live_progress = "";
          const st = data.task_statuses[t.id];
          if (st) {
            t.status = st.status;
            t.status_key = st.status_key;
          }
        });
      }
      renderAll();
    });

    es.addEventListener("scan_done", (ev) => {
      const data = JSON.parse(ev.data);
      state.hasScannedOnce = true;
      state.liveScanTotals = null;
      state.busyMode = data.busy_mode || "idle";
      state.progress = data.progress ?? 100;
      state.statusMessage = data.status_message || state.statusMessage;
      state.snapshot = data.snapshot || state.snapshot;
      renderAll();
    });

    es.addEventListener("task_start", (ev) => {
      const data = JSON.parse(ev.data);
      const task = state.tasks.find((t) => t.id === data.task_id);
      const taskProg = typeof data.task_progress === "number" ? data.task_progress : null;
      if (task) {
        task.status = data.status;
        task.status_key = data.status_key;
        task.detail = "";
        task.progress = taskProg;
      }
      state.activeTask = {
        id: data.task_id,
        title: data.title || (task ? task.title : data.task_id),
        idx: data.idx || 1,
        total: data.total || 1,
        progress: taskProg,
        started_at: typeof data.started_at === "number" ? data.started_at : Date.now() / 1000,
        last_output_at: typeof data.last_output_at === "number" ? data.last_output_at : Date.now() / 1000,
      };
      if (typeof data.progress === "number") state.progress = data.progress;
      if (data.status_message) state.statusMessage = data.status_message;
      renderHeaderAndBusy();
      renderModules();
      renderActiveTaskUI();
      syncActiveTaskTicker();
    });

    es.addEventListener("task_done", (ev) => {
      const data = JSON.parse(ev.data);
      const task = state.tasks.find((t) => t.id === data.task_id);
      if (task) {
        task.status = data.status;
        task.status_key = data.status_key;
        task.detail = data.detail || "";
        if (typeof data.task_progress === "number") {
          task.progress = data.task_progress;
        }
      }
      finalizeCmdBar(
        data.task_id,
        typeof data.task_progress === "number" ? data.task_progress : task?.progress,
        data.status_key,
        data.status ? `(${data.status})` : ""
      );
      if (state.activeTask && state.activeTask.id === data.task_id) {
        state.activeTask = null;
      }
      if (typeof data.progress === "number") state.progress = data.progress;
      renderHeaderAndBusy();
      renderModules();
      renderActiveTaskUI();
      syncActiveTaskTicker();
    });

    es.addEventListener("run_done", (ev) => {
      const data = JSON.parse(ev.data);
      state.busyMode = "idle";
      state.progress = 100;
      state.activeTask = null;
      state.statusMessage = data.status_message || state.statusMessage;
      state.lastCleanAt = data.last_clean_at || state.lastCleanAt;
      state.lastFreedFmt = data.last_freed_fmt || state.lastFreedFmt;
      state.comparison = data.comparison || null;
      renderAll();

      if (data.summary) openComparisonModal(data.summary);
    });

    es.addEventListener("snapshot", (ev) => {
      const data = JSON.parse(ev.data);
      if (data.snapshot) {
        state.snapshot = data.snapshot;
        state.hasScannedOnce = true;
        renderTelemetry();
        renderInsight();
      }
    });

    es.addEventListener("log", (ev) => {
      appendLogEntry(JSON.parse(ev.data));
      if (state.activeTask) {
        state.activeTask.last_output_at = Date.now() / 1000;
      }
    });

    es.addEventListener("logs_cleared", () => {
      state.logs = [];
      renderLogs();
    });

    es.addEventListener("status", (ev) => {
      const data = JSON.parse(ev.data);
      if (data.status_message) {
        state.statusMessage = data.status_message;
        renderHeaderAndBusy();
      }
    });

    es.addEventListener("progress", (ev) => {
      const data = JSON.parse(ev.data);
      if (typeof data.progress === "number") {
        applyLiveProgress(data.progress);
      }
      if (data.task_id && typeof data.task_progress === "number") {
        const task = state.tasks.find((t) => t.id === data.task_id);
        if (task) task.progress = data.task_progress;
        if (state.activeTask && state.activeTask.id === data.task_id) {
          state.activeTask.progress = data.task_progress;
          if (typeof data.last_output_at === "number") {
            state.activeTask.last_output_at = data.last_output_at;
          }
          renderActiveTaskUI();
        }
      }
    });

    es.addEventListener("power_plan", (ev) => {
      renderPowerPlan(JSON.parse(ev.data));
    });

    es.addEventListener("update_status", (ev) => {
      const upd = JSON.parse(ev.data);
      renderUpdateBanner(upd);
      if (upd.stage === "restarting") {
        setTimeout(() => {
          try {
            window.close();
          } catch {}
        }, 900);
      }
    });

    es.onerror = () => {
      // EventSource automatically reconnects if the backend is alive
    };
  }

  async function init() {
    const initial = await api("/api/state");
    state.isAdmin = Boolean(initial.is_admin);
    state.busyMode = initial.busy_mode || "idle";
    state.progress = initial.progress || 0;
    state.statusMessage = initial.status_message || "Pronto.";
    state.tasks = initial.tasks || [];
    state.activeTask = initial.active_task || null;
    state.update = initial.update || null;
    state.powerPlan = initial.power_plan || null;
    state.snapshot = initial.snapshot || null;
    state.lastCleanAt = initial.last_clean_at || "";
    state.lastFreedFmt = initial.last_freed_fmt || "";
    state.logs = initial.logs || [];
    state.comparison = initial.last_comparison || null;
    state.hasScannedOnce = Boolean(initial.has_session_scan);
    el.appVersion.textContent = `v${initial.app_version || "2.3.0"}`;

    renderAll();
    connectSSE();
    api("/api/startup")
      .then((data) => renderStartupSummary(Array.isArray(data.apps) ? data.apps : []))
      .catch(() => {});
    if (state.busyMode === "idle" && !state.hasScannedOnce) {
      handleScanClick();
    }
  }

  init().catch((err) => {
    el.statusText.textContent = `Erro ao inicializar interface: ${err.message}`;
  });
})();
