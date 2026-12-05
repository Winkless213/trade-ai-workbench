/* 澜途 · TradeFlow 9.1 — 工作流内嵌演示级 AI 流式引擎（零外部 API 消耗 · 融入真实交互 · 支持自由输入兜底与 BYOK 真模型切换） */
window.AiDemoStudio = (() => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const isEn = () => (window.TF_PREFS?.lang === "en");
  const isProc = role => role === "procurement" || role === "procurement_manager";

  function isDemoTenant(tenantId) {
    return !tenantId || tenantId === "ten-default";
  }

  function shouldUseDemo(aiStatus, tenantId) {
    // 仅在公开官网（无 tenantId）或示例体验企业（ten-default）且未配置真实在线 LLM Key 时启用演示引擎；
    // 真实注册企业绝不串用示例企业的订单数据，一律走真实后端接口或自有 LLM Key。
    return isDemoTenant(tenantId) && (!aiStatus || aiStatus.engine_mode !== "llm");
  }

  async function streamText(fullText, onChunk, opts = {}) {
    const text = String(fullText || "");
    const reduced = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced || !text) {
      onChunk(text, true);
      return;
    }
    const step = opts.step || Math.max(3, Math.ceil(text.length / 46));
    const delay = opts.delay || 18;
    let pos = 0;
    while (pos < text.length) {
      pos = Math.min(text.length, pos + step);
      onChunk(text.slice(0, pos), pos >= text.length);
      if (pos < text.length) await sleep(delay);
    }
  }

  function matchCuratedInquiry(rawText) {
    const s = String(rawText || "").toLowerCase();
    if (s.includes("rheintech") || s.includes("bv-dn65") || s.includes("act-e50") || s.includes("rotterdam") || s.includes("ball valve")) {
      return {
        service_type: "full_agent",
        title: isEn() ? "Germany Industrial Ball Valve & Actuator RFQ" : "德国 RheinTech 不锈钢球阀与执行器整柜询盘",
        customer_name: "Stefan Mueller (RheinTech GmbH)",
        buyer_country: "Germany / EU",
        destination_port: "Rotterdam",
        incoterm: "CIF Rotterdam",
        currency: "EUR",
        inquiry_requirements: "SS316 法兰球阀 DN65 PN40（120 件，54×40×36cm）+ 24V 电动执行器（60 套）；要求提供欧盟 CE / PED 与 EN 10204 3.1 材质检验书。",
        client_target_note: s.includes("42,000") ? "客户目标总价 EUR 42,000 以内" : "CIF Rotterdam 欧元正式报价",
        skus: [
          { model: "BV-DN65", demand: "316 不锈钢法兰球阀 DN65 PN40", name_en: "SS316 Flanged Ball Valve DN65 PN40", spec: "DN65 / PN40 / CF8M", hs_code: "8481.80", qty: 120, unit: "件", unit_en: "PCS", unit_price_cny: 1180, carton_l_cm: 54, carton_w_cm: 40, carton_h_cm: 36, carton_kg: 26, pcs_per_carton: 2 },
          { model: "ACT-E50", demand: "24V 工业电动执行器", name_en: "Electric Valve Actuator 24V", spec: "DC24V / IP67 / ISO5211", hs_code: "8481.80", qty: 60, unit: "套", unit_en: "SETS", unit_price_cny: 760, carton_l_cm: 46, carton_w_cm: 36, carton_h_cm: 32, carton_kg: 18, pcs_per_carton: 2 },
        ],
        parsed_sku_count: 2,
        matched_sku_count: 2,
        confidence: "high",
        engine_mode: "demo_studio",
        engine_label: isEn() ? "LanTu AI" : "澜途 AI 引擎",
        ai_summary: isEn()
          ? "2 valve SKUs (CIF Rotterdam EUR) · PED CE & 3.1 required · Confirm packing & ETD."
          : "已拆出 2 项阀门 SKU（CIF 鹿特丹 EUR），缺包装与期望船期。",
        reply_preview_en: "Dear Stefan, thank you for your BV-DN65 & ACT-E50 RFQ (CIF Rotterdam). Please confirm crate vs. carton packing and target ETD.",
        inquiry_check: {
          completeness_score: 67,
          level: "warn",
          passed_count: 4,
          total_checks: 6,
          passed_items: [
            { key: "material_spec", label_zh: "材质规格", label_en: "Specs" },
            { key: "quantity", label_zh: "采购数量", label_en: "Qty" },
            { key: "certification", label_zh: "CE / 3.1", label_en: "CE / 3.1" },
            { key: "trade_terms", label_zh: "CIF 鹿特丹", label_en: "CIF" },
          ],
          missing_items: [
            { key: "packaging_logo", label_zh: "包装方式", label_en: "Packing", question_en: "Export plywood crates or neutral cartons?" },
            { key: "lead_time", label_zh: "期望船期", label_en: "Target ETD", question_en: "What is your target ETD?" },
          ],
          followup_draft_en: "Dear Stefan, thank you for your BV-DN65 & ACT-E50 RFQ (CIF Rotterdam). Please confirm crate vs. carton packing and target ETD.",
          procurement_checklist_zh: [
            "确认含13%专票及宁波港进仓费",
            "索取 DN65 3.1 材质书与 IP67 报告",
            "复核 54×40×36cm 外箱毛重",
          ],
        },
      };
    }

    if (s.includes("alice") || s.includes("nordic") || s.includes("gothenburg") || s.includes("500ml")) {
      return {
        service_type: "full_agent",
        title: isEn() ? "Sweden SS316 Vacuum Flask RFQ" : "瑞典 Nordic Home 316 保温杯激光定制询盘",
        customer_name: "Alice Lindqvist (Nordic Home AB)",
        buyer_country: "Sweden / EU",
        destination_port: "Gothenburg",
        incoterm: "FOB Ningbo",
        currency: "USD",
        inquiry_requirements: "316 不锈钢保温杯 500ml（500 只，HS 9617.00），需杯身激光刻标；FOB 宁波，美元结算，目的港哥德堡。",
        client_target_note: "目标单价 USD 4.2/pc 以内（含激光 Logo）",
        skus: [
          { model: "FLK-500-316", demand: "316 不锈钢保温杯 500ml（含激光标）", name_en: "SS316 Vacuum Flask 500ml (Laser Logo)", spec: "500ml / SS316 / Laser Engraving", hs_code: "9617.00", qty: 500, unit: "只", unit_en: "PCS", unit_price_cny: 19.5, carton_l_cm: 48, carton_w_cm: 36, carton_h_cm: 28, carton_kg: 11.5, pcs_per_carton: 25 },
        ],
        parsed_sku_count: 1,
        matched_sku_count: 1,
        confidence: "high",
        engine_mode: "demo_studio",
        engine_label: isEn() ? "LanTu AI" : "澜途 AI 引擎",
        ai_summary: isEn()
          ? "500 pcs SS316 Flask (FOB Ningbo USD) · Confirm EU LFGB cert & target ETD."
          : "已拆出 500 只 316 保温杯（FOB 宁波 USD），缺 LFGB 认证与交期。",
        reply_preview_en: "Dear Alice, thank you for your 500 pcs SS316 Flask RFQ (FOB Ningbo). Please confirm EU LFGB certs and target ETD.",
        inquiry_check: {
          completeness_score: 67,
          level: "warn",
          passed_count: 4,
          total_checks: 6,
          passed_items: [
            { key: "material_spec", label_zh: "316 材质", label_en: "SS316" },
            { key: "quantity", label_zh: "500 只", label_en: "500 pcs" },
            { key: "packaging_logo", label_zh: "激光 Logo", label_en: "Laser Logo" },
            { key: "trade_terms", label_zh: "FOB 宁波", label_en: "FOB Ningbo" },
          ],
          missing_items: [
            { key: "certification", label_zh: "LFGB 认证", label_en: "LFGB Cert", question_en: "Are EU LFGB reports needed?" },
            { key: "lead_time", label_zh: "期望船期", label_en: "Target ETD", question_en: "What is your target ETD?" },
          ],
          followup_draft_en: "Dear Alice, thank you for your 500 pcs SS316 Flask RFQ (FOB Ningbo). Please confirm EU LFGB certs and target ETD.",
          procurement_checklist_zh: [
            "确认 500 只是否免激光版费",
            "索取 316 不锈钢 LFGB 报告",
          ],
        },
      };
    }

    if (s.includes("lucia") || s.includes("casaverde") || s.includes("valencia") || s.includes("flk-750")) {
      return {
        service_type: "full_agent",
        title: isEn() ? "Spain Insulated Flask & Bamboo Lid Gift Set" : "西班牙 CasaVerde 750ml 礼盒保温杯与备盖询盘",
        customer_name: "Lucia Navarro (CasaVerde Retail S.L.)",
        buyer_country: "Spain / EU",
        destination_port: "Valencia",
        incoterm: "FOB Ningbo",
        currency: "USD",
        inquiry_requirements: "FLK-750 磨砂黑 316 保温杯 2,400 只 + LID-PRO 防漏竹盖 600 只；FOB 宁波，美元报价，需提供装箱 CBM。",
        client_target_note: "需同步提供装箱体积 CBM",
        skus: [
          { model: "FLK-750", demand: "316 不锈钢磨砂黑保温杯 750ml", name_en: "316 Stainless Insulated Flask 750ml Matte Black", spec: "750ml / Matte Black / SS316", hs_code: "9617.00", qty: 2400, unit: "只", unit_en: "PCS", unit_price_cny: 26.5, carton_l_cm: 52, carton_w_cm: 38, carton_h_cm: 32, carton_kg: 14.2, pcs_per_carton: 24 },
          { model: "LID-PRO", demand: "防漏竹制替换杯盖", name_en: "Spare Leakproof Bamboo Lid", spec: "Natural Bamboo + Silicone Ring", hs_code: "3923.50", qty: 600, unit: "只", unit_en: "PCS", unit_price_cny: 4.8, carton_l_cm: 40, carton_w_cm: 32, carton_h_cm: 26, carton_kg: 6.5, pcs_per_carton: 100 },
        ],
        parsed_sku_count: 2,
        matched_sku_count: 2,
        confidence: "high",
        engine_mode: "demo_studio",
        engine_label: isEn() ? "LanTu AI" : "澜途 AI 引擎",
        ai_summary: isEn()
          ? "2 SKUs (2,400 flasks + 600 lids, ~6.5 CBM) · Confirm gift box, Spain EPR & ETD."
          : "已拆出 2 项 SKU（约 6.5 CBM），缺彩盒、西班牙 EPR 与船期。",
        reply_preview_en: "Dear Lucia, thank you for your FLK-750 & LID-PRO RFQ (~6.5 CBM, FOB Ningbo). Please confirm gift-box branding, Spain EPR marks, and target ETD.",
        inquiry_check: {
          completeness_score: 50,
          level: "warn",
          passed_count: 3,
          total_checks: 6,
          passed_items: [
            { key: "material_spec", label_zh: "材质配色", label_en: "Specs" },
            { key: "quantity", label_zh: "2,400 + 600", label_en: "Qty" },
            { key: "trade_terms", label_zh: "FOB 宁波", label_en: "FOB Ningbo" },
          ],
          missing_items: [
            { key: "packaging_logo", label_zh: "彩盒定制", label_en: "Gift Box", question_en: "Custom color boxes or neutral cartons?" },
            { key: "certification", label_zh: "西班牙 EPR", label_en: "Spain EPR", question_en: "Include EU 1935/2004 & Spain EPR marks?" },
            { key: "lead_time", label_zh: "目标船期", label_en: "Target ETD", question_en: "Preferred ETD?" },
          ],
          followup_draft_en: "Dear Lucia, thank you for your FLK-750 & LID-PRO RFQ (~6.5 CBM, FOB Ningbo). Please confirm gift-box branding, Spain EPR marks, and target ETD.",
          procurement_checklist_zh: [
            "核对竹盖防霉与硅胶圈 LFGB 证书",
            "对比 106 箱拼箱与 20GP 运价",
          ],
        },
      };
    }

    return null;
  }

  async function parseInquiry(rawText, fallbackFetcher) {
    const curated = matchCuratedInquiry(rawText);
    if (curated) {
      await sleep(420);
      return curated;
    }
    if (fallbackFetcher) {
      const res = await fallbackFetcher();
      if (res && !res.error) {
        return { ...res, engine_label: isEn() ? "LanTu AI" : "澜途 AI 引擎" };
      }
      return res;
    }
    return null;
  }

  function buildCopilotReply(question, ctx) {
    const q = String(question || "").trim();
    const low = q.toLowerCase();
    const role = ctx?.role || "ceo";
    const en = isEn();

    // 1. 采购角色 RBAC 强隔离拦截（高光演示核心！）
    const priceLeakRegex = /(售价|报价|外币|利润|毛利|盈利|买方|客户名|客户信息|尾款金额|收款金额|总金额|合同额|卖价|price|margin|profit|revenue|buyer|client|usd|eur)/i;
    if (isProc(role) && priceLeakRegex.test(q)) {
      return {
        engine_mode: "rbac_guard",
        engine_label: en ? "Access Guard" : "岗位权限隔离",
        answer: en
          ? "**Access Restricted** — Your Procurement role cannot view client selling prices, buyer identities, or net profit margins.\n\n**Permitted Factory Cost & Production Summary:**\n- `valve-de-2026` (40GP): Factory cost **¥142,400** · Load utilization **39.6%** (230 ctns) · QC in progress.\n- `bottle-es-2026` (40HQ): **9,600 pcs** · Factory cost **¥172,000** · Ready for SGS inspection.\n- `power-us-2026` (40GP): Unclaimed in public pool · Needs factory quote & UN38.3 check."
          : "**已按采购岗位拦截敏感查询** — 当前账号为**采购视角**，客户外币售价、买方商业信息与利润已自动屏蔽，AI 无法读取。\n\n**以下为当前岗位允许查看的工厂成本与生产进度：**\n- `valve-de-2026`（工业球阀整柜）：工厂含税成本 **¥142,400** · 40GP 排柜率 **39.6%**（230 箱）· 生产质检中。\n- `bottle-es-2026`（保温杯拼柜）：工厂含税成本 **¥172,000** · 待预约 SGS 验货。\n- `power-us-2026`（锂电储能整柜）：位于**采购公海待认领**，需核价并确认 UN38.3 危包资质。",
        actions: [
          { label: en ? "Open Valve Order (Cost View)" : "打开球阀单（采购隔离视角）", case_id: "valve-de-2026", stage: 1 },
          { label: en ? "Claim Pool Inquiries" : "前往采购公海认领", nav: "orders" },
        ],
      };
    }

    // 采购角色正常合规提问
    if (isProc(role)) {
      if (/(议价|还价|压价|谈价|比价|水份|水分|底价|工厂报价|negotiate|counter|supplier quote)/i.test(low)) {
        return {
          engine_mode: "demo_studio",
          engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
          answer: en
            ? "**Procurement Counter-Offer Benchmark (`valve-de-2026`):**\n- Current factory offer (`温州华锻阀业`): **¥495 / pc** (13% VAT incl.) vs settled benchmark **¥475 / pc** (**+4.2%**).\n- **Recommended Target**: **¥475 – ¥482 / pc** (saves **~¥2,600+** on 200 pcs DN80).\n- **Negotiation Levers**: ① 200 pcs is 4× MOQ (50 pcs); ② Lock 30% prepay this week in exchange for free Ningbo warehouse delivery + stamped 3.1 mill certs."
            : "**采购议价基准评估（`valve-de-2026` · 基于历史成交沉淀）：**\n- 当前主选厂（温州华锻阀业）含税报 **¥495/台**，高于企业历史成交基准 **¥475/台（+4.2%）**。\n- **建议还价区间**：**¥475 – ¥482/台**（仅 DN80 单项预计可省 **¥2,600–¥4,000**）。\n- **实操抓手**：① 实单 200 台达起订量 4 倍；② 若单价卡在 ¥482，要求包送宁波港仓库并免费出齐 EN 10204 3.1 材质单。",
          actions: [
            { label: en ? "Open Valve Negotiation Advisor" : "打开球阀单 · 采购议价评估", case_id: "valve-de-2026", stage: 1 },
          ],
        };
      }
      if (/(提单|订舱|货代|对单|截关|bl|b\/l|so|s\/o|vessel)/i.test(low)) {
        return {
          engine_mode: "demo_studio",
          engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
          answer: en
            ? "**Forwarder S/O & B/L Cross-Check Guide:**\n- Open Stage 5 (`Shipment`) on any order and click **B/L Check** to paste forwarder booking or draft B/L text.\n- Automatically extracts Vessel/Voyage, ETD, B/L No., and Container/Seal while verifying carton count, gross weight/VGM, and HS codes against your 3D load plan."
            : "**货代订舱单 / 提单草稿智能对单指引：**\n- 进入订单「装柜出运」页点击 **提单 / S/O 对单**，粘贴货代文本即可自动提取船名航次、ETD、提单号与箱封号。\n- 同步交叉核对总箱数、毛重/VGM 偏差、HS 编码与完箱截关衔接，防止改单费与报关退单。",
          actions: [
            { label: en ? "Open Valve B/L Check" : "打开球阀单 · 提单智能对单", case_id: "valve-de-2026", stage: 5 },
          ],
        };
      }
      if (/(装柜|排柜|货柜|容积|装载|container|load|3d)/i.test(low)) {
        return {
          engine_mode: "demo_studio",
          engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
          answer: en
            ? "**Container Utilization Review (Procurement Scope):**\n- `valve-de-2026`: Planned on **40GP** at **39.6% volume** (230/230 ctns, 8,600 kg). 3D verification confirms **20GP overflows by 63 cartons** — keep **40GP** or split shipment.\n- `flask-es-2026`: **40HQ** assigned for 2,400 pcs gift cartons; verify final gross weight before stuffing.\n- **Action**: Confirm actual factory carton dimensions on Stage 5 before locking booking."
            : "**各在途订单 3D 货柜装载率核查（采购视角）：**\n- `valve-de-2026`（工业球阀）：当前 **40GP** 全装 230/230 箱（容积率 **39.6%** / 8,600 kg）；3D 实算 **20GP 超出 63 箱**，建议维持 **40GP** 或评估拆批走柜。\n- `flask-es-2026`（保温杯）：已规划 **40HQ** 装载 2,400 只礼盒装，请装柜前复核单箱实测毛重。\n- **建议**：进入装柜测算页确认最新实测外箱尺寸，避免爆柜或超重。",
          actions: [
            { label: en ? "Open 3D Load Plan" : "打开球阀单 3D 排柜", case_id: "valve-de-2026", stage: 5 },
          ],
        };
      }
      return {
        engine_mode: "demo_studio",
        engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
        answer: en
          ? "**Procurement Action Summary:**\n- **1 Unclaimed Inquiry** in pool: `power-us-2026` (US 1024Wh Portable Power Station) requires factory quote & Class 9 DG packaging check.\n- **2 Active Factory Orders**: `valve-de-2026` (30% prepay ¥71,220 awaiting CEO release) & `flask-es-2026` (pending SGS QC scheduling)."
          : "**当前采购跟单与公海待办梳理：**\n- **待认领公海询盘（1 笔）**：`power-us-2026`（美国便携储能电源），需比价两家工厂并核实 UN38.3 / 9 类危包证。\n- **在途生产订单（2 笔）**：`valve-de-2026` 工厂 30% 预付款（¥71,220）待总经理批付；`flask-es-2026` 具备排期条件，建议尽快预约 SGS 验货。",
        actions: [
          { label: en ? "Open Power Station Inquiry" : "打开储能电源询盘", case_id: "power-us-2026", stage: 1 },
          { label: en ? "Open Valve Prepay Status" : "查看球阀单生产进度", case_id: "valve-de-2026", stage: 4 },
        ],
      };
    }

    // 2. 业务 / 总经理 / 财务视角精选场景
    if (/(催收|催款|起草|函电|邮件|draft|email|notice|remind)/i.test(low)) {
      return {
        engine_mode: "demo_studio",
        engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
        answer: en
          ? "**Drafted 70% Balance Settlement Email (`flask-es-2026` · Redline Cleared):**\n\n> Dear Lucia,\n> \n> We are pleased to share that production and export packing for your **2,400 pcs SS316 Vacuum Flasks (`flask-es-2026`)** for Valencia are complete and ready for loading.\n> \n> Per our signed Proforma Invoice, kindly arrange the **70% balance payment of EUR 39,213** at your earliest convenience and share the T/T bank slip. Once verified by our treasury team, we will immediately release the original B/L and full EU 1935/2004 compliance documents.\n> \n> Best regards,\n> Export Operations Team\n\n**Redline QA**: Passed (zero margin disclosure, aligned with 70% pre-shipment B/L release gate)."
          : "**已起草 70% 尾款催收英文函电（`flask-es-2026` · 防泄密质检通过）：**\n\n> Dear Lucia,\n> \n> We are pleased to confirm that production and export packing for your **2,400 pcs SS316 Vacuum Flasks (`flask-es-2026`)** bound for Valencia are complete and ready for vessel loading.\n> \n> Per our signed Proforma Invoice, kindly arrange the **70% balance of EUR 39,213** and share the bank slip. Upon receipt verification, we will immediately release the original B/L together with EU 1935/2004 compliance certificates.\n> \n> Best regards,\n> Export Operations Team\n\n**红线质检结果**：通过（严格匹配 70% 尾款放单条款，无底价及工厂隐私泄露）。",
        actions: [
          { label: en ? "Open Client Comms & Send" : "进入西班牙保温杯单 · 沟通页发送", case_id: "bottle-es-2026", stage: 3 },
          { label: en ? "Verify Bank Slip" : "前往收付款核销尾款", nav: "finance" },
        ],
      };
    }

    if (/(尾款|核销|水单|收汇|收款|balance|slip|payment|treasury)/i.test(low)) {
      return {
        engine_mode: "demo_studio",
        engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
        answer: en
          ? "**Pending Balance & Settlement Gate Report:**\n- **`flask-es-2026`** (CasaVerde Retail S.L., Valencia): **70% Balance EUR 39,213** pending bank slip verification (`SLIP-EUR-8821` awaiting reconciliation). **B/L release is automatically locked** until verified.\n- **`valve-de-2026`** (RheinTech GmbH, Hamburg): 30% deposit settled; factory 30% prepay **¥71,220** pending CEO approval.\n- **Recommendation**: Reconcile `SLIP-EUR-8821` in Treasury to unlock Valencia B/L release."
          : "**待核销尾款与放单门禁明细：**\n- **`flask-es-2026`**（西班牙保温杯 · 瓦伦西亚）：**70% 尾款 EUR 39,213** 待水单核销（已收到待核水单 `SLIP-EUR-8821`），**系统已自动锁定提单放行**，防止无款放货。\n- **`valve-de-2026`**（德国球阀 · 汉堡）：客户定金已到账；另有工厂 30% 预付款 **¥71,220** 待审批放款。\n- **可执行动作**：点击下方直接进入收付款台账核销水单，核销后自动解锁提单。",
        actions: [
          { label: en ? "Reconcile in Treasury" : "前往收付款核销水单", nav: "finance" },
          { label: en ? "Inspect Spain Order" : "打开西班牙保温杯单", case_id: "bottle-es-2026", stage: 4 },
        ],
      };
    }

    if (/(排柜|装柜|柜型|运费|3d|container|freight)/i.test(low)) {
      return {
        engine_mode: "demo_studio",
        engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
        answer: en
          ? "**3D Container & Freight Optimization Analysis:**\n- **`valve-de-2026`**: 230 cartons / 8,600 kg occupy **39.6% of 40GP** (zero collision). 3D simulation confirms **20GP fits only 167/230 ctns (63 overflow)** — maintain **40GP** or co-load.\n- **`power-us-2026`**: Class 9 lithium batteries (UN3480) require DG stacking clearance & axle weight check.\n- Click below to inspect live interactive 3D packing."
          : "**各单 3D 柜型配载与运费优化评估：**\n- **`valve-de-2026`**（德国球阀）：230 箱 / 8,600 kg 全装 **40GP（容积率 39.6%）**；经 3D 实算 **20GP 仅可装 167 箱（超 63 箱）**，建议维持 **40GP** 或结合客户复购拼柜。\n- **`power-us-2026`**（美国储能）：属海运 **9 类危险品（UN3480）**，排柜时需预留危包箱散热与柜门加固空间。\n- 点击下方直接打开三维排柜画布拖拽查看。",
        actions: [
          { label: en ? "Open Valve 3D Load Plan" : "打开球阀单 3D 排柜", case_id: "valve-de-2026", stage: 5 },
          { label: en ? "Open Load Calculator" : "进入独立装柜测算工具", nav: "pack" },
        ],
      };
    }

    // 默认高管/业务全局汇总（含自由输入）
    return {
      engine_mode: "demo_studio",
      engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
      answer: en
        ? "**Executive Portfolio & Margin Brief (Live Ledger):**\n- **Confirmed Contracted Value**: **$103,902** across 2 formal orders (`valve-de-2026` USD 42,842 + `flask-es-2026` EUR 56,019) · **Est. Net Profit: +$32,076 (30.9%)**.\n- **Active Inquiry Pipeline**: **$116,510** (`power-us-2026`, Los Angeles FOB, awaiting procurement claim & UL 2743 check).\n- **Priority Actions**:\n  1. Approve factory prepay ¥71,220 for `valve-de-2026`.\n  2. Reconcile EUR 39,213 balance slip to unlock `flask-es-2026` B/L."
        : "**在手正式订单金额、净利与重点风险汇总：**\n- **已确认正式合同额**：**$103,902**（含德国球阀 `USD 42,842` + 西班牙保温杯 `EUR 56,019`），**核算总净利 +$32,076（综合净利率 30.9%）**，均高于 18% 公司毛利底线。\n- **在跟商机池**：**$116,510**（美国储能电源 `power-us-2026`，待采购认领核价及确认 UL 2743 / UN3480 危包证）。\n- **建议优先处理**：① 审批 `valve-de-2026` 工厂 30% 预付款（¥71,220）；② 核销 `flask-es-2026` 尾款水单以解锁提单放行。",
      actions: [
        { label: en ? "Review Valve Prepay" : "打开德国球阀单（待审批）", case_id: "valve-de-2026", stage: 1 },
        { label: en ? "Open Treasury Ledger" : "查看收付款与水单", nav: "finance" },
        { label: en ? "Inspect US Power Inquiry" : "查看美国储能询盘", case_id: "power-us-2026", stage: 1 },
      ],
    };
  }

  async function auditOrder(order, role) {
    await sleep(480);
    const cid = order?.case_id || "";
    const en = isEn();
    const proc = isProc(role);

    if (cid === "bottle-es-2026" || cid === "flask-es-2026") {
      return {
        engine_mode: "demo_studio",
        engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
        risk_level: "medium",
        headline: en
          ? "Pre-Shipment Audit: 4/5 Passed · 70% Balance Settlement Required Before B/L Release"
          : "五维 AI 审单结论：4 项通过 · 1 项门禁拦截（70% 尾款未核销，提单锁定）",
        container_advice: en
          ? "40HQ selected for 2,400 pcs gift-box cartons; verify actual master carton weight before gate-in."
          : "已匹配 40HQ 装载 2,400 只礼盒装；装柜前复核实测单箱毛重即可按期截关。",
        findings: [
          ...(proc ? [] : [{ category: en ? "Margin" : "毛利红线", severity: "ok", title: en ? "Net margin +30.8% exceeds 18% floor" : "核算毛利率 30.8%，高于公司 18% 审批红线", action: en ? "No executive override needed." : "毛利健康，无需触发低毛利审批。" }]),
          { category: en ? "Docs" : "单证 7 项", severity: "ok", title: en ? "QT / PI / CI / PL quantities & HS 9617.00 reconciled" : "QT / PI / CI / 装箱单件数毛重与 HS 9617.00 完全吻合", action: en ? "Ready for customs broker filing." : "可直接导出带章英文全套单证交货代报关。" },
          { category: en ? "Debrand" : "规格书脱敏", severity: "ok", title: en ? "Supplier header & factory contact page stripped" : "已清除工厂页眉、Logo 与尾页联系方式", action: en ? "Client-safe datasheet synced to buyer portal." : "客户净版 PDF 已同步至买方追踪链接。" },
          { category: en ? "Compliance" : "清关合规", severity: "ok", title: en ? "EU 1935/2004 LFGB & Spain EPR cited" : "已命中欧盟 EU 1935/2004 食品接触与西班牙 EPR 规范", action: en ? "Attach test report alongside CI." : "建议随箱单附上 LFGB 材质检测报告副本。" },
          ...(proc ? [] : [{ category: en ? "Settlement" : "收汇门禁", severity: "warn", title: en ? "70% Balance EUR 39,213 pending verification" : "70% 尾款 EUR 39,213 尚未核销，系统自动锁定提单", action: en ? "Verify bank slip SLIP-EUR-8821 in Treasury to unlock B/L." : "请在「收付款」核销水单 SLIP-EUR-8821，入账后自动放行提单。" }]),
        ],
      };
    }

    if (cid === "power-us-2026") {
      return {
        engine_mode: "demo_studio",
        engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
        risk_level: "high",
        headline: en
          ? "Pre-Quote AI Risk Alert: Class 9 Lithium DG Docs & Procurement Quote Pending"
          : "五维 AI 体检预警：属 9 类锂电危包货，需补齐 UL 2743 与工厂核价",
        container_advice: en
          ? "1024Wh battery packs exceed 100Wh threshold — must declare UN3480 Class 9 DG with certified cartons."
          : "1024Wh 锂电超 100Wh 阈值，海运须按 IMDG 第 9 类危险品（UN3480）申报危包证。",
        findings: [
          { category: en ? "Compliance" : "危包合规", severity: "high", title: en ? "UN38.3, UL 2743, FCC Part 15 & Class 9 DG required" : "美国清关与海运强需 UL 2743、FCC 及 9 类危包证", action: en ? "Collect factory UN38.3 & MSDS before formal PI." : "出正式 PI 前务必向工厂索取 UN38.3 与危包性能单。" },
          { category: en ? "Sourcing" : "采购核价", severity: "warn", title: en ? "Inquiry currently unclaimed in procurement pool" : "当前处于采购公海待认领，尚未锁定工厂含税底价", action: en ? "Assign buyer to benchmark 2 compliant factories." : "请采购认领并比价至少 2 家持危包资质的电池厂。" },
          { category: en ? "3D Load" : "配载提示", severity: "info", title: en ? "450 ctns planned for 20GP / 40GP comparison" : "450 箱预估装 20GP 偏紧，建议复核危包箱堆码上限", action: en ? "Verify DG stacking limit in Stage 5." : "在装柜测算页确认单箱承重与柜门预留空间。" },
        ],
      };
    }

    // 默认含 valve-de-2026 及任意新建自建订单
    return {
      engine_mode: "demo_studio",
      engine_label: en ? "LanTu AI" : "澜途 AI 引擎",
      risk_level: "low",
      headline: en
        ? `5-Axis AI Audit Passed (${cid || "Order"}) · Margin, Docs & EU PED Compliance Verified`
        : `五维 AI 审单通过（${cid || "本单"}）· 毛利、单证与欧盟 PED 合规全部达标`,
      container_advice: en
        ? "40GP fits all 230 cartons (39.6% vol, 8,600 kg); 20GP overflows by 63 cartons — keep 40GP."
        : "当前 40GP 全装 230 箱（容积率 39.6% / 8,600 kg）；20GP 超 63 箱，维持 40GP 稳妥直装。",
      findings: [
        ...(proc ? [] : [{ category: en ? "Margin" : "毛利红线", severity: "ok", title: en ? "Net margin +28.4% safely above 18% floor" : "核算净利率 28.4%，安全高于 18% 公司红线", action: en ? "Approved for formal PI & export release." : "已满足正式签约与出运利润要求。" }]),
        { category: en ? "Docs" : "单证 7 项", severity: "ok", title: en ? "QT / PI / CI / PL SKU counts, weights & HS 8481.80 match" : "QT / PI / CI / 装箱单件数、毛重与 HS 8481.80 全部吻合", action: en ? "Zero cross-document discrepancies." : "单证零偏差，可直接用于报关与客户清关。" },
        { category: en ? "Debrand" : "规格书脱敏", severity: "ok", title: en ? "3 supplier marks & contact tail page removed" : "已自动剥离 3 处工厂抬头商标与联络尾页", action: en ? "Clean 3-page datasheet verified." : "3 页客户净版规格书已校验，无上游泄露风险。" },
        { category: en ? "Compliance" : "清关引文", severity: "ok", title: en ? "Grounded in EU PED 2014/68/EU & EN 10204 3.1" : "已命中欧盟 PED 2014/68/EU 承压指令与 3.1 材质书", action: en ? "Include signed 3.1 mill cert in shipping pack." : "出货资料包附带工厂盖章 3.1 材质检验书即可清关。" },
        ...(proc ? [] : [{ category: en ? "Payment" : "收付进度", severity: "info", title: en ? "30% deposit received; 30% factory prepay awaiting approval" : "客户 30% 定金已核销；工厂 30% 预付款待总经理批付", action: en ? "Approve prepay to lock production schedule." : "批付预付款即可锁死工厂排产交期，尾款核销后放提单。" }]),
      ],
    };
  }

  async function draftSalesReply(order, intent = "hold_price", customNote = "") {
    await sleep(420);
    const buyer = order?.stage3_qc?.customer_name || "Valued Partner";
    const first = buyer.split(/[\s(]/)[0] || "Partner";
    const cid = order?.case_id || "ORDER";
    const port = order?.stage1_sourcing?.destination_port || "destination port";
    const cur = order?.fulfillment?.currency || "USD";
    const noteLine = customNote ? `\n\nAdditionally, per your note: ${customNote}` : "";

    const templates = {
      hold_price: {
        reply_en: `Dear ${first},\n\nThank you for your feedback regarding ${cid}. Our official ${cur} quotation reflects certified SS316 raw materials, full export compliance testing, and third-party pre-shipment QC to ensure smooth customs clearance at ${port}.\n\nWhile we must hold our unit pricing to preserve these quality standards, we can prioritize your production slot and include full stamped EN 10204 3.1 / inspection documentation at no extra cost.${noteLine}\n\nPlease confirm so we can lock your production schedule.\n\nBest regards,\nExport Operations Team`,
        reply_zh: "礼貌坚守我方正式报价底线，强调 316 材质、全套清关认证与出货质检保障，并用优先排产替代降价。",
        key_points: ["坚守毛利红线不让价", "强化认证与质检价值", "提供优先排产促单"],
      },
      chase_deposit: {
        reply_en: `Dear ${first},\n\nFollowing up on Proforma Invoice ${cid} for ${port}. Our factory production line is reserved for your batch; kindly arrange the 30% T/T deposit and share the bank slip so we can immediately release raw material procurement and confirm your ETD.${noteLine}\n\nBest regards,\nExport Operations Team`,
        reply_zh: "礼貌催促买方支付 30% 定金并回传水单，说明产线已预留、到账即启动备料并锁定船期。",
        key_points: ["挂钩产线预留制造紧迫感", "明确 30% 定金水单触发排产", "零敏感信息泄露"],
      },
      chase_balance: {
        reply_en: `Dear ${first},\n\nGood news — production and export packing for ${cid} (${port}) are completed and have passed outgoing QC inspection. Per our PI terms, please arrange the 70% balance settlement and share the T/T slip so our finance team can immediately verify receipt and release the original B/L and full clearance set.${noteLine}\n\nBest regards,\nExport Operations Team`,
        reply_zh: "告知大货已检验装箱完毕，按 PI 约定催收 70% 尾款水单，明确入账后立即放行正本提单与清关资料。",
        key_points: ["质检完工增强买方信心", "紧扣 70% 尾款放单门禁", "合规专业英文商务语气"],
      },
      shipment_update: {
        reply_en: `Dear ${first},\n\nHere is the latest shipping update for ${cid} bound for ${port}: container stuffing and 3D load verification are finalized, and customs declaration is underway. We will send the vessel tracking link and clean datasheet pack as soon as the container gates in.${noteLine}\n\nBest regards,\nExport Operations Team`,
        reply_zh: "同步装柜配载完成与报关进度，预告即将推送买方实时船期追踪链接与净版规格书。",
        key_points: ["主动透明同步出运节点", "联动买方查单追踪体验", "强化专业履约信任感"],
      },
    };
    const picked = templates[intent] || templates.hold_price;
    return {
      ...picked,
      redline_passed: true,
      engine_mode: "demo_studio",
      engine_label: isEn() ? "LanTu AI" : "澜途 AI 引擎",
    };
  }

  return { isDemoTenant, shouldUseDemo, streamText, parseInquiry, buildCopilotReply, auditOrder, draftSalesReply };
})();
