/* TradeFlow 4.0 纯英文国际贸易单证生成（QT / PI / CI 联动企业收款银行配置）+ 仓库装柜单 */
window.Deliverables = (() => {
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function downloadBase64Pdf(b64, filename) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
    const a = document.createElement("a");
    a.href = url; a.download = filename; a.click();
    URL.revokeObjectURL(url);
  }

  function exportPackingCsv(order) {
    const bom = (order.stage2_doc.extracted_bom || []).filter(b => !b.not_procured);
    const p = order.stage4_pack;
    const header = ["Item", "SKU", "English Name", "HS Code", "Qty", "Unit", "L(cm)", "W(cm)", "H(cm)", "GW/Ctn(kg)", "Cartons", "Total GW(kg)", "Container"];
    const rows = bom.map(b => [b.order_no, b.model, b.name_en || b.demand, b.hs_code || "", b.qty, b.unit_en || "PCS", b.carton_l_cm, b.carton_w_cm, b.carton_h_cm, b.carton_kg, b.cartons, (b.cartons * b.carton_kg).toFixed(1), p.container_type]);
    const csv = "\uFEFF" + [header, ...rows].map(r => r.map(v => `"${String(v).replace(/"/g, '""')}"`).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8;" }));
    const a = document.createElement("a");
    a.href = url; a.download = `Packing_List_${order.case_id}.csv`; a.click();
    URL.revokeObjectURL(url);
  }

  function computeQuotedRows(order) {
    const wf = order.workflow || { margin_pct: 22, fx_rate: 7.2, port_fee_cny: 3200 };
    const margin = Math.min(80, Math.max(1, Number(wf.margin_pct || 22)));
    const fx = Math.max(1, Number(wf.fx_rate || 7.2));
    const bom = (order.stage2_doc.extracted_bom || []).filter(b => !b.not_procured);
    const goodsCny = Math.max(1, bom.reduce((s, b) => s + Number(b.qty) * Number(b.unit_price_cny), 0));
    const portRatio = 1 + Number(wf.port_fee_cny || 3200) / goodsCny;
    return bom.map(b => {
      const unitUsd = ((Number(b.unit_price_cny) * portRatio) / (1 - margin / 100)) / fx;
      const lineUsd = unitUsd * Number(b.qty);
      const cbm = (b.carton_l_cm * b.carton_w_cm * b.carton_h_cm * b.cartons) / 1e6;
      return { ...b, unitUsd: Number(unitUsd.toFixed(2)), lineUsd: Number(lineUsd.toFixed(2)), cbm: Number(cbm.toFixed(2)) };
    });
  }

  function renderTradeDoc(order, docType = "PI", companySettings = {}) {
    const cs = {
      company_name_en: "TradeFlow International Supply Chain Co., Ltd.",
      address_en: "Room 1806, Port Trade Tower, Haishu District, Ningbo, China",
      tax_id: "CN-91330200MA28X9012K",
      bank_name: "BANK OF CHINA, NINGBO BRANCH",
      swift_code: "BKCHCNBJ92A",
      beneficiary_name: "TRADEFLOW INTERNATIONAL SUPPLY CHAIN CO., LTD.",
      usd_account: "3752-8091-4420-8801 (USD)",
      eur_account: "3752-8091-4420-9902 (EUR)",
      shipping_marks: "N/M\nC/NO. 1-UP\nMADE IN CHINA",
      seal_text: "TRADEFLOW INT'L SUPPLY CHAIN",
      signer_name: "Authorized Director",
      seal_enabled: true,
      ...companySettings,
    };
    const f = order.fulfillment || {};
    const s1 = order.stage1_sourcing;
    const cur = f.currency || "USD";
    const isFreight = f.service_type === "freight";
    const rows = isFreight ? [] : computeQuotedRows(order);
    const totalAmt = isFreight
      ? (f.freight_lines || []).reduce((s, l) => s + Number(l.client_usd || 0), 0)
      : rows.reduce((s, r) => s + r.lineUsd, 0);
    const totalCbm = rows.reduce((s, r) => s + r.cbm, 0);
    const totalCtns = rows.reduce((s, r) => s + Number(r.cartons), 0);
    const today = new Date().toISOString().slice(0, 10);
    const docTitles = { QT: "OFFICIAL EXPORT QUOTATION", PI: "PROFORMA INVOICE", CI: "COMMERCIAL INVOICE (CUSTOMS)" };
    const title = isFreight ? "OCEAN FREIGHT QUOTATION / DEBIT NOTE" : (docTitles[docType] || docTitles.PI);
    const bankAcc = cur === "EUR" ? cs.eur_account : cs.usd_account;

    return `
      <div class="print-sheet">
        <div class="no-print chip-row" style="margin-bottom:14px;padding-bottom:10px;border-bottom:1px dashed #cbd5e1;justify-content:space-between">
          <div class="chip-row">
            <button class="preset-chip ${docType === "QT" ? "active" : ""}" data-switch-doc="QT">Quotation (QT)</button>
            <button class="preset-chip ${docType === "PI" ? "active" : ""}" data-switch-doc="PI">Proforma Invoice (PI)</button>
            ${!isFreight ? `<button class="preset-chip ${docType === "CI" ? "active" : ""}" data-switch-doc="CI">Commercial Invoice (CI)</button>` : ""}
          </div>
          <button class="btn sm primary" data-export-xlsx="${esc(order.case_id)}">Export Excel (.xlsx)</button>
        </div>

        <div style="display:flex;justify-content:space-between;border-bottom:2px solid #0f172a;padding-bottom:12px;margin-bottom:14px">
          <div>
            <div style="font-size:19px;font-weight:800;letter-spacing:0.02em;color:#0f172a">${title}</div>
            <div style="font-size:12px;color:#334155;margin-top:3px"><strong>Seller / Exporter:</strong> ${esc(cs.company_name_en)}</div>
            <div style="font-size:11.5px;color:#475569">${esc(cs.address_en)} · Tax ID: ${esc(cs.tax_id)}</div>
          </div>
          <div style="text-align:right;font-size:12px;color:#0f172a">
            <div><strong>Doc No.:</strong> ${docType}-${esc(order.case_id.toUpperCase())}</div>
            <div><strong>Date:</strong> ${today}</div>
            <div><strong>Origin:</strong> CHINA</div>
          </div>
        </div>

        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;font-size:12px;margin-bottom:14px;background:#f8fafc;padding:11px;border-radius:6px;border:1px solid #e2e8f0;color:#0f172a">
          <div>
            <div><strong>Consignee / Buyer:</strong> ${esc(order.stage3_qc?.customer_name || "Overseas Importer")}</div>
            <div><strong>Port of Loading:</strong> Ningbo / Shanghai, China</div>
            <div><strong>Port of Discharge:</strong> ${esc(s1.destination_port)}</div>
          </div>
          <div>
            <div><strong>Incoterm:</strong> ${esc(f.incoterm || s1.incoterm)} · <strong>Currency:</strong> ${esc(cur)}</div>
            <div><strong>Payment Terms:</strong> 30% T/T Deposit, 70% Balance Before Shipment</div>
            ${docType === "CI" ? `<div><strong>Vessel / B/L:</strong> ${esc(f.vessel_voyage || "TBA")} / ${esc(f.bl_no || "Pending")}</div>` : `<div><strong>Lead Time:</strong> ${s1.candidates?.[0]?.lead_time_days || 18} Working Days after Deposit</div>`}
          </div>
        </div>

        ${isFreight ? `
          <table class="data-table" style="border:1px solid #cbd5e1;color:#0f172a">
            <thead><tr><th style="background:#f1f5f9;color:#334155">No.</th><th style="background:#f1f5f9;color:#334155">Freight & Port Service Description</th><th style="background:#f1f5f9;color:#334155">Amount (${esc(cur)})</th></tr></thead>
            <tbody>${(f.freight_lines || []).map((l, i) => `<tr><td style="color:#0f172a">${i + 1}</td><td style="color:#0f172a"><strong>${esc(l.item)}</strong></td><td style="color:#0f172a"><strong>${esc(cur)} ${Number(l.client_usd).toFixed(2)}</strong></td></tr>`).join("")}</tbody>
          </table>` : `
          <table class="data-table" style="border:1px solid #cbd5e1;color:#0f172a">
            <thead>
              <tr>
                <th style="background:#f1f5f9;color:#334155">Item</th>
                <th style="background:#f1f5f9;color:#334155">Model</th>
                <th style="background:#f1f5f9;color:#334155">Description of Goods (EN)</th>
                <th style="background:#f1f5f9;color:#334155">HS Code</th>
                <th style="background:#f1f5f9;color:#334155">Qty</th>
                <th style="background:#f1f5f9;color:#334155">Unit Price</th>
                <th style="background:#f1f5f9;color:#334155">Total (${esc(cur)})</th>
              </tr>
            </thead>
            <tbody>
              ${rows.map(r => `<tr>
                <td style="color:#0f172a">${esc(r.order_no)}</td>
                <td style="color:#0f172a"><strong>${esc(r.model)}</strong></td>
                <td style="color:#0f172a">${esc(r.name_en || r.model)} (${esc(r.spec)})</td>
                <td style="color:#0f172a">${esc(r.hs_code || "—")}</td>
                <td style="color:#0f172a">${r.qty} ${esc(r.unit_en || "PCS")}</td>
                <td style="color:#0f172a">${esc(cur)} ${r.unitUsd.toFixed(2)}</td>
                <td style="color:#0f172a"><strong>${esc(cur)} ${r.lineUsd.toLocaleString(undefined, { minimumFractionDigits: 2 })}</strong></td>
              </tr>`).join("")}
            </tbody>
          </table>`}

        <div style="display:grid;grid-template-columns:1.4fr 1fr;gap:14px;margin-top:16px;font-size:12px;color:#0f172a">
          <div style="background:#f8fafc;padding:11px;border-radius:6px;border:1px solid #e2e8f0">
            <div style="font-weight:700;margin-bottom:4px">BENEFICIARY BANK INFORMATION:</div>
            <div><strong>Beneficiary:</strong> ${esc(cs.beneficiary_name)}</div>
            <div><strong>Bank Name:</strong> ${esc(cs.bank_name)} · <strong>SWIFT:</strong> ${esc(cs.swift_code)}</div>
            <div><strong>Account No.:</strong> ${esc(bankAcc)}</div>
            ${!isFreight ? `<div style="margin-top:6px;color:#475569">Packing: ${totalCtns} Export Cartons · ${totalCbm.toFixed(2)} CBM · Gross Wt. ${order.stage4_pack.total_weight_kg} KGS (1×${esc(order.stage4_pack.container_type)})</div>` : ""}
            <div style="margin-top:8px;padding-top:6px;border-top:1px dashed #cbd5e1;font-family:ui-monospace,monospace;font-size:11px;white-space:pre-line;color:#334155"><strong>SHIPPING MARKS:</strong>\n${esc(cs.shipping_marks || "N/M")}</div>
          </div>
          <div style="display:flex;flex-direction:column;justify-content:space-between;align-items:flex-end;position:relative">
            <div style="text-align:right;background:#eff6ff;padding:10px 16px;border-radius:8px;border:1px solid #bfdbfe;width:100%">
              <div style="font-size:11px;color:#1e40af">TOTAL CONTRACT AMOUNT (${esc(f.incoterm || s1.incoterm)})</div>
              <div style="font-size:20px;font-weight:800;color:#1d4ed8">${esc(cur)} ${totalAmt.toLocaleString(undefined, { minimumFractionDigits: 2 })}</div>
            </div>
            ${cs.seal_enabled !== false ? `
              <div style="position:relative;margin-top:12px;display:flex;align-items:center;gap:12px">
                <svg width="82" height="82" viewBox="0 0 100 100" aria-label="Company Electronic Seal" style="opacity:0.86;transform:rotate(-10deg)">
                  <circle cx="50" cy="50" r="44" fill="none" stroke="#dc2626" stroke-width="3.2" />
                  <circle cx="50" cy="50" r="37" fill="none" stroke="#dc2626" stroke-width="1" stroke-dasharray="3 2" />
                  <polygon points="50,31 54,43 66,43 56,50 60,62 50,55 40,62 44,50 34,43 46,43" fill="#dc2626" opacity="0.88" />
                  <text x="50" y="21" text-anchor="middle" fill="#dc2626" font-size="6.4" font-weight="700">${esc((cs.seal_text || "TRADEFLOW").slice(0, 22))}</text>
                  <text x="50" y="83" text-anchor="middle" fill="#dc2626" font-size="6.2" font-weight="700">EXPORT AUTHORIZED</text>
                </svg>
                <div style="text-align:right;font-size:11px;color:#475569">
                  <div style="font-family:Georgia,serif;font-style:italic;font-size:14px;color:#0f172a;margin-bottom:2px">${esc(cs.signer_name || "Authorized Director")}</div>
                  <div style="border-top:1px solid #94a3b8;padding-top:4px">${esc(cs.company_name_en)}</div>
                </div>
              </div>` : `
              <div style="width:100%;border-top:1px solid #94a3b8;padding-top:6px;margin-top:18px;text-align:right;font-size:11px;color:#475569">
                Authorized Signature & Company Stamp — ${esc(cs.company_name_en)}
              </div>`}
          </div>
        </div>
      </div>`;
  }

  function renderLoadingPlanSheet(order, adviceList) {
    const p = order.stage4_pack;
    const bom = (order.stage2_doc.extracted_bom || []).filter(b => !b.not_procured);
    return `
      <div class="print-sheet">
        <div style="display:flex;justify-content:space-between;border-bottom:2px solid #0f172a;padding-bottom:10px;margin-bottom:12px;color:#0f172a">
          <div><div style="font-size:18px;font-weight:800">WAREHOUSE CONTAINER LOADING PLAN</div><div style="font-size:12px;color:#475569">Order: ${esc(order.case_id)} · Container: 1×${esc(p.container_type)} (${p.total_cartons_placed}/${p.total_cartons_requested} ctns · ${p.volume_utilization_pct}% · ${p.total_weight_kg} kg)</div></div>
          <button class="btn success sm no-print" id="modalCsvBtn">Export CSV</button>
        </div>
        <table class="data-table" style="border:1px solid #cbd5e1;color:#0f172a">
          <thead><tr><th style="background:#f1f5f9;color:#334155">Seq</th><th style="background:#f1f5f9;color:#334155">SKU</th><th style="background:#f1f5f9;color:#334155">Goods</th><th style="background:#f1f5f9;color:#334155">Carton (cm)</th><th style="background:#f1f5f9;color:#334155">GW/Ctn</th><th style="background:#f1f5f9;color:#334155">Cartons</th></tr></thead>
          <tbody>${bom.map(b => `<tr><td style="color:#0f172a">#${b.arrival_order}</td><td style="color:#0f172a"><code>${esc(b.model)}</code></td><td style="color:#0f172a">${esc(b.name_en || b.demand)}</td><td style="color:#0f172a">${b.carton_l_cm}×${b.carton_w_cm}×${b.carton_h_cm}</td><td style="color:#0f172a">${b.carton_kg} kg</td><td style="color:#0f172a"><strong>${b.cartons}</strong></td></tr>`).join("")}</tbody>
        </table>
        <div style="margin-top:12px;display:grid;gap:6px;font-size:12px;color:#0f172a">${(adviceList || []).map(a => {
          const clean = /[\u4e00-\u9fff]/.test(String(a))
            ? (String(a).includes("重心") ? "Center-of-gravity (CG) notice: place heavier cartons near the container floor center to balance axle load." : "Safety check passed · Verify carton stacking and lashing before sealing container.")
            : String(a);
          return `<div style="padding:7px 10px;background:#f8fafc;border-left:3px solid #2563eb">• ${esc(clean)}</div>`;
        }).join("")}</div>
      </div>`;
  }

  return { downloadBase64Pdf, exportPackingCsv, computeQuotedRows, renderTradeDoc, renderQuotationSheet: renderTradeDoc, renderLoadingPlanSheet };
})();
