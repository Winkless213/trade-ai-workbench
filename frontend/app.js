/* TradeFlow 5.0 全局控制器（账号登录 · 企业工作空间 · 询盘与订单跟进 · 查单链接 · 主题与语言切换） */
(() => {
  const AUTH_KEY = "tradeflow_v5_session";
  const savedSess = (() => { try { return JSON.parse(localStorage.getItem(AUTH_KEY) || "null"); } catch { return null; } })();

  const state = {
    session: savedSess, authState: { mode: "login", email: "", password: "" },
    lpState: { roleTab: "boss", yearly: false },
    trackToken: "", trackData: null, inviteToken: "", inviteData: null,
    nav: "orders", activeCaseId: "", stage: 1, liveBackend: false, bellOpen: false,
    orders: [], funnel: null, financeData: null, masterData: null, adminData: null, standardCatalog: [], assignables: { sales_team: [], procurement_team: [] }, notifications: [], memos: [], portalInquiries: [],
    dashState: {
      todoBucket: "all", searchKw: "", standaloneCleanDoc: null, masterTab: "products", adminTab: "company", portalCaseId: "",
      plannerState: {
        ctype: "20GP",
        packMode: "grouped",
        rows: [
          { model: "BOX-A", carton_l_cm: 58, carton_w_cm: 42, carton_h_cm: 38, carton_kg: 19, cartons: 120, allow_stack: true },
          { model: "BOX-B", carton_l_cm: 48, carton_w_cm: 36, carton_h_cm: 32, carton_kg: 14, cartons: 80, allow_stack: true },
        ],
        result: null,
        dirty: false,
        loading: false,
        autoSynced: false,
        view: { yaw: 0.62, pitch: 0.44, zoom: 1, maxZ: 239, highlightSku: "", hoverKey: "" },
      },
    },
    modalState: null, orderUi: {},
  };

  let toastTimer = null, bellCloseTimer = null, swapRaf1 = 0, swapRaf2 = 0;
  let activeThemeVt = null, themeVtSeq = 0, lastThemeVtAt = 0;
  let prevNavKey = "", prevCaseKey = "", prevStageNum = 1;
  const modalTimers = new Map();
  const SWR_STALE_MS = 25000;
  const WORKSPACE_SCRIPTS = [
    "deliverables.js?v=8.4",
    "dashboard.js?v=12.0",
    "finance_view.js?v=11.2",
    "admin_portal.js?v=11.2",
    "stage1.js?v=11.6",
    "stage2.js?v=8.4",
    "stage3.js?v=11.2",
    "stage4_fulfill.js?v=12.0",
    "stage4.js?v=12.0",
    "ai_copilot.js?v=11.6",
  ];
  let wsScriptsReady = !!(window.DashboardView && window.FinanceView && window.AdminPortalView && window.Stage1View);
  let wsScriptsPromise = null;
  let loadedSessionToken = "";
  let lastWorkspaceRefreshAt = 0;
  let refreshInFlight = null;
  let refreshInFlightToken = "";
  const perfDiag = {
    wsScriptsStatus: wsScriptsReady ? "ready" : "idle",
    wsScriptsLoaded: wsScriptsReady ? WORKSPACE_SCRIPTS.length : 0,
    wsScriptsFailedSrc: "",
    instantRouteHits: 0,
    swrRefreshes: 0,
    swrDeferredForFocus: 0,
  };
  window.__TF_PERF_DIAG = perfDiag;

  function ensureWorkspaceScripts() {
    if (wsScriptsReady) return Promise.resolve(true);
    if (wsScriptsPromise) return wsScriptsPromise;
    perfDiag.wsScriptsStatus = "loading";
    perfDiag.wsScriptsFailedSrc = "";
    wsScriptsPromise = Promise.all(WORKSPACE_SCRIPTS.map(src => new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[data-ws-src="${src}"]`);
      if (existing?.dataset.loaded === "1") return resolve();
      if (existing) existing.remove();
      const s = document.createElement("script");
      s.src = src;
      s.async = false;
      s.dataset.wsSrc = src;
      s.onload = () => {
        s.dataset.loaded = "1";
        perfDiag.wsScriptsLoaded += 1;
        resolve();
      };
      s.onerror = () => reject(new Error(src));
      document.body.appendChild(s);
    }))).then(() => {
      wsScriptsReady = true;
      perfDiag.wsScriptsStatus = "ready";
      return true;
    }).catch(err => {
      wsScriptsPromise = null;
      perfDiag.wsScriptsStatus = "error";
      perfDiag.wsScriptsFailedSrc = err?.message || "unknown";
      console.error("[TradeFlow] Workspace script load failed:", err);
      toast(tr("工作台模块加载失败，请刷新重试", "Workspace module failed to load, please retry"));
      return false;
    });
    return wsScriptsPromise;
  }

  function warmWorkspaceScriptsIdle() {
    if (wsScriptsReady || wsScriptsPromise) return;
    const run = () => { if (state.nav === "login" || state.session?.token) ensureWorkspaceScripts(); };
    if (window.requestIdleCallback) window.requestIdleCallback(run, { timeout: 1800 });
    else setTimeout(run, 350);
  }

  function isWorkspaceNav(navKey = state.nav) {
    return !!state.session?.token && !["public_track", "public_invite", "landing", "login"].includes(navKey);
  }

  function hasActiveUserInput() {
    const ae = document.activeElement;
    if (ae && ae !== document.body && ae.matches?.("input, textarea, select, [contenteditable='true']")) return true;
    return ["newOrderModal", "docModal", "profileModal"].some(id => {
      const m = document.getElementById(id);
      return m && !m.hidden;
    });
  }
  const prefersReduced = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const hdrs = () => ({ "Content-Type": "application/json", ...(state.session?.token ? { Authorization: `Bearer ${state.session.token}` } : {}) });

  const ALLOWED_NAVS = {
    ceo: ["orders", "order_detail", "finance", "master", "cleaner", "planner", "admin"],
    sales_manager: ["orders", "order_detail", "finance", "master", "cleaner", "planner"],
    sales: ["orders", "order_detail", "finance", "master", "cleaner", "planner"],
    procurement_manager: ["orders", "order_detail", "master", "cleaner", "planner"],
    procurement: ["orders", "order_detail", "master", "cleaner", "planner"],
    finance: ["orders", "order_detail", "finance", "master"],
  };

  function getNavLabel(navKey, role) {
    const isProc = window.TF_ROLES?.isProc(role);
    if (navKey === "orders" || navKey === "order_detail") {
      if (isProc) return tr("寻源与跟单", "Sourcing & Orders");
      if (role === "finance") return tr("订单与单证", "Orders & Docs");
      return tr("询盘与订单", "Inquiries & Orders");
    }
    if (navKey === "review") return tr("待我审核", "Pending Review");
    if (navKey === "pool") return tr("待认领询盘", "Unclaimed Inquiries");
    if (navKey === "finance") return tr("收付款", "Treasury");
    if (navKey === "master") return isProc ? tr("商品与工厂", "Products & Factories") : tr("客商与商品", "Directory");
    if (navKey === "cleaner") return tr("规格书清理", "Datasheet Clean");
    if (navKey === "planner") return tr("装柜测算", "Load Planner");
    if (navKey === "admin") return tr("企业设置", "Company Settings");
    return tr("询盘与订单", "Inquiries & Orders");
  }

  function isNavAllowed(navKey, role) {
    const allowed = ALLOWED_NAVS[role] || ALLOWED_NAVS.sales;
    return allowed.includes(navKey);
  }

  function enforceRoleRoute(role, notify = false) {
    if (["public_track", "public_invite", "landing", "login"].includes(state.nav)) return;
    if (!isNavAllowed(state.nav, role)) {
      state.nav = "orders";
      setHash("#/orders");
      if (notify) toast(tr("当前角色无权访问该页面，已返回工作台", "Restricted for your role; returned to workspace"));
    }
  }

  function saveSession(sess) {
    state.session = sess;
    if (sess) {
      window.TF_PREFS.role = sess.user.role;
      try { localStorage.setItem(AUTH_KEY, JSON.stringify(sess)); } catch {}
    } else {
      loadedSessionToken = "";
      lastWorkspaceRefreshAt = 0;
      try { localStorage.removeItem(AUTH_KEY); } catch {}
    }
  }

  function showModal(id) {
    const el = document.getElementById(id);
    if (!el) return;
    if (modalTimers.has(id)) { clearTimeout(modalTimers.get(id)); modalTimers.delete(id); }
    el.classList.remove("closing"); el.hidden = false;
  }

  function hideModal(id) {
    const el = document.getElementById(id);
    if (!el || el.hidden) return;
    if (prefersReduced()) { el.classList.remove("closing"); el.hidden = true; return; }
    if (modalTimers.has(id)) clearTimeout(modalTimers.get(id));
    el.classList.add("closing");
    modalTimers.set(id, setTimeout(() => { el.classList.remove("closing"); el.hidden = true; modalTimers.delete(id); }, 165));
  }

  function swingBellIcon() {
    const svg = document.querySelector("#bellBtn .tf-icon");
    if (svg?.animate && !prefersReduced()) {
      svg.getAnimations().forEach(a => a.cancel());
      svg.animate([{ transform: "rotate(0deg)" }, { transform: "rotate(18deg)" }, { transform: "rotate(-15deg)" }, { transform: "rotate(10deg)" }, { transform: "rotate(-5deg)" }, { transform: "rotate(0deg)" }], { duration: 540, easing: "cubic-bezier(0.36, 0.07, 0.19, 0.97)" });
    }
  }

  function closeBellAnimated() {
    if (!state.bellOpen) return;
    state.bellOpen = false;
    const pop = document.getElementById("bellPopover");
    if (!pop || pop.hidden || prefersReduced()) { if (pop) { pop.classList.remove("closing"); pop.hidden = true; } return; }
    clearTimeout(bellCloseTimer); pop.classList.add("closing");
    bellCloseTimer = setTimeout(() => { pop.classList.remove("closing"); pop.hidden = true; bellCloseTimer = null; }, 145);
  }

  function spinThemeIcon(btnEl) {
    const svg = btnEl?.querySelector?.(".tf-icon");
    if (svg?.animate && !prefersReduced()) {
      svg.getAnimations().forEach(a => a.cancel());
      svg.animate(
        [
          { transform: "rotate(-45deg) scale(0.84)", opacity: 0.55 },
          { transform: "rotate(0deg) scale(1)", opacity: 1 },
        ],
        { duration: 170, easing: "cubic-bezier(0.22, 1, 0.36, 1)" }
      );
    }
  }

  function runInstantSurfaceSwap(applyFn) {
    const rootEl = document.documentElement;
    if (swapRaf1) { cancelAnimationFrame(swapRaf1); swapRaf1 = 0; }
    if (swapRaf2) { cancelAnimationFrame(swapRaf2); swapRaf2 = 0; }
    rootEl.classList.add("theme-instant-swap");
    applyFn();
    swapRaf1 = requestAnimationFrame(() => {
      swapRaf1 = 0;
      swapRaf2 = requestAnimationFrame(() => {
        swapRaf2 = 0;
        rootEl.classList.remove("theme-instant-swap");
      });
    });
  }

  function runThemeReveal(originEl, applyFn) {
    const now = performance.now();
    const rapid = now - lastThemeVtAt < 240;
    lastThemeVtAt = now;
    if (prefersReduced() || !document.startViewTransition || rapid) {
      if (activeThemeVt) { try { activeThemeVt.skipTransition(); } catch {} activeThemeVt = null; }
      document.documentElement.removeAttribute("data-vt");
      runInstantSurfaceSwap(applyFn);
      return;
    }
    const rect = originEl?.getBoundingClientRect ? originEl.getBoundingClientRect() : null;
    const cx = rect ? Math.round(rect.left + rect.width / 2) : Math.max(0, window.innerWidth - 140);
    const cy = rect ? Math.round(rect.top + rect.height / 2) : 32;
    const maxR = Math.ceil(Math.hypot(Math.max(cx, window.innerWidth - cx), Math.max(cy, window.innerHeight - cy)));

    const mySeq = ++themeVtSeq;
    if (activeThemeVt) { try { activeThemeVt.skipTransition(); } catch {} }
    const rootEl = document.documentElement;
    rootEl.classList.add("theme-instant-swap");
    rootEl.setAttribute("data-vt", "reveal");

    let vt;
    try {
      vt = document.startViewTransition(() => { applyFn(); });
    } catch {
      rootEl.removeAttribute("data-vt");
      runInstantSurfaceSwap(applyFn);
      return;
    }
    activeThemeVt = vt;

    let revealAnim = null;
    vt.ready.then(() => {
      if (mySeq !== themeVtSeq) return;
      revealAnim = rootEl.animate(
        { clipPath: [`circle(0px at ${cx}px ${cy}px)`, `circle(${maxR}px at ${cx}px ${cy}px)`] },
        { duration: 380, easing: "cubic-bezier(0.22, 1, 0.36, 1)", pseudoElement: "::view-transition-new(root)" }
      );
    }).catch(() => {});

    vt.finished.finally(() => {
      if (revealAnim) { try { revealAnim.cancel(); } catch {} }
      if (mySeq === themeVtSeq) {
        activeThemeVt = null;
        rootEl.removeAttribute("data-vt");
        rootEl.classList.remove("theme-instant-swap");
      }
    });
  }

  function toggleThemeAnimated(originEl) {
    const next = window.TF_PREFS.theme === "dark" ? "light" : "dark";
    const btn = originEl || document.getElementById("themeBtn") || document.getElementById("extThemeBtn");
    runThemeReveal(btn, () => {
      window.savePrefs({ theme: next });
      const iconHtml = next === "dark" ? icon("sun", 15) : icon("moon", 15);
      const wsBtn = document.getElementById("themeBtn");
      const extBtn = document.getElementById("extThemeBtn");
      if (wsBtn) { wsBtn.innerHTML = iconHtml; spinThemeIcon(wsBtn); }
      if (extBtn) { extBtn.innerHTML = iconHtml; spinThemeIcon(extBtn); }
    });
  }

  function toggleLangAnimated() {
    const nextLang = window.TF_PREFS.lang === "en" ? "zh" : "en";
    const now = performance.now();
    if (prefersReduced() || !document.startViewTransition || (activeThemeVt && now - lastThemeVtAt < 160)) {
      runInstantSurfaceSwap(() => {
        window.savePrefs({ lang: nextLang });
        const keepNav = prevNavKey; renderAll(); prevNavKey = keepNav;
      });
      return;
    }
    lastThemeVtAt = now;
    const mySeq = ++themeVtSeq;
    if (activeThemeVt) { try { activeThemeVt.skipTransition(); } catch {} }
    const rootEl = document.documentElement;
    rootEl.classList.add("theme-instant-swap");
    rootEl.setAttribute("data-vt", "fade");
    const vt = document.startViewTransition(() => {
      window.savePrefs({ lang: nextLang });
      const keepNav = prevNavKey; renderAll(); prevNavKey = keepNav;
    });
    activeThemeVt = vt;
    vt.finished.finally(() => {
      if (mySeq === themeVtSeq) {
        activeThemeVt = null;
        rootEl.removeAttribute("data-vt");
        rootEl.classList.remove("theme-instant-swap");
      }
    });
  }

  function toast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg; el.hidden = false;
    if (el.animate && !prefersReduced()) {
      el.getAnimations().forEach(a => a.cancel());
      const xShift = window.innerWidth > 640 ? "-50%" : "0px";
      el.animate([{ opacity: 0.4, transform: `translate(${xShift}, 10px) scale(0.96)` }, { opacity: 1, transform: `translate(${xShift}, 0) scale(1)` }], { duration: 220, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
    }
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.hidden = true; }, 3100);
  }

  function setHash(h) { if (location.hash !== h) history.replaceState(null, "", h); }
  function getOrder(id) { return state.orders.find(o => o.case_id === (id || state.activeCaseId)) || state.orders[0]; }
  function getUiState(o) {
    if (!state.orderUi[o.case_id]) {
      state.orderUi[o.case_id] = {
        showRejected: false, customCompliance: null, customComplianceQ: "", docPage: 2, showInlineUpload: false, uploadedDoc: null,
        maskPii: false, adoptedFix: false, draftText: "", draftAudit: null, overridePack: null, containerOpts: [], containerOptsLoaded: false,
        packView: { yaw: 0.62, pitch: 0.44, zoom: 1, maxZ: o.stage4_pack?.container_dims_cm?.H || 239, highlightSku: "", hoverKey: "" },
      };
    }
    return state.orderUi[o.case_id];
  }

  async function refreshAllData() {
    if (state.nav === "public_invite" && state.inviteToken) {
      try {
        const ri = await fetch(`/api/public/invite/${encodeURIComponent(state.inviteToken)}`, { cache: "no-store" });
        state.inviteData = ri.ok ? await ri.json() : { error: (await ri.json()).detail || "Invalid invite" };
      } catch { state.inviteData = { error: "Offline" }; }
      return;
    }
    if (state.nav === "public_track" && state.trackToken) {
      try {
        const rt = await fetch(`/api/public/track/${encodeURIComponent(state.trackToken)}`, { cache: "no-store" });
        state.trackData = rt.ok ? await rt.json() : { error: (await rt.json()).detail || "Invalid link" };
      } catch { state.trackData = { error: "Offline" }; }
      return;
    }
    const curToken = state.session?.token || "";
    if (!curToken) return;
    if (refreshInFlight && refreshInFlightToken === curToken) return refreshInFlight;
    const reqRole = state.session?.user?.role || "";
    const isProcReq = window.TF_ROLES?.isProc(reqRole);
    const isMgrReq = window.TF_ROLES?.isManagerOrCeo(reqRole);
    refreshInFlightToken = curToken;
    refreshInFlight = (async () => {
      try {
        const [ro, rf, rm, rn, ra, rp, rc, rt] = await Promise.all([
          fetch("/api/orders", { headers: hdrs(), cache: "no-store" }),
          isProcReq ? Promise.resolve(null) : fetch("/api/finance", { headers: hdrs(), cache: "no-store" }),
          fetch("/api/master-data", { headers: hdrs(), cache: "no-store" }),
          fetch("/api/notifications", { headers: hdrs(), cache: "no-store" }),
          fetch("/api/admin", { headers: hdrs(), cache: "no-store" }),
          isProcReq ? Promise.resolve(null) : fetch("/api/portal-inquiries", { headers: hdrs(), cache: "no-store" }),
          fetch("/api/catalog/standard", { headers: hdrs(), cache: "no-store" }),
          isMgrReq ? fetch("/api/team/assignables", { headers: hdrs(), cache: "no-store" }) : Promise.resolve(null),
        ]);
        if (state.session?.token !== curToken) return;
        if (ro.status === 401) {
          saveSession(null);
          toast(tr("登录已失效，请重新登录", "Session expired, please sign in"));
          setHash("#/login"); return;
        }
        if (!ro.ok) throw new Error("offline");
        const od = await ro.json();
        state.orders = od.orders || [];
        state.funnel = od.funnel || null;
        if (od.user) saveSession({ token: curToken, user: od.user });
        state.financeData = rf && rf.ok ? await rf.json() : null;
        state.masterData = rm.ok ? await rm.json() : null;
        const nf = rn.ok ? await rn.json() : {};
        state.notifications = nf.notifications || [];
        state.memos = nf.memos || [];
        state.adminData = ra.ok ? await ra.json() : null;
        state.portalInquiries = rp && rp.ok ? ((await rp.json()).inquiries || []) : [];
        state.standardCatalog = rc && rc.ok ? ((await rc.json()).items || []) : [];
        state.assignables = rt && rt.ok ? await rt.json() : { sales_team: [], procurement_team: [] };
        state.liveBackend = true;
        loadedSessionToken = curToken;
        lastWorkspaceRefreshAt = Date.now();
      } catch {
        if (state.session?.token !== curToken) return;
        const r = await fetch("data/showcase_bundle.json", { cache: "no-store" });
        const b = await r.json();
        state.orders = b.cases.map(c => ({ ...c, workflow: { order_status: "待核价", margin_pct: 22, fx_rate: 7.2, port_fee_cny: 3200, selected_supplier_idx: 0 }, fulfillment: { currency: "USD", incoterm: "FOB", production_stage: "placed", shipment_status: "Pending" } }));
        state.liveBackend = false;
        loadedSessionToken = curToken;
        lastWorkspaceRefreshAt = Date.now();
      } finally {
        if (refreshInFlightToken === curToken) {
          refreshInFlight = null;
          refreshInFlightToken = "";
        }
      }
      if (!state.orders.some(x => x.case_id === state.activeCaseId)) state.activeCaseId = state.orders[0]?.case_id || "";
    })();
    return refreshInFlight;
  }

  function refreshWorkspaceSilently() {
    const startToken = state.session?.token || "";
    if (!startToken || refreshInFlight) return;
    perfDiag.swrRefreshes += 1;
    refreshAllData().then(() => {
      if (!isWorkspaceNav() || state.session?.token !== startToken || !wsScriptsReady) return;
      if (hasActiveUserInput()) {
        perfDiag.swrDeferredForFocus += 1;
        renderChrome();
        return;
      }
      const keepNav = prevNavKey;
      renderAll();
      prevNavKey = keepNav;
    });
  }

  async function enterOrSyncWorkspace({ forceRefresh = false } = {}) {
    const curToken = state.session?.token || "";
    if (!curToken) { renderAll(); return; }
    const hasWarmCache = !forceRefresh && loadedSessionToken === curToken;
    if (hasWarmCache && wsScriptsReady) {
      perfDiag.instantRouteHits += 1;
      renderAll();
      if (Date.now() - lastWorkspaceRefreshAt > SWR_STALE_MS) refreshWorkspaceSilently();
      return;
    }
    const [scriptsOk] = await Promise.all([
      ensureWorkspaceScripts(),
      hasWarmCache ? Promise.resolve() : refreshAllData(),
    ]);
    if (!scriptsOk) return;
    renderAll();
    if (hasWarmCache && Date.now() - lastWorkspaceRefreshAt > SWR_STALE_MS) refreshWorkspaceSilently();
  }

  const safeJson = async r => {
    try { return await r.json(); }
    catch { return { detail: r.status >= 500 ? tr("服务器繁忙或异常，请稍后重试", "Server error, please retry") : `HTTP ${r.status}` }; }
  };

  async function saveOrderPatch(caseId, patch) {
    const r = await fetch(`/api/orders/${caseId}`, { method: "PATCH", headers: hdrs(), body: JSON.stringify(patch) });
    const d = await safeJson(r);
    if (!r.ok) return toast(d.detail || "Permission denied");
    const idx = state.orders.findIndex(x => x.case_id === caseId);
    if (idx >= 0) state.orders[idx] = d;
    renderAll();
  }

  async function doOrderAction(caseId, action, payload) {
    const r = await fetch(`/api/orders/${caseId}/action`, { method: "POST", headers: hdrs(), body: JSON.stringify({ action, ...payload }) });
    const d = await safeJson(r);
    if (!r.ok) return toast(d.detail || "Action blocked");
    toast(tr("已更新", "Saved"));
    await refreshAllData(); renderAll();
  }

  async function saveBomAndRepack(caseId, nextBom) {
    const o = getOrder(caseId);
    const r = await fetch(`/api/cases/${caseId}/pack`, { method: "POST", headers: hdrs(), body: JSON.stringify({ container_type: o.stage4_pack.container_type, pack_mode: "grouped", custom_bom: nextBom, persist: true }) });
    const d = await safeJson(r);
    if (!r.ok) return toast(d.detail || tr("排柜参数无效", "Invalid packing parameters"));
    await refreshAllData();
    if (state.orderUi[caseId]) state.orderUi[caseId].containerOptsLoaded = false;
    toast(tr("已保存并更新排柜", "Saved & updated packing"));
    openOrder(caseId, 5);
  }

  async function removeOrder(caseId) {
    await fetch(`/api/orders/${caseId}`, { method: "DELETE", headers: hdrs() });
    await refreshAllData(); toast(tr("已删除", "Deleted")); renderAll();
  }

  function closeMobileSidebar() {
    document.getElementById("sidebar")?.classList.remove("open");
  }

  function openOrder(caseId, tab = 1) {
    closeMobileSidebar();
    state.activeCaseId = caseId; state.stage = tab; state.nav = "order_detail";
    setHash(`#/orders/${caseId}/${tab}`); window.scrollTo(0, 0); renderAll();
  }

  async function openTrackPreview(shareToken) {
    const fullUrl = `${location.origin}${location.pathname}#/track/${shareToken}`;
    try { await navigator.clipboard.writeText(fullUrl); } catch {}
    toast(tr("已复制买家查单链接", "Tracking link copied"));
    state.trackToken = shareToken; state.nav = "public_track";
    setHash(`#/track/${shareToken}`);
    await refreshAllData(); renderAll();
  }

  async function exportOrderXlsx(caseId) {
    const r = await fetch(`/api/orders/${encodeURIComponent(caseId)}/export-xlsx`, { headers: hdrs() });
    if (!r.ok) { const d = await r.json().catch(() => ({})); return toast(d.detail || "Export failed"); }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `TradeFlow_${caseId.toUpperCase()}_Quote_PL.xlsx`; a.click();
    URL.revokeObjectURL(url);
    toast(tr("已导出双页签 Excel（含报价与箱单公式）", "Exported formatted Excel (.xlsx)"));
  }

  function openPiModal(caseId, docType = "PI") {
    const o = getOrder(caseId);
    const cs = state.adminData?.company_settings || {};
    const paint = dt => {
      document.getElementById("docModalTitle").textContent = `${dt} · ${o.case_id.toUpperCase()}`;
      document.getElementById("docModalBody").innerHTML = window.Deliverables.renderTradeDoc(o, dt, cs);
      document.getElementById("docPrintBtn").hidden = false; showModal("docModal");
      document.querySelectorAll("[data-switch-doc]").forEach(b => b.addEventListener("click", () => paint(b.dataset.switchDoc)));
      document.querySelectorAll("[data-export-xlsx]").forEach(b => b.addEventListener("click", () => exportOrderXlsx(b.dataset.exportXlsx)));
    };
    paint(docType);
  }

  function openLoadingModal(orderObj, adviceList) {
    document.getElementById("docModalTitle").textContent = `Loading Plan · ${orderObj.case_id}`;
    document.getElementById("docModalBody").innerHTML = window.Deliverables.renderLoadingPlanSheet(orderObj, adviceList);
    document.getElementById("docPrintBtn").hidden = false; showModal("docModal");
    document.getElementById("modalCsvBtn")?.addEventListener("click", () => window.Deliverables.exportPackingCsv(orderObj));
  }

  function openImageZoomModal(title, urls) {
    document.getElementById("docModalTitle").textContent = title;
    document.getElementById("docModalBody").innerHTML = `<div class="split-6-6">${(urls || []).filter(Boolean).map(u => `<img src="${esc(u)}" style="width:100%;border-radius:8px;background:#fff" />`).join("")}</div>`;
    document.getElementById("docPrintBtn").hidden = true; showModal("docModal");
  }

  async function uploadMediaFiles(fileList, category = "inquiry") {
    const files = Array.from(fileList || []).filter(Boolean);
    if (!files.length) return [];
    const fd = new FormData();
    files.forEach(f => fd.append("files", f));
    fd.append("category", category);
    const authHdr = state.session?.token ? { Authorization: `Bearer ${state.session.token}` } : {};
    const r = await fetch("/api/media/upload", { method: "POST", headers: authHdr, body: fd });
    const d = await r.json();
    if (!r.ok) { toast(d.detail || tr("上传失败", "Upload failed")); return []; }
    if ((d.errors || []).length) toast(d.errors[0]);
    return d.items || [];
  }

  let modalPasteHandler = null;
  const SAMPLE_VALVE_RFQ = "From: Stefan Mueller (RheinTech GmbH)\nSubject: RFQ Industrial Valves CIF Rotterdam EUR\nHi team, please quote CIF Rotterdam in EUR:\n1) BV-DN65: SS316 Flanged Ball Valve DN65 PN40 - 120 pcs (HS 8481.80) 54x40x36cm\n2) ACT-E50: Electric Valve Actuator 24V - 60 sets\nNeed CE & EN 10204 3.1 mill cert, target under EUR 42,000 total.\nBest regards,\nStefan Mueller";

  function openNewOrderModal(opts) {
    const isOpts = opts && !(opts instanceof Event) && typeof opts === "object";
    const prefill = !!(isOpts && opts.prefillSample);
    const curRole = state.session?.user?.role || "sales";
    state.modalState = {
      role: curRole,
      isDemoTenant: state.session?.user?.tenant_id === "ten-default",
      standardCatalog: state.standardCatalog || [],
      inquiryCheck: null,
      highlightParse: prefill,
      serviceType: "full_agent", title: "", customer_name: "", buyer_country: "", destination_port: "", incoterm: "FOB Ningbo", currency: "USD",
      supplier_cn: "", brand_short: "", margin_pct: 22, min_lead_days: 20, inquiry_requirements: "", client_target_note: "",
      rawInquiry: prefill ? SAMPLE_VALVE_RFQ : "", inquiry_media: [], showCostFields: false,
      skus: [{ model: "", name_en: "", hs_code: "", qty: 200, unit_en: "PCS", unit_price_cny: 0, carton_l_cm: 52, carton_w_cm: 38, carton_h_cm: 34, pcs_per_carton: 10 }],
    };
    const modalTitleEl = document.getElementById("newOrderModalTitle");
    if (modalTitleEl) modalTitleEl.textContent = tr("新建成品询盘 / 订单", "New Inquiry / Order");

    const syncFields = () => {
      const ms = state.modalState;
      ms.title = document.getElementById("noTitle")?.value ?? ms.title;
      ms.customer_name = document.getElementById("noCust")?.value ?? ms.customer_name;
      ms.buyer_country = document.getElementById("noCountry")?.value ?? ms.buyer_country;
      ms.destination_port = document.getElementById("noPort")?.value ?? ms.destination_port;
      ms.incoterm = document.getElementById("noIncoterm")?.value ?? ms.incoterm;
      ms.currency = document.getElementById("noCurrency")?.value ?? ms.currency;
      ms.min_lead_days = Number(document.getElementById("noLead")?.value || ms.min_lead_days || 20);
      ms.client_target_note = document.getElementById("noTargetNote")?.value ?? ms.client_target_note;
      ms.inquiry_requirements = document.getElementById("noReqText")?.value ?? ms.inquiry_requirements;
      ms.rawInquiry = document.getElementById("noRawInquiryTxt")?.value ?? ms.rawInquiry;
      if (document.getElementById("noSup")) ms.supplier_cn = document.getElementById("noSup").value;
      if (document.getElementById("noBrand")) ms.brand_short = document.getElementById("noBrand").value;
      if (document.getElementById("noMargin")) ms.margin_pct = Number(document.getElementById("noMargin").value || 22);
      document.querySelectorAll("[data-sku-idx]").forEach(row => {
        const s = ms.skus[Number(row.dataset.skuIdx)];
        if (!s) return;
        s.model = row.querySelector(".sku-model")?.value ?? s.model;
        s.name_en = row.querySelector(".sku-en")?.value ?? s.name_en;
        s.qty = Number(row.querySelector(".sku-qty")?.value) || 10;
        s.unit_en = row.querySelector(".sku-unit")?.value || "PCS";
        if (row.querySelector(".sku-hs")) s.hs_code = row.querySelector(".sku-hs").value;
        if (row.querySelector(".sku-cny")) s.unit_price_cny = Math.max(0, Number(row.querySelector(".sku-cny").value || 0));
        if (row.querySelector(".sku-l")) s.carton_l_cm = Number(row.querySelector(".sku-l").value) || 52;
        if (row.querySelector(".sku-w")) s.carton_w_cm = Number(row.querySelector(".sku-w").value) || 38;
        if (row.querySelector(".sku-h")) s.carton_h_cm = Number(row.querySelector(".sku-h").value) || 34;
        if (row.querySelector(".sku-ppc")) s.pcs_per_carton = Number(row.querySelector(".sku-ppc").value) || 1;
      });
    };

    const handleAttachFiles = async files => {
      if (!files || !files.length) return;
      syncFields();
      state.modalState.uploadingMedia = true;
      paintModal();
      const uploaded = await uploadMediaFiles(files, "inquiry");
      state.modalState.uploadingMedia = false;
      if (uploaded.length) {
        state.modalState.inquiry_media = [...(state.modalState.inquiry_media || []), ...uploaded];
        toast(`${tr("已附加", "Attached")} ${uploaded.length} ${tr("份资料", "file(s)")}`);
      }
      paintModal();
    };

    const paintModal = () => {
      document.getElementById("newOrderFormWrap").innerHTML = window.FinanceView.renderOrderModal(state.modalState);
      showModal("newOrderModal");

      document.querySelectorAll("[data-svc]").forEach(b => b.addEventListener("click", () => { syncFields(); state.modalState.serviceType = b.dataset.svc; paintModal(); }));
      document.getElementById("noToggleCostChk")?.addEventListener("change", e => { syncFields(); state.modalState.showCostFields = !!e.target.checked; paintModal(); });
      document.getElementById("noRawInquiryTxt")?.addEventListener("input", e => { state.modalState.rawInquiry = e.target.value; });

      const mediaInp = document.getElementById("inqMediaFiles");
      mediaInp?.addEventListener("change", () => handleAttachFiles(mediaInp.files));
      const dz = document.getElementById("inqDropZone");
      if (dz) {
        dz.addEventListener("dragover", e => { e.preventDefault(); dz.classList.add("dragover"); });
        dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
        dz.addEventListener("drop", e => { e.preventDefault(); dz.classList.remove("dragover"); handleAttachFiles(e.dataTransfer?.files); });
      }
      if (modalPasteHandler) document.removeEventListener("paste", modalPasteHandler);
      modalPasteHandler = e => {
        const mask = document.getElementById("newOrderModal");
        if (!mask || mask.hidden) return;
        const items = Array.from(e.clipboardData?.items || []);
        const pastedFiles = items.filter(it => it.kind === "file").map(it => it.getAsFile()).filter(Boolean);
        if (pastedFiles.length) { e.preventDefault(); handleAttachFiles(pastedFiles); }
      };
      document.addEventListener("paste", modalPasteHandler);

      document.querySelectorAll("[data-toggle-mvis]").forEach(b => b.addEventListener("click", () => {
        syncFields();
        const m = state.modalState.inquiry_media[Number(b.dataset.toggleMvis)];
        if (m) m.visible_to_procurement = !(m.visible_to_procurement !== false);
        paintModal();
      }));
      document.querySelectorAll("[data-rm-media]").forEach(b => b.addEventListener("click", () => {
        syncFields();
        state.modalState.inquiry_media.splice(Number(b.dataset.rmMedia), 1);
        paintModal();
      }));
      document.querySelectorAll("[data-zoom-url]").forEach(img => img.addEventListener("click", () => openImageZoomModal(tr("参考图片预览", "Image Preview"), [img.dataset.zoomUrl])));

      document.getElementById("noSampleInqBtn")?.addEventListener("click", () => {
        syncFields();
        state.modalState.rawInquiry = "From: Stefan Mueller (RheinTech GmbH)\nSubject: RFQ Industrial Valves CIF Rotterdam EUR\nHi team, please quote CIF Rotterdam in EUR:\n1) BV-DN65: SS316 Flanged Ball Valve DN65 PN40 - 120 pcs (HS 8481.80) 54x40x36cm\n2) ACT-E50: Electric Valve Actuator 24V - 60 sets\nNeed CE & EN 10204 3.1 mill cert, target under EUR 42,000 total.\nBest regards,\nStefan Mueller";
        paintModal();
      });
      document.getElementById("noRunCheckBtn")?.addEventListener("click", async () => {
        syncFields();
        const ms = state.modalState;
        const r = await fetch("/api/orders/check-inquiry", {
          method: "POST", headers: hdrs(),
          body: JSON.stringify({
            raw_text: ms.rawInquiry || "",
            title: ms.title || "",
            customer_name: ms.customer_name || "",
            destination_port: ms.destination_port || "",
            incoterm: ms.incoterm || "",
            inquiry_requirements: ms.inquiry_requirements || "",
            skus: (ms.skus || []).filter(s => s.model || s.name_en),
            media_items: ms.inquiry_media || [],
          }),
        });
        if (!r.ok) return toast(tr("检查失败，请重试", "Check failed"));
        ms.inquiryCheck = await r.json();
        toast(`${tr("询盘完整度", "Inquiry Completeness")}: ${ms.inquiryCheck.completeness_score}/100`);
        paintModal();
      });
      document.getElementById("noCopyFollowupBtn")?.addEventListener("click", async () => {
        const txt = state.modalState.inquiryCheck?.followup_draft_en || "";
        if (!txt) return;
        try { await navigator.clipboard.writeText(txt); } catch {}
        toast(tr("已复制英文追问话术，可直接发给客户补充参数", "English follow-up questions copied"));
      });
      document.querySelectorAll("[data-pick-std]").forEach(b => b.addEventListener("click", () => {
        syncFields();
        const item = (state.modalState.standardCatalog || []).find(x => x.sku_id === b.dataset.pickStd);
        if (!item) return;
        const nextRow = {
          std_sku_id: item.sku_id, std_valid_until: item.valid_until,
          model: item.model, demand: item.demand, name_en: item.name_en || item.demand, spec: item.spec || "",
          hs_code: item.hs_code || "", qty: item.moq || 100, unit: item.unit || "件", unit_en: item.unit_en || "PCS",
          unit_price_cny: item.guide_price_cny, carton_l_cm: item.carton_l_cm, carton_w_cm: item.carton_w_cm,
          carton_h_cm: item.carton_h_cm, carton_kg: item.carton_kg, pcs_per_carton: item.pcs_per_carton,
        };
        const sks = state.modalState.skus || [];
        if (sks.length === 1 && !sks[0].model && !sks[0].name_en) sks[0] = nextRow;
        else sks.push(nextRow);
        if (!state.modalState.title) state.modalState.title = `${item.demand} 标准品询盘`;
        toast(`${tr("已选用标准产品", "Added standard SKU")}: ${item.model}`);
        paintModal();
      }));

      document.getElementById("noRunParseBtn")?.addEventListener("click", async () => {
        syncFields();
        const raw = (state.modalState.rawInquiry || "").trim();
        const mediaItems = state.modalState.inquiry_media || [];
        if (!raw && !mediaItems.length) return toast(tr("请粘贴文字需求或上传图片/文档后再识别", "Paste text or attach files first"));
        state.modalState.aiParsing = true;
        state.modalState.highlightParse = false;
        paintModal();
        const useDemo = !!window.AiDemoStudio?.shouldUseDemo(state.adminData?.ai_settings, state.session?.user?.tenant_id) && !mediaItems.length;
        let d = null;
        let ok = false;
        const backendFetcher = async () => {
          const r = await fetch("/api/orders/parse-inquiry", { method: "POST", headers: hdrs(), body: JSON.stringify({ raw_text: raw, media_items: mediaItems }) });
          const res = await safeJson(r);
          ok = r.ok;
          return res;
        };
        if (useDemo) {
          d = await window.AiDemoStudio.parseInquiry(raw, backendFetcher);
          if (d && d.engine_mode === "demo_studio") ok = true;
        } else {
          d = await backendFetcher();
        }
        state.modalState.aiParsing = false;
        if (!ok || !d) { paintModal(); return toast(d?.detail || "Parse failed"); }
        const isCeo = state.modalState.role === "ceo";
        Object.assign(state.modalState, {
          serviceType: d.service_type || "full_agent", title: d.title || state.modalState.title,
          customer_name: d.customer_name || state.modalState.customer_name,
          buyer_country: d.buyer_country || state.modalState.buyer_country,
          destination_port: d.destination_port || state.modalState.destination_port,
          incoterm: d.incoterm || state.modalState.incoterm,
          currency: d.currency || state.modalState.currency,
          inquiry_requirements: d.inquiry_requirements || raw.slice(0, 480),
          client_target_note: d.client_target_note || state.modalState.client_target_note,
          skus: d.skus && d.skus.length ? d.skus.map(s => (isCeo && state.modalState.showCostFields) ? s : { ...s, unit_price_cny: 0 }) : state.modalState.skus,
          aiSummary: d.ai_summary || "",
          inquiryCheck: d.inquiry_check || null,
        });
        toast(`${tr("澜途 AI 已拆解", "Extracted")} ${d.parsed_sku_count || d.skus?.length || 0} ${tr("条产品明细并完成 6 维体检", "items & 6-point check")}`);
        paintModal();
      });

      document.getElementById("noAddSkuBtn")?.addEventListener("click", () => {
        syncFields();
        state.modalState.skus.push({ model: "", name_en: "", hs_code: "", qty: 100, unit_en: "PCS", unit_price_cny: 0, carton_l_cm: 52, carton_w_cm: 38, carton_h_cm: 34, pcs_per_carton: 10 });
        paintModal();
      });
      document.querySelectorAll("[data-rm-sku]").forEach(b => b.addEventListener("click", () => { syncFields(); state.modalState.skus.splice(Number(b.dataset.rmSku), 1); paintModal(); }));
      document.getElementById("noDemoFillBtn")?.addEventListener("click", () => {
        Object.assign(state.modalState, {
          title: "波兰商用变频热泵整柜出口", customer_name: "Jan Kowalski (NordicHeat Sp.)", buyer_country: "Poland / EU", destination_port: "Gdansk",
          incoterm: "FOB Ningbo", currency: "EUR", supplier_cn: "顺德科暖热能设备厂", brand_short: "KENUAN", showCostFields: state.modalState.role === "ceo",
          inquiry_requirements: "R32 变频热泵 18kW 整机 + 旁通阀组件；需 CE / ERP A+++ 证书与英文铭牌，木箱加固防撞包装。",
          client_target_note: "客户目标单台 EUR 620 以内",
          skus: [
            { model: "HP-18KW-EU", name_en: "R32 Inverter Heat Pump 18kW", hs_code: "8418.61", qty: 48, unit_en: "SETS", unit_price_cny: 3650, carton_l_cm: 104, carton_w_cm: 46, carton_h_cm: 72, pcs_per_carton: 1 },
            { model: "BYP-50", name_en: "PVC Bypass Valve Manifold Kit", hs_code: "8481.80", qty: 60, unit_en: "SETS", unit_price_cny: 165, carton_l_cm: 48, carton_w_cm: 36, carton_h_cm: 32, pcs_per_carton: 2 },
          ],
        });
        paintModal();
      });
      document.getElementById("noSubmitCreateBtn")?.addEventListener("click", async () => {
        syncFields();
        const ms = state.modalState;
        const allowRawCost = ms.role === "ceo" && !!ms.showCostFields;
        const payload = {
          service_type: ms.serviceType, title: ms.title || ms.skus[0]?.name_en || "成品寻源询盘",
          customer_name: ms.customer_name || "Overseas Buyer", buyer_country: ms.buyer_country || "EU",
          destination_port: ms.destination_port || "Hamburg", incoterm: ms.incoterm || "FOB Ningbo",
          currency: ms.currency || "USD", supplier_cn: allowRawCost ? (ms.supplier_cn || "") : "",
          brand_short: ms.brand_short || "SUPPLIER", margin_pct: Number(ms.margin_pct || 22),
          min_lead_days: Number(ms.min_lead_days || 20),
          inquiry_requirements: ms.inquiry_requirements || ms.rawInquiry || "",
          client_target_note: ms.client_target_note || "",
          inquiry_media: ms.inquiry_media || [],
          inquiry_check: ms.inquiryCheck || {},
          buyer_message: ms.rawInquiry || ms.inquiry_requirements || "",
          skus: ms.skus.map(s => ({
            ...s,
            model: s.model || "SKU-01",
            demand: s.name_en || s.demand || "出口成品",
            name_en: s.name_en || s.demand || "Export Product",
            unit_price_cny: s.std_sku_id ? Number(s.unit_price_cny || 0) : (allowRawCost ? Number(s.unit_price_cny || 0) : 0),
          })),
          freight_lines: ms.serviceType === "freight" ? [{ item: document.getElementById("frtItem1")?.value || "Ocean Freight", cost_usd: Number(document.getElementById("frtCost1")?.value || 2350), client_usd: Number(document.getElementById("frtSell1")?.value || 2920) }] : [],
        };
        const r = await fetch("/api/orders", { method: "POST", headers: hdrs(), body: JSON.stringify(payload) });
        const d = await safeJson(r);
        if (!r.ok) return toast(d.detail || tr("创建失败，请检查表单内容", "Failed to create inquiry"));
        hideModal("newOrderModal");
        await refreshAllData(); openOrder(d.case_id, 1);
      });
    };
    paintModal();
    if (prefill) {
      toast(tr("已载入示例询盘", "Sample RFQ loaded"));
    }
  }

  async function switchDemoRole(email, opts = {}) {
    const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password: "Trade2026!" }) });
    const d = await safeJson(r);
    if (!r.ok) return toast(d.detail || tr("视角切换失败", "Role switch failed"));
    saveSession(d);
    state.nav = "orders";
    state.dashState.todoBucket = "all";
    prevNavKey = "";
    setHash("#/orders");
    await enterOrSyncWorkspace({ forceRefresh: true });
    if (opts.openCopilot) {
      window.AiCopilot?.openDrawer();
      toast(tr("已切换至采购视角", "Switched to Procurement"));
    } else if (opts.after) {
      opts.after();
    } else {
      toast(`${tr("已切换视角：", "Switched to ")}${d.user.name}`);
    }
  }

  function renderExternal() {
    const ext = document.getElementById("externalRoot");
    document.getElementById("workspaceRoot").hidden = true;
    ext.hidden = false;
    const doSignIn = async (email, password, opts = {}) => {
      const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) });
      const d = await safeJson(r);
      if (!r.ok) return toast(d.detail || "Sign in failed");
      if (opts.syncLandingTheme && window.LandingView?.getTheme) {
        window.savePrefs({ theme: window.LandingView.getTheme() });
      }
      saveSession(d); state.nav = "orders"; state.dashState.todoBucket = "all"; prevNavKey = ""; setHash("#/orders"); window.scrollTo(0, 0);
      toast(opts.isDemoEntry
        ? tr("已进入在线体验", "Live Demo Ready")
        : `${tr("欢迎，", "Welcome, ")}${d.user.name}`);
      await enterOrSyncWorkspace({ forceRefresh: true });
    };

    window.LandingView?.cleanup();
    if (state.nav === "public_invite") {
      ext.innerHTML = window.AuthSaasView.renderInvitePage(state.inviteData, state.inviteToken);
      document.getElementById("invAcceptBtn")?.addEventListener("click", async e => {
        const name = (document.getElementById("invNameInp")?.value || "").trim();
        const password = document.getElementById("invPassInp")?.value || "";
        const r = await fetch(`/api/public/invite/${encodeURIComponent(e.currentTarget.dataset.inviteToken)}/accept`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, password }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        saveSession(d); state.nav = "orders"; state.dashState.todoBucket = "all"; prevNavKey = ""; setHash("#/orders");
        toast(`${tr("欢迎加入，", "Welcome aboard, ")}${d.user.name}`);
        await enterOrSyncWorkspace({ forceRefresh: true });
      });
    } else if (state.nav === "public_track") {
      ext.innerHTML = window.AuthSaasView.renderPublicTrackPage(state.trackData, state.trackToken, !!state.session);
      document.getElementById("backToErpBtn")?.addEventListener("click", () => { state.nav = "orders"; setHash("#/orders"); enterOrSyncWorkspace(); });
      document.getElementById("trkSubmitBtn")?.addEventListener("click", async e => {
        const buyer = (document.getElementById("trkBuyer")?.value || "").trim();
        const product = (document.getElementById("trkProduct")?.value || "").trim();
        const qty = (document.getElementById("trkQty")?.value || "").trim();
        if (!buyer || !product) return toast(tr("请填写公司联系人与产品规格", "Please enter company name and product"));
        const r = await fetch(`/api/public/track/${encodeURIComponent(e.currentTarget.dataset.token)}/inquiry`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ buyer, product, qty }) });
        if (r.ok) { toast(tr("询盘已发送给负责业务员", "Inquiry sent to your sales contact")); document.getElementById("trkProduct").value = ""; }
      });
    } else if (state.nav === "landing") {
      ext.innerHTML = window.LandingView.render(state.lpState, state.session);
      const goAuth = mode => {
        if (window.LandingView?.getTheme) window.savePrefs({ theme: window.LandingView.getTheme() });
        state.authState.mode = mode; state.nav = "login"; setHash(mode === "register" ? "#/register" : "#/login"); window.scrollTo(0, 0); renderExternal();
      };
      const enterWorkspaceOnly = () => {
        if (state.session?.token) {
          state.nav = "orders"; prevNavKey = ""; setHash("#/orders"); window.scrollTo(0, 0);
          return enterOrSyncWorkspace();
        }
        goAuth("login");
      };
      const switchLpPage = nextPage => {
        const cleanPage = ["overview", "features", "try"].includes(nextPage) ? nextPage : (nextPage === "workflow" ? "features" : "overview");
        state.lpState.page = cleanPage;
        const targetHash = cleanPage === "overview" ? (state.session?.token ? "#/home" : "#/") : `#/${cleanPage}`;
        if (location.hash !== targetHash) history.pushState(null, "", targetHash);
        window.scrollTo({ top: 0, behavior: "instant" });
        renderExternal();
      };
      document.getElementById("lpLoginBtn")?.addEventListener("click", () => goAuth("login"));
      document.getElementById("lpRegisterBtn")?.addEventListener("click", () => goAuth("register"));
      document.getElementById("lpStartBtn")?.addEventListener("click", () => enterWorkspaceOnly());
      ext.querySelectorAll("[data-lp-go]").forEach(b => b.addEventListener("click", () => {
        const to = b.dataset.lpGo;
        if (to === "workspace") return enterWorkspaceOnly();
        goAuth(to === "register" ? "register" : "login");
      }));
      window.LandingView.bind(ext, state.lpState, () => renderExternal(), switchLpPage);
    } else {
      warmWorkspaceScriptsIdle();
      ext.innerHTML = window.AuthSaasView.renderAuthGate(state.authState);
      ext.querySelectorAll("[data-auth-mode]").forEach(b => b.addEventListener("click", () => {
        const mode = b.dataset.authMode === "register" ? "register" : "login";
        state.authState.mode = mode;
        setHash(mode === "register" ? "#/register" : "#/login");
        renderExternal();
      }));
      const submitLogin = () => doSignIn(document.getElementById("auEmail").value, document.getElementById("auPass").value);
      const submitRegister = async () => {
        const payload = {
          email: document.getElementById("regEmail")?.value || "",
          password: document.getElementById("regPass")?.value || "",
        };
        const r = await fetch("/api/auth/register-tenant", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const d = await safeJson(r);
        if (!r.ok) return toast(d.detail || "Registration failed");
        saveSession(d); state.nav = "orders"; state.dashState.todoBucket = "all"; prevNavKey = ""; setHash("#/orders"); window.scrollTo(0, 0);
        toast(tr("账号已创建", "Account created"));
        await enterOrSyncWorkspace({ forceRefresh: true });
      };
      document.getElementById("auLoginBtn")?.addEventListener("click", submitLogin);
      document.getElementById("auDemoBtn")?.addEventListener("click", () => doSignIn("lin@tradeflow.io", "Trade2026!", { isDemoEntry: true }));
      document.getElementById("auPass")?.addEventListener("keydown", e => { if (e.key === "Enter") submitLogin(); });
      document.getElementById("auRegisterBtn")?.addEventListener("click", submitRegister);
      document.getElementById("regPass")?.addEventListener("keydown", e => { if (e.key === "Enter") submitRegister(); });
    }
    document.getElementById("extLangBtn")?.addEventListener("click", () => toggleLangAnimated());
    document.getElementById("extThemeBtn")?.addEventListener("click", e => {
      const triggerBtn = e.currentTarget;
      if (state.nav === "landing" && window.LandingView?.toggleTheme) {
        runThemeReveal(triggerBtn, () => {
          const next = window.LandingView.toggleTheme();
          window.savePrefs({ theme: next });
          const shell = document.querySelector("#externalRoot .lp-shell");
          if (shell) {
            shell.setAttribute("data-lp-theme", next);
            if (triggerBtn) {
              triggerBtn.innerHTML = next === "dark" ? icon("sun", 15) : icon("moon", 15);
              spinThemeIcon(triggerBtn);
            }
          } else {
            renderExternal();
          }
        });
      } else {
        toggleThemeAnimated(triggerBtn);
      }
    });
  }

  function openProfileModal() {
    const u = state.session?.user;
    if (!u) return;
    const role = u.role;
    const roleZh = window.TF_ROLES?.labelZh(role) || role;
    const roleEn = window.TF_ROLES?.labelEn(role) || role;
    const scopeMap = {
      ceo: tr("管理全部订单、收付款与团队", "Full access"),
      sales_manager: tr("管理业务询盘，审批报价与 PI", "Team leads & approvals"),
      sales: tr("跟进名下客户与订单报价", "Assigned clients & quotes"),
      procurement_manager: tr("分配寻源，审定报价与产品库", "Sourcing & catalog"),
      procurement: tr("认领询盘并录入工厂报价", "Supplier quotes"),
      finance: tr("水单核销、工厂付款与退税", "Treasury & rebates"),
    };
    document.getElementById("profileModalTitle").textContent = tr("个人账号与安全", "Account & Security");
    const body = document.getElementById("profileModalBody");
    body.innerHTML = `
      <div class="subtle-box" style="display:grid;gap:6px;font-size:12.8px">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
          <strong style="font-size:14.5px">${esc(tAuto(u.name))}</strong>
          <span class="badge info">${esc(tr(roleZh, roleEn))}</span>
        </div>
        <div class="sub-hint">${esc(u.email)} · ${esc(tr(u.tenant_zh || "", u.tenant_en || ""))}</div>
        ${u.dept ? `<div class="sub-hint">${tr("所属部门", "Department")}: ${esc(tAuto(u.dept))}</div>` : ""}
        <div style="margin-top:4px;padding-top:6px;border-top:1px solid var(--border);font-size:12px;color:var(--muted)">
          <strong>${tr("当前权限范围：", "Access scope: ")}</strong>${esc(scopeMap[role] || "")}
        </div>
      </div>

      <form id="changePwForm" style="display:grid;gap:10px;margin-top:4px">
        <strong style="font-size:13px;display:inline-flex;align-items:center;gap:6px">${icon("key", 14)} ${tr("修改登录密码", "Change Password")}</strong>
        <div>
          <label class="field-lbl">${tr("当前密码", "Current Password")}</label>
          <input type="password" class="inp full-w" id="cpOldPass" autocomplete="current-password" required />
        </div>
        <div>
          <label class="field-lbl">${tr("新密码（至少 6 位）", "New Password (min 6 chars)")}</label>
          <input type="password" class="inp full-w" id="cpNewPass" autocomplete="new-password" minlength="6" required />
        </div>
        <div>
          <label class="field-lbl">${tr("确认新密码", "Confirm New Password")}</label>
          <input type="password" class="inp full-w" id="cpConfirmPass" autocomplete="new-password" minlength="6" required />
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:2px">
          <button type="button" class="btn sm ghost" id="cpCancelBtn">${tr("取消", "Cancel")}</button>
          <button type="submit" class="btn primary sm" id="cpSubmitBtn">${tr("保存新密码", "Update Password")}</button>
        </div>
      </form>`;
    document.getElementById("cpCancelBtn")?.addEventListener("click", () => hideModal("profileModal"));
    document.getElementById("changePwForm")?.addEventListener("submit", async e => {
      e.preventDefault();
      const old_password = document.getElementById("cpOldPass")?.value || "";
      const new_password = document.getElementById("cpNewPass")?.value || "";
      const confirm = document.getElementById("cpConfirmPass")?.value || "";
      if (new_password.length < 6) return toast(tr("新密码长度不能少于 6 位", "Password must be at least 6 characters"));
      if (new_password !== confirm) return toast(tr("两次输入的新密码不一致", "New passwords do not match"));
      const btn = document.getElementById("cpSubmitBtn");
      if (btn) btn.disabled = true;
      try {
        const r = await fetch("/api/auth/change-password", { method: "POST", headers: hdrs(), body: JSON.stringify({ old_password, new_password }) });
        const d = await r.json();
        if (!r.ok) { if (btn) btn.disabled = false; return toast(d.detail || "Failed"); }
        toast(tr("登录密码已更新，下次登录请使用新密码", "Password updated"));
        hideModal("profileModal");
      } catch {
        if (btn) btn.disabled = false;
        toast(tr("网络异常，请重试", "Network error"));
      }
    });
    showModal("profileModal");
  }

  function renderChrome() {
    const u = state.session.user;
    const role = u.role;
    const isProc = window.TF_ROLES?.isProc(role);
    const isMgr = role === "sales_manager" || role === "procurement_manager";
    window.TF_PREFS.role = role;
    const roleZh = window.TF_ROLES?.labelZh(role) || role;
    const roleEn = window.TF_ROLES?.labelEn(role) || role;
    const isDemoTenant = u.tenant_id === "ten-default";
    document.getElementById("sbLogoIcon").innerHTML = window.brandMark ? brandMark(34) : icon("logo", 18);
    document.getElementById("sbTenantTitle").innerHTML = window.brandWordmark ? brandWordmark() : "TradeFlow";
    document.getElementById("sbBrandSub").textContent = isDemoTenant
      ? tr("示例企业 · 体验模式", "Sample Co. · Demo")
      : tr(u.tenant_zh || "企业工作空间", u.tenant_en || "Workspace");
    const envPill = document.getElementById("demoEnvPill");
    if (envPill) {
      envPill.hidden = !isDemoTenant;
      envPill.textContent = tr("体验模式", "Demo Mode");
      envPill.title = tr("当前使用公开示例企业数据，可随时创建专属企业空间", "Using sample company data — create your own workspace anytime");
    }
    const regOwnBtn = document.getElementById("sbRegisterOwnBtn");
    if (regOwnBtn) {
      regOwnBtn.hidden = !isDemoTenant;
      regOwnBtn.innerHTML = `${icon("sparkles", 13)} <span>${tr("创建正式企业空间", "Create Company Space")}</span>`;
    }
    const newBtn = document.getElementById("openNewOrderBtn");
    const hideNewBtn = isProc || role === "finance";
    newBtn.innerHTML = `${icon("plus", 15)} ${t("newOrder")}`;
    newBtn.hidden = hideNewBtn;
    if (newBtn.parentElement) newBtn.parentElement.hidden = hideNewBtn;
    document.getElementById("docPrintBtn").innerHTML = `${icon("printer", 14)} ${tr("打印 / PDF", "Print / PDF")}`;
    document.getElementById("docCloseBtn").textContent = tr("关闭", "Close");
    document.getElementById("newOrderModalTitle").textContent = t("newOrder");
    const homeBtn = document.getElementById("sbBackHomeBtn");
    if (homeBtn) homeBtn.innerHTML = `${icon("globe", 14)} <span>${tr("返回产品官网", "Product Showcase")}</span>`;
    const mobLogoutBtn = document.getElementById("sbMobileLogoutBtn");
    if (mobLogoutBtn) mobLogoutBtn.innerHTML = `${icon("arrowRight", 14)} <span>${tr("退出登录", "Sign out")}</span>`;
    const footBtn = document.getElementById("sbUserFoot");
    footBtn.title = tr("查看个人账号或修改密码", "Account & change password");
    footBtn.innerHTML = `
      <span class="sb-user-left">
        <span class="sb-user-name">${esc(tAuto(u.name))}</span>
        <span class="sb-user-role">${esc(tr(roleZh, roleEn))}</span>
      </span>
      <span class="sb-user-right">${icon("key", 13)}</span>`;
    document.getElementById("topContextTitle").textContent =
      (state.nav === "orders" && state.dashState.todoBucket === "review")
        ? getNavLabel("review", role)
        : ((state.nav === "orders" && isProc && state.dashState.todoBucket === "pool")
          ? getNavLabel("pool", role)
          : getNavLabel(state.nav, role));
    document.getElementById("logoutBtn").textContent = tr("退出", "Sign out");
    document.getElementById("themeBtn").innerHTML = window.TF_PREFS.theme === "dark" ? icon("sun", 15) : icon("moon", 15);
    document.getElementById("langBtn").dataset.lang = window.TF_PREFS.lang;

    const unread = state.notifications.filter(n => n.unread).length;
    document.getElementById("bellBtn").innerHTML = `${icon("bell", 15)}${unread ? `<span class="bell-dot">${unread}</span>` : ""}`;
    const pop = document.getElementById("bellPopover");
    if (state.bellOpen) {
      if (bellCloseTimer) { clearTimeout(bellCloseTimer); bellCloseTimer = null; }
      pop.classList.remove("closing"); pop.hidden = false;
      const catLabel = c => ({ task: tr("待办", "Task"), chat: tr("留言", "Note"), system: tr("通知", "Notice") }[c] || c);
      pop.innerHTML = `
        <div class="card-head"><strong>${tr("通知", "Notifications")} (${unread})</strong><button class="btn sm ghost" id="markAllReadBtn">${tr("全部已读", "Mark read")}</button></div>
        ${state.notifications.length ? state.notifications.slice(0, 8).map((n, idx) => `
          <div class="subtle-box" style="cursor:pointer;animation-delay:${idx * 25}ms;${n.unread ? "border-left:3px solid var(--primary)" : "opacity:0.65"}" data-nf-order="${esc(n.order_id)}" data-nf-tab="${esc(n.tab || 1)}">
            <div style="display:flex;justify-content:space-between;font-size:11.5px"><span class="badge ${n.urgency === "urgent" ? "warn" : "info"}">${esc(catLabel(n.category))}</span><span class="sub-hint">${esc(tAuto(n.time))}</span></div>
            <div style="font-weight:700;margin-top:3px">${esc(tAuto(n.title))}</div>
            <div class="sub-hint">${esc(tAuto(n.body))}</div>
          </div>`).join("") : `<div class="sub-hint">${tr("暂无通知", "No notifications")}</div>`}`;
      document.getElementById("markAllReadBtn")?.addEventListener("click", async () => {
        await fetch("/api/notifications/read-all", { method: "POST", headers: hdrs() });
        state.notifications.forEach(n => { n.unread = false; }); renderChrome();
      });
      pop.querySelectorAll("[data-nf-order]").forEach(el => el.addEventListener("click", () => {
        closeBellAnimated();
        if (el.dataset.nfOrder) openOrder(el.dataset.nfOrder, Number(el.dataset.nfTab || 1));
      }));
    } else if (!bellCloseTimer) {
      pop.classList.remove("closing"); pop.hidden = true;
    }

    const getStage = o => o.record_stage || o.fulfillment?.record_stage || ((o.fulfillment?.deposit_status === "paid" || o.fulfillment?.balance_status === "paid") ? "order" : "inquiry");
    const activeOrders = state.orders.filter(o => getStage(o) !== "lost");
    const poolCount = activeOrders.filter(o => o.ownership?.in_public_pool).length;
    const unmatchedSlips = (state.financeData?.slips || []).filter(s => s.status === "unmatched").length;
    const pendingPrepay = activeOrders.filter(o => o.fulfillment?.supplier_prepay_status === "awaiting_ceo_approval").length;
    const reviewCount = state.orders.filter(o => {
      const f = o.fulfillment || {};
      const st = getStage(o);
      if (role === "procurement_manager") return st !== "lost" && f.offer_review_status === "pending_manager";
      if (role === "sales_manager") return (st !== "lost" && f.quote_approval_status === "pending_manager") || (st === "lost" && f.lost_review_status === "pending_manager");
      if (role === "ceo") return (st !== "lost" && (f.offer_review_status === "pending_manager" || f.quote_approval_status === "pending_manager")) || (st === "lost" && f.lost_review_status === "pending_manager");
      return false;
    }).length;
    const finBadge = (role === "ceo" || role === "finance") ? (unmatchedSlips + pendingPrepay) : 0;

    const bizItems = [{ key: "orders", ic: "orders", label: getNavLabel("orders", role), count: activeOrders.length, warn: false }];
    if (isMgr || (role === "ceo" && reviewCount > 0)) {
      bizItems.push({ key: "review", ic: "userCheck", label: getNavLabel("review", role), count: reviewCount, warn: reviewCount > 0 });
    }
    if (isProc) {
      bizItems.push({ key: "pool", ic: "inbox", label: getNavLabel("pool", role), count: poolCount, warn: poolCount > 0 });
    } else {
      bizItems.push({ key: "finance", ic: "wallet", label: getNavLabel("finance", role), count: finBadge > 0 ? finBadge : undefined, warn: finBadge > 0 });
    }
    bizItems.push({ key: "master", ic: "database", label: getNavLabel("master", role) });

    const sections = [{ title: tr("业务", "Workspace"), items: bizItems }];
    if (role !== "finance") {
      sections.push({
        title: tr("工具", "Tools"),
        items: [
          { key: "cleaner", ic: "fileShield", label: getNavLabel("cleaner", role) },
          { key: "planner", ic: "cube", label: getNavLabel("planner", role) },
        ],
      });
    }
    if (role === "ceo") {
      sections.push({
        title: tr("管理", "Admin"),
        items: [{ key: "admin", ic: "settings", label: getNavLabel("admin", role) }],
      });
    }

    const isItemActive = key => {
      if (key === "review") return state.nav === "orders" && state.dashState.todoBucket === "review";
      if (key === "pool") return state.nav === "orders" && isProc && state.dashState.todoBucket === "pool";
      if (key === "orders") return (state.nav === "orders" && state.dashState.todoBucket !== "review" && !(isProc && state.dashState.todoBucket === "pool")) || state.nav === "order_detail";
      return state.nav === key;
    };

    document.getElementById("sbNavMenu").innerHTML = sections.map(sec => `
      <div class="sb-group-label">${esc(sec.title)}</div>
      ${sec.items.map(it => `
        <button class="sb-item ${isItemActive(it.key) ? "active" : ""}" data-nav="${esc(it.key)}">
          <span class="sb-item-left">${icon(it.ic, 16)} <span>${esc(it.label)}</span></span>
          ${it.count !== undefined ? `<span class="sb-count ${it.warn ? "warn" : ""}">${it.count}</span>` : ""}
        </button>`).join("")}
    `).join("");

    document.querySelectorAll("#sbNavMenu .sb-item").forEach(b => b.addEventListener("click", () => {
      document.getElementById("sidebar").classList.remove("open");
      const k = b.dataset.nav;
      if (k === "pool" || k === "review") {
        state.dashState.todoBucket = k;
        state.nav = "orders";
        setHash("#/orders");
      } else {
        if (k === "orders" && (state.dashState.todoBucket === "pool" || state.dashState.todoBucket === "review")) state.dashState.todoBucket = "all";
        state.nav = k;
        setHash(`#/${k}`);
      }
      perfDiag.instantRouteHits += 1;
      renderAll();
      if (Date.now() - lastWorkspaceRefreshAt > SWR_STALE_MS) refreshWorkspaceSilently();
    }));

    document.getElementById("sbRecentLabel").textContent = tr("最近跟进", "Recent");
    document.getElementById("sidebarOrderList").innerHTML = activeOrders.slice(0, 6).map(o => {
      const fin = window.DashboardView.calcOrderFinancials(o);
      const st = getStage(o);
      const tag = st === "order"
        ? `<span class="sb-stage-tag order">${tr("正式单", "Order")}</span>`
        : `<span class="sb-stage-tag inquiry">${tr("询盘", "Inq")}</span>`;
      return `<button class="sb-order-btn ${state.nav === "order_detail" && o.case_id === state.activeCaseId ? "current" : ""}" data-sb-order="${esc(o.case_id)}">
        <div class="sb-order-title">${esc(window.tOrderTitle(o))}</div>
        <div class="sb-order-meta">${tag}${esc(tStatus(o.workflow?.order_status || "待核价"))}${fin.isolated ? "" : ` · ${fin.currency} ${fin.revenueUsd.toLocaleString()}`}</div>
      </button>`;
    }).join("");
    document.querySelectorAll("[data-sb-order]").forEach(b => b.addEventListener("click", () => openOrder(b.dataset.sbOrder, 1)));
  }

  function renderAll() {
    if (state.nav === "public_track" || state.nav === "public_invite" || state.nav === "landing" || state.nav === "login" || !state.session?.token) return renderExternal();
    if (!wsScriptsReady) {
      ensureWorkspaceScripts().then(ok => { if (ok) renderAll(); });
      return;
    }
    window.LandingView?.cleanup();
    const role = state.session.user.role;
    enforceRoleRoute(role, false);
    document.getElementById("externalRoot").hidden = true;
    document.getElementById("workspaceRoot").hidden = false;
    renderChrome();

    const vp = document.getElementById("pageViewport");
    if (state.nav !== prevNavKey && !prefersReduced()) {
      vp.classList.remove("cascade-enter"); void vp.offsetWidth; vp.classList.add("cascade-enter");
    }
    prevNavKey = state.nav;

    const baseCtx = {
      orders: state.orders, funnel: state.funnel, financeData: state.financeData, masterData: state.masterData, adminData: state.adminData,
      standardCatalog: state.standardCatalog, assignables: state.assignables,
      memos: state.memos, portalInquiries: state.portalInquiries, dashState: state.dashState, role, liveBackend: state.liveBackend, hdrs,
      session: state.session, activeCaseId: state.activeCaseId,
      getNavLabel: k => getNavLabel(k, role),
      goNav: nav => {
        closeMobileSidebar();
        if (!isNavAllowed(nav, role)) { enforceRoleRoute(role, true); return renderAll(); }
        state.nav = nav; setHash(`#/${nav}`); window.scrollTo(0, 0); renderAll();
      },
      uploadMediaFiles,
      replaceLocalOrder: ord => {
        const idx = state.orders.findIndex(x => x.case_id === ord.case_id);
        if (idx >= 0) state.orders[idx] = ord;
      },
      convertPortalInquiry: async inqId => {
        const r = await fetch(`/api/portal-inquiries/${encodeURIComponent(inqId)}/convert`, { method: "POST", headers: hdrs(), body: "{}" });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Convert failed");
        toast(`${tr("已转为询盘", "Converted to inquiry")} ${d.order.case_id}`);
        await refreshAllData();
        openOrder(d.order.case_id, 1);
      },
      dismissPortalInquiry: async inqId => {
        const r = await fetch(`/api/portal-inquiries/${encodeURIComponent(inqId)}`, { method: "DELETE", headers: hdrs() });
        if (r.ok) { state.portalInquiries = (await r.json()).inquiries || []; toast(tr("已忽略该询盘", "Dismissed")); renderAll(); }
      },
      rerender: renderAll, openNewOrderModal, openOrder, openTrackPreview, openPiModal, openLoadingModal, openImageZoomModal, exportOrderXlsx,
      saveOrderPatch, doOrderAction, saveBomAndRepack, removeOrder, toast,
      onTourAction: act => {
        if (act === "dismiss") { state.dashState.hideDemoTour = true; renderAll(); return; }
        if (act === "rfq") {
          if (window.TF_ROLES?.isProc(role) || role === "finance") {
            switchDemoRole("lin@tradeflow.io", { after: () => openNewOrderModal({ prefillSample: true }) });
          } else {
            openNewOrderModal({ prefillSample: true });
          }
          return;
        }
        if (act === "copilot") { window.AiCopilot?.openDrawer(); return; }
        if (act === "switch_proc") {
          switchDemoRole("chen@tradeflow.io", {
            openCopilot: false,
            after: () => {
              openOrder("valve-de-2026", 1);
              toast(tr("已切换至采购视角", "Switched to Procurement"));
            },
          });
          return;
        }
        if (act === "switch_ceo") { switchDemoRole("lin@tradeflow.io", { openCopilot: false }); return; }
        if (act === "audit_pdf") {
          const ui = getUiState(getOrder("valve-de-2026") || { case_id: "valve-de-2026" });
          ui.showBlCheck = true;
          openOrder("valve-de-2026", 5);
          toast(tr("已打开 AI 提单对单", "Opened B/L Check"));
        }
      },
      verifySlip: async (slip_id, order_id, phase) => {
        const r = await fetch("/api/finance/verify-slip", { method: "POST", headers: hdrs(), body: JSON.stringify({ slip_id, order_id, phase }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        toast(tr("银行水单已核销入账", "Bank slip verified"));
        await refreshAllData(); renderAll();
      },
      importBankCsv: async csv_text => {
        const r = await fetch("/api/finance/import-slips", { method: "POST", headers: hdrs(), body: JSON.stringify({ csv_text }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Import failed");
        state.financeData = d;
        state.dashState.showSlipCsv = false;
        const ir = d.import_result || {};
        toast(`${tr("已导入水单", "Imported")} ${ir.imported_count || 0} (${tr("跳过", "skipped")} ${ir.skipped_rows || 0})`);
        renderAll();
      },
      saveMemo: async p => {
        const r = await fetch("/api/memos", { method: "POST", headers: hdrs(), body: JSON.stringify(p) });
        if (r.ok) { state.memos = (await r.json()).memos; renderAll(); }
      },
    };

    window.AiCopilot?.syncUser(baseCtx);

    if (state.nav !== "planner") window.AdminPortalView.cleanupPlanner?.();

    if (state.nav === "order_detail") {
      const o = getOrder();
      if (!o || !o.stage1_sourcing) { state.nav = "orders"; return renderAll(); }
      const fin = window.DashboardView.calcOrderFinancials(o);
      const rStage = o.record_stage || o.fulfillment?.record_stage || ((o.fulfillment?.deposit_status === "paid" || o.fulfillment?.balance_status === "paid") ? "order" : "inquiry");
      const rStageBadge = rStage === "order" ? `<span class="badge ok">${tr("正式订单", "Confirmed Order")}</span>` : (rStage === "lost" ? `<span class="badge bad">${tr("已丢单", "Closed Lost")}</span>` : `<span class="badge warn">${tr("询盘跟进", "Inquiry")}</span>`);
      const tabs = [[1, t("tab1")], [2, t("tab2")], [3, t("tab3")], [4, t("tab4")], [5, t("tab5")]];
      const views = { 1: window.Stage1View, 2: window.Stage2View, 3: window.Stage3View, 4: window.Stage4FulfillView, 5: window.Stage4View };
      const v = views[state.stage] || window.Stage1View;
      const stageCtx = { ...baseCtx, currentOrder: o, uiState: getUiState(o) };
      const salesTeam = state.assignables?.sales_team || [];
      const procTeam = state.assignables?.procurement_team || [];
      const canAssignSales = window.TF_ROLES?.isSalesApprover(role) && salesTeam.length > 0;
      const canAssignProc = window.TF_ROLES?.isProcApprover(role) && procTeam.length > 0;
      vp.innerHTML = `
        <div class="order-header-card">
          <div class="breadcrumb-row">
            <button class="back-link" id="backDashBtn">← ${esc(getNavLabel("orders", role))}</button>
            <div class="chip-row">
              ${rStageBadge}
              <span class="badge info">${esc(tStatus(o.workflow?.order_status || "待核价"))}</span>
              ${!fin.isolated && o.tracking_token ? `<button class="btn sm" id="topTrackLinkBtn">${icon("globe", 13)} ${tr("查单链接", "Track Link")}</button>` : ""}
              ${!fin.isolated ? `<button class="btn sm" id="topQtBtn">${t("docQT")}</button><button class="btn sm" id="topPiBtn">${t("docPI")}</button><button class="btn sm" id="topCiBtn">${t("docCI")}</button>` : ""}
              <button class="btn primary sm" id="topLoadBtn">${icon("printer", 13)} ${t("docPack")}</button>
            </div>
          </div>
          <div class="order-title-row" style="display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap">
            <div><h2>${esc(window.tOrderTitle(o))}</h2><div class="sub-hint">${esc(o.case_id)} · ${tr("业务", "Sales")} ${esc(o.ownership?.owner_sales_name || "—")} · ${tr("采购", "Buyer")} ${esc(o.ownership?.in_public_pool ? tr("待认领", "Unclaimed") : tAuto(o.ownership?.claimed_by_name || "—"))} · ${esc(window.tPort(o.stage1_sourcing.destination_port))}</div></div>
            ${(canAssignSales || canAssignProc) ? `
              <div class="chip-row" id="orderAssignBar">
                ${canAssignSales ? `
                  <select id="assignSalesSel" class="select-inline" style="font-size:12px" title="${tr("指派负责业务", "Assign Sales Owner")}">
                    ${salesTeam.map(m => `<option value="${esc(m.user_id)}" ${m.user_id === o.ownership?.owner_sales_id ? "selected" : ""}>${tr("业务", "Sales")}: ${esc(m.name)}</option>`).join("")}
                  </select>` : ""}
                ${canAssignProc ? `
                  <select id="assignProcSel" class="select-inline" style="font-size:12px" title="${tr("指派负责采购", "Assign Buyer")}">
                    <option value="" ${!o.ownership?.claimed_by_id ? "selected" : ""}>${tr("采购: 待认领", "Buyer: Unclaimed")}</option>
                    ${procTeam.map(m => `<option value="${esc(m.user_id)}" ${m.user_id === o.ownership?.claimed_by_id ? "selected" : ""}>${tr("采购", "Buyer")}: ${esc(m.name)}</option>`).join("")}
                  </select>` : ""}
                <button type="button" class="btn sm" id="applyAssignBtn">${tr("改派", "Assign")}</button>
              </div>` : ""}
          </div>
          <div class="wf-tabs">${tabs.map(([n, l]) => `<button class="wf-tab ${state.stage === n ? "active" : ""}" data-wftab="${n}"><span class="wf-num">${n}</span><span>${l}</span></button>`).join("")}</div>
        </div>
        <div id="orderStageBody" class="${prevCaseKey === o.case_id && state.stage !== prevStageNum ? (state.stage > prevStageNum ? "stage-slide-next" : "stage-slide-prev") : ""}">${v.render(stageCtx)}</div>`;
      prevCaseKey = o.case_id; prevStageNum = state.stage;
      document.getElementById("backDashBtn").addEventListener("click", () => { state.nav = "orders"; setHash("#/orders"); renderAll(); });
      document.getElementById("topTrackLinkBtn")?.addEventListener("click", () => openTrackPreview(o.tracking_token));
      document.getElementById("topQtBtn")?.addEventListener("click", () => openPiModal(o.case_id, "QT"));
      document.getElementById("topPiBtn")?.addEventListener("click", () => {
        if (role === "sales") {
          const f0 = o.fulfillment || {};
          if (f0.offer_review_status === "pending_manager") return toast(tr("采购报价尚待采购经理审定，审定通过后方可签发正式 PI", "Offer pending Procurement Manager review"));
          if (f0.quote_approval_status === "pending_manager") return toast(tr("该单毛利/PI 尚待业务经理复核批准，请先等待经理放行", "Quote/PI pending Sales Manager approval"));
        }
        openPiModal(o.case_id, "PI");
      });
      document.getElementById("topCiBtn")?.addEventListener("click", () => openPiModal(o.case_id, "CI"));
      document.getElementById("topLoadBtn")?.addEventListener("click", () => openLoadingModal(o, window.Stage4View.translateIssues(o.stage4_pack.issues).map(x => x.text)));
      document.getElementById("applyAssignBtn")?.addEventListener("click", () => {
        const pl = {};
        const sSel = document.getElementById("assignSalesSel");
        const pSel = document.getElementById("assignProcSel");
        if (sSel) pl.owner_sales_id = sSel.value;
        if (pSel) pl.claimed_by_id = pSel.value;
        doOrderAction(o.case_id, "assign_order", pl);
      });
      document.querySelectorAll("[data-wftab]").forEach(b => b.addEventListener("click", () => openOrder(o.case_id, Number(b.dataset.wftab))));
      v.bind(stageCtx);
      return;
    }

    if (state.nav === "finance") { vp.innerHTML = window.FinanceView.renderFinance(baseCtx); window.FinanceView.bindFinance(baseCtx); }
    else if (state.nav === "master") {
      vp.innerHTML = window.AdminPortalView.renderMaster(baseCtx);
      document.querySelectorAll("#masterTabBar [data-mt]").forEach(b => b.addEventListener("click", () => { state.dashState.masterTab = b.dataset.mt; renderAll(); }));
      document.getElementById("addStdSkuBtn")?.addEventListener("click", async () => {
        const payload = {
          model: (document.getElementById("stdModelInp")?.value || "").trim(),
          demand: (document.getElementById("stdDemandInp")?.value || "").trim(),
          supplier_alias: (document.getElementById("stdSupInp")?.value || "").trim(),
          guide_price_cny: Number(document.getElementById("stdPriceInp")?.value || 0),
          valid_until: document.getElementById("stdValidInp")?.value || "2027-06-30",
        };
        const r = await fetch("/api/catalog/standard", { method: "POST", headers: hdrs(), body: JSON.stringify(payload) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        state.standardCatalog = d.items || [];
        toast(tr("标准产品已上架", "Standard catalog SKU published"));
        renderAll();
      });
      document.querySelectorAll("[data-del-std]").forEach(b => b.addEventListener("click", async () => {
        const r = await fetch("/api/catalog/standard", { method: "POST", headers: hdrs(), body: JSON.stringify({ delete_sku_id: b.dataset.delStd }) });
        if (r.ok) { state.standardCatalog = (await r.json()).items || []; toast(tr("已下架标准品", "Standard SKU removed")); renderAll(); }
      }));
    } else if (state.nav === "cleaner") { vp.innerHTML = window.DashboardView.renderCleaner(baseCtx); window.DashboardView.bindCleaner(baseCtx); }
    else if (state.nav === "planner") {
      vp.innerHTML = window.AdminPortalView.renderStandalonePlanner(baseCtx);
      window.AdminPortalView.bindStandalonePlanner(baseCtx);
    } else if (state.nav === "admin") {
      vp.innerHTML = window.AdminPortalView.renderAdmin(baseCtx);
      document.querySelectorAll("#adminTabBar [data-at]").forEach(b => b.addEventListener("click", () => { state.dashState.adminTab = b.dataset.at; renderAll(); }));
      document.getElementById("adSaveCompanyBtn")?.addEventListener("click", async () => {
        const nextCs = {
          ...(state.adminData?.company_settings || {}),
          company_name_en: document.getElementById("adCompEn").value, company_name_zh: document.getElementById("adCompZh").value,
          tax_id: document.getElementById("adTax").value, bank_name: document.getElementById("adBank").value,
          swift_code: document.getElementById("adSwift").value, usd_account: document.getElementById("adUsdAcc").value,
          eur_account: document.getElementById("adEurAcc").value, address_en: document.getElementById("adAddr").value,
          shipping_marks: document.getElementById("adMarks")?.value || "",
          seal_text: document.getElementById("adSealText")?.value || "",
          signer_name: document.getElementById("adSigner")?.value || "",
          min_margin_pct: Number(document.getElementById("adMinMargin")?.value ?? 18),
          seal_enabled: !!document.getElementById("adSealEnabled")?.checked,
        };
        const r = await fetch("/api/admin/company_settings", { method: "PATCH", headers: hdrs(), body: JSON.stringify({ data: nextCs }) });
        if (r.ok) { state.adminData = await r.json(); toast(tr("公司抬头、箱唛与电子公章已保存", "Company & seal settings saved")); renderAll(); }
      });
      document.querySelectorAll("#aiPresetBar [data-ai-preset]").forEach(b => b.addEventListener("click", () => {
        document.querySelectorAll("#aiPresetBar [data-ai-preset]").forEach(x => x.classList.remove("active"));
        b.classList.add("active");
        const u = document.getElementById("aiBaseUrl");
        const m = document.getElementById("aiModel");
        if (u) u.value = b.dataset.aiUrl || "";
        if (m) m.value = b.dataset.aiModel || "";
      }));
      const readAiForm = () => ({
        provider_preset: document.querySelector("#aiPresetBar [data-ai-preset].active")?.dataset.aiPreset || state.adminData?.ai_settings?.provider_preset || "deepseek",
        base_url: (document.getElementById("aiBaseUrl")?.value || "").trim(),
        model: (document.getElementById("aiModel")?.value || "").trim(),
        api_key: (document.getElementById("aiApiKey")?.value || "").trim(),
        temperature: Number(document.getElementById("aiTemp")?.value ?? 0.25),
        enabled: !!document.getElementById("aiEnabledChk")?.checked,
      });
      document.getElementById("adSaveAiBtn")?.addEventListener("click", async () => {
        const r = await fetch("/api/admin/ai_settings", { method: "PATCH", headers: hdrs(), body: JSON.stringify({ data: readAiForm() }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Save AI settings failed");
        state.adminData = d;
        state.dashState.aiTestResult = null;
        toast(tr("AI 设置已保存", "AI settings saved"));
        renderAll();
      });
      document.getElementById("adTestAiBtn")?.addEventListener("click", async () => {
        const btn = document.getElementById("adTestAiBtn");
        if (btn) { btn.disabled = true; btn.textContent = tr("测试连通中…", "Testing…"); }
        try {
          const r = await fetch("/api/ai/test", { method: "POST", headers: hdrs(), body: JSON.stringify({ config: readAiForm() }) });
          const d = await r.json();
          state.dashState.aiTestResult = d;
          toast(d.detail || (d.ok ? "OK" : "Failed"));
        } catch {
          state.dashState.aiTestResult = { ok: false, detail: tr("无法连接测试接口", "Network error") };
        }
        renderAll();
      });
      document.getElementById("adCreateInviteBtn")?.addEventListener("click", async () => {
        const email = (document.getElementById("invEmailInp")?.value || "").trim();
        const role = document.getElementById("invRoleSel")?.value || "sales";
        const r = await fetch("/api/admin/invitations", { method: "POST", headers: hdrs(), body: JSON.stringify({ email, role }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        state.adminData = d.admin;
        const url = `${location.origin}${location.pathname}#/invite/${d.invitation.token}`;
        try { await navigator.clipboard.writeText(url); } catch {}
        toast(tr("一次性邀请链接已生成并复制", "One-time invite link created & copied"));
        renderAll();
      });
      document.querySelectorAll("[data-copy-invite]").forEach(b => b.addEventListener("click", async () => {
        const tok = b.dataset.copyInvite;
        const url = `${location.origin}${location.pathname}#/invite/${tok}`;
        try { await navigator.clipboard.writeText(url); } catch {}
        toast(tr("已复制邀请链接，正在预览入职页…", "Copied invite URL, opening preview…"));
        state.inviteToken = tok; state.nav = "public_invite"; setHash(`#/invite/${tok}`);
        await refreshAllData(); renderAll();
      }));
      document.querySelectorAll("[data-revoke-invite]").forEach(b => b.addEventListener("click", async () => {
        const r = await fetch(`/api/admin/invitations/${encodeURIComponent(b.dataset.revokeInvite)}`, { method: "DELETE", headers: hdrs() });
        if (r.ok) { state.adminData = await r.json(); toast(tr("已撤销邀请", "Invite revoked")); renderAll(); }
      }));
      document.querySelectorAll("[data-switch-plan]").forEach(b => b.addEventListener("click", async () => {
        const r = await fetch("/api/admin/plan", { method: "POST", headers: hdrs(), body: JSON.stringify({ plan: b.dataset.switchPlan }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        state.adminData = d; toast(tr("企业套餐已切换并立即生效", "Plan updated")); await refreshAllData(); renderAll();
      }));
      document.getElementById("adSaveChannelBtn")?.addEventListener("click", async () => {
        const nextCh = {
          ...(state.adminData?.channel_integrations || {}),
          email_imap_host: document.getElementById("chImap").value,
          email_smtp_host: document.getElementById("chSmtp").value,
          email_smtp_port: Number(document.getElementById("chSmtpPort")?.value || 465),
          email_account: document.getElementById("chEmail").value,
          email_smtp_pass: document.getElementById("chSmtpPass")?.value || "",
          whatsapp_base_url: document.getElementById("chWaUrl").value,
          whatsapp_instance: document.getElementById("chWaInst").value,
          whatsapp_api_key: document.getElementById("chWaKey")?.value || "",
          whatsapp_webhook_secret: document.getElementById("chWaSec").value,
        };
        const r = await fetch("/api/admin/channel_integrations", { method: "PATCH", headers: hdrs(), body: JSON.stringify({ data: nextCh }) });
        if (r.ok) { state.adminData = await r.json(); toast(tr("渠道配置已保存", "Channel settings saved")); renderAll(); }
      });
      document.getElementById("adTestWaWebhookBtn")?.addEventListener("click", async () => {
        const sec = document.getElementById("chWaSec")?.value || state.adminData?.channel_integrations?.whatsapp_webhook_secret || "";
        const r = await fetch("/api/integrations/webhook/whatsapp", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Webhook-Secret": sec },
          body: JSON.stringify({ tenant_id: state.session.user.tenant_id, case_id: state.orders[0]?.case_id || "", sender: "Marcus Weber", text: "Hi, please send updated PI with company seal and confirm ETD." }),
        });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Webhook failed");
        toast(`${tr("测试消息已同步至订单", "Test message synced to")} ${d.routed_order_id}`);
        await refreshAllData(); renderAll();
      });
      document.getElementById("adCreateUserBtn")?.addEventListener("click", async () => {
        const payload = {
          name: (document.getElementById("newStfName")?.value || "").trim(),
          email: (document.getElementById("newStfEmail")?.value || "").trim(),
          password: document.getElementById("newStfPass")?.value || "Trade2026!",
          role: document.getElementById("newStfRole")?.value || "sales",
        };
        const r = await fetch("/api/admin/users", { method: "POST", headers: hdrs(), body: JSON.stringify(payload) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        state.adminData = d; toast(tr("成员已添加", "Member added")); renderAll();
      });
      document.querySelectorAll("[data-toggle-uid]").forEach(b => b.addEventListener("click", async () => {
        const r = await fetch("/api/admin/users", { method: "POST", headers: hdrs(), body: JSON.stringify({ toggle_user_id: b.dataset.toggleUid }) });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        state.adminData = d; renderAll();
      }));
      document.getElementById("adRunScanBtn")?.addEventListener("click", async () => {
        const r = await fetch("/api/admin/run_inspection", { method: "PATCH", headers: hdrs(), body: "{}" });
        if (r.ok) { const d = await r.json(); toast(`${tr("巡检完成，发现", "Scan complete, hits:")} ${d.total_hits}`); await refreshAllData(); renderAll(); }
      });
      document.getElementById("adResetDemoBtn")?.addEventListener("click", async () => {
        const r = await fetch("/api/admin/reset-demo", { method: "POST", headers: hdrs(), body: "{}" });
        const d = await r.json();
        if (!r.ok) return toast(d.detail || "Failed");
        toast(tr("已重置示例数据", "Sample data reset"));
        await refreshAllData(); renderAll();
      });
    } else {
      vp.innerHTML = window.DashboardView.renderOrders(baseCtx);
      window.DashboardView.bindOrders(baseCtx);
    }
  }

  function applyHashRoute() {
    const h = (location.hash || "").replace(/^#\/?/, "").split("/");
    if (h[0] === "invite" && h[1]) { state.nav = "public_invite"; state.inviteToken = h[1]; return; }
    if (h[0] === "track" && h[1]) { state.nav = "public_track"; state.trackToken = h[1]; return; }
    if (["home", "features", "workflow", "try"].includes(h[0])) {
      state.lpState.page = h[0] === "home" ? "overview" : (h[0] === "workflow" ? "features" : h[0]);
      state.nav = "landing";
      return;
    }
    if (h[0] === "register") { state.authState.mode = "register"; state.nav = "login"; return; }
    if (h[0] === "login") { state.authState.mode = "login"; state.nav = "login"; return; }
    if (!h[0]) {
      if (state.session?.token) { state.nav = "orders"; }
      else { state.lpState.page = "overview"; state.nav = "landing"; }
      return;
    }
    if (!state.session?.token) { state.nav = "login"; return; }
    if (h[0] === "orders" && h[1]) { state.activeCaseId = h[1]; state.stage = Number(h[2] || 1); state.nav = "order_detail"; }
    else if (["orders", "finance", "master", "cleaner", "planner", "admin"].includes(h[0])) state.nav = h[0];
    else state.nav = "orders";
    enforceRoleRoute(state.session.user?.role || "sales", false);
  }

  async function syncCurrentRoute({ initial = false } = {}) {
    applyHashRoute();
    if (state.nav === "public_invite" || state.nav === "public_track") {
      await refreshAllData();
      renderAll();
      return;
    }
    if (isWorkspaceNav()) {
      await enterOrSyncWorkspace({ forceRefresh: initial });
      return;
    }
    renderAll();
  }

  async function init() {
    const onRouteSync = () => { closeMobileSidebar(); syncCurrentRoute({ initial: false }); };
    window.addEventListener("hashchange", onRouteSync);
    window.addEventListener("popstate", onRouteSync);
    document.getElementById("bellBtn").addEventListener("click", e => {
      e.stopPropagation();
      if (state.bellOpen) { closeBellAnimated(); swingBellIcon(); }
      else { state.bellOpen = true; renderChrome(); swingBellIcon(); }
    });
    document.addEventListener("click", e => {
      if (state.bellOpen && !e.target.closest("#bellPopover") && !e.target.closest("#bellBtn")) closeBellAnimated();
      const sb = document.getElementById("sidebar");
      if (sb?.classList.contains("open") && !e.target.closest("#sidebar") && !e.target.closest("#mobileMenuBtn")) sb.classList.remove("open");
    }, true);
    document.getElementById("aiCopilotBtn")?.addEventListener("click", () => window.AiCopilot?.toggleDrawer());
    document.getElementById("mobileMenuBtn")?.addEventListener("click", () => document.getElementById("sidebar").classList.toggle("open"));
    document.getElementById("mobileSidebarCloseBtn")?.addEventListener("click", () => closeMobileSidebar());
    document.getElementById("langBtn").addEventListener("click", () => toggleLangAnimated());
    document.getElementById("themeBtn").addEventListener("click", e => toggleThemeAnimated(e.currentTarget));
    const doLogout = () => {
      closeMobileSidebar(); closeBellAnimated(); window.AiCopilot?.closeDrawer(); hideModal("profileModal"); saveSession(null); state.orders = []; state.financeData = null; state.adminData = null; state.dashState.todoBucket = "all"; state.authState.mode = "login"; setHash("#/login"); renderAll();
    };
    document.getElementById("logoutBtn").addEventListener("click", doLogout);
    document.getElementById("sbMobileLogoutBtn")?.addEventListener("click", doLogout);
    document.getElementById("sbRegisterOwnBtn")?.addEventListener("click", () => {
      document.getElementById("sidebar")?.classList.remove("open");
      closeBellAnimated();
      window.AiCopilot?.closeDrawer();
      state.authState.mode = "register";
      state.nav = "login";
      setHash("#/register");
      window.scrollTo(0, 0);
      renderAll();
    });
    document.getElementById("sbBackHomeBtn")?.addEventListener("click", () => {
      document.getElementById("sidebar")?.classList.remove("open");
      closeBellAnimated();
      window.AiCopilot?.closeDrawer();
      state.nav = "landing";
      state.lpState.page = "overview";
      setHash("#/home");
      window.scrollTo(0, 0);
      renderAll();
    });
    document.getElementById("sbUserFoot")?.addEventListener("click", openProfileModal);
    document.getElementById("closeProfileBtn")?.addEventListener("click", () => hideModal("profileModal"));
    document.getElementById("openNewOrderBtn").addEventListener("click", openNewOrderModal);
    document.getElementById("closeNewOrderBtn").addEventListener("click", () => hideModal("newOrderModal"));
    document.getElementById("docCloseBtn").addEventListener("click", () => hideModal("docModal"));
    document.getElementById("docPrintBtn").addEventListener("click", () => window.print());
    window.addEventListener("keydown", e => { if (e.key === "Escape") { closeBellAnimated(); window.AiCopilot?.closeDrawer(); hideModal("docModal"); hideModal("newOrderModal"); hideModal("profileModal"); } });
    await syncCurrentRoute({ initial: true });
  }

  init();
})();
