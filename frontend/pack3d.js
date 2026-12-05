// 工程级 HTML5 Canvas 三维排柜渲染器（支持视角预设、滚轮缩放、SKU 高亮与鼠标悬停拾取）
window.Pack3DRenderer = (function () {
  let lastHitPolys = [];

  function pointInPoly(px, py, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i].sx, yi = pts[i].sy;
      const xj = pts[j].sx, yj = pts[j].sy;
      const intersect = ((yi > py) !== (yj > py)) && (px < (xj - xi) * (py - yi) / ((yj - yi) || 1e-6) + xi);
      if (intersect) inside = !inside;
    }
    return inside;
  }

  function shadeHex(hex, factor) {
    const c = (hex || "#3b82f6").replace("#", "");
    if (c.length !== 6) return hex;
    const r = Math.min(255, Math.max(0, Math.round(parseInt(c.slice(0, 2), 16) * factor)));
    const g = Math.min(255, Math.max(0, Math.round(parseInt(c.slice(2, 4), 16) * factor)));
    const b = Math.min(255, Math.max(0, Math.round(parseInt(c.slice(4, 6), 16) * factor)));
    return `rgb(${r},${g},${b})`;
  }

  function drawContainer(canvas, packData, state) {
    if (!canvas || !packData) return;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth || 780;
    const h = canvas.clientHeight || 390;
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // 渐变工程深色背景
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, "#0b1120");
    grad.addColorStop(1, "#111c33");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    const dims = packData.container_dims_cm;
    const L = dims.L, W = dims.W, H = dims.H;
    const yaw = state.yaw ?? 0.62;
    const pitch = state.pitch ?? 0.44;
    const zoom = state.zoom ?? 1.0;
    const maxZ = state.maxZ ?? (H + 80);
    const hlSku = state.highlightSku || "";
    const hoverKey = state.hoverKey || "";

    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    const baseScale = Math.min(w / (L * 1.12), h / (H * 1.85 + W * 0.72)) * 0.94 * zoom;
    const ox = w * 0.50;
    const oy = h * 0.60;

    function proj(px, py, pz) {
      const x = px - L / 2, y = py - W / 2, z = pz - H / 2;
      const rx = x * cy - y * sy;
      const ry = x * sy + y * cy;
      const rz = z * cp - ry * sp;
      const depth = ry * cp + z * sp;
      return { sx: ox + rx * baseScale, sy: oy - rz * baseScale, depth };
    }

    // 底板 100cm 工程标尺网格
    ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let gx = 0; gx <= L; gx += 100) {
      const a = proj(gx, 0, 0), b = proj(gx, W, 0);
      ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
    }
    for (let gy = 0; gy <= W; gy += 60) {
      const a = proj(0, gy, 0), b = proj(L, gy, 0);
      ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy);
    }
    ctx.stroke();

    // 柜门 15cm 安全红线区
    const d0 = proj(L - 15, 0, 0), d1 = proj(L - 15, W, 0), d2 = proj(L, W, 0), d3 = proj(L, 0, 0);
    ctx.fillStyle = "rgba(245, 158, 11, 0.18)";
    ctx.beginPath();
    ctx.moveTo(d0.sx, d0.sy); ctx.lineTo(d1.sx, d1.sy); ctx.lineTo(d2.sx, d2.sy); ctx.lineTo(d3.sx, d3.sy);
    ctx.closePath(); ctx.fill();

    // 绘制货箱并记录拾取多边形
    lastHitPolys = [];
    const items = (packData.placed_items || []).filter(b => b.z <= maxZ);
    const sorted = items.map(b => {
      const c = proj(b.x + b.length / 2, b.y + b.width / 2, b.z + b.height / 2);
      return { b, depth: c.depth };
    }).sort((a, b) => b.depth - a.depth);

    const facesDef = [
      { idx: [4, 5, 6, 7], shade: 1.12 },
      { idx: [0, 1, 5, 4], shade: 0.92 },
      { idx: [1, 2, 6, 5], shade: 0.76 },
      { idx: [2, 3, 7, 6], shade: 0.84 },
      { idx: [3, 0, 4, 7], shade: 0.70 },
    ];

    for (const { b } of sorted) {
      const key = `${b.sku_model}#${b.instance_id}`;
      const isFault = (b.z + b.height > H + 0.5) || (b.z > 0.5 && state.faultDemoBoxKey === key);
      const isDimmed = hlSku && b.sku_model !== hlSku;
      const isHover = hoverKey === key;
      const baseHex = isFault ? "#ef4444" : (b.color || "#3b82f6");
      const alpha = isDimmed ? 0.16 : 0.95;

      const p = [
        proj(b.x, b.y, b.z), proj(b.x + b.length, b.y, b.z),
        proj(b.x + b.length, b.y + b.width, b.z), proj(b.x, b.y + b.width, b.z),
        proj(b.x, b.y, b.z + b.height), proj(b.x + b.length, b.y, b.z + b.height),
        proj(b.x + b.length, b.y + b.width, b.z + b.height), proj(b.x, b.y + b.width, b.z + b.height),
      ];

      for (const f of facesDef) {
        const poly = f.idx.map(k => p[k]);
        ctx.beginPath();
        ctx.moveTo(poly[0].sx, poly[0].sy);
        for (let k = 1; k < 4; k++) ctx.lineTo(poly[k].sx, poly[k].sy);
        ctx.closePath();
        ctx.globalAlpha = alpha;
        ctx.fillStyle = shadeHex(baseHex, f.shade);
        ctx.fill();
        ctx.globalAlpha = isDimmed ? 0.15 : 1;
        ctx.strokeStyle = isHover ? "#ffffff" : (isFault ? "#fde047" : "rgba(15,23,42,0.65)");
        ctx.lineWidth = isHover ? 1.8 : (isFault ? 1.5 : 0.65);
        ctx.stroke();
        if (!isDimmed) lastHitPolys.push({ poly, box: b, key });
      }
    }
    ctx.globalAlpha = 1;

    // 外框与重心十字标记
    const corners = [
      proj(0,0,0), proj(L,0,0), proj(L,W,0), proj(0,W,0),
      proj(0,0,H), proj(L,0,H), proj(L,W,H), proj(0,W,H),
    ];
    ctx.strokeStyle = "rgba(148, 163, 184, 0.55)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    for (const [a, b] of [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]]) {
      ctx.moveTo(corners[a].sx, corners[a].sy); ctx.lineTo(corners[b].sx, corners[b].sy);
    }
    ctx.stroke();

    const cogPt = proj((packData.cog_x_pct / 100) * L, (packData.cog_y_pct / 100) * W, 2);
    ctx.fillStyle = "#38bdf8";
    ctx.beginPath(); ctx.arc(cogPt.sx, cogPt.sy, 4.5, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px sans-serif";
    const lblFront = window.tr ? window.tr("柜尾", "Front") : "柜尾";
    const lblDoor = window.tr ? window.tr("柜门", "Door") : "柜门";
    ctx.fillText(`${lblFront} (0cm)`, corners[0].sx - 24, corners[0].sy + 15);
    ctx.fillText(`${lblDoor} (${L}cm)`, corners[1].sx - 22, corners[1].sy + 15);
  }

  function pickBoxAt(mx, my) {
    for (let i = lastHitPolys.length - 1; i >= 0; i--) {
      if (pointInPoly(mx, my, lastHitPolys[i].poly)) return lastHitPolys[i];
    }
    return null;
  }

  return { drawContainer, pickBoxAt };
})();
