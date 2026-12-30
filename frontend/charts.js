// Real-data SVG charts and interactive knowledge graph renderer (zero external CDN)

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

export function renderBarChart(entries, { color = "#2563eb", maxVal = null, height = 220 } = {}) {
  if (!entries.length) {
    return `<div class="subtle" style="padding:20px 0;">No data available yet.</div>`;
  }
  const computedMax = maxVal ?? Math.max(1, ...entries.map((e) => Number(e.value) || 0));
  const width = 560;
  const padL = 120;
  const padR = 56;
  const rowH = Math.max(24, Math.min(34, Math.floor((height - 20) / entries.length)));
  const svgH = entries.length * rowH + 20;
  const barArea = width - padL - padR;

  const rows = entries.map((e, i) => {
    const val = Number(e.value) || 0;
    const bw = Math.max(2, (val / computedMax) * barArea);
    const y = 12 + i * rowH;
    return `
      <text x="${padL - 8}" y="${y + 15}" text-anchor="end" font-size="11" fill="currentColor" opacity="0.85">${escapeHtml(e.label)}</text>
      <rect x="${padL}" y="${y + 3}" width="${bw.toFixed(1)}" height="${rowH - 10}" rx="4" fill="${e.color || color}" />
      <text x="${padL + bw + 6}" y="${y + 15}" font-size="11" font-weight="600" fill="currentColor">${escapeHtml(e.display ?? val)}</text>
    `;
  }).join("");
  return `<svg viewBox="0 0 ${width} ${svgH}" width="100%" style="max-height:${height + 80}px;display:block;">${rows}</svg>`;
}

export function renderGroupedBenchmarkSvg(rows) {
  if (!rows || !rows.length) return `<div class="subtle">No benchmark data yet.</div>`;
  const w = 780;
  const h = 290;
  const padL = 48;
  const padB = 56;
  const padT = 32;
  const cw = w - padL - 20;
  const ch = h - padB - padT;
  const gw = cw / rows.length;
  const bw = Math.min(24, gw * 0.24);
  const series = [
    { key: "recall_at_5", label: "Recall@5", color: "#2563eb" },
    { key: "mrr", label: "MRR", color: "#0d9488" },
    { key: "ndcg_at_5", label: "nDCG@5", color: "#7c3aed" },
  ];

  const legend = series.map((s, idx) =>
    `<rect x="${padL + idx * 105}" y="8" width="11" height="11" rx="2" fill="${s.color}"/>` +
    `<text x="${padL + idx * 105 + 16}" y="18" font-size="11" fill="currentColor">${s.label}</text>`
  ).join("");

  const grid = [0, 0.2, 0.4, 0.6, 0.8, 1.0].map((v) => {
    const y = padT + ch * (1 - v);
    return `<line x1="${padL}" y1="${y}" x2="${w - 20}" y2="${y}" stroke="var(--border)" stroke-width="1"/>` +
           `<text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10" fill="currentColor" opacity="0.65">${v.toFixed(1)}</text>`;
  }).join("");

  const bars = rows.map((r, i) => {
    const gx = padL + i * gw + (gw - (bw * 3 + 6)) / 2;
    const bHtml = series.map((s, bi) => {
      const val = Math.max(0, Math.min(1, Number(r[s.key] || 0)));
      const bh = ch * val;
      const x = gx + bi * (bw + 3);
      const y = padT + ch - bh;
      return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${s.color}"><title>${r.strategy} ${s.label}: ${val.toFixed(3)}</title></rect>`;
    }).join("");
    const cx = padL + i * gw + gw / 2;
    return `${bHtml}<text x="${cx.toFixed(1)}" y="${h - 32}" text-anchor="middle" font-size="11" font-weight="600" fill="currentColor">${escapeHtml(r.strategy)}</text>` +
           `<text x="${cx.toFixed(1)}" y="${h - 17}" text-anchor="middle" font-size="9.5" fill="currentColor" opacity="0.65">${Number(r.p50_latency_ms || 0).toFixed(1)} ms</text>`;
  }).join("");

  return `<svg viewBox="0 0 ${w} ${h}" width="100%" style="display:block;">${legend}${grid}${bars}</svg>`;
}

