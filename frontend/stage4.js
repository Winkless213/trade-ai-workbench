/* 环节 5：20GP/40GP/40HQ 智能比柜卡片、三维排柜视口、海运 5 节点与防钱货两空放单硬门禁 */
window.Stage4View = (() => {
  let packSeq = 0;
  let cleanupListeners = null;
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const SHIP_NODES = ["Pending", "Booked", "Loaded", "InTransit", "Released"];

  function translateIssues(issues) {
    if (!issues || !issues.length) return [{ level: "ok", text: tr("装载检查通过 · 无超重与碰撞", "Safety checks passed · No collisions or overload") }];
    return issues.map(i => ({ level: i.severity === "error" ? "bad" : "warn", text: tAuto(i.message) }));
  }

  function render(ctx) {
    const { currentOrder: c, uiState, liveBackend } = ctx;
    const p = uiState.overridePack || c.stage4_pack;
    const f = c.fulfillment || {};
    const fin = window.DashboardView.calcOrderFinancials(c);
    const ps = uiState.packView;
    const maxH = Math.round(p.container_dims_cm.H);
    const curZ = Math.min(maxH, Math.round(ps.maxZ || maxH));
    const adviceList = translateIssues(p.issues);
    const opts = uiState.containerOpts || [];
    const curShip = f.shipment_status || "Pending";
    const shipIdx = SHIP_NODES.indexOf(curShip);

    const skuMap = new Map();
    (p.placed_items || []).forEach(b => {
      const prev = skuMap.get(b.sku_model) || { color: b.color, count: 0 };
      prev.count += 1; skuMap.set(b.sku_model, prev);
    });
    const maxSeg = Math.max(1, ...(p.weight_segments || []).map(s => s.weight_kg));

    return `
      ${opts.length ? `
      <div class="grid-3">
        ${opts.map(o => `<div class="kpi-card clickable" data-pick-ctype="${esc(o.container_type)}" style="${p.container_type === o.container_type ? "border-color:var(--primary)" : ""}">
          <div class="kpi-label"><strong>${esc(o.container_type)}</strong>${o.recommended ? `<span class="badge ok">${tr("推荐", "Best")}</span>` : `<span class="badge ${o.fits_all ? "info" : "bad"}">${o.fits_all ? tr("可装下", "Fits") : `${tr("超 ", "Over ")}${o.unfitted_cartons}`}</span>`}</div>
          <div class="kpi-num">${o.volume_pct}% <span style="font-size:13px;font-weight:500;color:var(--muted)">${o.placed_cartons}/${o.total_cartons} ${tr("箱", "ctns")} · ${o.weight_kg} kg</span></div>
        </div>`).join("")}
      </div>` : ""}

      <div class="split-8-4">
        <div class="panel-card" style="padding:14px">
          <div class="card-head">
            <div>
              <h3>${tr("三维排柜", "3D Loading")} · ${esc(p.container_type)}</h3>
              <div class="sub-hint">${p.total_cartons_placed}/${p.total_cartons_requested} ${tr("箱", "ctns")} · ${p.volume_utilization_pct}% · ${p.total_weight_kg} kg</div>
            </div>
            <div class="chip-row">
              <button class="btn sm" id="exportCsvBtn">CSV</button>
            </div>
          </div>

          <div class="viewport-box">
            <div class="vp-hud-top">
              <div class="chip-row">
                ${[["iso", tr("立体", "3D")], ["side", tr("侧视", "Side")], ["top", tr("俯视", "Top")], ["door", tr("柜门", "Door")]].map(([k, l]) => `<button class="btn sm" data-cam="${k}" style="background:rgba(15,23,42,0.85);color:#f8fafc;border-color:#334155">${l}</button>`).join("")}
              </div>
              <div class="chip-row">
                <button class="preset-chip ${!ps.highlightSku ? "active" : ""}" data-sku="" style="background:rgba(15,23,42,0.85);color:#fff;border-color:#475569">${tr("全部", "All")} (${p.total_cartons_placed})</button>
                ${Array.from(skuMap.entries()).map(([sku, info]) => `<button class="preset-chip ${ps.highlightSku === sku ? "active" : ""}" data-sku="${esc(sku)}" style="background:rgba(15,23,42,0.85);color:#e2e8f0;border-color:#475569"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${esc(info.color)};margin-right:4px"></span>${esc(sku)} (${info.count})</button>`).join("")}
              </div>
            </div>
            <canvas id="packCanvas"></canvas>
            <div class="vp-tooltip" id="vpTooltip">${tr("拖拽旋转 · 滚轮缩放 · 悬停查看箱重", "Drag to orbit · Scroll to zoom · Hover box")}</div>
          </div>

          <div class="axle-grid-6">
            ${(p.weight_segments || []).map(s => `<div class="subtle-box" style="padding:6px 8px;font-size:11.5px"><div class="sub-hint">${tr(`第${s.segment}段`, `Seg ${s.segment}`)}</div><strong>${s.weight_kg} kg</strong><div class="score-track" style="margin-top:4px"><div class="score-fill" style="width:${Math.min(100, Math.round((s.weight_kg / maxSeg) * 100))}%"></div></div></div>`).join("")}
          </div>
        </div>

        <div style="display:grid;gap:14px">
          <div class="panel-card">
            <div class="card-head">
              <h3>${tr("海运出运", "Shipment")}</h3>
              <button type="button" class="btn sm" id="s5ToggleBlAiBtn">${icon("sparkles", 13)} ${uiState.showBlCheck ? tr("收起", "Hide") : tr("AI 对单", "B/L Check")}</button>
            </div>
            ${uiState.showBlCheck ? `
              <div class="subtle-box" style="display:grid;gap:7px;border-color:var(--primary-border)">
                ${ctx.session?.user?.tenant_id === "ten-default" ? `<div style="display:flex;justify-content:flex-end"><button type="button" class="preset-chip" id="s5SampleBlBtn">${tr("示例提单", "Sample B/L")}</button></div>` : ""}
                <textarea id="s5RawBlInp" class="input-inline full-w" rows="3" style="font-size:12px;resize:vertical" placeholder="${tr("粘贴货代订舱单或提单草稿…", "Paste S/O or B/L draft…")}">${esc(uiState.rawBlText || "")}</textarea>
                <div style="display:flex;justify-content:flex-end">
                  <button type="button" class="btn primary sm" id="s5RunBlCheckBtn" ${uiState.blCheckBusy ? "disabled" : ""}>${uiState.blCheckBusy ? tr("对单中…", "Checking…") : tr("提取并对单", "Verify B/L")}</button>
                </div>
                ${uiState.blCheckResult ? (() => {
                  const br = uiState.blCheckResult;
                  return `
                  <div class="callout ${br.risk_level}" style="font-size:12.2px"><strong>${esc(br.headline)}</strong></div>
                  <div style="display:grid;gap:4px">
                    ${(br.checks || []).map(ch => `
                      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;font-size:11.8px;padding:4px 0;border-bottom:1px solid var(--border)">
                        <div><strong>${esc(ch.label)}</strong><div class="sub-hint">${esc(ch.detail)}</div></div>
                        <span class="badge ${ch.status}">${ch.status.toUpperCase()}</span>
                      </div>`).join("")}
                  </div>
                  ${br.container_advice ? `<div class="sub-hint" style="font-size:11.8px">${esc(br.container_advice)}</div>` : ""}`;
                })() : ""}
              </div>` : ""}
            ${fin.isolated && f.balance_status === "paid" ? `<div class="callout ok">${tr("财务已核销尾款 · 准予放单", "Balance Cleared · Release Ready")}</div>` : ""}
            <div class="step-track">
              ${SHIP_NODES.map((st, idx) => `<button class="step-pill ${idx < shipIdx ? "done" : (idx === shipIdx ? "current" : "")}" data-ship-step="${st}">${esc(tShipStage(st))}</button>`).join("")}
            </div>
            <div class="form-grid-2">
              <div class="span-2"><label class="field-lbl">${tr("船名航次", "Vessel / Voyage")}</label><input id="shVessel" class="input-inline full-w" value="${esc(uiState.draftShipFields?.vessel_voyage ?? f.vessel_voyage ?? "")}" placeholder="COSCO HAMBURG / V.109W" /></div>
              <div><label class="field-lbl">ETD</label><input id="shEtd" class="input-inline full-w" value="${esc(uiState.draftShipFields?.etd ?? f.etd ?? "")}" placeholder="2026-12-18" /></div>
              <div><label class="field-lbl">${tr("提单号", "B/L No.")}</label><input id="shBl" class="input-inline full-w" value="${esc(uiState.draftShipFields?.bl_no ?? f.bl_no ?? "")}" placeholder="COSU689201440" /></div>
              <div class="span-2"><label class="field-lbl">${tr("箱号 / 封号", "Container / Seal")}</label><input id="shCntr" class="input-inline full-w" value="${esc(uiState.draftShipFields?.container_no ?? f.container_no ?? "")}" placeholder="CSNU4091280 / SL90218" /></div>
            </div>
            <button class="btn primary sm" id="nextShipBtn">${tr("推进出运", "Advance Shipment")}</button>
          </div>

          <div class="panel-card">
            <h3>${tr("分层与检查", "Slice & Checks")}</h3>
            <label class="field-lbl">${tr("高度剖切", "Height")} <strong id="layerValTxt">${curZ} / ${maxH} cm</strong>
              <input type="range" id="packLayer" min="25" max="${maxH}" value="${curZ}" style="width:100%;margin-top:4px" />
            </label>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px">
              <select class="select-inline" id="packCtype">${["20GP", "40GP", "40HQ", "45HQ"].map(v => `<option value="${v}" ${p.container_type === v ? "selected" : ""}>${v}</option>`).join("")}</select>
              <button class="btn sm" id="recalcPackBtn" ${liveBackend ? "" : "disabled"}>${tr("重算", "Recalculate")}</button>
            </div>
            ${adviceList.map(a => `<div class="callout ${a.level}">${esc(a.text)}</div>`).join("")}
          </div>
        </div>
      </div>`;
  }

  function bind(ctx) {
    const { currentOrder: c, uiState, liveBackend, openLoadingModal, openPiModal, doOrderAction, rerender, toast } = ctx;
    const ps = uiState.packView;
    const canvas = document.getElementById("packCanvas");
    const tip = document.getElementById("vpTooltip");
    const getPack = () => uiState.overridePack || c.stage4_pack;
    ps.maxZ = Math.min(Math.round(getPack().container_dims_cm.H), Math.round(ps.maxZ || getPack().container_dims_cm.H));

    if (liveBackend && !uiState.containerOptsLoaded) {
      uiState.containerOptsLoaded = true;
      fetch(`/api/orders/${c.case_id}/container-options`, { headers: ctx.hdrs() }).then(r => r.ok ? r.json() : { options: [] }).then(d => { uiState.containerOpts = d.options || []; rerender(); }).catch(() => {});
    }

    function redraw() { if (canvas) window.Pack3DRenderer.drawContainer(canvas, getPack(), ps); }
    redraw();

    if (cleanupListeners) { cleanupListeners(); cleanupListeners = null; }
    let dragging = false, lx = 0, ly = 0, camRaf = 0;
    const stopCamTween = () => { if (camRaf) { cancelAnimationFrame(camRaf); camRaf = 0; } };
    canvas?.addEventListener("mousedown", e => { stopCamTween(); dragging = true; lx = e.clientX; ly = e.clientY; });
    const onUp = () => { dragging = false; };
    const onMove = e => {
      if (!canvas?.isConnected) return;
      const rect = canvas.getBoundingClientRect();
      if (dragging) { ps.yaw += (e.clientX - lx) * 0.008; ps.pitch = Math.max(0.06, Math.min(1.38, ps.pitch + (e.clientY - ly) * 0.006)); lx = e.clientX; ly = e.clientY; redraw(); return; }
      if (e.target !== canvas) return;
      const hit = window.Pack3DRenderer.pickBoxAt(e.clientX - rect.left, e.clientY - rect.top);
      const nextKey = hit ? hit.key : "";
      if (nextKey !== ps.hoverKey) { ps.hoverKey = nextKey; redraw(); }
      if (hit && tip) tip.textContent = `${hit.box.sku_model} (#${hit.box.instance_id}) · ${hit.box.length}×${hit.box.width}×${hit.box.height} cm · ${hit.box.weight} kg`;
    };
    window.addEventListener("mouseup", onUp); window.addEventListener("mousemove", onMove);
    cleanupListeners = () => { stopCamTween(); window.removeEventListener("mouseup", onUp); window.removeEventListener("mousemove", onMove); };
    canvas?.addEventListener("wheel", e => { e.preventDefault(); stopCamTween(); ps.zoom = Math.max(0.65, Math.min(1.85, (ps.zoom || 1) * (e.deltaY < 0 ? 1.08 : 0.92))); redraw(); }, { passive: false });

    const presets = { iso: { yaw: 0.62, pitch: 0.44, zoom: 1 }, side: { yaw: 0, pitch: 0.06, zoom: 1.05 }, top: { yaw: 0, pitch: 1.35, zoom: 0.98 }, door: { yaw: 1.57, pitch: 0.14, zoom: 1.1 } };
    function tweenCamera(target) {
      stopCamTween();
      if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) { Object.assign(ps, target); redraw(); return; }
      const sYaw = ps.yaw, sPitch = ps.pitch, sZoom = ps.zoom || 1, t0 = performance.now();
      const step = now => {
        if (!canvas?.isConnected) return;
        const p = Math.min(1, (now - t0) / 260);
        const ease = 1 - Math.pow(1 - p, 3);
        ps.yaw = sYaw + (target.yaw - sYaw) * ease;
        ps.pitch = sPitch + (target.pitch - sPitch) * ease;
        ps.zoom = sZoom + (target.zoom - sZoom) * ease;
        redraw();
        if (p < 1) camRaf = requestAnimationFrame(step); else camRaf = 0;
      };
      camRaf = requestAnimationFrame(step);
    }
    document.querySelectorAll("[data-cam]").forEach(b => b.addEventListener("click", () => tweenCamera(presets[b.dataset.cam])));
    document.querySelectorAll("[data-sku]").forEach(b => b.addEventListener("click", () => { ps.highlightSku = b.dataset.sku || ""; rerender(); }));
    document.getElementById("packLayer")?.addEventListener("input", e => { ps.maxZ = Number(e.target.value); document.getElementById("layerValTxt").textContent = `${Math.round(ps.maxZ)} / ${Math.round(getPack().container_dims_cm.H)} cm`; redraw(); });

    async function switchCtype(ctype) {
      if (!liveBackend) return;
      const mySeq = ++packSeq;
      const r = await fetch(`/api/cases/${c.case_id}/pack`, { method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ container_type: ctype, pack_mode: "grouped", persist: true }) });
      if (mySeq !== packSeq) return;
      const d = await r.json();
      c.stage4_pack = d; uiState.overridePack = null; ps.maxZ = d.container_dims_cm.H;
      toast(tr(`已切换至 ${ctype}`, `Switched to ${ctype}`)); rerender();
    }
    document.querySelectorAll("[data-pick-ctype]").forEach(el => el.addEventListener("click", () => switchCtype(el.dataset.pickCtype)));
    document.getElementById("recalcPackBtn")?.addEventListener("click", () => switchCtype(document.getElementById("packCtype").value));

    document.getElementById("exportCsvBtn")?.addEventListener("click", () => window.Deliverables.exportPackingCsv({ ...c, stage4_pack: getPack() }));
    document.getElementById("openLoadingSheetBtn")?.addEventListener("click", () => openLoadingModal({ ...c, stage4_pack: getPack() }, translateIssues(getPack().issues).map(x => x.text)));
    document.getElementById("openCiSheetBtn")?.addEventListener("click", () => openPiModal(c.case_id, "CI"));

    const getShipFields = () => ({
      vessel_voyage: (document.getElementById("shVessel")?.value || "").trim(),
      etd: (document.getElementById("shEtd")?.value || "").trim(),
      bl_no: (document.getElementById("shBl")?.value || "").trim(),
      container_no: (document.getElementById("shCntr")?.value || "").trim(),
    });
    document.getElementById("s5ToggleBlAiBtn")?.addEventListener("click", () => { uiState.showBlCheck = !uiState.showBlCheck; rerender(); });
    document.getElementById("s5SampleBlBtn")?.addEventListener("click", () => {
      const pCur = getPack();
      const samples = {
        "valve-de-2026": `BOOKING & DRAFT B/L CONFIRMATION\nVESSEL / VOYAGE: COSCO HAMBURG / V.109W\nSI CUT-OFF: 2026-12-15\nETD: 2026-12-18\nB/L NO.: COSU689201440\nCONTAINER / SEAL: CSNU4091280 / SL90218\nPORT OF DISCHARGE: Hamburg, Germany\nPACKAGES: ${pCur.total_cartons_placed || 230} CTNS\nGROSS WEIGHT: ${Math.round((pCur.total_weight_kg || 8600) + 320)} KGS\nHS CODE: 8481.80`,
        "bottle-es-2026": `DRAFT BILL OF LADING\nVESSEL / VOYAGE: MSC VALENCIA / V.412W\nCUT-OFF: 2026-12-16\nETD: 2026-12-19\nB/L NO.: MEDU774109220\nCONTAINER / SEAL: MSCU8821904 / ES4410\nPOD: Valencia, Spain\nPACKAGES: ${pCur.total_cartons_placed || 400} CTNS\nGROSS WEIGHT: ${Math.round(pCur.total_weight_kg || 5200)} KGS\nHS CODE: 9617.00`,
        "power-us-2026": `DG BOOKING S/O (IMDG CLASS 9 UN3480)\nVESSEL / VOYAGE: MATSON MANUKAI / V.228E\nCUT-OFF: 2026-12-20\nETD: 2026-12-23\nB/L NO.: MATS991024881\nCONTAINER / SEAL: MATU5120984 / US7712\nPOD: Los Angeles, US\nPACKAGES: ${pCur.total_cartons_placed || 450} CTNS\nGROSS WEIGHT: ${Math.round(pCur.total_weight_kg || 6870)} KGS\nHS CODE: 8507.60`,
      };
      uiState.rawBlText = samples[c.case_id] || samples["valve-de-2026"];
      const el = document.getElementById("s5RawBlInp");
      if (el) el.value = uiState.rawBlText;
    });
    document.getElementById("s5RunBlCheckBtn")?.addEventListener("click", async () => {
      if (uiState.blCheckBusy) return;
      const raw = (document.getElementById("s5RawBlInp")?.value || "").trim();
      if (!raw) return toast(tr("请粘贴订舱单或提单草稿内容", "Paste S/O or B/L text first"));
      uiState.rawBlText = raw;
      uiState.blCheckBusy = true; rerender();
      try {
        const r = await fetch(`/api/orders/${encodeURIComponent(c.case_id)}/ai-shipping-check`, {
          method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ raw_text: raw }),
        });
        const d = await r.json();
        uiState.blCheckBusy = false;
        if (!r.ok) { toast(d.detail || tr("核对失败", "Check failed")); rerender(); return; }
        uiState.blCheckResult = d;
        const ex = d.extracted_fields || {};
        const curF = c.fulfillment || {};
        uiState.draftShipFields = {
          vessel_voyage: ex.vessel_voyage || curF.vessel_voyage || "",
          etd: ex.etd || curF.etd || "",
          bl_no: ex.bl_no || curF.bl_no || "",
          container_no: ex.container_no || curF.container_no || "",
        };
        toast(tr("已自动回填海运要素并完成提单对单", "Extracted shipping fields & verified B/L"));
        rerender();
      } catch {
        uiState.blCheckBusy = false;
        toast(tr("核对请求失败，请重试", "Request failed"));
        rerender();
      }
    });
    document.querySelectorAll("[data-ship-step]").forEach(b => b.addEventListener("click", () => {
      const sf = getShipFields();
      uiState.draftShipFields = null;
      doOrderAction(c.case_id, "advance_shipment", { ...sf, shipment_status: b.dataset.shipStep });
    }));
    document.getElementById("nextShipBtn")?.addEventListener("click", () => {
      const cur = c.fulfillment?.shipment_status || "Pending";
      const next = SHIP_NODES[Math.min(SHIP_NODES.length - 1, SHIP_NODES.indexOf(cur) + 1)];
      const sf = getShipFields();
      uiState.draftShipFields = null;
      doOrderAction(c.case_id, "advance_shipment", { ...sf, shipment_status: next });
    });
  }

  return { render, bind, translateIssues };
})();
