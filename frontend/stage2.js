/* 环节 2：无品牌规格书脱敏对比、替换上传与报关 HS 编码 / 外箱尺重核定 */
window.Stage2View = (() => {
  let uploadSeq = 0;
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const PAGE_MAP_ZH = { cover: "封面页", promo: "工厂宣传页", product: "核心参数页", credential: "资质页", contact: "联系页", empty: "尾页" };

  function mapOrigToOutput(origPages, droppedPages) {
    const dropSet = new Set(droppedPages || []);
    const map = {};
    let idx = 0;
    for (let p = 1; p <= origPages; p++) map[p] = dropSet.has(p) ? null : idx++;
    return map;
  }

  function render(ctx) {
    const { currentOrder: c, uiState, liveBackend } = ctx;
    const docData = uiState.uploadedDoc || c.stage2_doc;
    const selPage = Math.min(docData.original_pages, Math.max(1, uiState.docPage || 2));
    const pageMap = mapOrigToOutput(docData.original_pages, docData.dropped_pages);
    const outIdx = pageMap[selPage];
    const beforeSrc = docData.before_preview_images[selPage - 1] || "";
    const afterSrc = outIdx !== null && outIdx !== undefined ? (docData.after_preview_images[outIdx] || "") : "";
    const fin = window.DashboardView.calcOrderFinancials(c);
    const bom = c.stage2_doc.extracted_bom || [];
    const quotedRows = fin.isolated ? [] : window.Deliverables.computeQuotedRows(c);

    const pagePills = Array.from({ length: docData.original_pages }, (_, i) => {
      const p = i + 1;
      const dropped = pageMap[p] === null;
      const rawType = ((docData.page_plan || []).find(x => x.p === p) || {}).type || "product";
      return `<button class="preset-chip ${selPage === p ? "active" : ""}" data-docpage="${p}">${tr(`第${p}页`, `P${p}`)} · ${tr(PAGE_MAP_ZH[rawType] || "参数页", rawType)}${dropped ? tr(" (已剔除)", " (Dropped)") : ""}</button>`;
    }).join("");

    return `
      <div class="panel-card">
        <div class="card-head">
          <div>
            <h3>${tr("客户版规格书", "Clean Datasheet")}</h3>
            <div class="sub-hint">${tr(`已清除 Logo ${docData.logo_xrefs_deleted} · 品牌词 ${docData.company_text_removed + docData.sentence_replaced} · 联系方式 ${docData.contact_lines_removed}`, `Removed ${docData.logo_xrefs_deleted} logos · ${docData.company_text_removed + docData.sentence_replaced} brands · ${docData.contact_lines_removed} contacts`)}</div>
          </div>
          <div class="chip-row">
            <button class="btn sm" id="toggleReplacePdfBtn">${icon("upload", 14)} ${uiState.showInlineUpload ? tr("收起", "Hide") : tr("替换 PDF", "Replace PDF")}</button>
            <button class="btn success sm" id="downloadCleanPdfBtn">${icon("fileShield", 14)} ${tr("下载 PDF", "Download")}</button>
            ${!fin.isolated ? `<button class="btn primary sm" id="previewPiBtn">${t("docPI")}</button>` : ""}
          </div>
        </div>

        ${uiState.showInlineUpload ? `
          <div class="subtle-box" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
            <label class="btn sm" for="inlinePdfFile">${icon("upload", 14)} <span id="inlinePdfName">${tr("选择 PDF", "Choose PDF")}</span></label>
            <input type="file" id="inlinePdfFile" accept="application/pdf,.pdf" hidden ${liveBackend ? "" : "disabled"} />
            <input type="text" id="inlineBrandTok" class="input-inline" value="${esc((docData.brand_tokens || []).join(", "))}" placeholder="${tr("供应商或品牌词（逗号分隔）", "Supplier / brand names")}" style="flex:1;min-width:200px" />
            <button class="btn primary sm" id="inlineRunCleanBtn" ${liveBackend ? "" : "disabled"}>${tr("开始清理", "Clean")}</button>
          </div>` : ""}

        <div class="chip-row">${pagePills}</div>

        <div class="doc-compare-stage">
          <div class="doc-pane">
            <div class="card-head"><strong>${tr(`原件 · 第 ${selPage} 页`, `Original · P${selPage}`)}</strong><span class="sub-hint">${tr("点击放大", "Zoom")}</span></div>
            <div class="doc-img-frame" id="zoomCompareFrame">${beforeSrc ? `<img src="${esc(beforeSrc)}" alt="Before" />` : ""}</div>
          </div>
          <div class="doc-pane">
            <div class="card-head"><strong>${afterSrc ? tr(`客户版 · 第 ${outIdx + 1} 页`, `Clean · P${outIdx + 1}`) : tr("已移除此页", "Page Removed")}</strong><span class="badge ${afterSrc ? "ok" : "warn"}">${afterSrc ? tr("已清理", "Clean") : tr("已剔除", "Dropped")}</span></div>
            ${afterSrc ? `<div class="doc-img-frame" id="zoomAfterFrame"><img src="${esc(afterSrc)}" alt="After" /></div>` : `<div class="dropped-placeholder"><div><strong>${tr("已自动移除工厂宣传/联系页", "Promo / contact page removed")}</strong></div></div>`}
          </div>
        </div>
      </div>

      <div class="panel-card">
        <div class="card-head">
          <h3>${tr("报关与箱规", "Customs & Packing")}</h3>
          <button class="btn primary sm" id="saveBomToPackBtn">${tr("保存并排柜", "Save & Pack")}</button>
        </div>

        <div style="overflow-x:auto">
          <table class="data-table">
            <thead><tr><th>${tr("型号", "SKU")}</th><th>${tr("英文品名", "English Name")}</th><th>HS</th><th>${tr("数量", "Qty")}</th>${!fin.isolated ? `<th>${tr("单价", "Unit")}</th>` : ""}<th>${tr("箱规 (cm)", "Carton (cm)")}</th><th>${tr("叠放", "Stack")}</th><th>${tr("箱数", "Ctns")}</th></tr></thead>
            <tbody>
              ${bom.map((b, idx) => {
                const qr = quotedRows.find(q => q.model === b.model);
                return `<tr style="${b.not_procured ? "opacity:0.45" : ""}">
                  <td><code>${esc(b.model)}</code></td>
                  <td><input class="input-inline bom-en-inp" data-idx="${idx}" value="${esc(b.name_en || b.demand)}" style="width:190px" /></td>
                  <td><input class="input-inline bom-hs-inp" data-idx="${idx}" value="${esc(b.hs_code || "")}" placeholder="e.g. 8481.80" style="width:105px" /></td>
                  <td>${b.qty} ${esc(b.unit_en || "PCS")}</td>
                  ${!fin.isolated ? `<td><strong>${qr ? `${fin.currency} ${qr.unitUsd.toFixed(2)}` : "—"}</strong></td>` : ""}
                  <td>${b.carton_l_cm}×${b.carton_w_cm}×${b.carton_h_cm} (${b.carton_kg}kg)</td>
                  <td><input type="checkbox" class="bom-stack-chk" data-idx="${idx}" ${b.allow_stack ? "checked" : ""} /></td>
                  <td><input type="number" class="num-input bom-ctn-inp" data-idx="${idx}" min="1" max="900" value="${b.cartons}" /></td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      </div>`;
  }

  function bind(ctx) {
    const { currentOrder: c, uiState, liveBackend, openImageZoomModal, openPiModal, saveBomAndRepack, rerender, toast } = ctx;
    const docData = uiState.uploadedDoc || c.stage2_doc;
    document.querySelectorAll("[data-docpage]").forEach(b => b.addEventListener("click", () => { uiState.docPage = Number(b.dataset.docpage); rerender(); }));
    document.getElementById("toggleReplacePdfBtn")?.addEventListener("click", () => { uiState.showInlineUpload = !uiState.showInlineUpload; rerender(); });
    document.getElementById("previewPiBtn")?.addEventListener("click", () => openPiModal(c.case_id, "PI"));
    document.getElementById("downloadCleanPdfBtn")?.addEventListener("click", () => {
      if (uiState.uploadedDoc?.clean_pdf_base64) return window.Deliverables.downloadBase64Pdf(uiState.uploadedDoc.clean_pdf_base64, `Customer_${uiState.uploadedDoc.source_pdf_name}`);
      if (c.stage2_doc.clean_pdf_url) { const a = document.createElement("a"); a.href = c.stage2_doc.clean_pdf_url; a.download = `Customer_Datasheet_${c.case_id}.pdf`; a.click(); }
    });
    const openZoom = () => {
      const selPage = Math.min(docData.original_pages, Math.max(1, uiState.docPage || 2));
      const outIdx = mapOrigToOutput(docData.original_pages, docData.dropped_pages)[selPage];
      const imgs = [docData.before_preview_images[selPage - 1]];
      if (outIdx !== null && docData.after_preview_images[outIdx]) imgs.push(docData.after_preview_images[outIdx]);
      openImageZoomModal(`Page ${selPage} Before vs After`, imgs);
    };
    document.getElementById("zoomCompareFrame")?.addEventListener("click", openZoom);
    document.getElementById("zoomAfterFrame")?.addEventListener("click", openZoom);

    const fInp = document.getElementById("inlinePdfFile");
    fInp?.addEventListener("change", () => { if (fInp.files[0]) document.getElementById("inlinePdfName").textContent = fInp.files[0].name; });
    document.getElementById("inlineRunCleanBtn")?.addEventListener("click", () => {
      const f = fInp?.files[0];
      if (!f) return toast(tr("请选择 PDF 文件", "Select a PDF file"));
      const toks = (document.getElementById("inlineBrandTok").value || "").split(",").map(s => s.trim()).filter(Boolean);
      const mySeq = ++uploadSeq;
      const reader = new FileReader();
      reader.onload = async () => {
        const btn = document.getElementById("inlineRunCleanBtn");
        if (btn) { btn.disabled = true; btn.textContent = tr("处理保存中…", "Saving…"); }
        const r = await fetch(`/api/orders/${c.case_id}/debrand-pdf`, { method: "POST", headers: ctx.hdrs(), body: JSON.stringify({ filename: f.name, pdf_base64: String(reader.result), brand_tokens: toks, auto_drop: true }) });
        if (mySeq !== uploadSeq) return;
        const d = await r.json();
        if (btn) { btn.disabled = false; btn.textContent = tr("开始清理", "Clean"); }
        if (!r.ok) return toast(d.detail || "Failed");
        if (d.order && ctx.replaceLocalOrder) ctx.replaceLocalOrder(d.order);
        uiState.uploadedDoc = null;
        uiState.showInlineUpload = false;
        uiState.docPage = 1;
        toast(tr("客户版规格书已保存至本订单", "Clean PDF saved to order & client link"));
        rerender();
      };
      reader.readAsDataURL(f);
    });

    document.getElementById("saveBomToPackBtn")?.addEventListener("click", () => {
      const nextBom = c.stage2_doc.extracted_bom.map((b, idx) => ({
        ...b,
        name_en: (document.querySelector(`.bom-en-inp[data-idx='${idx}']`)?.value || b.name_en || b.demand).trim(),
        hs_code: (document.querySelector(`.bom-hs-inp[data-idx='${idx}']`)?.value || "").trim(),
        cartons: Math.max(1, Math.min(900, Number(document.querySelector(`.bom-ctn-inp[data-idx='${idx}']`)?.value || b.cartons))),
        allow_stack: !!document.querySelector(`.bom-stack-chk[data-idx='${idx}']`)?.checked,
      }));
      saveBomAndRepack(c.case_id, nextBom);
    });
  }

  return { render, bind };
})();