export function renderKnowledgeGraphSvg(graphData) {
  const nodes = (graphData?.nodes || []).slice(0, 60);
  const edges = graphData?.edges || [];
  if (!nodes.length) {
    return `<div class="subtle" style="padding:36px;text-align:center;">No authorized graph nodes found in this workspace.</div>`;
  }
  const w = 860;
  const h = 480;
  const cx = w / 2;
  const cy = h / 2;

  const typeColor = {
    regulation: "#2563eb",
    regulator: "#0f766e",
    payment_rail: "#7c3aed",
    standard: "#0891b2",
    metric_control: "#b45309",
    control: "#15803d",
    risk: "#b91c1c",
    process: "#4f46e5",
    document: "#64748b",
  };

  // Place entities on inner rings and documents on outer ring for crisp readability
  const coreNodes = nodes.filter((n) => n.type !== "document");
  const docNodes = nodes.filter((n) => n.type === "document");
  const pos = new Map();

  coreNodes.forEach((n, i) => {
    const angle = (2 * Math.PI * i) / Math.max(1, coreNodes.length);
    const radius = i % 2 === 0 ? 135 : 190;
    pos.set(n.id, { x: cx + Math.cos(angle) * radius * 1.35, y: cy + Math.sin(angle) * radius * 0.92, node: n });
  });
  docNodes.forEach((n, i) => {
    const angle = (2 * Math.PI * i) / Math.max(1, docNodes.length) + 0.15;
    pos.set(n.id, { x: cx + Math.cos(angle) * 355, y: cy + Math.sin(angle) * 208, node: n });
  });

  const edgeSvg = edges.map((e) => {
    const s = pos.get(e.source);
    const t = pos.get(e.target);
    if (!s || !t) return "";
    const stroke = e.relation === "MENTIONS" ? "var(--border)" : "#60a5fa";
    const sw = e.relation === "MENTIONS" ? 0.9 : 1.7;
    const op = e.relation === "MENTIONS" ? 0.45 : 0.78;
    return `<line class="kg-edge" data-src="${escapeHtml(e.source)}" data-dst="${escapeHtml(e.target)}" x1="${s.x.toFixed(1)}" y1="${s.y.toFixed(1)}" x2="${t.x.toFixed(1)}" y2="${t.y.toFixed(1)}" stroke="${stroke}" stroke-width="${sw}" opacity="${op}"><title>${escapeHtml(e.relation)}: ${escapeHtml(e.evidence)}</title></line>`;
  }).join("");

  const nodeSvg = [...pos.entries()].map(([id, p]) => {
    const n = p.node;
    const r = n.type === "document" ? 6 : Math.min(18, 8 + Math.sqrt(Number(n.degree || 1)) * 1.8);
    const col = typeColor[n.type] || "#475569";
    const shortLbl = n.label.length > 22 ? n.label.slice(0, 20) + "…" : n.label;
    return `
      <g class="kg-node" data-id="${escapeHtml(id)}" data-label="${escapeHtml(n.label)}" data-type="${escapeHtml(n.type)}" data-degree="${n.degree}" style="cursor:pointer;">
        <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${r.toFixed(1)}" fill="${col}" stroke="#ffffff" stroke-width="1.5"/>
        <text x="${p.x.toFixed(1)}" y="${(p.y + r + 11).toFixed(1)}" text-anchor="middle" font-size="${n.type === "document" ? 8.5 : 10}" fill="currentColor" font-weight="${n.type === "document" ? 400 : 600}">${escapeHtml(shortLbl)}</text>
      </g>`;
  }).join("");

  return `<svg id="kg-svg" viewBox="0 0 ${w} ${h}" width="100%" style="background:var(--surface-alt);border:1px solid var(--border);border-radius:8px;display:block;">${edgeSvg}${nodeSvg}</svg>`;
}
