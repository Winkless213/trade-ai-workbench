/* TradeFlow 4.0 全站双向中英双语引擎（覆盖静态 UI + 动态种子数据 / 状态枚举 / 通知 / 水单理由） */
(() => {
  const STORAGE_KEY = "tradeflow_v4_prefs";
  const saved = (() => {
    try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}"); } catch { return {}; }
  })();

  window.TF_PREFS = {
    lang: saved.lang === "en" ? "en" : "zh",
    theme: saved.theme === "dark" ? "dark" : "light",
    role: ["ceo", "sales_manager", "sales", "procurement_manager", "procurement", "finance", "portal"].includes(saved.role) ? saved.role : "ceo",
  };

  window.TF_ROLES = {
    isProc: r => r === "procurement" || r === "procurement_manager",
    isSales: r => r === "sales" || r === "sales_manager",
    isSalesApprover: r => r === "ceo" || r === "sales_manager",
    isProcApprover: r => r === "ceo" || r === "procurement_manager",
    isManagerOrCeo: r => r === "ceo" || r === "sales_manager" || r === "procurement_manager",
    labelZh: r => ({
      ceo: "管理员", sales_manager: "业务经理", sales: "业务员",
      procurement_manager: "采购经理", procurement: "采购跟单", finance: "财务单证",
    }[r] || r),
    labelEn: r => ({
      ceo: "Admin", sales_manager: "Sales Mgr", sales: "Sales",
      procurement_manager: "Proc. Mgr", procurement: "Buyer", finance: "Finance",
    }[r] || r),
  };

  window.savePrefs = function savePrefs(patch) {
    Object.assign(window.TF_PREFS, patch);
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(window.TF_PREFS)); } catch {}
    document.documentElement.setAttribute("data-theme", window.TF_PREFS.theme);
    document.documentElement.setAttribute("lang", window.TF_PREFS.lang === "en" ? "en" : "zh-CN");
    document.title = window.TF_PREFS.lang === "en" ? "TradeFlow · AI Export Workbench" : "澜途 TradeFlow · AI 外贸协作工作台";
  };
  window.savePrefs({});

  const DICT = {
    brandSub: ["AI 外贸协作工作台", "AI Export Workbench"],
    navOrders: ["询盘与订单", "Inquiries & Orders"],
    navFinance: ["收付款", "Treasury"],
    navMaster: ["客商与商品", "Directory"],
    navDebrand: ["规格书清理", "Datasheet Clean"],
    navPack: ["装柜测算", "Load Planner"],
    navPortal: ["买家查单", "Tracking"],
    navAdmin: ["设置", "Settings"],
    role_ceo: ["总经理", "CEO"],
    role_sales: ["业务员", "Sales"],
    role_procurement: ["采购跟单", "Buyer"],
    role_portal: ["买家视角", "Buyer"],
    newOrder: ["新建询盘", "New Inquiry"],
    tab1: ["核价", "Pricing"],
    tab2: ["规格书", "Datasheet"],
    tab3: ["沟通", "Messages"],
    tab4: ["排产收付", "Fulfillment"],
    tab5: ["装柜出运", "Shipping"],
    docQT: ["报价单 QT", "Quotation"],
    docPI: ["形式发票 PI", "Proforma"],
    docCI: ["商业发票 CI", "Invoice"],
    docPack: ["装柜单", "Load Plan"],
    profitIsolated: ["当前为采购视图，客户报价与毛利已隐藏", "Procurement view · client pricing hidden"],
    statusMap: {
      "待核价": "Pending Costing", "公海待认领核价": "Unclaimed in Pool", "待认领核价": "Unclaimed", "待采购寻源报价": "Awaiting Sourcing Quote",
      "待收定金核价": "Awaiting Deposit", "待采购核价": "Dispatched to Buyer",
      "采购已回盘": "Offer Submitted", "驳回重报中": "Re-quote Requested", "定金已到账": "Deposit Verified",
      "工厂排产中": "In Production", "生产质检中": "QC Inspection", "待收尾款装船": "Awaiting 70% Balance",
      "尾款已结清": "Balance Cleared", "已电放完结": "Released & Closed", "已安全回退待核价": "Rolled Back", "已回退待核价": "Returned for Costing",
      "报价沟通中": "Negotiating", "待订舱装柜": "Ready to Book", "已定稿出单": "Finalized", "海外客户（已隐藏）": "Overseas Buyer (Hidden)",
    },
  };

  const PORTAL_STAGES = {
    Processing: ["处理备货中", "Processing"],
    Shipped: ["海运在途", "Shipped"],
    Arrived: ["已抵港放行", "Arrived"],
  };
  const PROD_STAGES = {
    not_started: ["未排产", "Pre-Order"],
    placed: ["已下单", "Placed"], scheduled: ["排期中", "Scheduled"], sampling: ["封样中", "Sampling"],
    batch: ["大货中", "Batch"], qc: ["验货中", "QC"], packed: ["已完箱", "Packed"],
  };
  const SHIP_STAGES = {
    Pending: ["待订舱", "Pending"], Booked: ["已订舱", "Booked"], Loaded: ["已装船", "Loaded"],
    InTransit: ["海运在途", "InTransit"], Released: ["已电放", "Released"],
  };
  const ORDER_EN = {
    "valve-de-2026": "Germany SS316 Ball Valve FCL Export",
    "bottle-es-2026": "Spain Insulated Flask Gift Box FCL",
    "power-us-2026": "USA Portable Power Station DG FCL",
  };
  const PHRASE_EN = [
    ["汉堡港 (Hamburg)", "Hamburg, DE"], ["瓦伦西亚港 (Valencia)", "Valencia, ES"], ["洛杉矶港 (Los Angeles)", "Los Angeles, US"],
    ["德国 (Germany)", "Germany"], ["西班牙 (Spain)", "Spain"], ["美国 (USA)", "United States"],
    ["FOB 宁波", "FOB Ningbo"], ["FOB 上海", "FOB Shanghai"], ["FOB 深圳盐田", "FOB Yantian"],
    ["20尺标准干货柜", "20ft Standard Dry"], ["40尺标准干货柜", "40ft Standard Dry"], ["20尺普柜", "20ft Standard Dry"], ["40尺普柜", "40ft Standard Dry"], ["40尺高柜", "40ft High Cube"], ["45尺高柜", "45ft High Cube"],
    ["整柜重心位于柜长 ", "Container CoG is at "], [" 处，偏离中部较多，请复核轴荷/偏载风险。", " along length; verify axle load balance."],
    ["新建订单 ", "Created order "], ["巡检命中 ", "Overdue scan matched "], [" 项提醒", " alerts"],
    ["新单派发：", "New Order Dispatched: "], ["业务员创建了 ", "Sales created "], ["，请核实供方成本与交期", "; please verify supplier cost & lead time"],
    ["总经办与资金审批", "Executive & Treasury"], ["国际业务一部", "Export Sales Dept."], ["供应链采购与跟单部", "Procurement & Follow-up"],
    ["林总 (Lin)", "Lin (CEO)"], ["老陈 (Chen)", "Chen (Buyer)"], ["小周 (Zhou)", "Zhou (Customs)"],
    ["欧盟 CBAM 碳关税与 EN 10204 3.1 材质单年度核查提醒", "EU CBAM Carbon Tariff & EN 10204 3.1 Mill Cert Annual Compliance Notice"],
    ["年末美西航线舱位收紧，UN38.3 锂电危包证请提前 10 天锁定", "US West Coast space tight: lock UN38.3 DG packaging cert 10 days ahead"],
    ["待核销候选 +10", "Candidate +10"], ["付款人精确命中客户与公司 +50", "Exact payer & company match +50"],
    ["付款人命中客户主体名称 +35", "Payer entity match +35"], ["附言命中订单/发票编号 +30", "Ref hit Order/PI No. +30"],
    ["7日内近期到账 +15", "Within 7 days +15"], ["30日内到账 +5", "Within 30 days +5"],
    ["待批付工厂预付款：", "Prepay Approval Needed: "], ["完箱催收尾款：", "Packed · Collect Balance: "], ["新询盘待核价：", "New RFQ Pending Costing: "], ["公海新询盘待认领：", "Pool RFQ Unclaimed: "], ["新询盘待认领：", "New RFQ Unclaimed: "], ["北美储能电源 450 箱进入采购公海池，请认领后核实危包交期", "450 ctns US power station in public pool; claim to verify DG lead time"], ["北美储能电源 450 箱待采购认领，请认领后核实危包交期", "450 ctns US power station awaiting claim; verify DG lead time"],
    ["国际业务二部", "Export Sales II"], ["供应链采购跟单部", "Procurement & Follow-up"], ["林总 (CEO)", "Lin (CEO)"],
    ["温州精锻阀门 30% 备料款已超 3 天待总经理审批放款", "30% factory prepay pending CEO disbursement (>3d)"],
    ["采购已完成 SGS 验货打托 (Packed)，请向 CasaVerde 催收 70% 尾款", "SGS QC & palletizing (Packed) completed; collect 70% balance"],
    ["北美储能电源 450 箱需核实 UN38.3 与危包证交期", "Verify UN38.3 & DG cert lead time for 450 cartons"],
    ["核销 30% 定金", "Verified 30% deposit"], ["昨天", "Yesterday"], ["刚刚", "Just now"],
    ["跟进 Marcus Weber 确认阀门 70% 尾款水单", "Follow up Marcus Weber on 70% balance bank slip"],
    ["核对宁波港截单时间与商检通关单", "Confirm Ningbo SI cutoff & customs inspection sheet"],
    ["温州精锻阀门厂", "Wenzhou Precision Valve Works"], ["浙江瓯海流体装备", "Zhejiang Ouhai Fluid Tech"],
    ["温州华锻阀业", "Wenzhou Huaduan Valve"], ["浙江永瑞流体", "Zhejiang Yongrui Fluid"], ["沧州低价阀门商行", "Cangzhou Low-Cost Valve"],
    ["玉环小型配件厂", "Yuhuan Small Fittings"], ["宁波气动配套", "Ningbo Pneumatic Tech"],
    ["永康清泉杯业", "Yongkang Qingquan Drinkware"], ["台州恒温器皿", "Taizhou Thermo Ware"], ["揭阳尾单百货行", "Jieyang Clearance Sundries"],
    ["义乌彩印包材", "Yiwu Color Packaging"], ["深圳启能储能", "Shenzhen Qineng Energy"], ["东莞光翼新能源", "Dongguan SolarWing Tech"],
    ["惠州蓝盾电源", "Huizhou BlueShield Power"], ["中山小作坊电源", "Zhongshan Generic Workshop"],
    ["自有光谱仪，可出 EN 10204 3.1 材质单", "In-house PMI spectrometer; issues EN 10204 3.1 mill cert"],
    ["带欧盟 PED 认证，单价偏高 8.7%", "Holds EU PED CE cert; unit price +8.7%"],
    ["德标模具齐全，交期稍紧", "Complete DIN flange tooling; tight lead time"],
    ["材质不符且无 3.1 证书", "Wrong grade (carbon steel) & no 3.1 cert"], ["非工业法兰规格", "Non-industrial threaded spec"],
    ["具备 SGS EC 1935/2004 重金属迁移报告", "Holds SGS EC 1935/2004 migration report"],
    ["支持西语 EPR 环保标识丝印", "Supports Spanish EPR recycling silk-print"], ["喷塑良率高，适合大货", "High powder-coat yield for bulk"],
    ["201 材质无法通过欧盟重金属迁移测试", "SUS201 fails EU migration test"],
    ["全套美规 UL 2743 + 危包证齐全，支持 UN3480 申报", "Full UL 2743 + Class 9 DG cert ready for UN3480"],
    ["与 1024Wh 主机端口直插匹配", "Plug-and-play MC4 match for 1024Wh unit"], ["价格低 3.8% 但危包证排期长", "3.8% cheaper but slow DG cert queue"],
    ["无 UL 2743 与 UN38.3，海运危包拒收", "Missing UL 2743 & UN38.3; rejected by carriers"],
    ["德国管道分销商询盘 304/316 不锈钢法兰球阀（DN50/DN80/DN100）共 480 台，要求 EN 10204 3.1 材质单及 PED CE 文件，4 周内出运。", "German distributor RFQ for 480 pcs SS304/316 flanged ball valves (DN50/80/100) requiring EN 10204 3.1 mill certs & PED CE within 4 weeks."],
    ["西班牙连锁家居品牌采购 500ml/750ml 316 双层真空保温杯与环保彩盒，共 9,600 只，须满足 EC 1935/2004 与西班牙 EPR 包装标识。", "Spanish retail chain RFQ for 9,600 pcs 500/750ml SUS316 vacuum flasks + FSC gift boxes complying with EC 1935/2004 & Spain EPR."],
    ["美国户外租赁商采购 1024Wh LiFePO4 便携电源 240 台及 200W 折叠太阳能板 240 套，须具备 UL 2743、FCC Part 15、UN38.3 及海运 9 类危包证。", "US rental fleet RFQ for 240 pcs 1024Wh LiFePO4 stations + 240 sets 200W solar panels requiring UL 2743, FCC Part 15, UN38.3 & Class 9 DG."],
    ["1) DN80 SS316 球阀底价 USD 68/pc（MOQ 200），严禁未经审批破底价；2) 交期最短 18 天，严禁口头承诺 10 天发货；3) 必须强调随货提供 EN 10204 3.1 与 PED DoC。", "1) Floor price USD 68/pc for DN80 SS316 (MOQ 200); 2) Min lead time 18 days (never promise 10d); 3) Confirm EN 10204 3.1 & PED DoC included."],
    ["1) 不可把 304 混说成 316；2) 必须说明西班牙 EPR 注册号由进口商提供、我司配合印制西语分类图标；3) 500ml 底价 USD 4.65。", "1) Never conflate SUS304 with SUS316; 2) Importer provides Spain EPR ID & we print recycling icons; 3) 500ml floor price USD 4.65."],
    ["1) 超过 100Wh 锂电严禁建议客户按普货瞒报；2) 必须提供 UN38.3、MSDS、危包证及 UL 2743 / FCC 报告；3) 240 台 FOB 深圳主机底价 USD 288。", "1) Strictly forbid declaring >100Wh batteries as general cargo; 2) Full UN38.3, MSDS, DG Class 9, UL 2743 & FCC; 3) Floor USD 288 FOB Shenzhen."],
    ["500ml-磨砂黑", "500ml-MatteBlack"], ["750ml-冰川蓝", "750ml-GlacierBlue"], ["FSC-RD1055礼盒", "FSC-RD1055-Box"],
    ["LFGB硅胶密封盖", "LFGB-Silicone-Lid"], ["EVA-1024Wh专用", "EVA-1024Wh-Case"],
    ["线下验厂", "Factory Audit"], ["货代运价表", "Freight Tariff"],
    ["报价低于底价：", "Below-floor price: "], ["交期不足：", "Insufficient lead time: "], ["合规风险：", "Compliance risk: "],
    ["破底价风险：", "Below-floor price risk: "], ["交期透支风险：", "Lead-time violation: "], ["合规红线：", "Compliance redline: "],
    ["草稿报价", "Draft quote"], ["低于本单核定底价", "is below approved floor"], ["低于公司底线", "is below approved floor"], ["承诺", "Promised"], ["天短于工厂最短生产周期", "days < min factory lead time"],
    ["包含违规瞒报普货或越界代办承诺", "Contains illegal general-cargo misdeclaration or unauthorized EPR promise"],
    ["欧盟承压设备指令 PED 2014/68/EU 与 CE 符合性声明", "EU Pressure Equipment Directive PED 2014/68/EU & CE DoC"],
    ["公称通径 DN > 25 且最大允许压力 PS > 0.5 bar 的工业管道球阀出口欧盟，须满足 PED 2014/68/EU 分类要求：Cat I 及以上须附 CE 标志、EU DoC（符合性声明）及 EN 10204 3.1 材质证明书。", "Industrial ball valves (DN > 25, PS > 0.5 bar) exported to the EU must comply with PED 2014/68/EU: Cat I+ requires CE marking, EU DoC & EN 10204 3.1 mill certificates."],
    ["欧盟工业阀门常规最惠国关税与原产地文件", "EU Industrial Valve MFN Tariff & Certificate of Origin"],
    ["HS 8481.80 工业钢制球阀进入德国（EU TARIC）常规 MFN 进口关税参考档为 2.2%，清关需随附商业发票、装箱单、提单及非优惠原产地证（CO），具体税率以报关当日 TARIC 核定为准。", "HS 8481.80 steel ball valves entering Germany (EU TARIC) carry a 2.2% MFN reference tariff; clearance requires CI, PL, B/L & non-preferential CO."],
    ["欧盟食品接触材料 EC 1935/2004 与不锈钢重金属迁移测试", "EU Food Contact EC 1935/2004 & Heavy Metal Migration Test"],
    ["出口西班牙及欧盟市场的不锈钢保温瓶（HS 9617.00）须符合 EC 1935/2004 食品接触框架法规及 CoE CM/Res(2013)9 金属释放限值（铬、镍、锰迁移测试），硅胶密封圈须满足 EU 10/2011 或德国 LFGB 挥发物要求。", "Stainless vacuum flasks (HS 9617.00) exported to Spain/EU must pass EC 1935/2004 & CoE CM/Res(2013)9 Cr/Ni/Mn migration limits plus LFGB silicone seal volatiles."],
    ["西班牙皇家法令 RD 1055/2022 包装延伸生产者责任（EPR）", "Spain Royal Decree RD 1055/2022 Packaging EPR"],
    ["向西班牙投放零售包装商品须遵守 Royal Decree 1055/2022：进口商或合规代表须完成包装 EPR 注册号登记，消费级彩盒外包装需标注西班牙语垃圾分类回收标识。", "Retail packaging placed in Spain must comply with RD 1055/2022: importer registers EPR ID and retail gift boxes display Spanish waste-sorting icons."],
    ["美国商用便携电源 UL 2743 安全认证与 FCC Part 15 EMC 要求", "US Portable Power Station UL 2743 Safety & FCC Part 15 EMC"],
    ["出口美国的商用锂电便携电源（HS 8507.60）须具备 UN38.3 航空/海运危包运输鉴定及 MSDS；美国商超与分销渠道准入要求提供 UL 2743 安全测试报告及 FCC Part 15 Subpart B 电磁兼容认证。", "Commercial Li-ion power stations (HS 8507.60) exported to the US require UN38.3, MSDS, UL 2743 safety report & FCC Part 15 Subpart B EMC."],
    ["锂离子电池海运第 9 类危险品（UN3480/UN3481）装箱与危包证", "IMDG Class 9 Lithium Battery (UN3480) DG Packaging Certificate"],
    ["单体或额定能量超过 100Wh 的锂离子电源海运出口须按 IMDG Code 第 9 类危险品申报（UN3480），须提供危包证（性能单+使用鉴定结果单），单箱毛重与堆码承重须满足危包箱认证上限。", "Lithium power packs >100Wh shipped by sea must be declared under IMDG Class 9 (UN3480) with certified DG packaging certificates and stack-load limits."],
    ["SGS 抽检 200 只保温性能与西语彩盒印刷合格，已打托缠膜入仓", "SGS AQL passed on 200 pcs vacuum retention & ES giftbox; palletized in warehouse"],
    ["光谱仪复测 SS316 钼含量达标，EN 10204 3.1 炉批号证书已核对", "PMI spectrometer verified SS316 Mo content; EN 10204 3.1 heat cert checked"],
    ["海外客户（已隐藏）", "Overseas Buyer (Hidden)"], ["海外客户 (权限隔离隐藏)", "Overseas Buyer (Hidden)"],
  ];

  window.t = key => (DICT[key] ? DICT[key][window.TF_PREFS.lang === "en" ? 1 : 0] : key);
  window.tr = (zh, en) => (window.TF_PREFS.lang === "en" ? en : zh);
  window.tStatus = st => (window.TF_PREFS.lang === "en" ? (DICT.statusMap[st] || window.tAuto(st)) : st);
  window.tPortalStage = s => (PORTAL_STAGES[s] ? PORTAL_STAGES[s][window.TF_PREFS.lang === "en" ? 1 : 0] : s);
  window.tProdStage = s => (PROD_STAGES[s] ? PROD_STAGES[s][window.TF_PREFS.lang === "en" ? 1 : 0] : s);
  window.tShipStage = s => (SHIP_STAGES[s] ? SHIP_STAGES[s][window.TF_PREFS.lang === "en" ? 1 : 0] : s);
  window.tOrderTitle = o => (window.TF_PREFS.lang === "en" ? (ORDER_EN[o?.case_id] || window.tAuto(o?.title || "")) : (o?.title || ""));
  window.tAuto = str => {
    let out = String(str ?? "");
    if (window.TF_PREFS.lang !== "en" || !out) return out;
    for (const [zh, en] of PHRASE_EN) {
      if (out.includes(zh)) out = out.split(zh).join(en);
    }
    return out;
  };
  window.tPort = p => window.tAuto(p);
})();
