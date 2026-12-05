/* TradeFlow 极简商业登录/注册页 + 外部买家查单页（低密度、高留白、零技术黑话） */
window.AuthSaasView = (() => {
  const esc = s => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function renderMiniControls() {
    return `
      <div style="display:flex;align-items:center;gap:8px">
        <button class="lang-switch" id="extLangBtn" data-lang="${window.TF_PREFS.lang}" type="button" aria-label="Language">
          <span class="lang-thumb" aria-hidden="true"></span>
          <span class="lang-opt" data-opt="zh">中</span>
          <span class="lang-opt" data-opt="en">EN</span>
        </button>
        <button class="icon-btn theme-btn" id="extThemeBtn" type="button" aria-label="Theme">${window.TF_PREFS.theme === "dark" ? icon("sun", 15) : icon("moon", 15)}</button>
      </div>`;
  }

  function renderAuthGate(authState) {
    const isReg = authState.mode === "register";
    return `
      <div class="auth-shell">
        <div class="auth-topbar">
          <a href="#/" class="lp-brand">
            ${brandMark(30)}
            ${brandWordmark()}
          </a>
          ${renderMiniControls()}
        </div>

        <div class="auth-center">
          <div class="auth-card">
            <div style="text-align:center;margin-bottom:6px">
              <div class="auth-brand-crest">${brandMark(42)}</div>
              <h1 style="margin:0;font-size:20px;font-weight:600;letter-spacing:0.015em">${isReg ? tr("注册 澜途 · TradeFlow", "Create Account") : tr("登录 澜途 · TradeFlow", "Sign in to TradeFlow")}</h1>
            </div>

            ${!isReg ? `
              <div style="display:grid;gap:12px">
                <div>
                  <label class="field-lbl">${tr("企业邮箱", "Work Email")}</label>
                  <input id="auEmail" type="email" class="input-inline full-w" value="${esc(authState.email || "")}" placeholder="name@company.com" autocomplete="username" />
                </div>
                <div>
                  <label class="field-lbl">${tr("密码", "Password")}</label>
                  <input id="auPass" type="password" class="input-inline full-w" value="${esc(authState.password || "")}" placeholder="${tr("请输入登录密码", "Enter your password")}" autocomplete="current-password" />
                </div>
                <button type="button" class="btn primary full" id="auLoginBtn" style="height:38px">${tr("登录企业空间", "Sign in")}</button>
              </div>

              <div class="auth-switch-row">
                <span class="sub-hint">${tr("还没有企业账号？", "New to TradeFlow?")}</span>
                <button type="button" class="back-link" data-auth-mode="register">${tr("免费创建企业空间", "Create company workspace")}</button>
              </div>
              <div class="auth-demo-bar">
                <button type="button" class="btn ghost full" id="auDemoBtn" style="height:36px">${tr("体验演示空间", "Try Demo Workspace")}</button>
              </div>` : `
              <div style="display:grid;gap:12px">
                <div>
                  <label class="field-lbl">${tr("邮箱", "Email")}</label>
                  <input id="regEmail" type="email" class="input-inline full-w" placeholder="name@company.com" autocomplete="email" />
                </div>
                <div>
                  <label class="field-lbl">${tr("设置密码", "Password")}</label>
                  <input id="regPass" type="password" class="input-inline full-w" placeholder="${tr("至少 8 位", "At least 8 characters")}" autocomplete="new-password" />
                </div>
                <button type="button" class="btn primary full" id="auRegisterBtn" style="height:38px">${tr("免费注册", "Sign up")}</button>
              </div>

              <div class="auth-switch-row">
                <span class="sub-hint">${tr("已有账号？", "Already have an account?")}</span>
                <button type="button" class="back-link" data-auth-mode="login">${tr("返回登录", "Sign in")}</button>
              </div>`}
          </div>
        </div>
      </div>`;
  }

  function renderPublicTrackPage(trackData, shareToken, isPreviewFromErp) {
    if (!trackData || trackData.error) {
      return `<div class="auth-shell"><div class="auth-center"><div class="auth-card" style="text-align:center"><h2 style="margin:0">${tr("链接无效或已过期", "Link unavailable")}</h2><p class="sub-hint">${esc(trackData?.error || "")}</p></div></div></div>`;
    }
    const stages = ["Processing", "Shipped", "Arrived"];
    const pubStage = trackData.public_stage || "Processing";
    return `
      <div style="min-height:100vh;background:var(--bg)">
        <header class="top-header">
          <div class="top-left">
            ${brandMark(28)}
            <strong>${esc(tr(trackData.exporter_name_zh || "澜途 TradeFlow", trackData.exporter_name_en || "TradeFlow"))}</strong>
          </div>
          <div style="display:flex;align-items:center;gap:8px">
            ${isPreviewFromErp ? `<button class="btn sm" id="backToErpBtn">← ${tr("返回", "Back")}</button>` : ""}
            ${renderMiniControls()}
          </div>
        </header>

        <div class="page-viewport" style="max-width:980px;padding-top:28px">
          <div class="split-7-5">
            <div class="panel-card">
              <div class="card-head">
                <h3>#${esc(trackData.case_id)} · ${esc(tPort(trackData.destination || ""))}</h3>
                <span class="badge info">${esc(tPortalStage(pubStage))}</span>
              </div>
              <div class="step-track">
                ${stages.map((s, idx) => `<span class="step-pill ${stages.indexOf(pubStage) > idx ? "done" : (pubStage === s ? "current" : "")}">${idx + 1}. ${esc(tPortalStage(s))}</span>`).join("")}
              </div>
              <div class="subtle-box form-grid-2" style="font-size:12.5px">
                <div><span class="sub-hint">${tr("船名航次", "Vessel")}</span><div style="font-weight:600">${esc(trackData.vessel_voyage || "—")}</div></div>
                <div><span class="sub-hint">${tr("预计开船", "ETD")}</span><div style="font-weight:600">${esc(trackData.etd || "—")}</div></div>
                <div style="grid-column:1 / -1"><span class="sub-hint">${tr("提单状态", "B/L")}</span><div style="font-weight:600">${esc(trackData.bl_no || tr("待放单", "Pending"))}</div></div>
              </div>
              <div class="table-scroll">
                <table class="data-table">
                  <thead><tr><th>${tr("型号", "Model")}</th><th>${tr("商品", "Item")}</th><th>${tr("数量", "Qty")}</th></tr></thead>
                  <tbody>${(trackData.bom_summary || []).map(b => `<tr><td><code>${esc(b.model)}</code></td><td>${esc(tr(b.name_zh || b.name_en, b.name_en))}</td><td>${b.qty} ${esc(tr(b.unit_zh || b.unit_en, b.unit_en || "PCS"))}</td></tr>`).join("")}</tbody>
                </table>
              </div>
              ${trackData.clean_pdf_url ? `<div><a class="btn primary sm" href="${esc(trackData.clean_pdf_url)}" download>${icon("fileShield", 14)} ${tr("下载规格书", "Download PDF")}</a></div>` : ""}
            </div>

            <div class="panel-card">
              <div class="card-head"><h3>${tr("联系业务员", "Contact Sales")}</h3></div>
              <input id="trkBuyer" class="input-inline" placeholder="${tr("您的姓名或公司", "Your name / company")}" />
              <input id="trkProduct" class="input-inline" placeholder="${tr("新询价商品或留言内容", "Product or message")}" />
              <input id="trkQty" class="input-inline" placeholder="${tr("预计数量（选填）", "Quantity (optional)")}" />
              <button class="btn primary" id="trkSubmitBtn" data-token="${esc(shareToken)}">${icon("send", 14)} ${tr("发送", "Send")}</button>
            </div>
          </div>
        </div>
      </div>`;
  }

  function renderInvitePage(invData, token) {
    const valid = invData && !invData.error && invData.status === "pending";
    const roleMap = { ceo: tr("管理员", "Admin"), sales_manager: tr("业务经理", "Sales Manager"), sales: tr("业务员", "Sales"), procurement_manager: tr("采购经理", "Procurement Manager"), procurement: tr("采购跟单", "Buyer"), finance: tr("财务单证", "Finance") };
    return `
      <div class="auth-shell">
        <div class="auth-topbar">
          <a href="#/" class="lp-brand">
            ${brandMark(30)}
            ${brandWordmark()}
          </a>
          ${renderMiniControls()}
        </div>
        <main class="auth-center">
          <div class="auth-card">
            ${!valid ? `
              <div style="text-align:center">
                <h2 style="margin:0;font-size:20px">${tr("邀请链接无效或已过期", "Invitation Unavailable")}</h2>
                <p class="sub-hint" style="margin:8px 0 0">${esc(invData?.error || invData?.status || "")}</p>
              </div>
              <a href="#/login" class="btn primary full-w" style="text-decoration:none">${tr("返回登录", "Back to Sign in")}</a>` : `
              <div style="text-align:center">
                <h2 style="margin:0;font-size:20px">${tr("加入企业空间", "Join Workspace")}</h2>
                <p class="sub-hint" style="margin:6px 0 0">${esc(tr(invData.tenant_zh, invData.tenant_en))} · ${esc(roleMap[invData.role] || invData.role)}</p>
              </div>
              <div class="subtle-box" style="font-size:12.5px">
                <div><span class="sub-hint">${tr("受邀邮箱", "Email")}:</span> <strong>${esc(invData.email)}</strong></div>
                <div><span class="sub-hint">${tr("邀请人", "Invited by")}:</span> ${esc(invData.invited_by)}</div>
              </div>
              <div style="display:grid;gap:10px">
                <div><label class="field-lbl">${tr("您的姓名", "Full Name")}</label><input id="invNameInp" class="input-inline full-w" placeholder="${tr("输入姓名", "Your name")}" /></div>
                <div><label class="field-lbl">${tr("设置登录密码", "Set Password")}</label><input id="invPassInp" type="password" class="input-inline full-w" placeholder="${tr("至少 8 位密码", "At least 8 characters")}" /></div>
                <button class="btn primary full-w" id="invAcceptBtn" data-invite-token="${esc(token)}" type="button">${tr("完成入职并进入工作台", "Accept & Enter Workspace")}</button>
              </div>`}
          </div>
        </main>
      </div>`;
  }

  return { renderAuthGate, renderPublicTrackPage, renderInvitePage };
})();
