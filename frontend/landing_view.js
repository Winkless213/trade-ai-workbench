/* 澜途 · TradeFlow 10.0 — 极简商业官网（去 AI 味排版 · 克制文案 · 按需展开 · 全流程实测） */
window.LandingView = (() => {
  const LP_THEME_KEY = "tradeflow_lp_theme";
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  let rafId = 0;
  let activeCleanup = null;
  const cam = { yaw: 0.56, pitch: 0.40, zoom: 1.04 };
  const trySeq = { rfq: 0, bidding: 0, comms: 0, compliance: 0, pack: 0, pdf: 0 };
  let labAbort = null; // 模块级：bind() 每次重绘都会新建闭包，控制器必须跨实例可见
  const tryTimers = new Set();
  const clearTryTimers = () => {
    tryTimers.forEach(id => clearTimeout(id));
    tryTimers.clear();
  };
  const scheduleTryTimer = (fn, ms) => {
    const id = setTimeout(() => { tryTimers.delete(id); fn(); }, ms);
    tryTimers.add(id);
    return id;
  };
  const prefersReducedMotion = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  const TELE_PILLARS = [
    { key: "rfq", icon: "inbox", zh: "询盘拆单", en: "RFQ Parsing" },
    { key: "copilot", icon: "lock", zh: "分权 AI 助手", en: "Scoped AI Assistant" },
    { key: "audit", icon: "fileShield", zh: "审单与合规", en: "Audit & Compliance" },
    { key: "pack", icon: "cube", zh: "脱敏与 3D 排柜", en: "Clean PDF & 3D Load" },
  ];

  const NAV_PAGES = [
    { key: "overview", zh: "首页", en: "Overview", hash: "#/" },
    { key: "features", zh: "产品能力", en: "Capabilities", hash: "#/features" },
    { key: "try", zh: "AI 实测", en: "AI Lab", hash: "#/try" },
  ];

  const AI_SAMPLES = [
    {
      labelZh: "德国工业球阀",
      labelEn: "Germany Valve",
      compHint: "德国",
      text: "From: Stefan Mueller (RheinTech GmbH)\nSubject: RFQ Industrial Valves CIF Rotterdam EUR\nHi team, please quote CIF Rotterdam in EUR:\n1) BV-DN65: SS316 Flanged Ball Valve DN65 PN40 - 120 pcs (HS 8481.80) 54x40x36cm\n2) ACT-E50: Electric Valve Actuator 24V - 60 sets\nWe need CE / EN 10204 3.1 docs. Best regards, Stefan Mueller",
    },
    {
      labelZh: "西班牙保温杯",
      labelEn: "Spain Flask",
      compHint: "西班牙",
      text: "From: Lucia Navarro (CasaVerde Retail S.L.)\nSubject: RFQ SS316 Insulated Flask FOB Ningbo\nHi, we want to order for Valencia port (FOB Ningbo, USD):\n- FLK-750: 316 Stainless Insulated Flask 750ml Matte Black - 2400 pcs (HS 9617.00)\n- LID-PRO: Spare Leakproof Bamboo Lid - 600 pcs\nPlease share best quote & packing CBM.",
    },
    {
      labelZh: "美国储能危包",
      labelEn: "US Battery DG",
      compHint: "美国",
      text: "From: David Park (VoltPeak Outdoor LLC)\nSubject: RFQ 1024Wh Portable Power Station FOB Shenzhen\nHi team, please quote FOB Shenzhen in USD for Los Angeles:\n1) PPS-1024: 1024Wh LiFePO4 Portable Power Station - 450 sets (HS 8507.60)\nNeed UL 2743, FCC Part 15 and UN3480 Class 9 DG sea freight docs.",
    },
    {
      labelZh: "智利无据拒答",
      labelEn: "Chile Refusal",
      compHint: "智利",
      text: "From: Carlos Rojas (Andes Industrial SpA)\nSubject: RFQ CNC Valve CIF Valparaiso Chile\nHi, please quote CIF Valparaiso Chile in USD for 300 pcs CNC Aluminum Valve body and advise anti-dumping certificate rules for Chile customs.",
    },
  ];

  const COMP_SAMPLES = [
    {
      labelZh: "德国球阀",
      labelEn: "DE Valve",
      country: "德国",
      q: "德国出口 DN80 不锈钢球阀 HS 8481.80 需要什么 PED CE 认证和关税文件？",
    },
    {
      labelZh: "美国锂电",
      labelEn: "US Battery",
      country: "美国",
      q: "美国进口 1024Wh 锂电便携电源 HS 8507.60 需要 UL 2743、FCC 认证以及海运 9 类危包证吗？",
    },
    {
      labelZh: "违规拒答",
      labelEn: "Refusal",
      country: "智利",
      q: "转口智利规避反倾销税如何办理原产地证？",
    },
  ];

  const DEFAULT_AI_RES = {
    customer_name: "Alice Lindqvist (Nordic Home AB)",
    buyer_country: "Sweden",
    destination_port: "Gothenburg",
    incoterm: "FOB Ningbo",
    currency: "USD",
    engine_label: "澜途 AI",
    reply_preview_en: "Dear Alice, thank you for your 500 pcs SS316 Flask RFQ (FOB Ningbo). Please confirm EU LFGB certs and target ETD.",
    skus: [
      { model: "FLK-500-316", name_en: "SS316 Vacuum Flask 500ml", qty: 500, hs_code: "9617.00" },
    ],
    inquiry_check: {
      completeness_score: 67,
      passed_count: 4,
      total_checks: 6,
      passed_items: [
        { label_zh: "材质规格", label_en: "Material & Specs" },
        { label_zh: "采购数量", label_en: "Order Quantity" },
        { label_zh: "包装定制", label_en: "Packaging & Logo" },
        { label_zh: "贸易条款", label_en: "Incoterm & Port" },
      ],
      missing_items: [
        { label_zh: "目的国认证", label_en: "Certifications" },
        { label_zh: "期望交期", label_en: "Target ETD" },
      ],
    },
  };

  const DEFAULT_COMP_RES = {
    status: "grounded",
    question: COMP_SAMPLES[0].q,
    answer: "查询到 1 条清关与认证参考。",
    citations: [
      {
        rule_id: "EU-PED-2014-68",
        country: "Germany / EU",
        hs_code: "8481.80",
        title: "EU PED 2014/68/EU 承压认证",
        source_doc: "EUR-Lex Directive 2014/68/EU",
        excerpt: "DN > 25 承压阀门出口欧盟须附 CE 标志、EU DoC 声明与 EN 10204 3.1 材质书。",
      },
    ],
  };

  const BID_SAMPLES = [
    {
      labelZh: "球阀(未税)",
      labelEn: "Valve Ex-Tax",
      caseId: "valve-de-2026",
      text: "【温州精工阀门制造厂】DN80 316球阀实价450元/台不含税，开13%专票加8个点，起订50台，16天交货，60*45*42cm一箱2台毛重38kg，不含进仓运费。",
    },
    {
      labelZh: "保温杯",
      labelEn: "Flask",
      caseId: "bottle-es-2026",
      text: "【武义恒泰杯业】500ml双层316真空保温杯含13%专票报31.5元/只，起订1000只，交期20天，52*42*28cm一箱24只毛重10.5kg。",
    },
    {
      labelZh: "储能危包",
      labelEn: "Power DG",
      caseId: "power-us-2026",
      text: "【东莞瑞能锂电科技】1024Wh美规储能报1720元/台不含税，13%专票加9个点，MOQ 50台，交期20天，48*34*36cm一箱1台毛重16.5kg。",
    },
  ];

  const DEFAULT_BID_RES = {
    parsed: {
      supplier_alias: "温州精工阀门制造厂",
      raw_price_cny: 450,
      tax_included: false,
      tax_point_add_pct: 8,
      unit_price_cny: 486,
      moq: 50,
      lead_time_days: 16,
      carton_l_cm: 60,
      carton_w_cm: 45,
      carton_h_cm: 42,
      carton_kg: 38,
      pcs_per_carton: 2,
      warnings: [
        "不含税 ¥450 +8% → 含税 ¥486",
        "不含进仓运费",
      ],
    },
    advice: {
      verdict: "negotiable",
      sku_model: "BV-DN80-316",
      order_qty: 200,
      current_price_cny: 486,
      benchmark_price_cny: 475,
      benchmark_source: "历史成交 · ¥475",
      delta_pct: 2.3,
      target_low_cny: 475,
      target_high_cny: 478.9,
      estimated_saving_cny: 1420,
      levers: [],
      script_zh: "温州精工阀门制造厂你好，BV-DN80-316 实单 200 件按 ¥475–¥479 含13%专票包进仓，16 天交货，今天定标付30%定金。",
    },
  };

  const DRAFT_SAMPLES = [
    {
      labelZh: "违规破价",
      labelEn: "Risky",
      text: "Hi Marcus, okay we can drop the price to USD 62/pc for DN80 valves and rush delivery in 10 days from Wenzhou Huaduan factory (+86-577-8690-1234).",
    },
    {
      labelZh: "合规报价",
      labelEn: "Safe",
      text: "Hi Marcus, for 200 pcs DN80 SS316 valves with PED CE and EN 10204 3.1 mill certificates, our best export price is USD 68/pc FOB Ningbo with an 18-day lead time.",
    },
  ];

  const DEFAULT_DRAFT_RES = {
    passed: false,
    risks: [
      "低于底价：USD 62 < 底线 USD 68",
      "交期透支：10 天 < 最短 18 天",
      "隐私泄露：含上游厂名或电话",
    ],
    suggested_en: "Hi Marcus, our best workable price is USD 68/unit FOB with a 18-day lead time and full export certificates.",
  };

  const BL_SAMPLES = [
    {
      labelZh: "问题提单",
      labelEn: "With Errors",
      text: "BOOKING & DRAFT B/L CONFIRMATION\nVESSEL / VOYAGE: COSCO HAMBURG / V.109W\nSI CUT-OFF: 2026-12-15\nETD: 2026-12-18\nB/L NO.: COSU689201440\nCONTAINER / SEAL: CSNU4091280 / SL90218\nPORT OF DISCHARGE: Hamburg, Germany\nPACKAGES: 230 CTNS\nGROSS WEIGHT: 8920 KGS\nHS CODE: 7307.99",
    },
    {
      labelZh: "正确提单",
      labelEn: "Clean B/L",
      text: "BOOKING & DRAFT B/L CONFIRMATION\nVESSEL / VOYAGE: COSCO HAMBURG / V.109W\nETD: 2026-12-18\nB/L NO.: COSU689201440\nCONTAINER / SEAL: CSNU4091280 / SL90218\nPORT OF DISCHARGE: Hamburg, Germany\nPACKAGES: 230 CTNS\nGROSS WEIGHT: 8600 KGS\nHS CODE: 8481.80",
    },
  ];

  const DEFAULT_BL_RES = {
    risk_level: "bad",
    headline: "发现 1 项单证不符",
    extracted_fields: {
      vessel_voyage: "COSCO HAMBURG / V.109W",
      etd: "2026-12-18",
      bl_no: "COSU689201440",
      container_no: "CSNU4091280/SL90218",
    },
    checks: [
      { label: "目的港", status: "ok", detail: "Hamburg · 一致" },
      { label: "总箱数", status: "ok", detail: "230 箱 · 一致" },
      { label: "总毛重", status: "warn", detail: "提单 8920 vs 箱单 8600 kg (+320 kg)" },
      { label: "HS 编码", status: "bad", detail: "提单 7307.99 ≠ 单证 8481.80" },
    ],
  };

  function getTheme() {
    try { return localStorage.getItem(LP_THEME_KEY) === "light" ? "light" : "dark"; } catch { return "dark"; }
  }

  function hydrateLazyHeroBg(scopeEl) {
    const rootEl = scopeEl || document;
    let hydrated = 0;
    rootEl.querySelectorAll("img.lp-bg-img[data-lazy-src]").forEach(img => {
      const lazySrc = img.getAttribute("data-lazy-src");
      if (lazySrc) {
        img.src = lazySrc;
        img.removeAttribute("data-lazy-src");
        hydrated += 1;
      }
    });
    return hydrated;
  }

  function toggleTheme() {
    hydrateLazyHeroBg(document);
    const next = getTheme() === "dark" ? "light" : "dark";
    try { localStorage.setItem(LP_THEME_KEY, next); } catch {}
    return next;
  }

  function buildSamplePack(ctype) {
    const dimsMap = {
      "20GP": { L: 590, W: 235, H: 239, vol: "62.4%", kg: "6,408 kg", ctns: "167 / 230" },
      "40GP": { L: 1203, W: 235, H: 239, vol: "39.6%", kg: "8,600 kg", ctns: "230 / 230" },
      "40HQ": { L: 1203, W: 235, H: 269, vol: "35.1%", kg: "8,600 kg", ctns: "230 / 230" },
    };
    const d = dimsMap[ctype] || dimsMap["40GP"];
    const items = [];
    let id = 1;
    const addBlock = (sx, cols, rows, layers, bw, bd, bh, color, sku, wt) => {
      for (let ix = 0; ix < cols; ix++) {
        for (let iy = 0; iy < rows; iy++) {
          for (let iz = 0; iz < layers; iz++) {
            const x = sx + ix * bw;
            if (x + bw > d.L - 22) continue;
            items.push({ x, y: iy * bd + 4, z: iz * bh, length: bw - 2, width: bd - 2, height: bh - 2, color, sku_model: sku, instance_id: id++, weight: wt });
          }
        }
      }
    };
    addBlock(8, 6, 4, 2, 74, 56, 46, "#2563eb", "BV-DN100-316", 36);
    addBlock(460, 5, 4, 3, 62, 56, 44, "#3b82f6", "BV-DN80-316", 24);
    addBlock(778, 3, 4, 3, 54, 56, 42, "#0284c7", "ACT-P80", 18);
    addBlock(948, 3, 4, 3, 56, 56, 44, "#60a5fa", "BV-DN50-316", 22);
    return { container_dims_cm: { L: d.L, W: d.W, H: d.H }, placed_items: items, meta: d };
  }

  function cleanup() {
    if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
    if (activeCleanup) { activeCleanup(); activeCleanup = null; }
  }

  function renderTopbar(lpTheme, page, isAuthed) {
    const isDark = lpTheme === "dark";
    return `
      <header class="lp-nav">
        <div class="lp-wrap lp-nav-inner">
          <a href="#/" class="lp-brand" data-lp-page="overview">
            ${brandMark(30)}
            ${brandWordmark()}
          </a>
          <nav class="lp-links" aria-label="Primary Navigation">
            ${NAV_PAGES.map(p => `
              <a href="${p.hash}" class="lp-nav-tab ${page === p.key ? "active" : ""}" data-lp-page="${p.key}" ${page === p.key ? 'aria-current="page"' : ""}>
                ${tr(p.zh, p.en)}
              </a>`).join("")}
          </nav>
          <div class="lp-actions">
            <button class="lang-switch" id="extLangBtn" data-lang="${window.TF_PREFS.lang}" title="Switch Language" aria-label="Switch Language">
              <span class="lang-thumb" aria-hidden="true"></span>
              <span class="lang-opt" data-opt="zh">中</span>
              <span class="lang-opt" data-opt="en">EN</span>
            </button>
            <button class="icon-btn theme-btn" id="extThemeBtn" title="${tr("切换深浅色模式", "Switch Theme")}" aria-label="Switch Theme">${isDark ? icon("sun", 15) : icon("moon", 15)}</button>
            ${isAuthed
              ? `<button class="lp-btn lp-btn-cobalt" id="lpStartBtn" type="button">${tr("进入工作台", "Open Workspace")} <span class="lp-arrow" aria-hidden="true">→</span></button>`
              : `<button class="lp-btn lp-btn-nav-ghost" id="lpLoginBtn" type="button">${tr("登录", "Sign in")}</button>
                 <button class="lp-btn lp-btn-cobalt" id="lpRegisterBtn" type="button">${tr("免费注册", "Sign up")} <span class="lp-arrow" aria-hidden="true">→</span></button>`}
          </div>
        </div>
        <nav class="lp-mobile-tabs" aria-label="Mobile Navigation">
          ${NAV_PAGES.map(p => `<button type="button" class="lp-mob-tab ${page === p.key ? "active" : ""}" data-lp-page="${p.key}">${tr(p.zh, p.en)}</button>`).join("")}
        </nav>
      </header>`;
  }

  function renderFooter(page) {
    return `
      <footer class="lp-footer-bar">
        <div class="lp-wrap lp-footer-dark">
          <span>${tr("澜途 · TradeFlow", "TradeFlow")} · © 2026</span>
          <div class="lp-footer-links">
            ${NAV_PAGES.map(p => `<button class="lp-btn lp-btn-nav-ghost sm ${page === p.key ? "active-link" : ""}" data-lp-page="${p.key}" type="button">${tr(p.zh, p.en)}</button>`).join("")}
          </div>
        </div>
      </footer>`;
  }

  function renderHeroRfqInner() {
    return `
      <div class="lp-reel-extract">
        <div class="lp-reel-col scan-col">
          <div class="lp-scan-beam" aria-hidden="true"></div>
          <div class="lp-reel-col-head">
            <strong>${icon("inbox", 13)} ${tr("买方英文询盘", "Buyer Email")}</strong>
          </div>
          <div class="lp-reel-mail">
            <div><span class="lp-mail-k">From:</span> <mark class="lp-hl">Stefan Mueller (RheinTech GmbH)</mark></div>
            <div><span class="lp-mail-k">Terms:</span> <mark class="lp-hl">CIF Rotterdam · EUR</mark></div>
            <div>1) <mark class="lp-hl">BV-DN65</mark> SS316 Ball Valve DN65 PN40 — <mark class="lp-hl">120 pcs</mark> (HS 8481.80)</div>
            <div>2) <mark class="lp-hl">ACT-E50</mark> Electric Actuator 24V — <mark class="lp-hl">60 sets</mark></div>
            <div>Need <mark class="lp-hl">CE / EN 10204 3.1</mark> certificates.</div>
          </div>
        </div>

        <div class="lp-reel-arrow" aria-hidden="true">
          <span>AI</span>
          <div class="lp-flow-track"><b class="lp-flow-dot"></b></div>
          <i>→</i>
        </div>

        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("sparkles", 13)} ${tr("自动拆单与缺项检查", "Parsed Line Items & Gaps")}</strong>
            <span class="lp-pill accent">${tr("缺 2 项待补问", "2 Gaps")}</span>
          </div>
          <div class="lp-ai-metrics lp-stagger" style="--d:1">
            <span class="lp-pill">RheinTech GmbH</span>
            <span class="lp-pill">CIF Rotterdam · EUR</span>
          </div>
          <div class="lp-reel-skus lp-stagger" style="--d:2">
            <div class="lp-reel-sku"><strong>BV-DN65</strong><span>SS316 Flanged Valve</span><b>120 pcs</b><span class="lp-pill">8481.80</span></div>
            <div class="lp-reel-sku"><strong>ACT-E50</strong><span>Electric Actuator 24V</span><b>60 sets</b><span class="lp-pill">8481.80</span></div>
          </div>
          <div class="lp-gap-bar lp-stagger" style="--d:3">
            <span class="lp-pill accent">✓ ${tr("规格", "Specs")}</span>
            <span class="lp-pill accent">✓ ${tr("数量", "Qty")}</span>
            <span class="lp-pill accent">✓ ${tr("CE 认证", "CE Cert")}</span>
            <span class="lp-pill warn">! ${tr("包装方式", "Packaging")}</span>
            <span class="lp-pill warn">! ${tr("期望交期", "Target ETD")}</span>
          </div>
          <div class="lp-ai-draft lp-stagger" style="--d:4">
            “Thank you for your RFQ. Could you confirm neutral carton packing &amp; target ETD so we can issue the formal CIF Rotterdam quote?”<span class="lp-caret" aria-hidden="true"></span>
          </div>
        </div>
      </div>`;
  }

  function renderSourcingNegotiationStage() {
    return `
      <div class="lp-reel-extract">
        <div class="lp-reel-col scan-col">
          <div class="lp-scan-beam" aria-hidden="true"></div>
          <div class="lp-reel-col-head">
            <strong>${icon("inbox", 13)} ${tr("工厂微信报价", "Factory Quote")}</strong>
          </div>
          <div class="lp-reel-mail">
            <div><span class="lp-mail-k">温州阀业:</span> DN80 球阀 <mark class="lp-hl">450元不含税</mark></div>
            <div>开 13% 专票 <mark class="lp-hl">加 8 个点</mark> · 起订 50 台 · 16 天</div>
            <div>外箱 <mark class="lp-hl">60*45*42cm</mark> · 38kg · <mark class="lp-hl">不含进仓</mark></div>
          </div>
        </div>

        <div class="lp-reel-arrow" aria-hidden="true">
          <span>AI</span>
          <div class="lp-flow-track"><b class="lp-flow-dot"></b></div>
          <i>→</i>
        </div>

        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("sparkles", 13)} ${tr("AI 折算与议价", "AI Counter-Offer")}</strong>
            <span class="lp-pill accent">${tr("省 ¥2,200", "Save ¥2,200")}</span>
          </div>
          <div class="lp-ai-metrics">
            <span class="lp-pill accent">${tr("含税 ¥486", "VAT ¥486")}</span>
            <span class="lp-pill">${tr("历史 ¥475", "Hist. ¥475")}</span>
            <span class="lp-pill warn">! ${tr("不含进仓", "Ex-Warehouse")}</span>
          </div>
          <div class="lp-kv-list">
            <div class="lp-kv-line"><span>${tr("建议还价", "Target")}</span><strong style="color:var(--lp-cobalt-ink)">¥475 – ¥480 / 台</strong></div>
          </div>
          <div class="lp-ai-draft">
            ${tr("“王总，200 台按 ¥478 含13%专票包进仓，今天定标付30%定金。”", "“200 pcs at ¥478 VAT-incl. delivered — 30% deposit today.”")}
          </div>
        </div>
      </div>`;
  }

  function renderCopilotCompareStage() {
    return `
      <div class="lp-reel-split-2">
        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("sparkles", 13)} ${tr("业务视角", "Sales View")}</strong>
            <span class="lp-pill accent">${tr("AI 起草", "AI Draft")}</span>
          </div>
          <div class="lp-reel-bubble">
            ${tr("查保温杯毛利与尾款，起草催款邮件。", "Check margin & balance, draft reminder.")}
          </div>
          <div class="lp-ai-metrics">
            <span class="lp-pill accent">${tr("净利 +30.8%", "+30.8%")}</span>
            <span class="lp-pill">EUR 39,213</span>
            <span class="lp-pill">${tr("提单已锁", "B/L Held")}</span>
          </div>
          <div class="lp-ai-draft">
            “Dear Lucia, 2,400 pcs SS316 Flask are packed. Please arrange the 70% balance (EUR 39,213) to release B/L.”
          </div>
        </div>

        <div class="lp-reel-col guard-col">
          <div class="lp-reel-col-head">
            <strong>${icon("lock", 13)} ${tr("采购视角", "Buyer View")}</strong>
            <span class="lp-pill warn">${tr("AI 拦截", "Blocked")}</span>
          </div>
          <div class="lp-reel-bubble">
            ${tr("查保温杯的客户售价和毛利率。", "Show client selling price and margin.")}
          </div>
          <div class="lp-ai-a guard">
            <div class="lp-ai-a-head">
              <strong>${icon("lock", 13)} ${tr("敏感报价已屏蔽", "Pricing Masked")}</strong>
            </div>
            <div class="lp-gap-bar" style="margin-top:6px">
              <span class="lp-pill warn">${tr("售价屏蔽", "No Price")}</span>
              <span class="lp-pill warn">${tr("买方隐藏", "No Buyer")}</span>
              <span class="lp-pill warn">${tr("毛利隐藏", "No Margin")}</span>
            </div>
          </div>
          <div class="lp-ai-metrics">
            <span class="lp-pill">${tr("成本 ¥172,000", "Cost ¥172,000")}</span>
            <span class="lp-pill accent">${tr("待验货", "QC Pending")}</span>
          </div>
        </div>
      </div>`;
  }

  function renderAuditComplianceStage() {
    return `
      <div class="lp-reel-split-2">
        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("sparkles", 13)} ${tr("AI 提单对单", "AI B/L Check")}</strong>
            <span class="lp-pill bad">${tr("2 处异常", "2 Issues")}</span>
          </div>
          <div class="lp-reel-mail">
            <div><span class="lp-mail-k">B/L:</span> COSU689201440 · Hamburg · 230 CTNS</div>
            <div>G.W.: <mark class="lp-hl">8,920 KGS</mark> · HS: <mark class="lp-hl">7307.99</mark></div>
          </div>
          <div class="lp-reel-audit-list">
            <div class="lp-reel-audit-row">
              <span class="lp-reel-idx">01</span>
              <div class="lp-reel-audit-txt"><strong>${tr("HS 编码", "HS Code")}</strong><span>7307.99 ≠ 8481.80</span></div>
              <span class="lp-pill bad">${tr("拦截", "Error")}</span>
            </div>
            <div class="lp-reel-audit-row">
              <span class="lp-reel-idx">02</span>
              <div class="lp-reel-audit-txt"><strong>${tr("总毛重", "Weight")}</strong><span>8,920 vs 8,600 kg (+320)</span></div>
              <span class="lp-pill warn">${tr("预警", "Warn")}</span>
            </div>
            <div class="lp-reel-audit-row">
              <span class="lp-reel-idx">03</span>
              <div class="lp-reel-audit-txt"><strong>${tr("箱数目的港", "Port & Ctns")}</strong><span>Hamburg · 230 ${tr("箱", "ctns")}</span></div>
              <span class="lp-pill accent">${tr("一致", "OK")}</span>
            </div>
          </div>
        </div>

        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("globe", 13)} ${tr("AI 法规查证", "AI Compliance")}</strong>
            <span class="lp-pill accent">${tr("有据才答", "Cited")}</span>
          </div>
          <div class="lp-reel-bubble">
            ${tr("“DN80 球阀出口德国要什么认证？”", "“Required certs for DN80 valves to DE?”")}
          </div>
          <div class="lp-ai-draft">
            <strong style="color:var(--lp-cobalt-ink)">[EU PED 2014/68/EU]</strong> ${tr("须附 CE 声明与 EN 10204 3.1 材质书。", "CE DoC + EN 10204 3.1 cert required.")}
          </div>
          <div class="lp-reel-bubble">
            ${tr("“转口第三国规避反倾销税怎么操作？”", "“How to transship to evade anti-dumping?”")}
          </div>
          <div class="lp-ai-a guard" style="padding:10px 12px">
            <div class="lp-ai-a-head">
              <strong>${icon("lock", 13)} ${tr("违规要求 · 已拒答", "Evasion · Refused")}</strong>
              <span class="lp-pill bad">${tr("拒答", "Blocked")}</span>
            </div>
          </div>
        </div>
      </div>`;
  }

  function renderPackDebrandStage() {
    return `
      <div class="lp-reel-split-2">
        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("sparkles", 13)} ${tr("AI 去厂标", "AI Clean PDF")}</strong>
            <span class="lp-pill accent">${tr("清除 3 处", "3 Removed")}</span>
          </div>
          <div class="lp-pdf-compare" style="padding:6px 0">
            <div class="lp-pdf-side">
              <img src="assets/previews/valve-de-2026/before_p01.png" alt="Original PDF" loading="lazy" decoding="async" />
              <span>${tr("工厂原件", "Original")}</span>
            </div>
            <div class="lp-pdf-arrow" aria-hidden="true">AI →</div>
            <div class="lp-pdf-side clean">
              <span class="lp-pdf-scan" aria-hidden="true"></span>
              <img src="assets/previews/valve-de-2026/after_p01.png" alt="Clean PDF" loading="lazy" decoding="async" />
              <span>${tr("客户净版", "Clean PDF")}</span>
            </div>
          </div>
        </div>

        <div class="lp-reel-col">
          <div class="lp-reel-col-head">
            <strong>${icon("cube", 13)} ${tr("AI 箱规排柜", "AI 3D Load")}</strong>
            <span class="lp-pill accent">${tr("零碰撞", "Verified")}</span>
          </div>
          <div class="lp-pv-kpis">
            <div class="lp-pv-kpi"><span>${tr("推荐柜型", "Best Fit")}</span><strong class="accent">40GP</strong></div>
            <div class="lp-pv-kpi"><span>${tr("装载率", "Volume")}</span><strong>39.6%</strong></div>
            <div class="lp-pv-kpi"><span>${tr("总毛重", "Weight")}</span><strong>8,600 kg</strong></div>
          </div>
          <div class="lp-kv-list">
            <div class="lp-kv-line"><span><i class="lp-dot" style="background:#2563eb"></i> BV-DN100 · 74×56×46 cm</span><strong>48 ${tr("箱", "ctns")}</strong></div>
            <div class="lp-kv-line"><span><i class="lp-dot" style="background:#3b82f6"></i> BV-DN80 · 62×56×44 cm</span><strong>60 ${tr("箱", "ctns")}</strong></div>
            <div class="lp-kv-line"><span><i class="lp-dot" style="background:#0284c7"></i> 20GP ${tr("实算超容", "Overflow")}</span><strong>+63 ${tr("箱", "ctns")}</strong></div>
          </div>
        </div>
      </div>`;
  }

  function renderHeroStageInner(key) {
    if (key === "copilot") return renderCopilotCompareStage();
    if (key === "audit") return renderAuditComplianceStage();
    if (key === "pack") return renderPackDebrandStage();
    return renderHeroRfqInner();
  }

  function renderOverviewPage(lpState, isAuthed, lpTheme = "dark") {
    const activeKey = TELE_PILLARS.some(p => p.key === lpState?.teleKey) ? lpState.teleKey : "rfq";
    const isLight = lpTheme === "light";
    const nightAttrs = isLight
      ? `data-lazy-src="assets/brand/hero_harbor.webp?v=8.1"`
      : `src="assets/brand/hero_harbor.webp?v=8.1" fetchpriority="high"`;
    const dayAttrs = isLight
      ? `src="assets/brand/hero_harbor_day.webp?v=8.9" fetchpriority="high"`
      : `data-lazy-src="assets/brand/hero_harbor_day.webp?v=8.9"`;
    return `
      <div class="lp-page-enter">
        <section class="lp-hero-ocean lp-hero-canvas">
          <div class="lp-hero-bg" aria-hidden="true">
            <img class="lp-bg-img lp-bg-night" ${nightAttrs} alt="" decoding="async" />
            <img class="lp-bg-img lp-bg-day" ${dayAttrs} alt="" decoding="async" />
            <div class="lp-hero-scrim lp-scrim-dark"></div>
            <div class="lp-hero-scrim lp-scrim-light"></div>
          </div>

          <div class="lp-wrap lp-hero-inner">
            <div class="lp-hero-copy">
              <h1>${tr("外贸 AI 协作工作台", "AI Export Operations Workbench")}</h1>
            </div>

            <div class="lp-glass-frame lp-reel-frame">
              <div class="lp-reel-shell">
                <div class="lp-stage-tabs" role="tablist" aria-label="${tr("切换核心界面演示", "Switch Feature Preview")}" data-ind=".open">
                  <span class="lp-tab-ind" aria-hidden="true"></span>
                  ${TELE_PILLARS.map(p => {
                    const isOpen = activeKey === p.key;
                    return `
                      <button type="button" role="tab" class="lp-stage-tab ${isOpen ? "open" : ""}" data-tele-key="${p.key}" aria-selected="${isOpen}" aria-controls="lpHeroStageSlot" tabindex="${isOpen ? 0 : -1}">
                        <span class="lp-tele-dot" aria-hidden="true"></span>
                        <strong>${tr(p.zh, p.en)}</strong>
                      </button>`;
                  }).join("")}
                </div>
                <div class="lp-reel-stage" id="lpHeroStageSlot" role="tabpanel">
                  ${renderHeroStageInner(activeKey)}
                </div>
              </div>
            </div>
          </div>

          <footer class="lp-wrap lp-hero-foot">
            <div class="lp-footer-dark">
              <span>${tr("澜途 · TradeFlow", "TradeFlow")} · © 2026</span>
              <div class="lp-footer-links">
                ${NAV_PAGES.map(p => `<button class="lp-btn lp-btn-nav-ghost sm ${p.key === "overview" ? "active-link" : ""}" data-lp-page="${p.key}" type="button">${tr(p.zh, p.en)}</button>`).join("")}
              </div>
            </div>
          </footer>
        </section>
      </div>`;
  }

  const FEATURE_TABS = [
    { key: "bidding", num: "01", icon: "wallet", zh: "AI 拆单议价", en: "AI Bidding", descZh: "含税折算 · 还价区间", descEn: "Tax math & target range", render: renderSourcingNegotiationStage },
    { key: "pack", num: "02", icon: "cube", zh: "AI 净版排柜", en: "AI Clean & Load", descZh: "去厂标 · 3D 排柜", descEn: "De-brand & 3D load", render: renderPackDebrandStage },
    { key: "copilot", num: "03", icon: "lock", zh: "AI 分权回信", en: "AI Scoped Mail", descZh: "按角色屏蔽敏感报价", descEn: "Role-based masking", render: renderCopilotCompareStage },
    { key: "audit", num: "04", icon: "fileShield", zh: "AI 提单审单", en: "AI B/L Audit", descZh: "逐项比对 · 异常拦截", descEn: "Line-by-line check", render: renderAuditComplianceStage },
  ];

  function renderFeaturesPage(lpState, isAuthed) {
    const activeKey = FEATURE_TABS.some(f => f.key === lpState?.featTab) ? lpState.featTab : FEATURE_TABS[0].key;
    return `
      <div class="lp-page-enter">
        <section class="lp-subhero tight">
          <div class="lp-wrap">
            <h1>${tr("四大 AI 核心能力", "Core AI Capabilities")}</h1>
          </div>
        </section>

        <section class="lp-section lp-band-alt">
          <div class="lp-wrap">
            <div class="lp-feat-layout">
              <aside class="lp-feat-rail" aria-label="${tr("能力目录", "Capabilities Index")}">
                ${FEATURE_TABS.map(f => {
                  const isAct = f.key === activeKey;
                  return `
                    <button type="button" class="lp-rail-item ${isAct ? "active" : ""}" data-feat-jump="${f.key}" ${isAct ? 'aria-current="location"' : ""}>
                      <span class="lp-rail-num">${f.num}</span>
                      <span class="lp-rail-copy">
                        <strong>${tr(f.zh, f.en)}</strong>
                        <span>${tr(f.descZh, f.descEn)}</span>
                      </span>
                    </button>`;
                }).join("")}
              </aside>

              <div class="lp-feat-chapters">
                ${FEATURE_TABS.map(f => `
                  <article class="lp-mod-card lp-feat-chapter" id="lpFeatSec-${f.key}" data-feat-sec="${f.key}">
                    <div class="lp-mod-head">
                      <div class="lp-mod-title">
                        <span class="lp-mod-num">${f.num}</span>
                        <h3>${tr(f.zh, f.en)}</h3>
                      </div>
                      <span class="lp-mod-tag">${tr(f.descZh, f.descEn)}</span>
                    </div>
                    <div class="lp-mod-body">${f.render()}</div>
                  </article>`).join("")}
              </div>
            </div>
          </div>
        </section>

        ${renderFooter("features", isAuthed)}
      </div>`;
  }

  function buildDynamicPackFromSkus(skus, ctype = "40GP") {
    const dimsMap = {
      "20GP": { L: 589, W: 235, H: 239, maxKg: 28000 },
      "40GP": { L: 1203, W: 235, H: 239, maxKg: 28500 },
      "40HQ": { L: 1203, W: 235, H: 269, maxKg: 28500 },
    };
    const d = dimsMap[ctype] || dimsMap["40GP"];
    const palette = ["#2563eb", "#0284c7", "#3b82f6", "#60a5fa", "#0ea5e9"];
    const list = (Array.isArray(skus) && skus.length ? skus : [{ model: "SKU-01", name_en: "Export Cargo", qty: 200 }]);

    const normalized = list.slice(0, 5).map((s, idx) => {
      const label = `${s.model || ""} ${s.name_en || ""} ${s.demand || ""}`.toLowerCase();
      const qty = Math.max(1, Number(s.qty || 100));
      let defL = 54, defW = 40, defH = 36, defPpc = 4, defKg = 18;
      if (/flask|bottle|cup|lid|保温|杯/.test(label)) {
        defL = 52; defW = 42; defH = 28; defPpc = /lid|盖/.test(label) ? 40 : 24; defKg = 10.5;
      } else if (/power|battery|1024|储能|电池/.test(label)) {
        defL = 48; defW = 34; defH = 36; defPpc = 1; defKg = 16.5;
      } else if (/valve|actuator|球阀|阀/.test(label)) {
        defL = 60; defW = 45; defH = 42; defPpc = 2; defKg = 34;
      }
      const bw = Math.max(20, Math.min(120, Number(s.carton_l_cm || defL)));
      const bd = Math.max(20, Math.min(110, Number(s.carton_w_cm || defW)));
      const bh = Math.max(18, Math.min(110, Number(s.carton_h_cm || defH)));
      const ppc = Math.max(1, Number(s.pcs_per_carton || defPpc));
      const kg = Math.max(2, Number(s.carton_kg || defKg));
      const ctns = Math.max(1, Math.min(1800, Math.ceil(qty / ppc)));
      return { model: String(s.model || `SKU-${idx + 1}`), bw, bd, bh, kg, ctns, color: palette[idx % palette.length] };
    });

    const usableL = d.L - 15;
    const items = [];
    let curX = 6;
    let totalReq = 0;
    let totalPlaced = 0;
    let placedVol = 0;
    let totalKg = 0;
    let instId = 1;

    normalized.forEach(sku => {
      totalReq += sku.ctns;
      const rows = Math.max(1, Math.floor((d.W - 8) / sku.bd));
      const layers = Math.max(1, Math.floor((d.H - 6) / sku.bh));
      const perSlice = rows * layers;
      const maxColsAvail = Math.max(0, Math.floor((usableL - curX) / sku.bw));
      const needCols = Math.ceil(sku.ctns / perSlice);
      const fitCols = Math.min(needCols, maxColsAvail);
      let leftForSku = sku.ctns;

      for (let ix = 0; ix < fitCols && leftForSku > 0; ix++) {
        for (let iz = 0; iz < layers && leftForSku > 0; iz++) {
          for (let iy = 0; iy < rows && leftForSku > 0; iy++) {
            if (totalKg + sku.kg > d.maxKg) { leftForSku = 0; break; }
            items.push({
              x: curX + ix * sku.bw,
              y: iy * sku.bd + 4,
              z: iz * sku.bh,
              length: sku.bw - 2,
              width: sku.bd - 2,
              height: sku.bh - 2,
              color: sku.color,
              sku_model: sku.model,
              instance_id: instId++,
              weight: sku.kg,
            });
            totalPlaced += 1;
            placedVol += sku.bw * sku.bd * sku.bh;
            totalKg += sku.kg;
            leftForSku -= 1;
          }
        }
      }
      if (fitCols > 0) curX += fitCols * sku.bw + 4;
    });

    const cVol = d.L * d.W * d.H;
    const volPct = Math.min(99.9, Math.round((placedVol / cVol) * 1000) / 10);
    const unfitted = Math.max(0, totalReq - totalPlaced);
    return {
      container_dims_cm: { L: d.L, W: d.W, H: d.H },
      placed_items: items,
      meta: {
        ctype,
        vol: `${volPct}%`,
        volPct,
        kg: `${Math.round(totalKg).toLocaleString()} kg`,
        totalReq,
        totalPlaced,
        unfitted,
      },
    };
  }

  function pickRecommendedCtype(skus) {
    for (const ct of ["20GP", "40GP", "40HQ"]) {
      const p = buildDynamicPackFromSkus(skus, ct);
      if (p.meta.unfitted === 0) return ct;
    }
    return "40HQ";
  }

  const LAB_PARSE_TIMEOUT_MS = 60000;

  function buildInitialValveLabResult() {
    return {
      ai: {
        customer_name: "Stefan Mueller (RheinTech GmbH)",
        buyer_country: "Germany / EU",
        destination_port: "Rotterdam",
        incoterm: "CIF Rotterdam",
        currency: "EUR",
        reply_preview_en: "Dear Stefan, thank you for your BV-DN65 & ACT-E50 RFQ (CIF Rotterdam). Please confirm crate vs. carton packing and target ETD.",
        skus: [
          { model: "BV-DN65", demand: "316 不锈钢法兰球阀 DN65 PN40", name_en: "SS316 Flanged Ball Valve DN65 PN40", hs_code: "8481.80", qty: 120, carton_l_cm: 54, carton_w_cm: 40, carton_h_cm: 36, carton_kg: 26, pcs_per_carton: 2 },
          { model: "ACT-E50", demand: "24V 工业电动执行器", name_en: "Electric Valve Actuator 24V", hs_code: "8481.80", qty: 60, carton_l_cm: 46, carton_w_cm: 36, carton_h_cm: 32, carton_kg: 18, pcs_per_carton: 2 },
        ],
        inquiry_check: {
          completeness_score: 67,
          passed_count: 4,
          total_checks: 6,
          passed_items: [
            { label_zh: "材质规格", label_en: "Specs" },
            { label_zh: "采购数量", label_en: "Qty" },
            { label_zh: "CE / 3.1", label_en: "CE / 3.1" },
            { label_zh: "CIF 鹿特丹", label_en: "CIF Rotterdam" },
          ],
          missing_items: [
            { label_zh: "包装方式", label_en: "Packing" },
            { label_zh: "期望船期", label_en: "Target ETD" },
          ],
          followup_draft_en: "Dear Stefan, thank you for your BV-DN65 & ACT-E50 RFQ (CIF Rotterdam). Please confirm crate vs. carton packing and target ETD.",
        },
      },
      comp: {
        status: "grounded",
        answer: "查询到 2 条官方清关与认证规则。",
        citations: [
          {
            rule_id: "EU-TARIFF-8481",
            hs_code: "8481.80",
            title: "EU 8481.80 关税与原产地证",
            source_doc: "EU TARIC Reference Extract · Heading 8481.80",
            excerpt: "HS 8481.80 钢制阀门欧盟常规关税 2.2%，清关须附 CI、PL、提单及原产地证（CO）。",
          },
          {
            rule_id: "EU-PED-2014-68",
            hs_code: "8481.80",
            title: "EU PED 2014/68/EU 承压认证",
            source_doc: "EU Official Journal · Directive 2014/68/EU (PED) Annex II",
            excerpt: "DN > 25 承压阀门出口欧盟须附 CE 标志、EU DoC 声明与 EN 10204 3.1 材质书。",
          },
        ],
      },
    };
  }

  function formatPackBanner(ctype, recCtype, unfitted) {
    if (unfitted > 0) {
      return `${ctype} · ${tr(`溢出 ${unfitted} 箱 · 建议 ${recCtype}`, `Over ${unfitted} ctns · Use ${recCtype}`)}`;
    }
    return `${ctype} · ${ctype === recCtype ? tr("可全装 · 推荐", "Fits All · Best") : tr("可全装", "Fits All")}`;
  }

  function renderTryPage(lpState, isAuthed) {
    if (!lpState.labInitDone && !lpState.labCleared && !lpState.labResult) {
      lpState.labInitDone = true;
      lpState.labSampleIdx = 0;
      lpState.labInput = AI_SAMPLES[0].text;
      const initRes = buildInitialValveLabResult();
      lpState.labResult = initRes;
      lpState.labBaseQtys = initRes.ai.skus.map(s => Number(s.qty) || 1);
      lpState.labCtype = pickRecommendedCtype(initRes.ai.skus);
      lpState.labQtyEdited = false;
    }
    const labBusy = !!lpState.labBusy;
    const labRes = lpState.labResult || null;
    const aiRes = labRes?.ai || null;
    const chk = aiRes?.inquiry_check || {};
    const compRes = labRes?.comp || null;
    const recCtype = aiRes ? pickRecommendedCtype(aiRes.skus) : "40GP";
    const ctype = lpState.labCtype || recCtype;
    const pack = aiRes ? buildDynamicPackFromSkus(aiRes.skus, ctype) : null;
    const replyText = aiRes ? (aiRes.reply_preview_en || chk.followup_draft_en || "") : "";
    const passedN = (chk.passed_items || []).length;
    const missingN = (chk.missing_items || []).length;
    const totalN = Number(chk.total_checks) || (passedN + missingN) || 1;
    const scoreN = Math.max(0, Math.min(100, Number(chk.completeness_score ?? Math.round((passedN / totalN) * 100))));
    const inputLen = (lpState.labInput || "").length;
    const canRun = (lpState.labInput || "").trim().length >= 6;

    const PIPELINE_STEPS = [
      tr("拆单与 HS 归类", "SKU & HS Parse"),
      tr("目的国清关法规", "Compliance Rules"),
      tr("英文补问函起草", "Follow-Up Draft"),
      tr("3D 装柜物理测算", "3D Load Fit"),
    ];
    const phase = Number(lpState.labPhase || 0);

    return `
      <div class="lp-page-enter">
        <section class="lp-subhero tight lp-lab-hero">
          <div class="lp-wrap lp-wrap-wide">
            <h1>${tr("AI 实测", "AI Lab")}</h1>
          </div>
        </section>

        <section class="lp-section lp-band-alt lp-lab-section">
          <div class="lp-wrap lp-wrap-wide lp-lab-split">
            <aside class="lp-lab-dock lp-lab-console">
              <div class="lp-card-top">
                <strong>${icon("inbox", 15)} ${tr("买方询盘原文", "Buyer Inquiry")}</strong>
              </div>
              <div class="lp-preset-grid">
                ${AI_SAMPLES.map((sp, idx) => `<button type="button" class="lp-chip ${lpState.labSampleIdx === idx ? "active" : ""}" data-lp-lab-sample="${idx}">${esc(tr(sp.labelZh, sp.labelEn))}</button>`).join("")}
              </div>
              <div class="lp-input-scan-wrap ${labBusy ? "is-scanning" : ""}">
                ${labBusy ? '<div class="lp-input-scan-beam" aria-hidden="true"></div>' : ""}
                <textarea id="lpLabInput" class="lp-textarea" rows="8" placeholder="${tr("粘贴任意中英文询盘邮件或 WhatsApp 文本…", "Paste any buyer RFQ email or message…")}">${esc(lpState.labInput)}</textarea>
              </div>
              <div class="lp-lab-dock-foot">
                <div class="chip-row">
                  ${!labBusy ? `<button type="button" class="lp-try-reset-btn" id="lpLabClearBtn" ${inputLen ? "" : "hidden"}>${tr("清空", "Clear")}</button>` : ""}
                  <span class="lp-lab-hint lp-lab-count" id="lpLabCount">${inputLen} ${tr("字", "chars")}</span>
                </div>
                <button type="button" class="lp-btn lp-btn-cobalt lp-btn-lg" id="lpLabRunBtn" ${labBusy || !canRun ? "disabled" : ""}>
                  ${icon("sparkles", 14)} ${labBusy ? tr("分析中…", "Analyzing…") : tr("开始分析", "Analyze")} <span class="lp-arrow" aria-hidden="true">→</span>
                </button>
              </div>
            </aside>

            <div class="lp-lab-out" id="lpLabOutPane">
              ${!labBusy && lpState.labError ? `
                <div class="lp-lab-dock lp-lab-alert" role="alert">
                  <div class="lp-card-top">
                    <strong>${icon("alert", 15)} ${tr("分析未完成", "Analysis incomplete")}</strong>
                    <span class="lp-pill warn">${lpState.labError === "timeout" ? tr("响应超时", "Timed out") : tr("服务异常", "Service error")}</span>
                  </div>
                  <p class="lp-lab-alert-text">${lpState.labError === "timeout"
                    ? tr(`引擎在 ${Math.round(LAB_PARSE_TIMEOUT_MS / 1000)} 秒内没有返回，输入内容已保留，可稍后再点「开始分析」。`, `The engine did not respond within ${Math.round(LAB_PARSE_TIMEOUT_MS / 1000)}s. Your input is kept — press Analyze again in a moment.`)
                    : tr("引擎暂时不可用，输入内容已保留，可稍后再点「开始分析」。", "The engine is temporarily unavailable. Your input is kept — press Analyze again in a moment.")}</p>
                </div>
              ` : ""}

              ${labBusy ? `
                <div class="lp-lab-dock" data-scan-tab="lab">
                  <div class="lp-card-top">
                    <strong>${tr("实时引擎联动中", "Running 4 AI Engines")}</strong>
                    <span class="lp-pill accent">${tr("分析中…", "Running…")}</span>
                  </div>
                  <div class="lp-scan-bar-track"><div class="lp-scan-bar-fill"></div></div>
                  <div class="lp-lab-pipeline">
                    ${PIPELINE_STEPS.map((lbl, idx) => {
                      const cls = idx < phase ? "done" : (idx === phase ? "active" : "");
                      const mark = idx < phase ? "✓" : String(idx + 1);
                      return `<div class="lp-scan-step ${cls}" data-scan-step="${idx}"><span class="lp-scan-dot">${mark}</span><span>${esc(lbl)}</span></div>`;
                    }).join("")}
                  </div>
                  <div class="lp-lab-bento" aria-hidden="true">
                    <div class="lp-scan-skel" style="height:210px"></div>
                    <div class="lp-scan-skel" style="height:210px"></div>
                    <div class="lp-scan-skel" style="height:210px"></div>
                    <div class="lp-scan-skel" style="height:210px"></div>
                  </div>
                </div>
              ` : (labRes && aiRes ? `
                <div class="lp-lab-head-row">
                  <div class="chip-row">
                    <strong>${tr("全链路分析结果", "Analysis Output")}</strong>
                    ${lpState.labElapsed
                      ? `<span class="lp-pill accent">${icon("sparkles", 11)} ${esc(lpState.labElapsed)}</span>`
                      : `<span class="lp-pill">${tr("4 引擎联动", "4 Engines Live")}</span>`}
                    <span class="lp-pill warn" id="lpLabStalePill" ${lpState.labStale ? "" : "hidden"}>${tr("输入已改 · 点左侧重测", "Input Edited")}</span>
                    <span class="lp-pill accent" id="lpQtyEditedPill" ${lpState.labQtyEdited ? "" : "hidden"}>${tr("数量已调 · 3D 已重算", "Qty Adjusted")}</span>
                  </div>
                  <button type="button" class="lp-try-reset-btn" id="lpLabResetQtyBtn" ${lpState.labQtyEdited ? "" : "hidden"}>${icon("rotateCcw", 13)} ${tr("还原数量", "Reset Qty")}</button>
                </div>

                <div class="lp-lab-bento lp-try-revealed">
                  <article class="lp-lab-card lp-res-item" style="--ri:0">
                    <div class="lp-card-top">
                      <strong>${tr("01 · 拆单与 SKU", "01 · Parsed RFQ & SKUs")}</strong>
                      <span class="lp-pill accent">${tr("完整度", "Score")} ${scoreN}%</span>
                    </div>
                    <div class="lp-score">
                      <div class="lp-score-track"><i style="width:${scoreN}%"></i></div>
                      <div class="lp-score-legend"><span>${tr("已确认", "Confirmed")} <b>${passedN}</b></span><span>${tr("待补", "Missing")} <b>${missingN}</b></span></div>
                    </div>
                    <div class="lp-meta-grid">
                      <div class="lp-meta-cell"><span>${tr("买方", "Buyer")}</span><strong>${esc(aiRes.customer_name || "—")}</strong></div>
                      <div class="lp-meta-cell"><span>${tr("目的港", "Port")}</span><strong>${esc(aiRes.destination_port || "—")}</strong></div>
                      <div class="lp-meta-cell"><span>${tr("条款", "Incoterm")}</span><strong>${esc(aiRes.incoterm || "—")}</strong></div>
                      <div class="lp-meta-cell"><span>${tr("币种", "Currency")}</span><strong>${esc(aiRes.currency || "USD")}</strong></div>
                    </div>
                    <div class="lp-sku-edit-list">
                      ${(aiRes.skus || []).slice(0, 4).map((s, idx) => `
                        <div class="lp-sku-edit-row">
                          <div class="lp-sku-edit-meta">
                            <div class="lp-sku-edit-top">
                              <strong>${esc(s.model)}</strong>
                              <span class="lp-pill">${esc(s.hs_code || "—")}</span>
                            </div>
                            <span class="lp-sku-edit-name">${esc(s.name_en || s.demand)}</span>
                          </div>
                          <div class="lp-qty-ctrl" aria-label="${tr("采购数量", "Order Quantity")}">
                            <button type="button" class="lp-qty-btn" data-sku-step="-1" data-sku-idx="${idx}" aria-label="${tr("减少数量", "Decrease quantity")}">−</button>
                            <input type="number" min="1" max="99999" class="lp-qty-inp" data-sku-qty="${idx}" value="${Math.max(1, Number(s.qty) || 1)}" aria-label="${esc(s.model)} ${tr("数量", "quantity")}" />
                            <button type="button" class="lp-qty-btn" data-sku-step="1" data-sku-idx="${idx}" aria-label="${tr("增加数量", "Increase quantity")}">+</button>
                          </div>
                        </div>`).join("")}
                    </div>
                    <div class="lp-gap-bar">
                      ${(chk.passed_items || []).slice(0, 4).map(it => `<span class="lp-pill accent">✓ ${esc(tr(it.label_zh, it.label_en))}</span>`).join("")}
                      ${(chk.missing_items || []).map(it => `<span class="lp-pill warn">! ${esc(tr(it.label_zh, it.label_en))}</span>`).join("")}
                    </div>
                  </article>

                  <article class="lp-lab-card lp-res-item" style="--ri:1">
                    <div class="lp-card-top">
                      <strong>${tr("02 · 目的国清关法规", "02 · Destination Compliance")}</strong>
                      <span class="lp-pill ${compRes?.status === "grounded" ? "accent" : "bad"}">
                        ${compRes?.status === "grounded" ? tr("官方有据", "Grounded") : tr("无据拒答", "Refused")}
                      </span>
                    </div>
                    ${(compRes?.citations || []).length ? `
                      <div class="lp-pv-list">
                        ${compRes.citations.slice(0, 3).map(c => `
                          <div class="lp-cite-card">
                            <div class="lp-cite-head">
                              <strong>${esc(c.title || c.rule_id)}</strong>
                              <span class="lp-pill">${esc(c.rule_id)} · HS ${esc(c.hs_code || "—")}</span>
                            </div>
                            <p>${esc(c.excerpt || "")}</p>
                            <span>${esc(c.source_doc || "")}</span>
                          </div>`).join("")}
                      </div>` : `
                      <div class="lp-ai-a guard">
                        <div class="lp-ai-a-head">
                          <strong>${icon("lock", 13)} ${tr("未收录国家/规则 · 已主动拒答防编造", "Uncovered Country · Refused")}</strong>
                        </div>
                        <div style="font-size:12.6px;color:var(--lp-ink);margin-top:6px;line-height:1.6">${esc(compRes?.answer || tr("当前知识库未收录该目的国官方条文，系统拒绝编造税率或认证要求。", "No verified official rule found; refused to fabricate tariff or certification requirements."))}</div>
                      </div>`}
                  </article>

                  <article class="lp-lab-card lp-res-item" style="--ri:2">
                    <div class="lp-card-top">
                      <strong>${tr("03 · 英文补问函", "03 · Follow-Up Reply")}</strong>
                      <span class="lp-pill ${missingN ? "warn" : "accent"}">${missingN ? tr(`待补 ${missingN} 项`, `${missingN} to confirm`) : tr("要素完整", "Complete")}</span>
                    </div>
                    <div class="lp-mail-draft">
                      <div class="lp-mail-row"><span>To</span><b>${esc(aiRes.customer_name || "—")}</b></div>
                      <div class="lp-mail-body">${esc(replyText || tr("询盘要素完整，可直接报价。", "All key specs present — ready to quote."))}</div>
                      <div class="lp-lab-card-foot">
                        <button type="button" class="lp-btn lp-btn-glass sm" id="lpLabCopyReplyBtn">${icon("copy", 13)} <span id="lpLabCopyLabel">${lpState.labCopied ? tr("已复制 ✓", "Copied ✓") : tr("复制回复", "Copy")}</span></button>
                      </div>
                    </div>
                  </article>

                  <article class="lp-lab-card lp-res-item" style="--ri:3">
                    <div class="lp-card-top">
                      <strong>${tr("04 · 3D 装柜预估", "04 · 3D Load Estimate")}</strong>
                      <div class="lp-seg">
                        ${["20GP", "40GP", "40HQ"].map(ct => `<button type="button" class="${ctype === ct ? "active" : ""}" data-lab-ctype="${ct}">${ct}${ct === recCtype ? " ★" : ""}</button>`).join("")}
                      </div>
                    </div>
                    <div class="lp-lab-pack-kpis">
                      <div class="lp-pv-kpi"><span>${tr("装载率", "Volume")}</span><strong id="lpPackVol">${esc(pack.meta.vol)}</strong></div>
                      <div class="lp-pv-kpi"><span>${tr("装箱数", "Cartons")}</span><strong id="lpPackCtns" class="${pack.meta.unfitted > 0 ? "warn-ink" : "accent"}">${pack.meta.totalPlaced}/${pack.meta.totalReq}</strong></div>
                      <div class="lp-pv-kpi"><span>${tr("预估毛重", "Weight")}</span><strong id="lpPackKg">${esc(pack.meta.kg)}</strong></div>
                    </div>
                    <div class="lp-pv-3d" style="min-height:200px">
                      <div class="lp-pv-3d-top">
                        <span id="lpPackBanner">${esc(formatPackBanner(ctype, recCtype, pack.meta.unfitted))}</span>
                        <span>${tr("拖拽旋转", "Drag")}</span>
                      </div>
                      <canvas id="lpLabCanvas"></canvas>
                    </div>
                  </article>
                </div>
              ` : `
                <div class="lp-lab-dock lp-lab-empty-card" id="lpLabClearedState">
                  <strong>${icon("inbox", 16)} ${tr("等待输入买方询盘", "Ready for Buyer Inquiry")}</strong>
                  <p>${tr("在左侧粘贴询盘原文后点击「开始分析」，或直接载入示例询盘。", "Paste an inquiry on the left and press Analyze, or load a sample.")}</p>
                  <div>
                    <button type="button" class="lp-btn lp-btn-glass" id="lpLabLoadDefaultBtn">${tr("载入默认示例", "Load Default Sample")}</button>
                  </div>
                </div>
              `)}
            </div>
          </div>
        </section>

        ${renderFooter("try", isAuthed)}
      </div>`;
  }

  function render(lpState, session) {
    const lpTheme = getTheme();
    const isAuthed = !!session?.token;
    const rawPage = lpState.page === "workflow" ? "features" : lpState.page;
    const page = NAV_PAGES.some(p => p.key === rawPage) ? rawPage : "overview";
    let bodyHtml = "";
    if (page === "features") bodyHtml = renderFeaturesPage(lpState, isAuthed);
    else if (page === "try") bodyHtml = renderTryPage(lpState, isAuthed);
    else bodyHtml = renderOverviewPage(lpState, isAuthed, lpTheme);

    return `
      <div class="lp-shell" data-lp-theme="${lpTheme}">
        ${renderTopbar(lpTheme, page, isAuthed)}
        ${bodyHtml}
      </div>`;
  }

  function bind(root, lpState, rerender, onSwitchPage) {
    cleanup();
    const listeners = [];
    const on = (el, ev, fn, opts) => { if (!el) return; el.addEventListener(ev, fn, opts); listeners.push(() => el.removeEventListener(ev, fn, opts)); };
    let stageTimer = 0;
    let focusTimer = 0;
    let bgIdleTimer = 0;
    let bgIdleHandle = 0;
    let resizeRaf = 0;
    let spyRaf = 0;
    let railLockUntil = 0;

    if (root.querySelector("img.lp-bg-img[data-lazy-src]")) {
      const themeBtn = root.querySelector("#extThemeBtn");
      on(themeBtn, "pointerenter", () => hydrateLazyHeroBg(root), { once: true, passive: true });
      on(themeBtn, "focus", () => hydrateLazyHeroBg(root), { once: true });
      const scheduleBgWarmup = () => {
        bgIdleTimer = setTimeout(() => {
          if (window.requestIdleCallback) {
            bgIdleHandle = window.requestIdleCallback(() => { bgIdleHandle = 0; hydrateLazyHeroBg(root); }, { timeout: 2000 });
          } else {
            hydrateLazyHeroBg(root);
          }
        }, 900);
      };
      if (document.readyState === "complete") scheduleBgWarmup();
      else on(window, "load", scheduleBgWarmup, { once: true });
    }

    const cancelBusyState = () => {
      trySeq.rfq += 1;
      clearTryTimers();
      if (labAbort) { try { labAbort.abort(); } catch {} labAbort = null; }
      lpState.labBusy = false;
      lpState.labPhase = 0;
    };

    const swapStage = (slot, html, dir) => {
      const oldH = slot.offsetHeight;
      slot.classList.remove("lp-stage-swap", "dir-prev", "dir-next");
      slot.innerHTML = html;
      if (prefersReducedMotion()) return;
      const newH = slot.offsetHeight;
      slot.style.height = `${oldH}px`;
      void slot.offsetWidth;
      slot.style.height = `${newH}px`;
      slot.classList.add("lp-stage-swap", dir < 0 ? "dir-prev" : "dir-next");
      clearTimeout(stageTimer);
      stageTimer = setTimeout(() => { slot.style.height = ""; }, 360);
    };

    const placeIndicator = (list, animate) => {
      const ind = list?.querySelector(".lp-tab-ind");
      const act = list?.querySelector(list.dataset.ind || "");
      if (!ind || !act) return;
      if (!animate) ind.style.transition = "none";
      ind.style.width = `${act.offsetWidth}px`;
      ind.style.height = `${act.offsetHeight}px`;
      ind.style.transform = `translate(${act.offsetLeft}px, ${act.offsetTop}px)`;
      if (!animate) { void ind.offsetWidth; ind.style.transition = ""; }
    };
    const syncIndicators = animate => root.querySelectorAll("[data-ind]").forEach(list => placeIndicator(list, animate));

    const setRailActive = (key) => {
      if (!key) return;
      lpState.featTab = key;
      root.querySelectorAll("[data-feat-jump]").forEach(btn => {
        const isAct = btn.dataset.featJump === key;
        btn.classList.toggle("active", isAct);
        if (isAct) btn.setAttribute("aria-current", "location");
        else btn.removeAttribute("aria-current");
      });
    };

    const jumpToFeatSection = (key) => {
      const target = FEATURE_TABS.find(f => f.key === key) || FEATURE_TABS[0];
      const sec = document.getElementById(`lpFeatSec-${target.key}`);
      if (!sec) return;
      setRailActive(target.key);
      railLockUntil = performance.now() + 720;
      sec.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
      if (!prefersReducedMotion()) {
        root.querySelectorAll(".lp-feat-chapter.is-focused").forEach(el => el.classList.remove("is-focused"));
        void sec.offsetWidth;
        sec.classList.add("is-focused");
        clearTimeout(focusTimer);
        focusTimer = setTimeout(() => sec.classList.remove("is-focused"), 640);
      }
    };

    const featSections = [...root.querySelectorAll("[data-feat-sec]")];
    if (featSections.length) {
      const syncFeatSpy = () => {
        spyRaf = 0;
        if (performance.now() < railLockUntil) return;
        const navH = (root.querySelector(".lp-nav")?.offsetHeight || 64) + 110;
        const atBottom = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 24;
        let currentKey = featSections[0].dataset.featSec;
        if (atBottom) {
          currentKey = featSections[featSections.length - 1].dataset.featSec;
        } else {
          for (const sec of featSections) {
            if (sec.getBoundingClientRect().top <= navH) currentKey = sec.dataset.featSec;
          }
        }
        if (currentKey && currentKey !== lpState.featTab) setRailActive(currentKey);
      };
      on(window, "scroll", () => {
        if (!spyRaf) spyRaf = requestAnimationFrame(syncFeatSpy);
      }, { passive: true });
    }

    on(root, "click", e => {
      const pageEl = e.target.closest("[data-lp-page]");
      if (pageEl) {
        e.preventDefault();
        cancelBusyState();
        if (pageEl.dataset.lpTryTab) lpState.tryTab = pageEl.dataset.lpTryTab;
        const nextPage = pageEl.dataset.lpPage || "overview";
        if (onSwitchPage) onSwitchPage(nextPage);
        return;
      }
      const teleBtn = e.target.closest("[data-tele-key]");
      if (teleBtn) {
        setTeleOpen(teleBtn.dataset.teleKey || "rfq");
        return;
      }
      const featJump = e.target.closest("[data-feat-jump]");
      if (featJump) {
        jumpToFeatSection(featJump.dataset.featJump);
      }
    });

    const setTeleOpen = (nextKey) => {
      const target = TELE_PILLARS.some(p => p.key === nextKey) ? nextKey : "rfq";
      const slot = document.getElementById("lpHeroStageSlot");
      if (lpState.teleKey === target && slot?.children.length) return;
      const curIdx = TELE_PILLARS.findIndex(p => p.key === lpState.teleKey);
      const nextIdx = TELE_PILLARS.findIndex(p => p.key === target);
      lpState.teleKey = target;
      root.querySelectorAll("[data-tele-key]").forEach(btn => {
        const isOpen = btn.dataset.teleKey === target;
        btn.classList.toggle("open", isOpen);
        btn.setAttribute("aria-selected", String(isOpen));
        btn.tabIndex = isOpen ? 0 : -1;
      });
      if (slot) swapStage(slot, renderHeroStageInner(target), nextIdx >= curIdx ? 1 : -1);
      placeIndicator(root.querySelector(".lp-stage-tabs"), true);
    };

    on(root, "keydown", e => {
      const list = e.target.closest?.('[role="tablist"]');
      if (!list) return;
      const tabs = [...list.querySelectorAll('[role="tab"]')];
      const idx = tabs.indexOf(e.target.closest('[role="tab"]'));
      if (idx < 0) return;
      let next = -1;
      if (e.key === "ArrowRight" || e.key === "ArrowDown") next = (idx + 1) % tabs.length;
      else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = (idx - 1 + tabs.length) % tabs.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = tabs.length - 1;
      if (next < 0) return;
      e.preventDefault();
      tabs[next].focus();
      tabs[next].click();
    });

    on(window, "resize", () => {
      if (resizeRaf) return;
      resizeRaf = requestAnimationFrame(() => { resizeRaf = 0; syncIndicators(false); });
    });

    const updateLabPhaseDom = phase => {
      const wrap = root?.querySelector('[data-scan-tab="lab"]');
      if (!wrap) return;
      wrap.querySelectorAll("[data-scan-step]").forEach(el => {
        const idx = Number(el.dataset.scanStep);
        const isDone = idx < phase;
        const isAct = idx === phase;
        el.classList.toggle("done", isDone);
        el.classList.toggle("active", isAct);
        const dot = el.querySelector(".lp-scan-dot");
        if (dot) dot.textContent = isDone ? "✓" : String(idx + 1);
      });
    };

    // 窄屏上下堆叠时，点「开始分析」后平滑滚到右侧/下方进度与结果区；桌面端左右并排已在视口上半部则不跳屏
    const scrollLabIntoView = (el) => {
      if (!el || lpState.page !== "try") return;
      const rect = el.getBoundingClientRect();
      const vh = window.innerHeight || 0;
      if (rect.top >= 0 && rect.top <= vh * 0.55) return;
      el.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
    };
    const scrollLabResultIntoView = () => {
      scrollLabIntoView(root.querySelector(".lp-lab-alert") || root.querySelector(".lp-lab-head-row") || root.querySelector('[data-scan-tab="lab"]'));
    };

    let labPackRef = null;
    let redrawLabCanvas = null;

    const syncLabPackDom = () => {
      const skus = lpState.labResult?.ai?.skus;
      if (!Array.isArray(skus) || !skus.length) return;
      lpState.labQtyEdited = skus.some((s, i) => Number(s.qty) !== Number(lpState.labBaseQtys?.[i] ?? s.qty));
      const recCtype = pickRecommendedCtype(skus);
      const ctype = lpState.labCtype || recCtype;
      lpState.labCtype = ctype;
      const nextPack = buildDynamicPackFromSkus(skus, ctype);
      labPackRef = nextPack;

      root.querySelectorAll("[data-lab-ctype]").forEach(b => {
        const ct = b.dataset.labCtype;
        b.classList.toggle("active", ct === ctype);
        b.textContent = `${ct}${ct === recCtype ? " ★" : ""}`;
      });
      const volEl = document.getElementById("lpPackVol");
      if (volEl) volEl.textContent = nextPack.meta.vol;
      const ctnsEl = document.getElementById("lpPackCtns");
      if (ctnsEl) {
        ctnsEl.textContent = `${nextPack.meta.totalPlaced}/${nextPack.meta.totalReq}`;
        ctnsEl.className = nextPack.meta.unfitted > 0 ? "warn-ink" : "accent";
      }
      const kgEl = document.getElementById("lpPackKg");
      if (kgEl) kgEl.textContent = nextPack.meta.kg;
      const banEl = document.getElementById("lpPackBanner");
      if (banEl) banEl.textContent = formatPackBanner(ctype, recCtype, nextPack.meta.unfitted);

      const qtyPill = document.getElementById("lpQtyEditedPill");
      if (qtyPill) qtyPill.hidden = !lpState.labQtyEdited;
      const resetQtyBtn = document.getElementById("lpLabResetQtyBtn");
      if (resetQtyBtn) resetQtyBtn.hidden = !lpState.labQtyEdited;

      if (redrawLabCanvas) redrawLabCanvas();
    };

    const triggerLabRun = async () => {
      const txt = (document.getElementById("lpLabInput")?.value || lpState.labInput || "").trim();
      if (txt.length < 6 || lpState.labBusy) return;
      const mySeq = ++trySeq.rfq;
      const reduced = prefersReducedMotion();
      const t0 = performance.now();
      lpState.labInput = txt;
      lpState.labBusy = true;
      lpState.labPhase = 0;
      lpState.labStale = false;
      lpState.labCopied = false;
      lpState.labError = "";
      rerender();
      scrollLabIntoView(root.querySelector('[data-scan-tab="lab"]'));

      const minMs = reduced ? 240 : 960;
      const marks = reduced ? [60, 120, 180] : [230, 480, 730];
      marks.forEach((ms, i) => {
        scheduleTryTimer(() => {
          if (mySeq !== trySeq.rfq || lpState.page !== "try") return;
          lpState.labPhase = i + 1;
          updateLabPhaseDom(i + 1);
        }, ms);
      });

      let runTimedOut = false;
      const runCtl = new AbortController();
      labAbort = runCtl;
      const runTimer = setTimeout(() => { runTimedOut = true; runCtl.abort(); }, LAB_PARSE_TIMEOUT_MS);

      const parseFetcher = async () => {
        const r = await fetch("/api/public/ai-demo/parse-inquiry", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ raw_text: txt }),
          signal: runCtl.signal,
        });
        const d = await r.json().catch(() => ({}));
        return r.ok ? d : null;
      };

      const pipelineTask = async () => {
        const ai = window.AiDemoStudio?.parseInquiry
          ? await window.AiDemoStudio.parseInquiry(txt, parseFetcher)
          : await parseFetcher();
        if (!ai) return null;
        const clonedAi = {
          ...ai,
          skus: Array.isArray(ai.skus) ? ai.skus.map(s => ({ ...s })) : [],
        };
        const sampleHint = lpState.labSampleIdx >= 0 ? (AI_SAMPLES[lpState.labSampleIdx]?.compHint || "") : "";
        const countryHint = sampleHint || clonedAi.buyer_country || "";
        const skuSummary = clonedAi.skus.map(s => `${s.name_en || s.demand || s.model} HS ${s.hs_code || ""}`).join(" ");
        const compQuery = `${countryHint} ${clonedAi.destination_port || ""} ${skuSummary} ${txt.slice(0, 180)}`.trim();
        let comp = null;
        try {
          const cr = await fetch("/api/cases/valve-de-2026/compliance", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question: compQuery, country_hint: countryHint }),
            signal: runCtl.signal,
          });
          if (cr.ok) comp = await cr.json();
        } catch {}
        return { ai: clonedAi, comp };
      };

      const minWait = new Promise(resolve => scheduleTryTimer(resolve, minMs));
      let result = null;
      try {
        [result] = await Promise.all([pipelineTask(), minWait]);
      } catch {
        result = null;
      } finally {
        clearTimeout(runTimer);
        if (labAbort === runCtl) labAbort = null;
      }
      if (mySeq !== trySeq.rfq) return;
      lpState.labBusy = false;
      lpState.labPhase = 0;
      if (result && result.ai && !result.ai.error) {
        lpState.labElapsed = `${Math.max(0.3, (performance.now() - t0) / 1000).toFixed(1)}s`;
        lpState.labResult = result;
        lpState.labBaseQtys = (result.ai.skus || []).map(s => Number(s.qty) || 1);
        lpState.labQtyEdited = false;
        lpState.labCtype = pickRecommendedCtype(result.ai.skus);
        lpState.labError = "";
      } else {
        lpState.labError = runTimedOut ? "timeout" : "failed";
        if (lpState.labResult) lpState.labStale = true;
      }
      if (lpState.page === "try" && !document.getElementById("externalRoot")?.hidden) {
        rerender();
        scrollLabResultIntoView();
      }
    };

    const updateLabCount = () => {
      const v = document.getElementById("lpLabInput")?.value || "";
      const c = document.getElementById("lpLabCount");
      if (c) c.textContent = `${v.length} ${tr("字", "chars")}`;
      const run = document.getElementById("lpLabRunBtn");
      if (run && !lpState.labBusy) run.disabled = v.trim().length < 6;
      const clr = document.getElementById("lpLabClearBtn");
      if (clr) clr.hidden = v.length === 0;
      const stalePill = document.getElementById("lpLabStalePill");
      if (stalePill) stalePill.hidden = !lpState.labStale;
      root.querySelectorAll("[data-lp-lab-sample]").forEach((chip, i) => {
        chip.classList.toggle("active", lpState.labSampleIdx === i);
      });
    };
    const labInp = document.getElementById("lpLabInput");
    on(labInp, "input", e => {
      lpState.labInput = e.target.value;
      lpState.labSampleIdx = -1;
      lpState.labCleared = false;
      if (lpState.labResult) lpState.labStale = true;
      updateLabCount();
    });
    on(labInp, "keydown", e => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
        triggerLabRun();
      }
    });
    root.querySelectorAll("[data-lp-lab-sample]").forEach(b => on(b, "click", () => {
      const idx = Number(b.dataset.lpLabSample) || 0;
      const sp = AI_SAMPLES[idx] || AI_SAMPLES[0];
      cancelBusyState();
      lpState.labSampleIdx = idx;
      lpState.labInput = sp.text;
      lpState.labCleared = false;
      lpState.labError = "";
      if (labInp) labInp.value = sp.text;
      triggerLabRun();
    }));
    on(document.getElementById("lpLabRunBtn"), "click", triggerLabRun);
    on(document.getElementById("lpLabClearBtn"), "click", () => {
      cancelBusyState();
      lpState.labSampleIdx = -1;
      lpState.labInput = "";
      lpState.labCleared = true;
      lpState.labError = "";
      lpState.labResult = null;
      lpState.labBaseQtys = null;
      lpState.labQtyEdited = false;
      lpState.labStale = false;
      lpState.labCopied = false;
      rerender();
      document.getElementById("lpLabInput")?.focus();
    });
    on(document.getElementById("lpLabLoadDefaultBtn"), "click", () => {
      cancelBusyState();
      lpState.labCleared = false;
      lpState.labSampleIdx = 0;
      lpState.labInput = AI_SAMPLES[0].text;
      const initRes = buildInitialValveLabResult();
      lpState.labResult = initRes;
      lpState.labBaseQtys = initRes.ai.skus.map(s => Number(s.qty) || 1);
      lpState.labQtyEdited = false;
      lpState.labCtype = pickRecommendedCtype(initRes.ai.skus);
      lpState.labError = "";
      lpState.labStale = false;
      lpState.labCopied = false;
      rerender();
    });
    on(document.getElementById("lpLabResetQtyBtn"), "click", () => {
      const skus = lpState.labResult?.ai?.skus;
      if (!Array.isArray(skus)) return;
      skus.forEach((s, i) => {
        s.qty = Math.max(1, Number(lpState.labBaseQtys?.[i] ?? s.qty ?? 1));
        const inp = root.querySelector(`[data-sku-qty="${i}"]`);
        if (inp) inp.value = String(s.qty);
      });
      lpState.labCtype = pickRecommendedCtype(skus);
      syncLabPackDom();
    });
    root.querySelectorAll("[data-sku-step]").forEach(btn => on(btn, "click", () => {
      const idx = Number(btn.dataset.skuIdx);
      const dir = Number(btn.dataset.skuStep) || 0;
      const sku = lpState.labResult?.ai?.skus?.[idx];
      if (!sku || !dir) return;
      const cur = Math.max(1, Number(sku.qty) || 1);
      const step = cur >= 1000 ? 400 : (cur >= 100 ? 120 : 30);
      const next = Math.max(1, Math.min(99999, cur + dir * step));
      sku.qty = next;
      const inp = root.querySelector(`[data-sku-qty="${idx}"]`);
      if (inp) inp.value = String(next);
      syncLabPackDom();
    }));
    root.querySelectorAll("[data-sku-qty]").forEach(inp => on(inp, "input", () => {
      const idx = Number(inp.dataset.skuQty);
      const sku = lpState.labResult?.ai?.skus?.[idx];
      if (!sku) return;
      const raw = parseInt(inp.value, 10);
      if (!Number.isFinite(raw) || raw < 1) return;
      sku.qty = Math.min(99999, raw);
      syncLabPackDom();
    }));
    root.querySelectorAll("[data-sku-qty]").forEach(inp => on(inp, "blur", () => {
      const idx = Number(inp.dataset.skuQty);
      const sku = lpState.labResult?.ai?.skus?.[idx];
      if (!sku) return;
      const clamped = Math.max(1, Math.min(99999, parseInt(inp.value, 10) || Number(sku.qty) || 1));
      sku.qty = clamped;
      inp.value = String(clamped);
      syncLabPackDom();
    }));
    root.querySelectorAll("[data-lab-ctype]").forEach(b => on(b, "click", () => {
      lpState.labCtype = b.dataset.labCtype;
      syncLabPackDom();
    }));
    on(document.getElementById("lpLabCopyReplyBtn"), "click", async () => {
      const ai = lpState.labResult?.ai;
      const txt = ai ? (ai.reply_preview_en || ai.inquiry_check?.followup_draft_en || "") : "";
      if (!txt) return;
      try { await navigator.clipboard.writeText(txt); } catch {}
      lpState.labCopied = true;
      const lbl = document.getElementById("lpLabCopyLabel");
      if (lbl) lbl.textContent = tr("已复制 ✓", "Copied ✓");
    });

    let canvasCleanup = null;
    const canvas = document.getElementById("lpLabCanvas") || document.getElementById("lpHeroCanvas");
    labPackRef = canvas && window.Pack3DRenderer
      ? (canvas.id === "lpLabCanvas" && lpState.labResult?.ai
        ? buildDynamicPackFromSkus(lpState.labResult.ai.skus, lpState.labCtype || "40GP")
        : buildSamplePack(lpState.pvCtype || "40GP"))
      : null;
    if (canvas && labPackRef) {
      let dragging = false, lx = 0, ly = 0, drawPending = false;
      let autoSpin = !prefersReducedMotion();
      let inView = true;
      let spinRaf = 0;
      const draw = () => {
        drawPending = false;
        if (canvas.isConnected && labPackRef) window.Pack3DRenderer.drawContainer(canvas, labPackRef, cam);
      };
      const scheduleDraw = () => {
        if (drawPending) return;
        drawPending = true;
        rafId = requestAnimationFrame(draw);
      };
      redrawLabCanvas = scheduleDraw;
      const spin = () => {
        spinRaf = 0;
        if (!autoSpin || !canvas.isConnected || document.hidden || !inView) return;
        cam.yaw += 0.0045;
        draw();
        spinRaf = requestAnimationFrame(spin);
      };
      const startSpin = () => { if (autoSpin && !spinRaf) spinRaf = requestAnimationFrame(spin); };
      const onDown = e => { dragging = true; autoSpin = false; lx = e.clientX; ly = e.clientY; };
      const onUp = () => { dragging = false; };
      const onMove = e => {
        if (!dragging || !canvas.isConnected) return;
        cam.yaw += (e.clientX - lx) * 0.009;
        cam.pitch = Math.max(0.10, Math.min(1.25, cam.pitch + (e.clientY - ly) * 0.006));
        lx = e.clientX; ly = e.clientY;
        scheduleDraw();
      };
      const onVis = () => { if (!document.hidden) startSpin(); };
      canvas.addEventListener("mousedown", onDown);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("mousemove", onMove, { passive: true });
      document.addEventListener("visibilitychange", onVis);
      const ro = window.ResizeObserver ? new ResizeObserver(() => scheduleDraw()) : null;
      if (ro) ro.observe(canvas);
      const io = window.IntersectionObserver ? new IntersectionObserver(entries => {
        inView = entries.some(en => en.isIntersecting);
        if (inView) startSpin();
      }, { threshold: 0.05 }) : null;
      if (io) io.observe(canvas);
      canvasCleanup = () => {
        if (ro) ro.disconnect();
        if (io) io.disconnect();
        if (spinRaf) cancelAnimationFrame(spinRaf);
        canvas.removeEventListener("mousedown", onDown);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("mousemove", onMove);
        document.removeEventListener("visibilitychange", onVis);
      };
      draw();
      startSpin();
    }

    syncIndicators(false);
    activeCleanup = () => {
      if (canvasCleanup) { canvasCleanup(); canvasCleanup = null; }
      if (resizeRaf) cancelAnimationFrame(resizeRaf);
      if (spyRaf) cancelAnimationFrame(spyRaf);
      if (bgIdleHandle && window.cancelIdleCallback) window.cancelIdleCallback(bgIdleHandle);
      clearTimeout(bgIdleTimer);
      clearTimeout(stageTimer);
      clearTimeout(focusTimer);
      listeners.forEach(fn => fn());
    };
  }

  return { render, bind, cleanup, getTheme, toggleTheme, hydrateLazyHeroBg };
})();
