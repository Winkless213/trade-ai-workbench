/* TradeFlow 订单列表与规格书清理工具 */
window.DashboardView = (() => {
  let cleanSeq = 0;
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function calcOrderFinancials(order) {
    const f = order.fulfillment || {};
    const wf = order.workflow || { margin_pct: 22, fx_rate: 7.2, port_fee_cny: 3200 };
    const fx = Math.max(1, Number(wf.fx_rate || 7.2));
    const bom = (order.stage2_doc?.extracted_bom || []).filter(b => !b.not_procured);
    const goodsCny = bom.reduce((s, b) => s + Number(b.qty) * Number(b.unit_price_cny), 0);
    const rebatePct = f.service_type === "freight" ? 0 : Number(f.tax_rebate_pct ?? 13);
    const rebateCny = Math.round((goodsCny / 1.13) * (rebatePct / 100));
    const portFee = f.service_type === "freight" ? 0 : Number(wf.port_fee_cny || 3200);
    const netCostCny = Math.max(0, goodsCny + portFee - rebateCny);
    if (order.profit_isolated || wf.margin_pct === null) {
      return { goodsCny, rebateCny, netCostCny, revenueUsd: null, profitUsd: null, margin: null, fx, currency: f.currency || "USD", isolated: true };
    }
    const margin = Math.min(80, Math.max(1, Number(wf.margin_pct || 22)));
    const revenueUsd = f.service_type === "freight"
      ? Math.round((f.freight_lines || []).reduce((s, l) => s + Number(l.client_usd || 0), 0))
      : Math.round(((goodsCny + portFee) / (1 - margin / 100)) / fx);
    const costUsd = f.service_type === "freight"
      ? Math.round((f.freight_lines || []).reduce((s, l) => s + Number(l.cost_usd || 0), 0))
      : Math.round(netCostCny / fx);
    return { goodsCny, rebateCny, netCostCny, revenueUsd, profitUsd: revenueUsd - costUsd, margin, fx, currency: f.currency || "USD", isolated: false };
  }

  function renderOrders(ctx) {
    const { orders, dashState, role, portalInquiries = [], funnel = null, session } = ctx;
    const uid = session?.user?.user_id || "";
    const isProc = window.TF_ROLES?.isProc(role);
    const isSalesMgrOrCeo = window.TF_ROLES?.isSalesApprover(role);
    const isProcMgrOrCeo = window.TF_ROLES?.isProcApprover(role);
    const isMgr = role === "sales_manager" || role === "procurement_manager";
    const bucket = dashState.todoBucket || "all";
    const kw = (dashState.searchKw || "").trim().toLowerCase();
    const getStage = o => o.record_stage || o.fulfillment?.record_stage || ((o.fulfillment?.deposit_status === "paid" || o.fulfillment?.balance_status === "paid") ? "order" : "inquiry");
    const needsMyReview = o => {
      const f = o.fulfillment || {};
      const st = getStage(o);
      if (role === "procurement_manager") return st !== "lost" && f.offer_review_status === "pending_manager";
      if (role === "sales_manager") return (st !== "lost" && f.quote_approval_status === "pending_manager") || (st === "lost" && f.lost_review_status === "pending_manager");
      if (role === "ceo") return (st !== "lost" && (f.offer_review_status === "pending_manager" || f.quote_approval_status === "pending_manager" || f.supplier_prepay_status === "awaiting_ceo_approval")) || (st === "lost" && f.lost_review_status === "pending_manager");
      return false;
    };
    const isMyOwn = o => {
      const ow = o.ownership || {};
      if (isProc) return ow.claimed_by_id === uid;
      return ow.owner_sales_id === uid;
    };
    const myReviews = orders.filter(needsMyReview);
    const myOwnOrders = orders.filter(isMyOwn);
    const myTodo = orders.filter(o => needsMyReview(o) || (getStage(o) !== "lost" && ((o.next_action?.owner_role === role) || ((role === "ceo" || role === "finance") && o.fulfillment?.supplier_prepay_status === "awaiting_ceo_approval"))));
    const inqOrders = orders.filter(o => getStage(o) === "inquiry");
    const formalOrders = orders.filter(o => getStage(o) === "order");
    const lostOrders = orders.filter(o => getStage(o) === "lost");
    const poolCount = orders.filter(o => getStage(o) !== "lost" && o.ownership?.in_public_pool).length;
    const pendingPrepay = orders.filter(o => getStage(o) !== "lost" && o.fulfillment?.supplier_prepay_status === "awaiting_ceo_approval");
    const pendingPrepayIds = new Set(pendingPrepay.map(o => o.case_id));
    const nonPrepayReviews = (role === "ceo" || role === "finance") ? myReviews.filter(o => !pendingPrepayIds.has(o.case_id)) : myReviews;
    const isDemoTenant = session?.user?.tenant_id === "ten-default";
    const openInquiries = (portalInquiries || []).filter(i => i.status !== "converted");
    const toUsd = (amt, cur) => Math.round((amt || 0) * (cur === "EUR" ? 1.09 : cur === "CNY" ? 1 / 7.2 : 1));
    const confirmedUsd = isProc ? 0 : (funnel && funnel.confirmed_order_usd != null
      ? Math.round(Number(funnel.confirmed_order_usd))
      : formalOrders.reduce((s, o) => { const f0 = calcOrderFinancials(o); return s + toUsd(f0.revenueUsd, f0.currency); }, 0));
    const confirmedProfit = isProc ? 0 : formalOrders.reduce((s, o) => { const f0 = calcOrderFinancials(o); return s + toUsd(f0.profitUsd, f0.currency); }, 0);
    const pipelineUsd = isProc ? 0 : (funnel && funnel.pipeline_inquiry_usd != null
      ? Math.round(Number(funnel.pipeline_inquiry_usd))
      : inqOrders.reduce((s, o) => { const f0 = calcOrderFinancials(o); return s + toUsd(f0.revenueUsd, f0.currency); }, 0));
    const curBreakdown = (() => {
      const m = funnel?.confirmed_by_currency;
      if (!m || Object.keys(m).length <= 1) return "";
      const sym = { USD: "$", EUR: "€", CNY: "¥" };
      return Object.entries(m).map(([k, v]) => `${sym[k] || `${k} `}${Math.round(Number(v)).toLocaleString()}`).join(" + ");
    })();
    const convRate = funnel ? funnel.conversion_rate_pct : (orders.length ? Math.round((formalOrders.length / orders.length) * 1000) / 10 : 0);

    const filtered = orders.filter(o => {
      const st = getStage(o);
      if (bucket === "review" && !needsMyReview(o)) return false;
      if (bucket === "own" && !isMyOwn(o)) return false;
      if (bucket === "inquiry" && st !== "inquiry") return false;
      if (bucket === "order" && st !== "order") return false;
      if (bucket === "lost" && st !== "lost") return false;
      if (bucket === "mine" && !(needsMyReview(o) || (st !== "lost" && (o.next_action?.owner_role === role || ((role === "ceo" || role === "finance") && o.fulfillment?.supplier_prepay_status === "awaiting_ceo_approval"))))) return false;
      if (bucket === "pool" && (st === "lost" || !o.ownership?.in_public_pool)) return false;
      if (bucket === "freight" && o.fulfillment?.service_type !== "freight") return false;
      if (bucket === "done" && o.fulfillment?.shipment_status !== "Released") return false;
      if (!kw) return true;
      return `${o.title} ${o.case_id} ${o.stage3_qc?.customer_name || ""} ${o.stage1_sourcing?.destination_port || ""}`.toLowerCase().includes(kw);
    });

    const stageBadge = st => st === "order"
      ? `<span class="badge ok">${tr("正式单", "Order")}</span>`
      : (st === "lost" ? `<span class="badge neutral">${tr("已丢单", "Lost")}</span>` : `<span class="badge info">${tr("询盘", "Inquiry")}</span>`);

    const pageHeadKey = bucket === "review" ? "review" : (isProc && bucket === "pool" ? "pool" : "orders");
    const pageHeadTitle = pageHeadKey === "orders"
      ? tr("业务总览", "Overview")
      : (ctx.getNavLabel ? ctx.getNavLabel(pageHeadKey) : t("navOrders"));

    return `
      <div class="page-head">
        <h1>${esc(pageHeadTitle)}</h1>
        ${!isProc && role !== "finance" ? `<button class="btn primary mobile-only-cta" id="dashNewOrderBtn">${icon("plus", 15)} ${t("newOrder")}</button>` : ""}
      </div>

      ${isDemoTenant && !dashState.hideDemoTour ? `
        <section class="demo-tour-bar" id="demoTourBar">
          <div class="demo-tour-left">
            <span class="demo-tour-title">${icon("sparkles", 14)} ${tr("快速体验", "Quick Tour")}</span>
            <span class="badge ${isProc ? "warn" : "info"}">${isProc ? tr("采购视角", "Procurement") : tr("总经理视角", "Executive")}</span>
          </div>
          <div class="demo-tour-steps">
            <button type="button" class="demo-tour-step" data-tour-act="rfq"><span class="demo-tour-num">01</span><span>${tr("试询盘拆单", "RFQ Parser")}</span></button>
            <button type="button" class="demo-tour-step" data-tour-act="copilot"><span class="demo-tour-num">02</span><span>${tr("问 AI 助手", "AI Assistant")}</span></button>
            <button type="button" class="demo-tour-step ${isProc ? "active-role" : ""}" data-tour-act="${isProc ? "switch_ceo" : "switch_proc"}"><span class="demo-tour-num">03</span><span>${isProc ? tr("切回总经理", "Back to CEO") : tr("切采购测议价", "Buyer & Bidding")}</span></button>
            <button type="button" class="demo-tour-step" data-tour-act="audit_pdf"><span class="demo-tour-num">04</span><span>${tr("测提单与排柜", "B/L & 3D Load")}</span></button>
          </div>
          <button type="button" class="btn sm ghost demo-tour-close" data-tour-act="dismiss" title="${tr("收起", "Dismiss")}">✕</button>
        </section>` : ""}

      ${(isSalesMgrOrCeo || isProcMgrOrCeo) && nonPrepayReviews.length ? `
        <div class="callout warn" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
          <span>${icon("userCheck", 14)} <strong>${tr(`待我审核 (${nonPrepayReviews.length})`, `Pending Review (${nonPrepayReviews.length})`)}</strong>${tr("：", ": ")}${nonPrepayReviews.slice(0, 3).map(o => `${o.case_id} (${tr(o.next_action?.zh || "待审核", o.next_action?.en || "Review")})`).join(" · ")}</span>
          <button class="btn primary sm" data-open-order="${esc(nonPrepayReviews[0].case_id)}" data-open-tab="1">${icon("arrowRight", 13)} ${tr("去审核", "Review")}</button>
        </div>` : ""}

      ${(role === "ceo" || role === "finance") && pendingPrepay.length ? `
        <div class="callout warn" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
          <span>${icon("alert", 14)} <strong>${tr(`待批预付款 (${pendingPrepay.length})`, `Pending Prepay (${pendingPrepay.length})`)}</strong>${tr("：", ": ")}${pendingPrepay.map(o => `${o.case_id} ¥${Number(o.fulfillment.supplier_prepay_cny).toLocaleString()}`).join(" · ")}</span>
          <button class="btn primary sm" data-quick-disburse="${esc(pendingPrepay[0].case_id)}">${icon("check", 14)} ${tr("批准放款", "Approve")}</button>
        </div>` : ""}

      ${(role === "ceo" || window.TF_ROLES?.isSales(role)) && openInquiries.length ? `
        <div class="panel-card" style="border-color:var(--primary-border)">
          <div class="card-head">
            <h3 style="display:inline-flex;align-items:center;gap:6px">${icon("globe", 15)} ${tr(`买方门户新询盘 (${openInquiries.length})`, `Buyer Portal Inquiries (${openInquiries.length})`)}</h3>
          </div>
          <div style="display:grid;gap:7px">
            ${openInquiries.slice(0, 5).map(inq => `
              <div class="subtle-box" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;font-size:12.5px">
                <div>
                  <strong>${esc(inq.buyer)}</strong> · ${esc(inq.product)} <span class="badge info">${esc(inq.qty)}</span>
                  <div class="sub-hint">${tr("关联原单", "Ref")}: ${esc(inq.ref_order)} · ${esc(inq.destination_port || "")} · ${esc(inq.ts || "")}</div>
                </div>
                <div class="chip-row">
                  <button type="button" class="btn primary sm" data-convert-inq="${esc(inq.id)}">${icon("plus", 13)} ${tr("转为询盘", "Convert to Inquiry")}</button>
                  <button type="button" class="btn sm ghost" data-dismiss-inq="${esc(inq.id)}">${tr("忽略", "Dismiss")}</button>
                </div>
              </div>`).join("")}
          </div>
        </div>` : ""}

      <div class="kpi-grid">
        ${isProc ? `
          <div class="kpi-card clickable" data-bucket="${role === "procurement_manager" ? "review" : "mine"}">
            <div class="kpi-label"><span>${role === "procurement_manager" ? tr("待我审定回盘", "Pending Offer Reviews") : tr("待我处理", "Action Needed")}</span>${icon("userCheck", 15)}</div>
            <div class="kpi-num" style="${role === "procurement_manager" && myReviews.length ? "color:var(--warn)" : ""}">${role === "procurement_manager" ? myReviews.length : myTodo.length}</div>
          </div>
          <div class="kpi-card clickable" data-bucket="pool">
            <div class="kpi-label"><span>${tr("待认领询盘", "Unclaimed Inquiries")}</span>${icon("orders", 15)}</div>
            <div class="kpi-num">${poolCount}</div>
          </div>
          <div class="kpi-card clickable" data-bucket="order">
            <div class="kpi-label"><span>${tr("已转正式订单", "Confirmed Orders")}</span>${icon("wallet", 15)}</div>
            <div class="kpi-num">${formalOrders.length} <span class="sub-hint" style="font-size:12px">· ¥${formalOrders.reduce((s, o) => s + calcOrderFinancials(o).goodsCny, 0).toLocaleString()}</span></div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label"><span>${tr("已完箱入仓", "Packed")}</span>${icon("ship", 15)}</div>
            <div class="kpi-num" style="color:var(--ok)">${orders.filter(o => o.fulfillment?.production_stage === "packed").length}</div>
          </div>` : `
          <div class="kpi-card clickable" data-bucket="order">
            <div class="kpi-label"><span>${tr("已确认合同额 (USD)", "Confirmed (USD Eq.)")}</span>${icon("wallet", 15)}</div>
            <div class="kpi-num">\$${confirmedUsd.toLocaleString()}</div>
            <div class="kpi-foot">${curBreakdown ? `${curBreakdown} · ` : ""}${formalOrders.length} ${tr("笔正式单 · 净利", "orders · Profit")} <strong style="color:var(--ok)">+\$${confirmedProfit.toLocaleString()}</strong></div>
          </div>
          <div class="kpi-card clickable" data-bucket="inquiry">
            <div class="kpi-label"><span>${tr("在跟询盘池", "Active Inquiries")}</span>${icon("orders", 15)}</div>
            <div class="kpi-num">${inqOrders.length}</div>
            <div class="kpi-foot">${pipelineUsd > 0 ? `${tr("潜在商机约", "Pipeline")} \$${pipelineUsd.toLocaleString()}` : tr("待采购寻源核价", "Awaiting factory quote")}</div>
          </div>
          <div class="kpi-card clickable" data-bucket="all">
            <div class="kpi-label"><span>${tr("询盘转化率", "Conversion Rate")}</span>${icon("sparkles", 15)}</div>
            <div class="kpi-num" style="color:var(--primary)">${convRate}%</div>
            <div class="kpi-foot">${tr("成交", "Won")} ${formalOrders.length} / ${tr("总计", "Total")} ${orders.length}${lostOrders.length ? ` · ${tr("丢单", "Lost")} ${lostOrders.length}` : ""}</div>
          </div>
          <div class="kpi-card clickable" data-bucket="${isSalesMgrOrCeo ? "review" : "mine"}">
            <div class="kpi-label"><span>${isSalesMgrOrCeo ? tr("待我审核", "Pending Review") : tr("待我处理", "Action Needed")}</span>${icon("userCheck", 15)}</div>
            <div class="kpi-num" style="${isSalesMgrOrCeo && myReviews.length ? "color:var(--warn)" : ""}">${isSalesMgrOrCeo ? myReviews.length : myTodo.length}</div>
          </div>`}
      </div>

      ${isSalesMgrOrCeo && funnel && (funnel.by_sales || []).length ? `
        <div class="panel-card">
          <div class="card-head">
            <h3>${tr("商机转化统计", "Conversion Funnel")}</h3>
            <div class="chip-row">
              <span class="badge info">${tr("询盘跟进", "Inquiry")} ${funnel.inquiry_count}</span>
              <span class="badge ok">${tr("正式成交", "Won")} ${funnel.order_count}</span>
              <span class="badge neutral">${tr("已丢单", "Lost")} ${funnel.lost_count}</span>
            </div>
          </div>
          <div class="split-7-5">
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr><th>${tr("业务员", "Sales Rep")}</th><th>${tr("成交 / 总询盘", "Won / Total")}</th><th>${tr("转化率", "Conv. Rate")}</th><th>${tr("正式成交额", "Confirmed")}</th></tr></thead>
                <tbody>
                  ${funnel.by_sales.map(rep => `
                    <tr>
                      <td><strong>${esc(rep.sales_name)}</strong></td>
                      <td>${rep.orders} / ${rep.total}${rep.lost ? ` <span class="sub-hint">(${tr("丢", "lost")} ${rep.lost})</span>` : ""}</td>
                      <td>
                        <div class="score-bar-wrap">
                          <div class="score-track"><div class="score-fill ${rep.conversion_rate_pct >= 50 ? "ok" : ""}" style="width:${Math.min(100, Math.round(rep.conversion_rate_pct))}%"></div></div>
                          <strong>${rep.conversion_rate_pct}%</strong>
                        </div>
                      </td>
                      <td><strong>\$${Number(rep.confirmed_usd || 0).toLocaleString()}</strong></td>
                    </tr>`).join("")}
                </tbody>
              </table>
            </div>
            <div class="subtle-box" style="display:grid;gap:8px;align-content:start">
              <strong style="font-size:12.5px">${tr("丢单原因分布", "Lost Reasons")}</strong>
              ${(funnel.lost_reasons || []).length ? funnel.lost_reasons.map(lr => `
                <div style="display:flex;justify-content:space-between;align-items:center;font-size:12.5px">
                  <span>${esc(lr.reason)}</span>
                  <span class="badge warn">${lr.count} ${tr("单", "")}</span>
                </div>`).join("") : `<div class="sub-hint">${tr("暂无丢单", "No lost inquiries")}</div>`}
            </div>
          </div>
        </div>` : ""}

      <div class="panel-card">
        <div class="card-head">
          <div class="chip-row" id="bucketBar">
            ${[
              ["all", isMgr ? tr("全组全部", "All Team") : tr("全部", "All")],
              ...(isMgr ? [["own", tr(`本人负责 ${myOwnOrders.length}`, `My Orders ${myOwnOrders.length}`)]] : []),
              ...((isSalesMgrOrCeo || isProcMgrOrCeo) ? [["review", tr(`待我审核 ${myReviews.length}`, `Review ${myReviews.length}`)]] : []),
              ["inquiry", tr(`询盘跟进 ${inqOrders.length}`, `Inquiries ${inqOrders.length}`)],
              ["order", tr(`正式订单 ${formalOrders.length}`, `Orders ${formalOrders.length}`)],
              ["mine", tr(`待办 ${myTodo.length}`, `Todo ${myTodo.length}`)],
              ["pool", tr(`待认领 ${poolCount}`, `Unclaimed ${poolCount}`)],
              ["freight", tr("货代单", "Freight")],
              ...(lostOrders.length ? [["lost", tr(`已丢单 ${lostOrders.length}`, `Lost ${lostOrders.length}`)]] : []),
              ["done", tr("已完结", "Done")],
            ].map(([k, lbl]) => `<button class="preset-chip ${bucket === k ? "active" : ""}" data-bk="${k}">${esc(lbl)}</button>`).join("")}
          </div>
          <input type="text" class="input-inline search-field" id="orderSearchInput" value="${esc(dashState.searchKw || "")}" placeholder="${tr("搜索询盘、订单或目的港…", "Search inquiries or orders…")}" />
        </div>

        <div style="overflow-x:auto">
          <table class="data-table">
            <thead>
              <tr>
                <th>${tr("询盘 / 订单", "Inquiry / Order")}</th>
                <th>${tr("目的港", "Destination")}</th>
                <th>${tr("货量与进度", "Cargo & Status")}</th>
                <th>${isProc ? tr("采购成本", "Cost") : tr("金额 / 净利", "Amount")}</th>
                <th>${tr("当前节点", "Next Step")}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              ${filtered.length ? filtered.map(o => {
                const st = getStage(o);
                const f = o.fulfillment || {};
                const ow = o.ownership || {};
                const fin = calcOrderFinancials(o);
                const na = o.next_action || { zh: "跟进", en: "Follow up", tab: "1", owner_role: "sales" };
                const isFreight = f.service_type === "freight";
                const needMine = needsMyReview(o) || na.owner_role === role;
                return `<tr style="${st === "lost" ? "opacity:0.68" : ""}">
                  <td>
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                      ${stageBadge(st)}
                      <span style="font-weight:600;cursor:pointer;color:var(--ink)" data-open-order="${esc(o.case_id)}" data-open-tab="1">${esc(window.tOrderTitle(o))}</span>
                    </div>
                    <div class="sub-hint">${isFreight ? `${tr("货代", "Freight")} · ` : ""}${esc(ow.owner_sales_name || "")}${ow.in_public_pool ? ` · <span style="color:var(--warn)">${tr("待认领", "Unclaimed")}</span>` : ` · ${esc(tAuto(ow.claimed_by_name || ""))}`}</div>
                  </td>
                  <td><div>${esc(window.tPort(o.stage1_sourcing?.destination_port || o.destination || ""))}</div><div class="sub-hint">${esc(tAuto(f.incoterm || "FOB"))}</div></td>
                  <td><div>${o.stage4_pack?.total_cartons_placed ?? 0} ${tr("箱", "ctns")} · ${esc(o.stage4_pack?.container_type || "40GP")}</div><div class="sub-hint">${st === "inquiry" ? (ow.in_public_pool ? tr("询盘阶段 · 待认领", "Inquiry · Unclaimed") : tr("询盘阶段 · 采购核价中", "Inquiry · Quoting")) : (st === "lost" ? tr("已归档 · 未成交", "Archived · Closed lost") : `${esc(tProdStage(f.production_stage || "placed"))} · ${esc(tShipStage(f.shipment_status || "Pending"))}`)}</div></td>
                  <td>${(!isFreight && fin.goodsCny <= 0) ? `<span class="badge warn">${tr("待采购报价", "Pending Quote")}</span>` : (fin.isolated ? `<strong>¥${fin.goodsCny.toLocaleString()}</strong>` : `<strong>${fin.currency} ${fin.revenueUsd.toLocaleString()}</strong><div style="font-size:11.5px;color:${st === "order" ? "var(--ok)" : "var(--muted)"}">${st === "order" ? `+${fin.currency} ${fin.profitUsd.toLocaleString()}` : tr("商机报价（未成交）", "Quoted (Inquiry)")}</div>`)}</td>
                  <td><span class="badge ${needMine ? "warn" : (st === "lost" ? "neutral" : "neutral")}">${esc(tr(na.zh, na.en))}</span></td>
                  <td>
                    <div class="chip-row" style="justify-content:flex-end;flex-wrap:nowrap">
                      ${isProc && st !== "lost" && ow.in_public_pool ? `<button class="btn success sm" data-claim-order="${esc(o.case_id)}">${tr("认领", "Claim")}</button>` : ""}
                      <button class="btn primary sm" data-open-order="${esc(o.case_id)}" data-open-tab="${esc(na.tab || "1")}">${tr("打开", "Open")}</button>
                      ${!fin.isolated && o.tracking_token ? `<button class="btn sm" data-track-token="${esc(o.tracking_token)}">${tr("查单", "Track")}</button>` : ""}
                      ${!fin.isolated ? `<button class="btn sm" data-pi-order="${esc(o.case_id)}">PI</button>` : ""}
                      ${o.workflow?.is_user_created && !isProc ? `<button class="btn danger sm" data-del-order="${esc(o.case_id)}">${icon("trash", 13)}</button>` : ""}
                    </div>
                  </td>
                </tr>`;
              }).join("") : (!orders.length && !kw && bucket === "all" ? `<tr><td colspan="6" style="padding:26px">
                <div class="subtle-box" style="display:grid;gap:12px;max-width:660px;margin:0 auto;text-align:left">
                  <strong style="font-size:14.5px;color:var(--ink)">${tr("快速开始", "Quick Start")}</strong>
                  <div class="chip-row">
                    ${!isProc && role !== "finance" ? `<button type="button" class="btn primary sm" id="emptyNewOrderBtn">${icon("plus", 14)} ${tr("1. 发起第一笔询盘", "1. Create First Inquiry")}</button>` : ""}
                    <button type="button" class="btn sm" id="emptyGoPlannerBtn">${icon("cube", 14)} ${tr("2. 试算 3D 装柜", "2. Try 3D Container Planner")}</button>
                    ${role === "ceo" ? `<button type="button" class="btn sm" id="emptyGoAdminBtn">${icon("users", 14)} ${tr("3. 配置抬头与邀请成员", "3. Company Setup & Invites")}</button>` : ""}
                  </div>
                </div>
              </td></tr>` : `<tr><td colspan="6" style="text-align:center;padding:28px" class="sub-hint">${tr("暂无记录", "No records")}</td></tr>`)}
            </tbody>
          </table>
        </div>
      </div>`;
  }

  function renderCleaner(ctx) {
    const { dashState, liveBackend } = ctx;
    const res = dashState.standaloneCleanDoc;
    return `
      <div class="page-head"><h1>${t("navDebrand")}</h1></div>
      <div class="panel-card">
        <label class="upload-zone" for="quickPdfFile">
          <div style="display:flex;align-items:center;gap:10px">
            ${icon("upload", 18)}
            <strong id="quickPdfName">${tr("选择工厂原版 PDF 目录", "Choose supplier PDF catalog")}</strong>
          </div>
          <span class="sub-hint">PDF</span>
        </label>
        <input type="file" id="quickPdfFile" accept="application/pdf,.pdf" hidden ${liveBackend ? "" : "disabled"} />
        <div style="display:flex;gap:10px;flex-wrap:wrap">
          <input type="text" id="quickBrandTokens" class="input-inline" placeholder="${tr("需清除的厂名或品牌词（逗号分隔）", "Supplier / brand names (comma-separated)")}" style="flex:1;min-width:220px" />
          <button class="btn primary" id="quickRunCleanBtn" ${liveBackend ? "" : "disabled"}>${tr("开始清理", "Clean PDF")}</button>
          ${ctx.session?.user?.tenant_id === "ten-default" ? `<button class="btn" id="quickSampleCleanBtn" type="button">${tr("载入示例工厂目录对比", "Load Sample Factory PDF")}</button>` : ""}
          ${res ? (res.sample_download_url ? `<a class="btn success" style="text-decoration:none;color:#fff" href="${esc(res.sample_download_url)}" download>${tr("下载客户版 PDF", "Download Clean PDF")}</a>` : `<button class="btn success" id="quickDlPdfBtn">${tr("下载 PDF", "Download")}</button>`) : ""}
        </div>
        ${res ? `<div class="split-6-6"><div class="doc-pane"><strong>${tr("原件", "Original")} (${res.original_pages})</strong><div>${res.before_preview_images.map(s => `<img src="${esc(s)}" style="max-width:100%;border-radius:6px" />`).join("")}</div></div><div class="doc-pane"><strong>${tr("客户版", "Cleaned")} (${res.output_pages})</strong><div>${res.after_preview_images.map(s => `<img src="${esc(s)}" style="max-width:100%;border-radius:6px" />`).join("")}</div></div></div>` : ""}
      </div>`;
  }

  function bindOrders(ctx) {
    const { dashState, rerender, openNewOrderModal, openOrder, openPiModal, removeOrder, doOrderAction } = ctx;
    document.getElementById("dashNewOrderBtn")?.addEventListener("click", openNewOrderModal);
    document.querySelectorAll("[data-tour-act]").forEach(el => el.addEventListener("click", () => ctx.onTourAction?.(el.dataset.tourAct)));
    document.getElementById("emptyNewOrderBtn")?.addEventListener("click", openNewOrderModal);
    document.getElementById("emptyGoPlannerBtn")?.addEventListener("click", () => ctx.goNav?.("planner"));
    document.getElementById("emptyGoAdminBtn")?.addEventListener("click", () => ctx.goNav?.("admin"));
    document.querySelectorAll("[data-bucket], #bucketBar .preset-chip").forEach(el => {
      el.addEventListener("click", () => { dashState.todoBucket = el.dataset.bucket || el.dataset.bk; rerender(); });
    });
    document.querySelectorAll("[data-quick-disburse]").forEach(b => b.addEventListener("click", () => doOrderAction(b.dataset.quickDisburse, "disburse_prepay", {})));
    document.querySelectorAll("[data-convert-inq]").forEach(b => b.addEventListener("click", () => ctx.convertPortalInquiry?.(b.dataset.convertInq)));
    document.querySelectorAll("[data-dismiss-inq]").forEach(b => b.addEventListener("click", () => ctx.dismissPortalInquiry?.(b.dataset.dismissInq)));
    const sInp = document.getElementById("orderSearchInput");
    sInp?.addEventListener("input", e => {
      dashState.searchKw = e.target.value; rerender();
      const nx = document.getElementById("orderSearchInput");
      if (nx) { nx.focus(); nx.setSelectionRange(nx.value.length, nx.value.length); }
    });
    document.querySelectorAll("[data-open-order]").forEach(el => el.addEventListener("click", () => openOrder(el.dataset.openOrder, Number(el.dataset.openTab || 1))));
    document.querySelectorAll("[data-claim-order]").forEach(el => el.addEventListener("click", () => doOrderAction(el.dataset.claimOrder, "claim_order", {})));
    document.querySelectorAll("[data-track-token]").forEach(el => el.addEventListener("click", () => ctx.openTrackPreview(el.dataset.trackToken)));
    document.querySelectorAll("[data-pi-order]").forEach(el => el.addEventListener("click", () => openPiModal(el.dataset.piOrder, "PI")));
    document.querySelectorAll("[data-del-order]").forEach(el => el.addEventListener("click", () => removeOrder(el.dataset.delOrder)));
  }

  function bindCleaner(ctx) {
    const { dashState, rerender, toast } = ctx;
    const fInp = document.getElementById("quickPdfFile");
    fInp?.addEventListener("change", () => { if (fInp.files[0]) document.getElementById("quickPdfName").textContent = fInp.files[0].name; });
    const runBtn = document.getElementById("quickRunCleanBtn");
    runBtn?.addEventListener("click", () => {
      const f = fInp?.files[0];
      if (!f) return toast(tr("请先选择 PDF 文件", "Select a PDF file first"));
      const toks = (document.getElementById("quickBrandTokens").value || "").split(",").map(s => s.trim()).filter(Boolean);
      const mySeq = ++cleanSeq; runBtn.disabled = true;
      const reader = new FileReader();
      reader.onload = async () => {
        const r = await fetch("/api/debrand/upload", { method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ filename: f.name, pdf_base64: String(reader.result), brand_tokens: toks, auto_drop: true }) });
        if (mySeq !== cleanSeq) return;
        const d = await r.json(); runBtn.disabled = false;
        if (!r.ok) return toast(d.detail || "Failed");
        dashState.standaloneCleanDoc = d; toast(tr("清理完成", "Done")); rerender();
      };
      reader.readAsDataURL(f);
    });
    document.getElementById("quickSampleCleanBtn")?.addEventListener("click", () => {
      dashState.standaloneCleanDoc = {
        source_pdf_name: "Valve_Factory_Catalog_DE.pdf",
        original_pages: 4,
        output_pages: 3,
        before_preview_images: [
          "assets/previews/valve-de-2026/before_p01.png",
          "assets/previews/valve-de-2026/before_p02.png",
          "assets/previews/valve-de-2026/before_p03.png",
          "assets/previews/valve-de-2026/before_p04.png",
        ],
        after_preview_images: [
          "assets/previews/valve-de-2026/after_p01.png",
          "assets/previews/valve-de-2026/after_p02.png",
          "assets/previews/valve-de-2026/after_p03.png",
        ],
        sample_download_url: "assets/docs/valve-de-2026/Customer_Datasheet_valve-de-2026.pdf",
      };
      toast(tr("已载入工业球阀 4 页工厂原件 → 3 页客户版对比", "Loaded sample 4-page raw PDF vs 3-page cleaned PDF"));
      rerender();
    });
    document.getElementById("quickDlPdfBtn")?.addEventListener("click", () => window.Deliverables.downloadBase64Pdf(dashState.standaloneCleanDoc.clean_pdf_base64, `Customer_${dashState.standaloneCleanDoc.source_pdf_name}`));
  }

  return { calcOrderFinancials, renderOrders, bindOrders, renderCleaner, bindCleaner };
})();
