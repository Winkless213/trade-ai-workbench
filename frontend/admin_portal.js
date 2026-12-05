/* 客商商品库、独立装柜测算与企业设置（电子公章/箱唛、员工邀请、套餐配额与渠道接入） */
window.AdminPortalView = (() => {
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  let plCleanup = null;
  let plSeq = 0;

  const PL_CONTAINERS = [
    { code: "20GP", zh: "20尺普柜", en: "20' Standard", L: 589, W: 235, H: 239, cbm: 33.1, maxKg: 21700 },
    { code: "40GP", zh: "40尺普柜", en: "40' Standard", L: 1203, W: 235, H: 239, cbm: 67.6, maxKg: 26500 },
    { code: "40HQ", zh: "40尺高柜", en: "40' High Cube", L: 1205, W: 235, H: 269, cbm: 76.2, maxKg: 25000 },
    { code: "45HQ", zh: "45尺高柜", en: "45' High Cube", L: 1358, W: 235, H: 269, cbm: 85.9, maxKg: 27600 },
  ];
  const PL_PRESETS = [
    { zh: "标准纸箱", en: "Std Carton", model: "STD-CTN", carton_l_cm: 60, carton_w_cm: 40, carton_h_cm: 40, carton_kg: 18, cartons: 100, allow_stack: true },
    { zh: "小件外箱", en: "Small Box", model: "SML-BOX", carton_l_cm: 45, carton_w_cm: 35, carton_h_cm: 30, carton_kg: 12, cartons: 150, allow_stack: true },
    { zh: "工业木箱", en: "Wood Crate", model: "CRATE-IND", carton_l_cm: 110, carton_w_cm: 80, carton_h_cm: 75, carton_kg: 85, cartons: 24, allow_stack: true },
    { zh: "欧标托盘", en: "Euro Pallet", model: "EUR-PLT", carton_l_cm: 120, carton_w_cm: 80, carton_h_cm: 120, carton_kg: 350, cartons: 10, allow_stack: false },
  ];
  const PL_COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899"];

  function plCalcStats(rows) {
    let totalCartons = 0, totalCbm = 0, totalKg = 0;
    const perRow = rows.map(r => {
      const l = Math.max(1, Number(r.carton_l_cm) || 0);
      const w = Math.max(1, Number(r.carton_w_cm) || 0);
      const h = Math.max(1, Number(r.carton_h_cm) || 0);
      const kg = Math.max(0, Number(r.carton_kg) || 0);
      const ct = Math.max(0, Math.round(Number(r.cartons) || 0));
      const oneCbm = (l * w * h) / 1e6;
      const cbm = oneCbm * ct;
      const wt = kg * ct;
      totalCartons += ct; totalCbm += cbm; totalKg += wt;
      return { oneCbm, cbm, wt };
    });
    const rec = PL_CONTAINERS.find(c => totalCbm <= c.cbm * 0.88 && totalKg <= c.maxKg)?.code || "45HQ";
    return { perRow, totalCartons, totalCbm, totalKg, rec };
  }

  function plBuildBom(rows) {
    return rows.map((r, i) => ({
      order_no: String(i + 1),
      model: String(r.model || `SKU-${i + 1}`).trim() || `SKU-${i + 1}`,
      demand: String(r.model || `SKU-${i + 1}`).trim() || `SKU-${i + 1}`,
      spec: `${r.carton_l_cm}x${r.carton_w_cm}x${r.carton_h_cm}cm`,
      qty: Math.max(0, Math.round(Number(r.cartons) || 0)),
      unit: "CTN",
      unit_price_cny: 100,
      carton_l_cm: Math.max(5, Number(r.carton_l_cm) || 50),
      carton_w_cm: Math.max(5, Number(r.carton_w_cm) || 40),
      carton_h_cm: Math.max(5, Number(r.carton_h_cm) || 35),
      carton_kg: Math.max(0.5, Number(r.carton_kg) || 15),
      cartons: Math.max(0, Math.round(Number(r.cartons) || 0)),
      pcs_per_carton: 1,
      allow_stack: r.allow_stack !== false,
      flat_stack: false,
      max_top_load_kg: r.allow_stack === false ? 0 : 180,
      supplier_group: "Calc",
      arrival_order: i + 1,
    }));
  }

  function renderMaster(ctx) {
    const d = ctx.masterData || { customers: [], suppliers: [], products: [], precipitated_history: [] };
    const stdList = ctx.standardCatalog || [];
    const isProc = window.TF_ROLES?.isProc(ctx.role);
    const canManageStd = window.TF_ROLES?.isProcApprover(ctx.role);
    const tab = (isProc && ctx.dashState.masterTab === "customers") ? "products" : (ctx.dashState.masterTab || "products");
    return `
      <div class="page-head">
        <h1>${esc(ctx.getNavLabel ? ctx.getNavLabel("master") : t("navMaster"))}</h1>
        <div class="chip-row" id="masterTabBar">
          ${[
            ["standard", tr(`标准产品库 (${stdList.length})`, `Standard Catalog (${stdList.length})`)],
            ["products", tr(`历史商品 (${d.products.length})`, `Products (${d.products.length})`)],
            ["suppliers", tr(`供应商 (${d.suppliers.length})`, `Suppliers (${d.suppliers.length})`)],
            ...(!isProc ? [["customers", tr(`客户 (${d.customers.length})`, `Customers (${d.customers.length})`)]] : []),
          ].map(([k, l]) => `<button class="preset-chip ${tab === k ? "active" : ""}" data-mt="${k}">${esc(l)}</button>`).join("")}
        </div>
      </div>

      <div class="panel-card">
        ${tab === "standard" ? `
          ${canManageStd ? `
            <div class="subtle-box" style="display:grid;gap:8px">
              <strong style="font-size:12.5px">${tr("新增 / 更新标准产品库", "Add Standard Catalog SKU")}</strong>
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
                <input id="stdModelInp" class="input-inline" style="width:140px" placeholder="${tr("型号 e.g. BV-100", "Model")}" />
                <input id="stdDemandInp" class="input-inline flex-field" placeholder="${tr("品名与规格", "Product & Spec")}" />
                <input id="stdSupInp" class="input-inline" style="width:160px" placeholder="${tr("供应商名称（业务不可见）", "Supplier (hidden from Sales)")}" />
                <input id="stdPriceInp" type="number" step="0.5" class="input-inline" style="width:110px" placeholder="${tr("指导价 ¥", "Cost ¥")}" />
                <input id="stdValidInp" type="date" class="input-inline" style="width:145px" value="2027-06-30" />
                <button type="button" class="btn primary sm" id="addStdSkuBtn">${icon("plus", 13)} ${tr("审定上架", "Publish")}</button>
              </div>
            </div>` : ""}
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>${tr("型号", "Model")}</th><th>${tr("品名与规格", "Product")}</th><th>${tr("核定指导底价", "Guide Cost")}</th><th>${tr("供方", "Supplier")}</th><th>${tr("有效期", "Valid Until")}</th>${canManageStd ? "<th></th>" : ""}</tr></thead>
            <tbody>${stdList.length ? stdList.map(it => `<tr>
              <td><strong>${esc(it.model)}</strong></td>
              <td>${esc(tr(it.demand, it.name_en || it.demand))}<div class="sub-hint">${esc(it.spec || "")} · HS ${esc(it.hs_code || "—")}</div></td>
              <td><strong>¥${Number(it.guide_price_cny || 0).toLocaleString()}</strong><div class="sub-hint">MOQ ${esc(it.moq || 50)} · ${esc(it.lead_time_days || 18)}${tr("天", "d")}</div></td>
              <td>${esc(it.supplier_alias || "—")}</td>
              <td><span class="badge ${it.expired ? "bad" : "ok"}">${it.expired ? tr("已过期", "Expired") : esc(it.valid_until || "—")}</span></td>
              ${canManageStd ? `<td><button type="button" class="btn sm danger" data-del-std="${esc(it.sku_id)}">${icon("trash", 12)}</button></td>` : ""}
            </tr>`).join("") : `<tr><td colspan="${canManageStd ? 6 : 5}" class="sub-hint" style="text-align:center;padding:20px">${tr("暂无标准品", "No standard SKUs")}</td></tr>`}</tbody>
          </table></div>` : ""}
        ${tab === "products" ? `
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>${tr("型号", "Model")}</th><th>${tr("品名", "Product")}</th><th>HS</th><th>${tr("主供与参考价", "Supplier & Cost")}</th></tr></thead>
            <tbody>${d.products.map(p => `<tr><td><strong>${esc(p.model)}</strong></td><td>${esc(tr(p.demand, p.name_en || p.demand))}<div class="sub-hint">${esc(tr(p.name_en, tAuto(p.spec)))}</div></td><td><span class="badge neutral">${esc(p.hs_code || "—")}</span></td><td>${esc(tAuto(p.supplier))} · <strong>¥${esc(p.unit_price_cny)}</strong></td></tr>`).join("")}</tbody>
          </table></div>
          ${d.precipitated_history.length ? `<div class="callout ok"><strong>${tr("历史成交基准", "Settled Benchmarks")}</strong>：${d.precipitated_history.map(h => `${esc(h.model)} · ${esc(tAuto(h.supplier))} ¥${esc(h.price_cny)}`).join(" / ")}</div>` : ""}` : ""}
        ${tab === "suppliers" ? `
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>${tr("供应商", "Supplier")}</th><th>${tr("渠道", "Source")}</th><th>${tr("交期", "Lead Time")}</th><th>${tr("评分", "Score")}</th></tr></thead>
            <tbody>${d.suppliers.map(s => `<tr><td><strong>${esc(tAuto(s.name))}</strong></td><td>${esc(tAuto(s.platform))}</td><td>${esc(s.lead_days)} ${tr("天", "d")}</td><td><span class="badge ok">${esc(s.score)}</span></td></tr>`).join("")}</tbody>
          </table></div>` : ""}
        ${tab === "customers" && !isProc ? `
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>${tr("客户", "Customer")}</th><th>${tr("负责业务", "Owner")}</th><th>${tr("目的地", "Destination")}</th><th>${tr("单数", "Orders")}</th><th>${tr("金额", "Volume")}</th></tr></thead>
            <tbody>${d.customers.map(c => `<tr><td><strong>${esc(c.name)}</strong></td><td>${esc(c.owner || "—")}</td><td>${esc(tAuto(c.country))} · ${esc(tPort(c.port))}</td><td>${esc(c.orders)}</td><td><strong>\$${Number(c.total_usd).toLocaleString()}</strong></td></tr>`).join("")}</tbody>
          </table></div>` : ""}
      </div>`;
  }

  function renderStandalonePlanner(ctx) {
    const ps = ctx.dashState.plannerState;
    if (!ps.view) ps.view = { yaw: 0.62, pitch: 0.44, zoom: 1, maxZ: 269, highlightSku: "", hoverKey: "" };
    if (!ps.packMode) ps.packMode = "grouped";
    const pack = ps.result;
    const stats = plCalcStats(ps.rows);
    const curSpec = PL_CONTAINERS.find(c => c.code === ps.ctype) || PL_CONTAINERS[1];

    const skuColorMap = new Map();
    const skuCountMap = new Map();
    (pack?.placed_items || []).forEach(b => {
      if (!skuColorMap.has(b.sku_model)) skuColorMap.set(b.sku_model, b.color);
      skuCountMap.set(b.sku_model, (skuCountMap.get(b.sku_model) || 0) + 1);
    });

    const maxH = Math.round(pack?.container_dims_cm?.H || curSpec.H);
    const curZ = Math.min(maxH, Math.round(ps.view.maxZ || maxH));
    const maxSeg = Math.max(1, ...(pack?.weight_segments || []).map(s => s.weight_kg));
    const unfitted = pack ? Math.max(0, (pack.total_cartons_requested || 0) - (pack.total_cartons_placed || 0)) : 0;
    const nextBigger = { "20GP": "40GP", "40GP": "40HQ", "40HQ": "45HQ" }[ps.ctype] || "";
    const importableOrders = (ctx.orders || []).filter(o => (o.stage2_doc?.extracted_bom || []).some(b => (b.cartons || 0) > 0 && !b.not_procured));

    const issues = pack?.issues || [];
    const adviceList = !pack ? [] : (!issues.length
      ? [{ level: "ok", text: tr("装载检查通过 · 无超重、超界或轴重失衡", "Safety checks passed · No collisions or overload") }]
      : issues.map(i => ({ level: i.severity === "error" ? "bad" : "warn", text: tAuto(i.message) })));

    return `
      <div class="page-head">
        <h1>${t("navPack")}</h1>
        <div class="chip-row">
          <select id="plPackMode" class="select-inline" title="${tr("排柜策略", "Packing Mode")}">
            <option value="grouped" ${ps.packMode === "grouped" ? "selected" : ""}>${tr("按 SKU 分区码放", "Grouped by SKU")}</option>
            <option value="compact" ${ps.packMode === "compact" ? "selected" : ""}>${tr("紧凑混装优先", "Compact Max Fill")}</option>
          </select>
          <button class="btn primary" id="plRunBtn" ${ps.loading ? "disabled" : ""}>
            ${icon("cube", 14)} ${ps.loading ? tr("测算中…", "Calculating…") : (ps.dirty ? tr("更新 3D 测算", "Recalculate 3D") : tr("开始测算", "Calculate"))}
          </button>
        </div>
      </div>

      <div class="pl-ctype-grid" id="plCtypeGrid">
        ${PL_CONTAINERS.map(c => {
          const estVolPct = Math.round((stats.totalCbm / c.cbm) * 100);
          const estWtPct = Math.round((stats.totalKg / c.maxKg) * 100);
          const over = estVolPct > 96 || estWtPct > 100;
          const isRec = stats.rec === c.code;
          const fillCls = over ? "bad" : (estVolPct >= 75 ? "ok" : "");
          return `
            <button type="button" class="pl-ctype-card ${ps.ctype === c.code ? "active" : ""}" data-pl-ctype="${c.code}">
              <div class="pl-ctype-head">
                <span class="pl-ctype-code">${c.code} <span class="sub-hint" style="font-weight:500">${tr(c.zh, c.en)}</span></span>
                ${isRec ? `<span class="badge ok">${tr("推荐", "Best")}</span>` : (over ? `<span class="badge bad">${tr("可能装不下", "Tight / Over")}</span>` : `<span class="badge neutral">${estVolPct}%</span>`)}
              </div>
              <div class="pl-ctype-meta">
                <span>${(c.L / 100).toFixed(2)}×${(c.W / 100).toFixed(2)}×${(c.H / 100).toFixed(2)} m</span>
                <span>${c.cbm} m³ · ${(c.maxKg / 1000).toFixed(1)}t</span>
              </div>
              <div class="pl-ctype-bar"><div class="pl-ctype-fill ${fillCls}" style="width:${Math.min(100, estVolPct)}%"></div></div>
            </button>`;
        }).join("")}
      </div>

      <div class="pl-main-grid">
        <div class="panel-card">
          <div class="pl-toolbar">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <h3 style="margin:0">${tr("箱规列表", "Carton Specs")}</h3>
              <span class="badge neutral" id="plHeaderCount">${ps.rows.length} ${tr("种", "SKUs")} · ${stats.totalCartons} ${tr("箱", "ctns")}</span>
            </div>
            <div class="chip-row">
              ${importableOrders.length ? `
                <select id="plImportOrderSel" class="select-inline" style="max-width:190px;padding:5px 8px;font-size:12px">
                  <option value="">${tr("从订单导入箱规…", "Import from order…")}</option>
                  ${importableOrders.map(o => `<option value="${esc(o.case_id)}">${esc(tr(o.title, o.title_en || o.title))}</option>`).join("")}
                </select>` : ""}
              <button type="button" class="btn sm primary" id="plAddRowBtn">${icon("plus", 13)} ${tr("添加箱规", "Add Carton")}</button>
            </div>
          </div>

          <div class="pl-presets">
            <span class="pl-presets-lbl">${tr("快捷模板", "Presets")}:</span>
            ${PL_PRESETS.map((pr, idx) => `<button type="button" class="preset-chip" data-pl-preset="${idx}">+ ${esc(tr(pr.zh, pr.en))} (${pr.carton_l_cm}×${pr.carton_w_cm}×${pr.carton_h_cm})</button>`).join("")}
          </div>

          <div class="pl-cards" id="plCardsList">
            ${ps.rows.map((r, i) => {
              const rs = stats.perRow[i];
              const color = skuColorMap.get(r.model) || PL_COLORS[i % PL_COLORS.length];
              return `
                <div class="pl-card" data-pl-idx="${i}">
                  <div class="pl-card-top">
                    <div class="pl-card-title">
                      <span class="pl-swatch" style="background:${esc(color)}"></span>
                      <input class="pl-sku-input pl-m" value="${esc(r.model)}" placeholder="${tr("输入型号 / SKU", "SKU / Model")}" aria-label="${tr("型号", "SKU")}" />
                    </div>
                    <div class="pl-card-actions">
                      <span class="pl-row-meta" data-pl-meta="${i}">${rs.cbm.toFixed(2)} m³ · ${Math.round(rs.wt).toLocaleString()} kg</span>
                      <button type="button" class="pl-icon-btn" data-pl-dup="${i}" title="${tr("复制此行", "Duplicate")}">${icon("copy", 13)}</button>
                      <button type="button" class="pl-icon-btn danger" data-pl-del="${i}" title="${tr("删除此行", "Delete")}" ${ps.rows.length <= 1 ? "disabled" : ""}>${icon("trash", 13)}</button>
                    </div>
                  </div>
                  <div class="pl-fields-5">
                    <div class="pl-field">
                      <label class="pl-flbl">${tr("长 (L)", "Length")}</label>
                      <div class="pl-inp-unit"><input type="number" min="5" max="1350" step="1" class="pl-l" value="${r.carton_l_cm}" /><span class="pl-unit">cm</span></div>
                    </div>
                    <div class="pl-field">
                      <label class="pl-flbl">${tr("宽 (W)", "Width")}</label>
                      <div class="pl-inp-unit"><input type="number" min="5" max="235" step="1" class="pl-w" value="${r.carton_w_cm}" /><span class="pl-unit">cm</span></div>
                    </div>
                    <div class="pl-field">
                      <label class="pl-flbl">${tr("高 (H)", "Height")}</label>
                      <div class="pl-inp-unit"><input type="number" min="5" max="269" step="1" class="pl-h" value="${r.carton_h_cm}" /><span class="pl-unit">cm</span></div>
                    </div>
                    <div class="pl-field">
                      <label class="pl-flbl">${tr("单箱重", "Weight")}</label>
                      <div class="pl-inp-unit"><input type="number" min="0.5" max="10000" step="0.5" class="pl-kg" value="${r.carton_kg}" /><span class="pl-unit">kg</span></div>
                    </div>
                    <div class="pl-field">
                      <label class="pl-flbl">${tr("箱数", "Cartons")}</label>
                      <div class="pl-inp-unit"><input type="number" min="1" max="5000" step="1" class="pl-ct" value="${r.cartons}" /><span class="pl-unit">${tr("箱", "ctns")}</span></div>
                    </div>
                  </div>
                  <div class="pl-card-foot">
                    <span data-pl-onecbm="${i}">${tr("单箱体积", "Unit vol")}: ${rs.oneCbm.toFixed(3)} m³</span>
                    <label class="pl-stack-chk">
                      <input type="checkbox" class="pl-stack" ${r.allow_stack !== false ? "checked" : ""} />
                      <span>${tr("允许叠放", "Stackable")}</span>
                    </label>
                  </div>
                </div>`;
            }).join("")}
          </div>

          <div class="pl-summary-bar">
            <div class="pl-sum-stats" id="plSummaryStats">
              <div class="pl-sum-item"><span>${tr("总箱数", "Cartons")}</span><strong>${stats.totalCartons} ${tr("箱", "ctns")}</strong></div>
              <div class="pl-sum-item"><span>${tr("理论总体积", "Total CBM")}</span><strong>${stats.totalCbm.toFixed(2)} m³</strong></div>
              <div class="pl-sum-item"><span>${tr("理论总毛重", "Total Weight")}</span><strong>${Math.round(stats.totalKg).toLocaleString()} kg</strong></div>
              <div class="pl-sum-item"><span>${tr("预估推荐", "Suggested")}</span><strong style="color:var(--primary)">${stats.rec}</strong></div>
            </div>
            <div class="chip-row">
              <button type="button" class="btn sm ghost" id="plResetBtn">${icon("rotateCcw", 13)} ${tr("重置", "Reset")}</button>
              <button type="button" class="btn sm primary" id="plRunBtn2" ${ps.loading ? "disabled" : ""}>${ps.dirty ? tr("同步更新 3D", "Update 3D") : tr("刷新测算", "Run 3D")}</button>
            </div>
          </div>
        </div>

        <div class="panel-card" style="padding:14px 16px">
          <div class="card-head">
            <div>
              <h3>${pack ? `${esc(tAuto(pack.container_name))} · ${pack.volume_utilization_pct}%` : `${curSpec.code}`}</h3>
              ${pack ? `<div class="sub-hint">${pack.total_cartons_placed}/${pack.total_cartons_requested} ${tr("箱已装", "ctns placed")} · ${Math.round(pack.total_weight_kg).toLocaleString()} / ${curSpec.maxKg.toLocaleString()} kg${ps.dirty ? ` · <span style="color:var(--warn)">${tr("待更新 3D", "Pending update")}</span>` : ""}</div>` : ""}
            </div>
            <div class="chip-row">
              ${pack ? `<span class="badge ${pack.gate_passed && unfitted === 0 ? "ok" : "bad"}">${unfitted > 0 ? tr(`余 ${unfitted} 箱未装`, `${unfitted} Unfitted`) : (pack.gate_passed ? tr("装柜通过", "Passed") : tr("需复核", "Check"))}</span>` : ""}
              ${pack ? `<button type="button" class="btn sm" id="plExportCsvBtn">${icon("download", 13)} CSV</button>` : ""}
            </div>
          </div>

          <div class="viewport-box">
            <div class="vp-hud-top">
              <div class="chip-row">
                ${[["iso", tr("立体", "3D")], ["side", tr("侧视", "Side")], ["top", tr("俯视", "Top")], ["door", tr("柜门", "Door")]].map(([k, l]) => `<button type="button" class="btn sm" data-pl-cam="${k}" style="background:rgba(15,23,42,0.85);color:#f8fafc;border-color:#334155">${l}</button>`).join("")}
              </div>
              ${pack ? `
              <div class="chip-row">
                <button type="button" class="preset-chip ${!ps.view.highlightSku ? "active" : ""}" data-pl-sku="" style="background:rgba(15,23,42,0.85);color:#fff;border-color:#475569">${tr("全部", "All")} (${pack.total_cartons_placed})</button>
                ${Array.from(skuCountMap.entries()).map(([sku, cnt]) => `<button type="button" class="preset-chip ${ps.view.highlightSku === sku ? "active" : ""}" data-pl-sku="${esc(sku)}" style="background:rgba(15,23,42,0.85);color:#e2e8f0;border-color:#475569"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${esc(skuColorMap.get(sku) || "#3b82f6")};margin-right:4px"></span>${esc(sku)} (${cnt})</button>`).join("")}
              </div>` : ""}
            </div>
            <canvas id="packCanvas"></canvas>
            <div class="vp-tooltip" id="vpTooltip">${tr("拖拽旋转 · 滚轮缩放 · 悬停查看单箱尺寸与重量", "Drag to orbit · Scroll to zoom · Hover box for specs")}</div>
          </div>

          ${pack ? `
            <div class="pl-ctrl-bar">
              <label class="pl-slice-wrap">
                <span class="field-lbl" style="margin:0">${tr("高度分层剖切", "Height Slice")} <strong id="plLayerValTxt">${curZ} / ${maxH} cm</strong></span>
                <input type="range" id="plPackLayer" min="25" max="${maxH}" value="${curZ}" style="width:100%" />
              </label>
              <span class="sub-hint">${tr("柜门预留 15cm 安全空间", "15cm door clearance reserved")}</span>
            </div>

            ${unfitted > 0 ? `
              <div class="callout bad" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                <span>${icon("alert", 14)} ${tr(`当前 ${ps.ctype} 装不下全部货物，还有 ${unfitted} 箱未能装入。`, `${unfitted} cartons do not fit in ${ps.ctype}.`)}</span>
                ${nextBigger ? `<button type="button" class="btn sm primary" id="plUpgradeCtypeBtn" data-next-ctype="${nextBigger}">${tr(`一键切换至 ${nextBigger}`, `Switch to ${nextBigger}`)}</button>` : ""}
              </div>` : ""}

            ${adviceList.map(a => `<div class="callout ${a.level}">${esc(a.text)}</div>`).join("")}

            ${(pack.weight_segments || []).length ? `
              <div>
                <div class="sub-hint" style="margin-bottom:6px">${tr("纵向 6 段轴重分布（单段上限 4,500 kg）", "6-Segment Longitudinal Weight Distribution (4,500 kg limit)")}</div>
                <div class="axle-grid-6">
                  ${pack.weight_segments.map(s => `<div class="subtle-box" style="padding:6px 8px;font-size:11.5px"><div class="sub-hint">${tr(`第${s.segment}段`, `Seg ${s.segment}`)}</div><strong>${s.weight_kg} kg</strong><div class="score-track" style="margin-top:4px"><div class="score-fill ${s.weight_kg > 4500 ? "bad" : ""}" style="width:${Math.min(100, Math.round((s.weight_kg / maxSeg) * 100))}%"></div></div></div>`).join("")}
                </div>
              </div>` : ""}
          ` : ""}
        </div>
      </div>`;
  }

  function cleanupPlanner() {
    if (plCleanup) { plCleanup(); plCleanup = null; }
  }

  function bindStandalonePlanner(ctx) {
    cleanupPlanner();
    const ps = ctx.dashState.plannerState;
    if (!ps.view) ps.view = { yaw: 0.62, pitch: 0.44, zoom: 1, maxZ: 269, highlightSku: "", hoverKey: "" };
    if (!ps.packMode) ps.packMode = "grouped";

    function syncRowsFromDom() {
      document.querySelectorAll("#plCardsList [data-pl-idx]").forEach(el => {
        const idx = Number(el.dataset.plIdx);
        const r = ps.rows[idx];
        if (!r) return;
        r.model = el.querySelector(".pl-m")?.value ?? r.model;
        r.carton_l_cm = Math.max(1, Number(el.querySelector(".pl-l")?.value) || 0);
        r.carton_w_cm = Math.max(1, Number(el.querySelector(".pl-w")?.value) || 0);
        r.carton_h_cm = Math.max(1, Number(el.querySelector(".pl-h")?.value) || 0);
        r.carton_kg = Math.max(0, Number(el.querySelector(".pl-kg")?.value) || 0);
        r.cartons = Math.max(0, Math.round(Number(el.querySelector(".pl-ct")?.value) || 0));
        r.allow_stack = !!el.querySelector(".pl-stack")?.checked;
      });
    }

    function refreshLiveMetrics() {
      const stats = plCalcStats(ps.rows);
      const hc = document.getElementById("plHeaderCount");
      if (hc) hc.textContent = `${ps.rows.length} ${tr("种", "SKUs")} · ${stats.totalCartons} ${tr("箱", "ctns")}`;
      stats.perRow.forEach((rs, i) => {
        const mEl = document.querySelector(`[data-pl-meta="${i}"]`);
        if (mEl) mEl.textContent = `${rs.cbm.toFixed(2)} m³ · ${Math.round(rs.wt).toLocaleString()} kg`;
        const oEl = document.querySelector(`[data-pl-onecbm="${i}"]`);
        if (oEl) oEl.textContent = `${tr("单箱体积", "Unit vol")}: ${rs.oneCbm.toFixed(3)} m³`;
      });
      const sumEl = document.getElementById("plSummaryStats");
      if (sumEl) {
        sumEl.innerHTML = `
          <div class="pl-sum-item"><span>${tr("总箱数", "Cartons")}</span><strong>${stats.totalCartons} ${tr("箱", "ctns")}</strong></div>
          <div class="pl-sum-item"><span>${tr("理论总体积", "Total CBM")}</span><strong>${stats.totalCbm.toFixed(2)} m³</strong></div>
          <div class="pl-sum-item"><span>${tr("理论总毛重", "Total Weight")}</span><strong>${Math.round(stats.totalKg).toLocaleString()} kg</strong></div>
          <div class="pl-sum-item"><span>${tr("预估推荐", "Suggested")}</span><strong style="color:var(--primary)">${stats.rec}</strong></div>`;
      }
      document.querySelectorAll("#plCtypeGrid [data-pl-ctype]").forEach(btn => {
        const c = PL_CONTAINERS.find(x => x.code === btn.dataset.plCtype);
        if (!c) return;
        const estVolPct = Math.round((stats.totalCbm / c.cbm) * 100);
        const estWtPct = Math.round((stats.totalKg / c.maxKg) * 100);
        const over = estVolPct > 96 || estWtPct > 100;
        const isRec = stats.rec === c.code;
        const badge = btn.querySelector(".badge");
        if (badge) {
          badge.className = `badge ${isRec ? "ok" : (over ? "bad" : "neutral")}`;
          badge.textContent = isRec ? tr("推荐", "Best") : (over ? tr("可能装不下", "Tight / Over") : `${estVolPct}%`);
        }
        const fill = btn.querySelector(".pl-ctype-fill");
        if (fill) {
          fill.className = `pl-ctype-fill ${over ? "bad" : (estVolPct >= 75 ? "ok" : "")}`;
          fill.style.width = `${Math.min(100, estVolPct)}%`;
        }
      });
      const b1 = document.getElementById("plRunBtn");
      const b2 = document.getElementById("plRunBtn2");
      if (b1 && !ps.loading) b1.innerHTML = `${icon("cube", 14)} ${tr("更新 3D 测算", "Recalculate 3D")}`;
      if (b2 && !ps.loading) b2.textContent = tr("同步更新 3D", "Update 3D");
    }

    async function runSimulation(opts = {}) {
      if (!opts.skipDomSync) syncRowsFromDom();
      const custom_bom = plBuildBom(ps.rows);
      if (custom_bom.reduce((s, b) => s + b.cartons, 0) <= 0) {
        ctx.toast(tr("待装柜箱数不能全部为 0", "Total cartons must be greater than 0"));
        return;
      }
      const mySeq = ++plSeq;
      ps.loading = true;
      if (!opts.silent) ctx.rerender();
      try {
        const res = await fetch("/api/cases/standalone/pack", {
          method: "POST",
          headers: ctx.hdrs(),
          body: JSON.stringify({ container_type: ps.ctype, pack_mode: ps.packMode || "grouped", custom_bom, persist: false }),
        });
        if (mySeq !== plSeq) return;
        const d = await res.json();
        ps.loading = false;
        if (!res.ok) {
          ctx.toast(d.detail || tr("排柜测算失败", "Packing failed"));
          ctx.rerender();
          return;
        }
        ps.result = d;
        ps.dirty = false;
        ps.autoSynced = true;
        ps.view.maxZ = d.container_dims_cm.H;
        ps.view.highlightSku = "";
        ctx.rerender();
      } catch {
        if (mySeq !== plSeq) return;
        ps.loading = false;
        ctx.toast(tr("无法连接排柜服务", "Packer service unavailable"));
        ctx.rerender();
      }
    }

    if (!ps.autoSynced && ctx.liveBackend && !ps.loading) {
      ps.autoSynced = true;
      runSimulation({ skipDomSync: true, silent: true });
    }

    document.querySelectorAll("#plCardsList input").forEach(inp => {
      inp.addEventListener("input", () => {
        syncRowsFromDom();
        ps.dirty = true;
        refreshLiveMetrics();
      });
      inp.addEventListener("keydown", e => {
        if (e.key === "Enter") { e.preventDefault(); runSimulation(); }
      });
    });

    document.getElementById("plAddRowBtn")?.addEventListener("click", () => {
      syncRowsFromDom();
      const n = ps.rows.length + 1;
      ps.rows.push({ model: `BOX-${String.fromCharCode(64 + ((n - 1) % 26) + 1)}${n > 26 ? n : ""}`, carton_l_cm: 50, carton_w_cm: 38, carton_h_cm: 36, carton_kg: 16, cartons: 60, allow_stack: true });
      ps.dirty = true;
      ctx.rerender();
      const lastInp = document.querySelector(`#plCardsList [data-pl-idx="${ps.rows.length - 1}"] .pl-m`);
      lastInp?.focus(); lastInp?.select();
    });

    document.querySelectorAll("[data-pl-preset]").forEach(btn => btn.addEventListener("click", () => {
      syncRowsFromDom();
      const pr = PL_PRESETS[Number(btn.dataset.plPreset)];
      if (!pr) return;
      const suffix = ps.rows.filter(r => String(r.model).startsWith(pr.model)).length;
      ps.rows.push({ ...pr, model: suffix ? `${pr.model}-${suffix + 1}` : pr.model });
      ps.dirty = true;
      runSimulation({ skipDomSync: true });
    }));

    document.querySelectorAll("[data-pl-dup]").forEach(btn => btn.addEventListener("click", () => {
      syncRowsFromDom();
      const idx = Number(btn.dataset.plDup);
      const src = ps.rows[idx];
      if (!src) return;
      ps.rows.splice(idx + 1, 0, { ...src, model: `${src.model}-2` });
      ps.dirty = true;
      runSimulation({ skipDomSync: true });
    }));

    document.querySelectorAll("[data-pl-del]").forEach(btn => btn.addEventListener("click", () => {
      syncRowsFromDom();
      if (ps.rows.length <= 1) return;
      ps.rows.splice(Number(btn.dataset.plDel), 1);
      ps.dirty = true;
      runSimulation({ skipDomSync: true });
    }));

    document.getElementById("plImportOrderSel")?.addEventListener("change", e => {
      const cid = e.target.value;
      if (!cid) return;
      const ord = (ctx.orders || []).find(o => o.case_id === cid);
      const bom = (ord?.stage2_doc?.extracted_bom || []).filter(b => (b.cartons || 0) > 0 && !b.not_procured);
      if (!bom.length) return;
      ps.rows = bom.map(b => ({
        model: b.model || b.demand || "SKU",
        carton_l_cm: Number(b.carton_l_cm) || 50,
        carton_w_cm: Number(b.carton_w_cm) || 40,
        carton_h_cm: Number(b.carton_h_cm) || 35,
        carton_kg: Number(b.carton_kg) || 15,
        cartons: Math.max(1, Math.round(Number(b.cartons) || 1)),
        allow_stack: b.allow_stack !== false,
      }));
      if (ord.stage4_pack?.container_type) ps.ctype = ord.stage4_pack.container_type;
      ps.dirty = true;
      ctx.toast(tr(`已导入订单箱规（${ps.rows.length} 种）`, `Imported ${ps.rows.length} carton lines`));
      runSimulation({ skipDomSync: true });
    });

    document.querySelectorAll("#plCtypeGrid [data-pl-ctype]").forEach(btn => btn.addEventListener("click", () => {
      syncRowsFromDom();
      ps.ctype = btn.dataset.plCtype;
      runSimulation({ skipDomSync: true });
    }));

    document.getElementById("plPackMode")?.addEventListener("change", e => {
      syncRowsFromDom();
      ps.packMode = e.target.value;
      runSimulation({ skipDomSync: true });
    });

    document.getElementById("plRunBtn")?.addEventListener("click", async () => {
      await runSimulation();
      document.getElementById("packCanvas")?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    document.getElementById("plRunBtn2")?.addEventListener("click", async () => {
      await runSimulation();
      document.getElementById("packCanvas")?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    document.getElementById("plUpgradeCtypeBtn")?.addEventListener("click", e => {
      syncRowsFromDom();
      ps.ctype = e.currentTarget.dataset.nextCtype || "40HQ";
      runSimulation({ skipDomSync: true });
    });
    document.getElementById("plResetBtn")?.addEventListener("click", () => {
      ps.ctype = "20GP";
      ps.rows = [
        { model: "BOX-A", carton_l_cm: 58, carton_w_cm: 42, carton_h_cm: 38, carton_kg: 19, cartons: 120, allow_stack: true },
        { model: "BOX-B", carton_l_cm: 48, carton_w_cm: 36, carton_h_cm: 32, carton_kg: 14, cartons: 80, allow_stack: true },
      ];
      ps.dirty = true;
      runSimulation({ skipDomSync: true });
    });
    document.getElementById("plExportCsvBtn")?.addEventListener("click", () => {
      if (!ps.result) return;
      syncRowsFromDom();
      window.Deliverables.exportPackingCsv({ case_id: `planner-${ps.ctype}`, stage2_doc: { extracted_bom: plBuildBom(ps.rows) }, stage4_pack: ps.result });
      ctx.toast(tr("已导出装箱清单 CSV", "Exported packing CSV"));
    });

    const canvas = document.getElementById("packCanvas");
    const tip = document.getElementById("vpTooltip");
    const pv = ps.view;
    function redraw() { if (canvas && ps.result) window.Pack3DRenderer.drawContainer(canvas, ps.result, pv); }
    redraw();

    let dragging = false, lx = 0, ly = 0, camRaf = 0;
    const stopCamTween = () => { if (camRaf) { cancelAnimationFrame(camRaf); camRaf = 0; } };
    const startDrag = (x, y) => { stopCamTween(); dragging = true; lx = x; ly = y; };
    const moveDrag = (x, y) => {
      pv.yaw += (x - lx) * 0.008;
      pv.pitch = Math.max(0.06, Math.min(1.38, pv.pitch + (y - ly) * 0.006));
      lx = x; ly = y; redraw();
    };
    canvas?.addEventListener("mousedown", e => startDrag(e.clientX, e.clientY));
    canvas?.addEventListener("touchstart", e => { if (e.touches[0]) startDrag(e.touches[0].clientX, e.touches[0].clientY); }, { passive: true });
    const onUp = () => { dragging = false; };
    const onMove = e => {
      if (!canvas?.isConnected || !ps.result) return;
      if (dragging) { moveDrag(e.clientX, e.clientY); return; }
      if (e.target !== canvas) return;
      const rect = canvas.getBoundingClientRect();
      const hit = window.Pack3DRenderer.pickBoxAt(e.clientX - rect.left, e.clientY - rect.top);
      const nextKey = hit ? hit.key : "";
      if (nextKey !== pv.hoverKey) { pv.hoverKey = nextKey; redraw(); }
      if (hit && tip) tip.textContent = `${hit.box.sku_model} (#${hit.box.instance_id}) · ${hit.box.length}×${hit.box.width}×${hit.box.height} cm · ${hit.box.weight} kg`;
    };
    const onTouchMove = e => { if (dragging && e.touches[0]) moveDrag(e.touches[0].clientX, e.touches[0].clientY); };
    window.addEventListener("mouseup", onUp);
    window.addEventListener("mousemove", onMove);
    window.addEventListener("touchend", onUp);
    window.addEventListener("touchmove", onTouchMove, { passive: true });
    plCleanup = () => {
      stopCamTween();
      window.removeEventListener("mouseup", onUp);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("touchend", onUp);
      window.removeEventListener("touchmove", onTouchMove);
    };
    canvas?.addEventListener("wheel", e => {
      e.preventDefault(); stopCamTween();
      pv.zoom = Math.max(0.65, Math.min(1.85, (pv.zoom || 1) * (e.deltaY < 0 ? 1.08 : 0.92)));
      redraw();
    }, { passive: false });

    const presets = { iso: { yaw: 0.62, pitch: 0.44, zoom: 1 }, side: { yaw: 0, pitch: 0.06, zoom: 1.05 }, top: { yaw: 0, pitch: 1.35, zoom: 0.98 }, door: { yaw: 1.57, pitch: 0.14, zoom: 1.1 } };
    function tweenCamera(target) {
      stopCamTween();
      if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) { Object.assign(pv, target); redraw(); return; }
      const sYaw = pv.yaw, sPitch = pv.pitch, sZoom = pv.zoom || 1, t0 = performance.now();
      const step = now => {
        if (!canvas?.isConnected) return;
        const p = Math.min(1, (now - t0) / 260);
        const ease = 1 - Math.pow(1 - p, 3);
        pv.yaw = sYaw + (target.yaw - sYaw) * ease;
        pv.pitch = sPitch + (target.pitch - sPitch) * ease;
        pv.zoom = sZoom + (target.zoom - sZoom) * ease;
        redraw();
        if (p < 1) camRaf = requestAnimationFrame(step); else camRaf = 0;
      };
      camRaf = requestAnimationFrame(step);
    }
    document.querySelectorAll("[data-pl-cam]").forEach(b => b.addEventListener("click", () => tweenCamera(presets[b.dataset.plCam])));
    document.querySelectorAll("[data-pl-sku]").forEach(b => b.addEventListener("click", () => { pv.highlightSku = b.dataset.plSku || ""; ctx.rerender(); }));
    document.getElementById("plPackLayer")?.addEventListener("input", e => {
      pv.maxZ = Number(e.target.value);
      const lbl = document.getElementById("plLayerValTxt");
      if (lbl && ps.result) lbl.textContent = `${Math.round(pv.maxZ)} / ${Math.round(ps.result.container_dims_cm.H)} cm`;
      redraw();
    });
  }

  function renderAdmin(ctx) {
    const ad = ctx.adminData || {};
    const cs = ad.company_settings || {};
    const ch = ad.channel_integrations || {};
    const ai = ad.ai_settings || { provider_preset: "deepseek", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat", temperature: 0.25, enabled: true, engine_mode: "rule_fallback", has_api_key: false, api_key_masked: "", key_source: "none" };
    const q = ad.quota || { plan: "free", label_zh: "免费版", label_en: "Free", seat_limit: 3, order_limit: 20, seats_used: 0, orders_used: 0 };
    const tab = ctx.dashState.adminTab || "company";
    const isDemoTenant = ctx.session?.user?.tenant_id === "ten-default";
    const ro = ctx.role !== "ceo" ? "disabled" : "";
    const roleLabel = r => tr(window.TF_ROLES?.labelZh(r) || r, window.TF_ROLES?.labelEn(r) || r);
    const fmtLim = (u, l) => l > 0 ? `${u} / ${l}` : `${u} / ${tr("不限", "Unlimited")}`;

    return `
      <div class="page-head">
        <h1>${t("navAdmin")}</h1>
        <div class="chip-row" id="adminTabBar">
          ${[
            ["company", tr("公司与单证", "Company")],
            ["ai", tr("AI 设置", "AI Settings")],
            ["org", tr("团队与邀请", "Team")],
            ["plan", tr("套餐与渠道", "Plan & Channels")],
            ["dict", tr("分类与公告", "Catalog")],
            ["audit", tr("巡检与日志", "Audit")],
          ].map(([k, l]) => `<button class="preset-chip ${tab === k ? "active" : ""}" data-at="${k}">${esc(l)}</button>`).join("")}
        </div>
      </div>
      ${ctx.role !== "ceo" ? `<div class="callout info">${icon("lock", 14)} ${tr("仅管理员可编辑系统设置", "Read-only · Admin access required to edit")}</div>` : ""}

      <div class="panel-card">
        ${tab === "company" ? `
          <div class="grid-3">
            <div><label class="field-lbl">${tr("英文抬头", "Exporter Name (EN)")}</label><input id="adCompEn" class="input-inline full-w" value="${esc(cs.company_name_en || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("中文名称", "Company Name (ZH)")}</label><input id="adCompZh" class="input-inline full-w" value="${esc(cs.company_name_zh || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("税号 / 海关编码", "Tax / Customs ID")}</label><input id="adTax" class="input-inline full-w" value="${esc(cs.tax_id || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("开户银行", "Bank Name")}</label><input id="adBank" class="input-inline full-w" value="${esc(cs.bank_name || "")}" ${ro} /></div>
            <div><label class="field-lbl">SWIFT</label><input id="adSwift" class="input-inline full-w" value="${esc(cs.swift_code || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("美元账号", "USD Account")}</label><input id="adUsdAcc" class="input-inline full-w" value="${esc(cs.usd_account || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("欧元账号", "EUR Account")}</label><input id="adEurAcc" class="input-inline full-w" value="${esc(cs.eur_account || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("电子公章印文", "E-Seal Text")}</label><input id="adSealText" class="input-inline full-w" value="${esc(cs.seal_text || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("授权签字人", "Authorized Signer")}</label><input id="adSigner" class="input-inline full-w" value="${esc(cs.signer_name || "")}" ${ro} /></div>
            <div><label class="field-lbl">${tr("最低毛利审批线 (%)", "Margin Approval Threshold (%)")}</label><input id="adMinMargin" type="number" step="1" min="5" max="60" class="input-inline full-w" value="${cs.min_margin_pct ?? 18}" ${ro} /></div>
            <div style="grid-column:1 / -1"><label class="field-lbl">${tr("注册地址 (英文)", "Address (EN)")}</label><input id="adAddr" class="input-inline full-w" value="${esc(cs.address_en || "")}" ${ro} /></div>
            <div style="grid-column:1 / -1"><label class="field-lbl">${tr("默认箱唛 (Shipping Marks)", "Default Shipping Marks")}</label><textarea id="adMarks" class="textarea-inline full-w" rows="4" ${ro}>${esc(cs.shipping_marks || "")}</textarea></div>
          </div>
          <label style="display:inline-flex;align-items:center;gap:7px;font-size:12.5px">
            <input type="checkbox" id="adSealEnabled" ${cs.seal_enabled !== false ? "checked" : ""} ${ro} />
            <span>${tr("在英文 QT / PI / CI 上加盖企业电子公章与签字", "Stamp electronic company seal on QT / PI / CI")}</span>
          </label>
          ${ctx.role === "ceo" ? `<div><button class="btn primary" id="adSaveCompanyBtn">${tr("保存", "Save")}</button></div>` : ""}` : ""}

        ${tab === "ai" ? `
          <div class="callout ${ai.enabled !== false ? "ok" : "neutral"}" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <span>${icon("sparkles", 14)} ${ai.engine_mode === "llm"
              ? tr(`当前模型：${esc(ai.model)}`, `Active model: ${esc(ai.model)}`)
              : tr("内置 AI 服务已就绪", "Built-in AI service ready")}</span>
            <span class="badge ${ai.enabled !== false ? "ok" : "neutral"}">${ai.enabled !== false ? tr("运行中", "Active") : tr("已暂停", "Paused")}</span>
          </div>

          <label style="display:inline-flex;align-items:center;gap:7px;font-size:12.5px">
            <input type="checkbox" id="aiEnabledChk" ${ai.enabled !== false ? "checked" : ""} ${ro} />
            <span>${tr("启用 AI 辅助功能", "Enable AI features")}</span>
          </label>

          <details class="subtle-box" style="display:grid;gap:10px" ${ai.has_api_key ? "open" : ""}>
            <summary style="cursor:pointer;font-size:12.5px;font-weight:600;color:var(--muted)">${tr("高级选项：接入企业私有模型接口（可选）", "Advanced: Private Model Endpoint (Optional)")}</summary>
            <div style="display:grid;gap:12px;margin-top:10px">
              <div class="chip-row" id="aiPresetBar">
                <span class="sub-hint">${tr("接口预设", "Presets")}:</span>
                ${[
                  ["deepseek", "DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"],
                  ["openai", "OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"],
                  ["gemini", "Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"],
                  ["custom", tr("自定义兼容接口", "Custom Endpoint"), "https://api.example.com/v1", "gpt-4o-mini"],
                ].map(([pk, pl, url, mdl]) => `<button type="button" class="preset-chip ${ai.provider_preset === pk ? "active" : ""}" data-ai-preset="${pk}" data-ai-url="${url}" data-ai-model="${mdl}" ${ro}>${esc(pl)}</button>`).join("")}
              </div>

              <div class="grid-3">
                <div style="grid-column:span 2"><label class="field-lbl">${tr("接口地址 (Base URL)", "Base URL")}</label><input id="aiBaseUrl" class="input-inline full-w" value="${esc(ai.base_url || "")}" placeholder="https://api.deepseek.com/v1" ${ro} /></div>
                <div><label class="field-lbl">${tr("模型名称 (Model)", "Model Name")}</label><input id="aiModel" class="input-inline full-w" value="${esc(ai.model || "")}" placeholder="deepseek-chat" ${ro} /></div>
                <div style="grid-column:span 2"><label class="field-lbl">API Key ${ai.api_key_masked ? `<span class="badge neutral">${esc(ai.api_key_masked)}</span>` : ""}</label><input id="aiApiKey" type="password" class="input-inline full-w" value="" placeholder="${ai.has_api_key ? tr("已配置密钥 · 留空保持不变，输入新 Key 将覆盖", "Key configured · leave blank to keep") : "sk-..."}" ${ro} /></div>
                <div><label class="field-lbl">${tr("生成灵活度 (Temperature)", "Temperature")}</label><input id="aiTemp" type="number" step="0.05" min="0" max="1.2" class="input-inline full-w" value="${ai.temperature ?? 0.25}" ${ro} /></div>
              </div>
            </div>
          </details>

          ${ctx.role === "ceo" ? `
            <div class="chip-row">
              <button type="button" class="btn primary" id="adSaveAiBtn">${icon("check", 14)} ${tr("保存 AI 设置", "Save AI Settings")}</button>
              <button type="button" class="btn" id="adTestAiBtn">${icon("sparkles", 14)} ${tr("测试连通性", "Test Connection")}</button>
            </div>` : ""}
          ${ctx.dashState.aiTestResult ? `
            <div class="callout ${ctx.dashState.aiTestResult.ok ? "ok" : "bad"}">
              <strong>${ctx.dashState.aiTestResult.ok ? tr("服务连通正常", "Connection Succeeded") : tr("连接失败", "Connection Failed")}</strong> · ${esc(ctx.dashState.aiTestResult.detail || "")}
            </div>` : ""}` : ""}

        ${tab === "org" ? `
          <div class="callout info" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
            <span>${tr("当前套餐", "Plan")}: <strong>${esc(tr(q.label_zh, q.label_en))}</strong> · ${tr("已用成员席位", "Seats")}: <strong>${esc(fmtLim(q.seats_used, q.seat_limit))}</strong></span>
            <span>${tr("订单额度", "Orders")}: <strong>${esc(fmtLim(q.orders_used, q.order_limit))}</strong></span>
          </div>
          ${ctx.role === "ceo" ? `
            <div class="subtle-box" style="display:grid;gap:10px">
              <strong style="font-size:12.5px">${tr("生成成员入职邀请链接", "Generate Staff Invite Link")}</strong>
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
                <input id="invEmailInp" type="email" class="input-inline flex-field" placeholder="${tr("受邀员工邮箱", "Staff email")}" />
                <select id="invRoleSel" class="select-inline">
                  <option value="sales">${tr("业务员", "Sales Rep")}</option>
                  <option value="sales_manager">${tr("业务经理", "Sales Manager")}</option>
                  <option value="procurement">${tr("采购跟单", "Buyer")}</option>
                  <option value="procurement_manager">${tr("采购经理", "Procurement Manager")}</option>
                  <option value="finance">${tr("财务单证", "Finance")}</option>
                  <option value="ceo">${tr("管理员 (CEO)", "Admin (CEO)")}</option>
                </select>
                <button class="btn primary sm" id="adCreateInviteBtn">${icon("send", 13)} ${tr("生成邀请链接", "Create Invite Link")}</button>
              </div>
              ${(ad.invitations || []).length ? `
                <div style="display:grid;gap:5px">
                  ${(ad.invitations || []).slice(0, 6).map(iv => `
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px;padding:6px 8px;background:var(--surface);border:1px solid var(--border);border-radius:7px">
                      <span><strong>${esc(iv.email)}</strong> · <span class="badge neutral">${esc(roleLabel(iv.role))}</span> · <span class="badge ${iv.status === "pending" ? "info" : (iv.status === "accepted" ? "ok" : "neutral")}">${esc(iv.status)}</span></span>
                      <div class="chip-row">
                        ${iv.status === "pending" ? `<button class="btn sm" data-copy-invite="${esc(iv.token)}">${tr("复制/打开链接", "Copy / Open")}</button><button class="btn sm danger" data-revoke-invite="${esc(iv.invite_id)}">${tr("撤销", "Revoke")}</button>` : ""}
                      </div>
                    </div>`).join("")}
                </div>` : ""}
            </div>

            <div class="subtle-box" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
              <input id="newStfName" class="input-inline flex-field" placeholder="${tr("直建员工姓名", "Direct add name")}" />
              <input id="newStfEmail" type="email" class="input-inline flex-field" placeholder="${tr("邮箱", "Email")}" />
              <input id="newStfPass" type="password" class="input-inline flex-field" placeholder="${tr("初始密码", "Password")}" />
              <select id="newStfRole" class="select-inline">
                <option value="sales">${tr("业务员", "Sales Rep")}</option>
                <option value="sales_manager">${tr("业务经理", "Sales Manager")}</option>
                <option value="procurement">${tr("采购跟单", "Buyer")}</option>
                <option value="procurement_manager">${tr("采购经理", "Procurement Manager")}</option>
                <option value="finance">${tr("财务单证", "Finance")}</option>
                <option value="ceo">${tr("管理员 (CEO)", "Admin (CEO)")}</option>
              </select>
              <button class="btn sm" id="adCreateUserBtn">${icon("plus", 13)} ${tr("直接添加", "Add Directly")}</button>
            </div>` : ""}
          <div class="table-scroll"><table class="data-table">
            <thead><tr><th>${tr("成员", "Member")}</th><th>${tr("部门", "Department")}</th><th>${tr("角色", "Role")}</th><th>${tr("状态", "Status")}</th></tr></thead>
            <tbody>${(ad.team_members || []).map(m => `<tr><td><strong>${esc(tAuto(m.name))}</strong><div class="sub-hint">${esc(m.email)}</div></td><td>${esc(tAuto(m.dept))}</td><td><span class="badge neutral">${esc(roleLabel(m.role))}</span></td><td><button class="btn sm ${m.active ? "success" : ""}" data-toggle-uid="${esc(m.user_id || "")}" ${ro}>${m.active ? tr("启用中", "Active") : tr("已停用", "Disabled")}</button></td></tr>`).join("")}</tbody>
          </table></div>` : ""}

        ${tab === "plan" ? `
          <div class="split-6-6">
            <div style="display:grid;gap:12px">
              <div class="card-head">
                <h4>${tr("套餐与配额", "Plan & Quotas")}</h4>
              </div>
              <div class="grid-3">
                ${[
                  ["free", tr("免费版", "Free"), tr("3 成员 / 20 单", "3 seats / 20 orders")],
                  ["team", tr("团队版", "Team"), tr("20 成员 / 不限单", "20 seats / Unlimited")],
                  ["enterprise", tr("企业版", "Enterprise"), tr("不限成员 / 不限单", "Unlimited all")],
                ].map(([pk, pl, desc]) => `
                  <div class="subtle-box" style="${q.plan === pk ? "border-color:var(--primary)" : ""}">
                    <div style="display:flex;justify-content:space-between;align-items:center"><strong>${pl}</strong>${q.plan === pk ? `<span class="badge info">${tr("当前", "Current")}</span>` : ""}</div>
                    <div class="sub-hint" style="margin:4px 0 8px">${desc}</div>
                    ${ctx.role === "ceo" && q.plan !== pk ? `<button class="btn sm primary full-w" data-switch-plan="${pk}">${tr("切换至此方案", "Switch")}</button>` : ""}
                  </div>`).join("")}
              </div>
              <div class="subtle-box" style="font-size:12.5px">
                <div>${tr("成员席位", "Seats")}: <strong>${esc(fmtLim(q.seats_used, q.seat_limit))}</strong> · ${tr("订单配额", "Orders")}: <strong>${esc(fmtLim(q.orders_used, q.order_limit))}</strong></div>
              </div>
            </div>

            <div style="display:grid;gap:10px">
              <div class="card-head">
                <h4>${tr("邮箱与 WhatsApp 渠道对接", "Email & WhatsApp Channels")}</h4>
                ${ch.last_webhook_at ? `<span class="badge ok">${esc(ch.last_webhook_at)}</span>` : ""}
              </div>
              <div class="form-grid-2">
                <div><label class="field-lbl">IMAP Host</label><input id="chImap" class="input-inline full-w" value="${esc(ch.email_imap_host || "")}" ${ro} /></div>
                <div><label class="field-lbl">SMTP Host</label><input id="chSmtp" class="input-inline full-w" value="${esc(ch.email_smtp_host || "")}" ${ro} /></div>
                <div><label class="field-lbl">SMTP Port</label><input id="chSmtpPort" type="number" class="input-inline full-w" value="${ch.email_smtp_port || 465}" ${ro} /></div>
                <div><label class="field-lbl">${tr("企业发信邮箱", "Sync Email")}</label><input id="chEmail" class="input-inline full-w" value="${esc(ch.email_account || "")}" ${ro} /></div>
                <div><label class="field-lbl">${tr("SMTP 授权码 / 密码", "SMTP Password")} ${ch.email_smtp_pass_masked ? `<span class="badge neutral">${esc(ch.email_smtp_pass_masked)}</span>` : ""}</label><input id="chSmtpPass" type="password" class="input-inline full-w" value="" placeholder="${ch.has_smtp_pass ? tr("已配置 · 留空保持不变", "Configured · leave blank") : tr("填写后可通过企业邮箱直接发信", "Enter to send via company email")}" ${ro} /></div>
                <div><label class="field-lbl">${tr("WhatsApp 服务地址", "WhatsApp Service URL")}</label><input id="chWaUrl" class="input-inline full-w" value="${esc(ch.whatsapp_base_url || "")}" ${ro} /></div>
                <div><label class="field-lbl">${tr("WhatsApp 实例名", "WhatsApp Instance")}</label><input id="chWaInst" class="input-inline full-w" value="${esc(ch.whatsapp_instance || "")}" ${ro} /></div>
                <div><label class="field-lbl">${tr("WhatsApp 接口密钥", "WhatsApp API Key")} ${ch.whatsapp_api_key_masked ? `<span class="badge neutral">${esc(ch.whatsapp_api_key_masked)}</span>` : ""}</label><input id="chWaKey" type="password" class="input-inline full-w" value="" placeholder="${ch.has_whatsapp_api_key ? tr("已配置 · 留空保持不变", "Configured · leave blank") : tr("填写后可直接发送 WhatsApp 消息", "Enter to enable WhatsApp messaging")}" ${ro} /></div>
                <div style="grid-column:1 / -1"><label class="field-lbl">${tr("消息回调密钥", "Callback Secret")} ${ch.whatsapp_webhook_secret_masked ? `<span class="badge neutral">${esc(ch.whatsapp_webhook_secret_masked)}</span>` : ""}</label><input id="chWaSec" type="password" class="input-inline full-w" value="" placeholder="${ch.has_whatsapp_webhook_secret ? tr("已配置 · 留空保持不变", "Configured · leave blank") : tr("消息回调密钥", "Message callback secret")}" ${ro} /></div>
              </div>
              <div class="sub-hint">${tr("回调地址：", "Callback URL: ")}<code>POST /api/integrations/webhook/whatsapp</code></div>
              ${ctx.role === "ceo" ? `
                <div class="chip-row">
                  <button class="btn primary sm" id="adSaveChannelBtn">${tr("保存渠道配置", "Save Channels")}</button>
                  ${isDemoTenant ? `<button class="btn sm" id="adTestWaWebhookBtn">${icon("send", 13)} ${tr("发送测试消息", "Send Test Message")}</button>` : ""}
                </div>` : ""}
            </div>
          </div>` : ""}

        ${tab === "dict" ? `
          <div class="split-6-6">
            <div><h4>${tr("商品分类", "Categories")}</h4>
              <div class="table-scroll"><table class="data-table"><thead><tr><th>${tr("编码", "Code")}</th><th>${tr("分类", "Category")}</th><th>HS</th><th>${tr("退税率", "Rebate")}</th></tr></thead>
              <tbody>${(ad.product_categories || []).map(c => `<tr><td>${esc(c.code)}</td><td>${esc(tr(c.name_zh, c.name_en))}</td><td>${esc(c.default_hs)}</td><td>${esc(c.rebate_pct)}%</td></tr>`).join("")}</tbody></table></div>
            </div>
            <div><h4>${tr("内部公告", "Notices")}</h4>
              ${(ad.notices || []).map(n => `<div class="callout ${n.level === "important" ? "warn" : "info"}" style="margin-bottom:8px"><strong>${esc(n.date)}</strong> · ${esc(tAuto(n.title))}</div>`).join("")}
            </div>
          </div>` : ""}

        ${tab === "audit" ? `
          <div class="card-head">
            <h4>${tr("逾期巡检", "Overdue Checks")}</h4>
            <div class="chip-row">
              ${ctx.role === "ceo" && ctx.session?.user?.tenant_id === "ten-default" ? `<button class="btn sm" id="adResetDemoBtn">${icon("rotateCcw", 13)} ${tr("重置示例数据", "Reset Sample Data")}</button>` : ""}
              ${ctx.role === "ceo" ? `<button class="btn primary sm" id="adRunScanBtn">${tr("立即扫描", "Run Scan")}</button>` : ""}
            </div>
          </div>
          <div class="grid-3">
            ${(ad.inspection_rules || []).map(r => `<div class="subtle-box"><strong>${esc(tr(r.name_zh, r.name_en))}</strong><div class="sub-hint">${tr("待处理提醒", "Alerts")} <strong>${esc(r.last_hits)}</strong></div></div>`).join("")}
          </div>
          <h4>${tr("操作日志", "Activity Log")}</h4>
          <div class="table-scroll"><table class="data-table"><thead><tr><th>${tr("时间", "Time")}</th><th>${tr("操作人", "Actor")}</th><th>${tr("动作", "Action")}</th><th>${tr("对象", "Target")}</th><th>${tr("详情", "Detail")}</th></tr></thead>
            <tbody>${(ad.audit_logs || []).slice(0, 12).map(l => `<tr><td>${esc(l.time)}</td><td>${esc(l.actor)}</td><td><strong>${esc(l.action)}</strong></td><td>${esc(l.target)}</td><td class="sub-hint">${esc(tAuto(l.detail))}</td></tr>`).join("")}</tbody>
          </table></div>` : ""}
      </div>`;
  }

  return { renderMaster, renderStandalonePlanner, bindStandalonePlanner, cleanupPlanner, renderAdmin };
})();
