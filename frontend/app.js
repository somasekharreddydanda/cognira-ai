// Cognira AI — Enterprise Web Application (13 real backend-wired pages, zero-build ES2022)

import { apiFetch, clearSession, getSavedUser, getToken, saveSession, streamChat } from "./api.js";
import { escapeHtml, renderBarChart, renderGroupedBenchmarkSvg, renderKnowledgeGraphSvg } from "./charts.js";

const state = {
  route: "landing",
  user: getSavedUser(),
  theme: localStorage.getItem("cognira_theme") || "light",
  sidebarOpen: false,
  chatHistory: [],
  activeConversationId: "",
  activeWikiType: "summary",
};

document.documentElement.setAttribute("data-theme", state.theme);

const NAV_SECTIONS = [
  { label: "Workspace", items: [
    { id: "dashboard", text: "Dashboard" },
    { id: "documents", text: "Document Management" },
    { id: "wiki", text: "Knowledge Base Explorer" },
  ]},
  { label: "Agentic Research", items: [
    { id: "chat", text: "AI Chat & Research" },
    { id: "timeline", text: "Agent Timeline & HITL" },
    { id: "graph", text: "Knowledge Graph" },
  ]},
  { label: "Intelligence", items: [
    { id: "compare", text: "Document Comparison" },
    { id: "retrieval", text: "Retrieval Comparison" },
  ]},
  { label: "Governance & Ops", items: [
    { id: "evaluation", text: "Evaluation & Benchmarks" },
    { id: "observability", text: "Observability & Audit" },
    { id: "settings", text: "Settings & Models" },
  ]},
];

const DEMO_PASSWORDS = {
  "admin@cognira.local": "CogniraAdmin!2026",
  "analyst@cognira.local": "CogniraAnalyst!2026",
  "risk@cognira.local": "CogniraRisk!2026",
  "viewer@cognira.local": "CogniraViewer!2026",
  "sandbox@cognira.local": "CogniraAdmin!2026",
};

function toast(msg, kind = "") {
  const root = document.getElementById("toast-root");
  const el = document.createElement("div");
  el.className = `toast ${kind ? "toast-" + kind : ""}`;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

function toggleTheme() {
  state.theme = state.theme === "light" ? "dark" : "light";
  localStorage.setItem("cognira_theme", state.theme);
  document.documentElement.setAttribute("data-theme", state.theme);
  render();
}

function navigate(route) {
  if (!getToken() && !["landing", "login"].includes(route)) {
    state.route = "login";
  } else {
    state.route = route;
  }
  state.sidebarOpen = false;
  window.location.hash = `#/${state.route}`;
  render();
}

window.addEventListener("cognira:unauthorized", () => {
  state.user = null;
  toast("Session expired — please sign in again.", "error");
  navigate("login");
});

window.addEventListener("hashchange", () => {
  const r = window.location.hash.replace(/^#\/?/, "").trim();
  if (r && r !== state.route) {
    state.route = r;
    render();
  }
});

function closeModal() {
  document.getElementById("modal-root").innerHTML = "";
}

async function openDocPreview(docId) {
  const modal = document.getElementById("modal-root");
  modal.innerHTML = `<div class="modal-backdrop"><div class="modal-panel"><div class="muted">Loading document ${escapeHtml(docId)}...</div></div></div>`;
  try {
    const d = await apiFetch(`/api/v1/documents/${encodeURIComponent(docId)}`);
    const treeHtml = renderTreePreview(d.pageindex_tree?.structure || []);
    const tablesHtml = (d.tables || []).length
      ? d.tables.map((t) => `<div style="margin-bottom:10px;"><strong>${escapeHtml(t.caption)}</strong><pre class="diff-box">${escapeHtml(t.markdown)}</pre></div>`).join("")
      : `<div class="subtle">No tables extracted from this document.</div>`;
    modal.innerHTML = `
      <div class="modal-backdrop" id="modal-bg">
        <div class="modal-panel">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;">
            <div>
              <h2 style="margin:0 0 6px;">${escapeHtml(d.title)}</h2>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <span class="badge">${escapeHtml(d.doc_category)}</span>
                <span class="badge badge-teal">${escapeHtml(d.domain_area)}</span>
                <span class="badge badge-neutral">v${d.version_number}</span>
                <span class="badge ${d.classification === 'internal' ? 'badge-success' : 'badge-warn'}">${escapeHtml(d.classification)}</span>
                ${d.injection_flagged ? `<span class="badge badge-danger">Indirect Injection Flagged</span>` : ""}
              </div>
            </div>
            <button class="btn btn-sm" id="modal-close">Close</button>
          </div>
          <p class="muted" style="font-size:12px;margin-top:10px;">ID: <code>${escapeHtml(d.id)}</code> · SHA-256: <code>${escapeHtml(d.sha256.slice(0, 16))}…</code> · Effective: ${escapeHtml(d.effective_date || "N/A")} · Review Due: ${escapeHtml(d.review_due_date || "N/A")} · Completeness: ${Math.round((d.missing_info?.completeness_score || 0) * 100)}%</p>
          <div class="tabs">
            <button class="tab-btn active" data-mtab="text">Document Text</button>
            <button class="tab-btn" data-mtab="tree">PageIndex Tree</button>
            <button class="tab-btn" data-mtab="chunks">Chunks (${d.chunks.length})</button>
            <button class="tab-btn" data-mtab="tables">Tables (${d.tables.length})</button>
          </div>
          <div id="mtab-text"><pre class="diff-box" style="white-space:pre-wrap;max-height:420px;">${escapeHtml(d.raw_text)}</pre></div>
          <div id="mtab-tree" style="display:none;"><div style="font-size:13px;">${treeHtml || "<span class='subtle'>No tree nodes</span>"}</div></div>
          <div id="mtab-chunks" style="display:none;">${d.chunks.map((c) => `<div class="trace-step"><strong>Chunk #${c.index} · ${escapeHtml(c.section)} (p.${c.page})</strong><div style="font-size:12px;margin-top:4px;">${escapeHtml(c.content)}</div></div>`).join("")}</div>
          <div id="mtab-tables" style="display:none;">${tablesHtml}</div>
        </div>
      </div>`;
    document.getElementById("modal-close").onclick = closeModal;
    document.getElementById("modal-bg").onclick = (e) => { if (e.target.id === "modal-bg") closeModal(); };
    modal.querySelectorAll("[data-mtab]").forEach((btn) => {
      btn.onclick = () => {
        modal.querySelectorAll("[data-mtab]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        ["text", "tree", "chunks", "tables"].forEach((t) => {
          document.getElementById(`mtab-${t}`).style.display = t === btn.dataset.mtab ? "block" : "none";
        });
      };
    });
  } catch (err) {
    modal.innerHTML = `<div class="modal-backdrop" id="modal-bg"><div class="modal-panel"><div class="badge badge-danger">${escapeHtml(err.message)}</div><div style="margin-top:12px;"><button class="btn" id="modal-close">Close</button></div></div></div>`;
    document.getElementById("modal-close").onclick = closeModal;
  }
}

function renderTreePreview(nodes, depth = 0) {
  return nodes.map((n) => `
    <div style="margin-left:${depth * 18}px;padding:6px 8px;border-left:2px solid var(--border);margin-bottom:4px;">
      <strong>[${escapeHtml(n.node_id || "")}] ${escapeHtml(n.title)}</strong>
      <span class="subtle">(pages ${n.start_index}–${n.end_index})</span>
      <div class="muted" style="font-size:12px;">${escapeHtml(n.summary || "")}</div>
      ${n.nodes ? renderTreePreview(n.nodes, depth + 1) : ""}
    </div>`).join("");
}

function renderShell(title, bodyHtml) {
  const user = state.user || {};
  const navHtml = NAV_SECTIONS.map((sec) => `
    <div class="nav-group">
      <div class="nav-label">${escapeHtml(sec.label)}</div>
      ${sec.items.map((it) => `
        <button class="nav-item ${state.route === it.id ? "active" : ""}" data-nav="${it.id}">
          ${escapeHtml(it.text)}
        </button>`).join("")}
    </div>`).join("");

  return `
    <div class="shell">
      <aside class="sidebar ${state.sidebarOpen ? "open" : ""}" id="sidebar">
        <div class="brand" style="cursor:pointer;" data-nav="landing">
          <div class="brand-mark">C</div>
          <div>
            <div class="brand-name">Cognira AI</div>
            <div class="brand-sub">BFSI Knowledge Intelligence</div>
          </div>
        </div>
        ${navHtml}
        <div class="sidebar-footer">
          <div style="font-weight:600;color:#fff;">${escapeHtml(user.full_name || "Guest")}</div>
          <div>${escapeHtml(user.role || "")} · ${escapeHtml(user.workspace_id || "")}</div>
          <div style="display:flex;gap:6px;margin-top:8px;">
            <button class="btn btn-sm" id="btn-switch-user" style="flex:1;">Switch Role</button>
            <button class="btn btn-sm" id="btn-logout">Sign Out</button>
          </div>
        </div>
      </aside>
      <div class="main-area">
        <header class="topbar">
          <div style="display:flex;align-items:center;gap:10px;">
            <button class="btn btn-sm mobile-toggle" id="btn-menu">Menu</button>
            <h1 class="topbar-title">${escapeHtml(title)}</h1>
          </div>
          <div class="topbar-actions">
            <span class="badge badge-teal">${escapeHtml(user.role || "")}</span>
            <span class="badge badge-neutral">${escapeHtml(user.workspace_id || "")}</span>
            <button class="btn btn-sm" id="btn-theme">${state.theme === "light" ? "Dark Mode" : "Light Mode"}</button>
          </div>
        </header>
        <main class="content" id="view-root">${bodyHtml}</main>
      </div>
    </div>`;
}

function wireShellEvents() {
  document.querySelectorAll("[data-nav]").forEach((el) => {
    el.onclick = () => navigate(el.dataset.nav);
  });
  const btnTheme = document.getElementById("btn-theme");
  if (btnTheme) btnTheme.onclick = toggleTheme;
  const btnMenu = document.getElementById("btn-menu");
  if (btnMenu) btnMenu.onclick = () => document.getElementById("sidebar")?.classList.toggle("open");
  const btnLogout = document.getElementById("btn-logout");
  if (btnLogout) btnLogout.onclick = () => { clearSession(); state.user = null; navigate("landing"); };
  const btnSwitch = document.getElementById("btn-switch-user");
  if (btnSwitch) btnSwitch.onclick = () => navigate("login");
}

// ---------------------------------------------------------------------------
// 1. Landing Page
// ---------------------------------------------------------------------------
async function viewLanding() {
  const app = document.getElementById("app");
  app.innerHTML = `
    <div style="min-height:100vh;display:flex;flex-direction:column;">
      <header class="topbar" style="padding:12px 28px;">
        <div style="display:flex;align-items:center;gap:10px;">
          <div class="brand-mark">C</div>
          <strong style="font-size:17px;">Cognira AI</strong>
          <span class="badge badge-neutral">v0.1.0</span>
        </div>
        <div class="topbar-actions">
          <button class="btn btn-sm" id="landing-theme">${state.theme === "light" ? "Dark Mode" : "Light Mode"}</button>
          <button class="btn btn-sm" id="landing-login">Sign In</button>
          <button class="btn btn-primary btn-sm" id="landing-open">${getToken() ? "Open Workspace" : "Try Demo Workspace"}</button>
        </div>
      </header>
      <section class="hero">
        <h1>Enterprise Agentic Knowledge Intelligence</h1>
        <p>Evidence-backed document intelligence for banking, insurance, payments, and regulatory compliance — combining Hybrid RAG, OpenKB/PageIndex vectorless trees, GraphRAG, LangGraph orchestration, RBAC security, and MCP tools.</p>
        <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
          <button class="btn btn-primary" id="hero-start">${getToken() ? "Go to Dashboard" : "Launch Workspace"}</button>
          <a class="btn" href="/docs" target="_blank" style="background:rgba(255,255,255,0.12);color:#fff;border-color:rgba(255,255,255,0.3);">OpenAPI Docs</a>
          <a class="btn" href="/metrics" target="_blank" style="background:rgba(255,255,255,0.12);color:#fff;border-color:rgba(255,255,255,0.3);">Prometheus Metrics</a>
        </div>
        <div id="live-ready" style="margin-top:18px;font-size:12px;color:#e2e8f0;">Checking live backend status...</div>
      </section>
      <div class="hero-inner">
        <div class="grid grid-3">
          <div class="card">
            <h3 class="card-title">Six Retrieval Strategies</h3>
            <p class="muted">Compare BM25, local SVD dense vectors, Hybrid RRF with reranking, PageIndex hierarchical trees, multi-hop GraphRAG, and an adaptive policy router with fallback caps.</p>
          </div>
          <div class="card">
            <h3 class="card-title">Permission-Safe by Design</h3>
            <p class="muted">Fixes OpenKB's global wiki leakage gap by tagging every chunk, wiki page, graph edge, and semantic cache entry with workspace and document-level ACL fingerprints.</p>
          </div>
          <div class="card">
            <h3 class="card-title">Auditable & Measurable</h3>
            <p class="muted">Benchmarked on 110 synthetic BFSI documents and 220 evaluation questions with true multi-doc Recall@5, MRR, nDCG, citation verification, and honest local vs. external cost reporting.</p>
          </div>
        </div>
        <div class="card" style="margin-top:18px;">
          <h3 class="card-title">Honest Runtime Disclosure</h3>
          <p class="muted" style="margin:0;">This local installation defaults to <strong>deterministic_local</strong> extractive synthesis and pure-NumPy TF-IDF/SVD embeddings (zero paid API keys, zero fabricated LLM outputs). Optional OpenAI-compatible, Neo4j, Redis, PostgreSQL+pgvector, and Langfuse connectors can be enabled via environment variables.</p>
        </div>
      </div>
    </div>`;
  document.getElementById("landing-theme").onclick = toggleTheme;
  document.getElementById("landing-login").onclick = () => navigate("login");
  document.getElementById("landing-open").onclick = () => navigate(getToken() ? "dashboard" : "login");
  document.getElementById("hero-start").onclick = () => navigate(getToken() ? "dashboard" : "login");
  try {
    const ready = await apiFetch("/ready");
    document.getElementById("live-ready").innerHTML =
      `<span class="badge badge-success">Backend Ready</span> &nbsp; ${ready.documents_total} indexed documents · Active mode: <strong>${escapeHtml(ready.llm.active_mode)}</strong>`;
  } catch (e) {
    document.getElementById("live-ready").innerHTML = `<span class="badge badge-danger">Backend unreachable: ${escapeHtml(e.message)}</span>`;
  }
}

// ---------------------------------------------------------------------------
// 2. Login & Workspace Selection
// ---------------------------------------------------------------------------
async function viewLogin() {
  const app = document.getElementById("app");
  let accounts = [];
  try {
    const res = await apiFetch("/api/v1/auth/demo-accounts");
    accounts = res.accounts || [];
  } catch { /* ignore */ }

  app.innerHTML = `
    <div class="login-shell">
      <div class="card login-card">
        <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px;">
          <div class="brand-mark">C</div>
          <div>
            <h2 style="margin:0;">Sign in to Cognira AI</h2>
            <div class="subtle">JWT Auth · Workspace Isolation · RBAC Demo Accounts</div>
          </div>
        </div>
        <form id="login-form" style="display:flex;flex-direction:column;gap:10px;">
          <div>
            <label class="subtle">Email</label>
            <input class="input" id="login-email" type="email" value="admin@cognira.local" required />
          </div>
          <div>
            <label class="subtle">Password</label>
            <input class="input" id="login-password" type="password" value="CogniraAdmin!2026" required />
          </div>
          <button class="btn btn-primary" type="submit">Sign In</button>
          <div id="login-error" class="subtle" style="color:var(--danger);"></div>
        </form>
        ${accounts.length ? `
          <hr style="border:none;border-top:1px solid var(--border);margin:16px 0;" />
          <div class="subtle" style="margin-bottom:8px;">Quick Role & Workspace Switch (local dev accounts only):</div>
          <div style="display:flex;flex-direction:column;gap:6px;">
            ${accounts.map((a) => `
              <button class="btn btn-sm" style="justify-content:space-between;" data-demo="${escapeHtml(a.email)}">
                <span><strong>${escapeHtml(a.label)}</strong></span>
                <span class="subtle">${escapeHtml(a.workspace)}</span>
              </button>`).join("")}
          </div>` : ""}
        <div style="margin-top:14px;display:flex;justify-content:space-between;">
          <button class="btn btn-sm" id="back-landing">Back to Landing</button>
          <button class="btn btn-sm" id="login-theme">${state.theme === "light" ? "Dark Mode" : "Light Mode"}</button>
        </div>
      </div>
    </div>`;

  const doLogin = async (email, password) => {
    const errEl = document.getElementById("login-error");
    errEl.textContent = "";
    try {
      const data = await apiFetch("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      saveSession(data.access_token, data.user);
      state.user = data.user;
      toast(`Signed in as ${data.user.full_name}`, "success");
      navigate("dashboard");
    } catch (err) {
      errEl.textContent = err.message;
    }
  };

  document.getElementById("login-form").onsubmit = (e) => {
    e.preventDefault();
    doLogin(document.getElementById("login-email").value, document.getElementById("login-password").value);
  };
  document.querySelectorAll("[data-demo]").forEach((btn) => {
    btn.onclick = () => {
      const email = btn.dataset.demo;
      doLogin(email, DEMO_PASSWORDS[email] || "CogniraAdmin!2026");
    };
  });
  document.getElementById("back-landing").onclick = () => navigate("landing");
  document.getElementById("login-theme").onclick = toggleTheme;
}

// ---------------------------------------------------------------------------
// 3. Dashboard
// ---------------------------------------------------------------------------
async function viewDashboard() {
  document.getElementById("app").innerHTML = renderShell("Dashboard", `<div class="muted">Loading live workspace metrics...</div>`);
  wireShellEvents();
  const d = await apiFetch("/api/v1/dashboard");
  const c = d.counts;
  const catEntries = Object.entries(d.by_category).map(([k, v]) => ({ label: k.replace(/_/g, " "), value: v, color: "#2563eb" }));
  const domEntries = Object.entries(d.by_domain).map(([k, v]) => ({ label: k, value: v, color: "#0f766e" }));
  const evalBadge = d.latest_eval
    ? `<span class="badge ${d.latest_eval.gate_status === "pass" ? "badge-success" : "badge-danger"}">Gate: ${escapeHtml(d.latest_eval.gate_status.toUpperCase())}</span>`
    : `<span class="badge badge-neutral">No eval run yet</span>`;

  document.getElementById("view-root").innerHTML = `
    <div class="grid grid-4" style="margin-bottom:16px;">
      <div class="card"><div class="kpi-lbl">Authorized Docs</div><div class="kpi-val">${c.latest_documents}</div><div class="subtle">${c.total_versions} versions · ${c.chunks} chunks</div></div>
      <div class="card"><div class="kpi-lbl">Knowledge Graph</div><div class="kpi-val">${c.graph_nodes}</div><div class="subtle">${c.graph_edges} authorized edges</div></div>
      <div class="card"><div class="kpi-lbl">Compiled Wiki</div><div class="kpi-val">${c.wiki_pages}</div><div class="subtle">ACL-scoped OKF pages</div></div>
      <div class="card"><div class="kpi-lbl">Security & HITL</div><div class="kpi-val">${c.flagged_injections} / ${c.pending_approvals}</div><div class="subtle">Injections flagged / Pending approvals</div></div>
    </div>
    <div class="grid grid-2" style="margin-bottom:16px;">
      <div class="card"><h3 class="card-title">Documents by Category</h3>${renderBarChart(catEntries, { height: 210 })}</div>
      <div class="card"><h3 class="card-title">Documents by BFSI Domain</h3>${renderBarChart(domEntries, { height: 210 })}</div>
    </div>
    <div class="grid grid-2">
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <h3 class="card-title" style="margin:0;">Latest Evaluation Gate</h3>${evalBadge}
        </div>
        ${d.latest_eval ? renderGroupedBenchmarkSvg(d.latest_eval.per_strategy) : `<div class="subtle">Run an evaluation from the Evaluation page.</div>`}
      </div>
      <div class="card">
        <h3 class="card-title">Recent Agent Runs</h3>
        ${d.recent_runs.length ? `<div class="table-wrap"><table><thead><tr><th>Query</th><th>Strategy</th><th>Status</th><th>Latency</th></tr></thead><tbody>
          ${d.recent_runs.map((r) => `<tr><td>${escapeHtml(r.query)}</td><td><span class="badge">${escapeHtml(r.strategy)}</span></td><td><span class="badge ${r.status === 'completed' ? 'badge-success' : 'badge-warn'}">${escapeHtml(r.status)}</span></td><td>${r.latency_ms} ms</td></tr>`).join("")}
        </tbody></table></div>` : `<div class="subtle">No queries executed yet in this session. Try AI Chat & Research.</div>`}
      </div>
    </div>`;
}

// ---------------------------------------------------------------------------
// 4. Document Management
// ---------------------------------------------------------------------------
async function viewDocuments() {
  document.getElementById("app").innerHTML = renderShell("Document Management", `<div class="muted">Loading authorized documents...</div>`);
  wireShellEvents();
  const canWrite = ["admin", "compliance_analyst"].includes(state.user?.role);
  const canDelete = state.user?.role === "admin";
  const [docsRes, jobsRes] = await Promise.all([
    apiFetch("/api/v1/documents?include_non_latest=true"),
    apiFetch("/api/v1/ingestion/jobs"),
  ]);

  const root = document.getElementById("view-root");
  root.innerHTML = `
    ${canWrite ? `
    <div class="card" style="margin-bottom:16px;">
      <h3 class="card-title">Upload & Index Documents (PDF, DOCX, TXT, MD, CSV, HTML)</h3>
      <form id="upload-form" class="grid grid-4" style="align-items:end;">
        <div><label class="subtle">Select file(s)</label><input class="input" id="up-files" type="file" multiple accept=".pdf,.docx,.txt,.md,.csv,.html,.htm" required /></div>
        <div><label class="subtle">Category</label><select id="up-cat"><option value="policy">policy</option><option value="regulatory_circular">regulatory_circular</option><option value="sop">sop</option><option value="compliance_manual">compliance_manual</option><option value="incident_report">incident_report</option><option value="financial_report">financial_report</option></select></div>
        <div><label class="subtle">Domain</label><select id="up-dom"><option value="banking">banking</option><option value="payments">payments</option><option value="insurance">insurance</option><option value="compliance">compliance</option></select></div>
        <div><label class="subtle">Classification</label><select id="up-cls"><option value="internal">internal</option><option value="restricted">restricted</option><option value="confidential">confidential</option></select></div>
        <div><label class="subtle">Doc Family (optional for versioning)</label><input class="input" id="up-fam" placeholder="e.g. basel-lcr-policy" /></div>
        <div><label class="subtle">Allowed Roles (comma-sep)</label><input class="input" id="up-roles" value="admin,compliance_analyst,risk_officer,viewer" /></div>
        <div><label class="subtle">Review Due Date</label><input class="input" id="up-due" type="date" /></div>
        <div style="display:flex;gap:8px;align-items:center;"><label style="font-size:12px;"><input type="checkbox" id="up-pii" /> Mask PII</label><button class="btn btn-primary" type="submit" style="flex:1;">Upload & Index</button></div>
      </form>
      <div id="upload-status" class="subtle" style="margin-top:8px;"></div>
    </div>` : `<div class="card" style="margin-bottom:16px;"><span class="badge badge-warn">Read-only role</span> Your role (<strong>${escapeHtml(state.user?.role)}</strong>) cannot upload or delete documents.</div>`}

    <div class="card" style="margin-bottom:16px;">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h3 class="card-title" style="margin:0;">Authorized Documents (${docsRes.count})</h3>
        <input class="input" id="doc-filter" placeholder="Filter by title or filename..." style="max-width:280px;" />
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Title</th><th>Category</th><th>Domain</th><th>Ver</th><th>Class</th><th>Flags</th><th>Actions</th></tr></thead>
          <tbody id="docs-tbody">
            ${docsRes.documents.map((d) => `
              <tr>
                <td><strong>${escapeHtml(d.title)}</strong><div class="subtle"><code>${escapeHtml(d.id)}</code> · ${escapeHtml(d.filename)}</div></td>
                <td>${escapeHtml(d.doc_category)}</td>
                <td>${escapeHtml(d.domain_area)}</td>
                <td>v${d.version_number} ${d.is_latest ? '<span class="badge badge-success">latest</span>' : '<span class="badge badge-neutral">old</span>'}</td>
                <td><span class="badge ${d.classification === 'internal' ? 'badge-neutral' : 'badge-warn'}">${escapeHtml(d.classification)}</span></td>
                <td>${d.injection_flagged ? '<span class="badge badge-danger">Injection</span> ' : ''}${d.pii_redacted_count ? `<span class="badge badge-warn">PII:${d.pii_redacted_count}</span>` : '<span class="subtle">clean</span>'}</td>
                <td style="white-space:nowrap;">
                  <button class="btn btn-sm" data-preview="${escapeHtml(d.id)}">Preview</button>
                  ${canDelete ? `<button class="btn btn-sm btn-danger" data-del="${escapeHtml(d.id)}">Delete</button>` : ""}
                </td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <h3 class="card-title">Recent Ingestion Jobs (${jobsRes.jobs.length})</h3>
      <div class="table-wrap">
        <table><thead><tr><th>Document</th><th>Stage</th><th>Status</th><th>Duration</th><th>Chunks/Tables</th></tr></thead><tbody>
          ${jobsRes.jobs.slice(0, 12).map((j) => `<tr><td><code>${escapeHtml(j.document_id)}</code></td><td>${escapeHtml(j.stage)}</td><td><span class="badge ${j.status === 'completed' ? 'badge-success' : 'badge-danger'}">${escapeHtml(j.status)}</span></td><td>${j.duration_ms} ms</td><td>${j.details?.chunks ?? 0} / ${j.details?.tables ?? 0}</td></tr>`).join("")}
        </tbody></table>
      </div>
    </div>`;

  const uploadForm = document.getElementById("upload-form");
  if (uploadForm) {
    uploadForm.onsubmit = async (e) => {
      e.preventDefault();
      const files = document.getElementById("up-files").files;
      if (!files.length) return;
      const fd = new FormData();
      for (const f of files) fd.append("files", f);
      fd.append("doc_category", document.getElementById("up-cat").value);
      fd.append("domain_area", document.getElementById("up-dom").value);
      fd.append("classification", document.getElementById("up-cls").value);
      fd.append("doc_family_id", document.getElementById("up-fam").value);
      fd.append("allowed_roles", document.getElementById("up-roles").value);
      fd.append("review_due_date", document.getElementById("up-due").value);
      fd.append("mask_pii", document.getElementById("up-pii").checked ? "true" : "false");
      document.getElementById("upload-status").textContent = "Uploading and indexing...";
      try {
        const res = await apiFetch("/api/v1/documents/upload", { method: "POST", body: fd });
        toast(`Processed ${res.uploaded} file(s)`, "success");
        viewDocuments();
      } catch (err) {
        document.getElementById("upload-status").textContent = `Error: ${err.message}`;
        toast(err.message, "error");
      }
    };
  }
  document.getElementById("doc-filter").oninput = (e) => {
    const q = e.target.value.toLowerCase();
    document.querySelectorAll("#docs-tbody tr").forEach((tr) => {
      tr.style.display = tr.textContent.toLowerCase().includes(q) ? "" : "none";
    });
  };
  document.querySelectorAll("[data-preview]").forEach((b) => { b.onclick = () => openDocPreview(b.dataset.preview); });
  document.querySelectorAll("[data-del]").forEach((b) => {
    b.onclick = async () => {
      if (!confirm(`Securely delete document ${b.dataset.del} and purge chunks, graph, wiki, and cache?`)) return;
      try {
        await apiFetch(`/api/v1/documents/${encodeURIComponent(b.dataset.del)}`, { method: "DELETE" });
        toast("Document securely deleted & cache invalidated.", "success");
        viewDocuments();
      } catch (err) { toast(err.message, "error"); }
    };
  });
}

// ---------------------------------------------------------------------------
// 5. Knowledge Base Explorer (OpenKB-compatible OKF Wiki)
// ---------------------------------------------------------------------------
async function viewWiki() {
  document.getElementById("app").innerHTML = renderShell("Knowledge Base Explorer", `<div class="muted">Loading ACL-filtered wiki...</div>`);
  wireShellEvents();
  const [wiki, lint] = await Promise.all([
    apiFetch(`/api/v1/wiki?page_type=${encodeURIComponent(state.activeWikiType)}`),
    apiFetch("/api/v1/wiki/lint"),
  ]);
  const canCompile = ["admin", "compliance_analyst"].includes(state.user?.role);

  document.getElementById("view-root").innerHTML = `
    <div class="card" style="margin-bottom:16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
      <div>
        <div class="tabs" style="margin:0;">
          ${[["summary", "Summaries"], ["concept", "Concepts"], ["entity", "Entities"]].map(([t, lbl]) => `<button class="tab-btn ${state.activeWikiType === t ? "active" : ""}" data-wtype="${t}">${lbl}</button>`).join("")}
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <span class="badge ${lint.status === 'healthy' ? 'badge-success' : 'badge-warn'}">Lint: ${lint.status} (${lint.broken_links.length} broken links, ${lint.page_count} visible pages)</span>
        ${canCompile ? `<button class="btn btn-sm btn-primary" id="btn-recompile">Recompile Authorized Wiki</button>` : ""}
      </div>
    </div>
    <div class="grid grid-2">
      ${wiki.pages.slice(0, 40).map((p) => `
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <h3 class="card-title" style="margin:0;">${escapeHtml(p.title)}</h3>
            <span class="badge badge-neutral">${escapeHtml(p.page_type)}${p.entity_subtype ? ":" + escapeHtml(p.entity_subtype) : ""}</span>
          </div>
          <div class="subtle" style="margin:4px 0 8px;"><code>${escapeHtml(p.slug)}</code> · ${p.source_doc_ids.length} authorized source(s)</div>
          <p class="muted" style="font-size:12.5px;margin:0 0 8px;">${escapeHtml(p.description)}</p>
          <div style="display:flex;gap:4px;flex-wrap:wrap;">
            ${(p.source_doc_ids || []).slice(0, 4).map((did) => `<span class="citation-pill" data-doc="${escapeHtml(did)}">${escapeHtml(did)}</span>`).join("")}
          </div>
        </div>`).join("") || `<div class="card muted">No wiki pages visible for your role.</div>`}
    </div>`;

  document.querySelectorAll("[data-wtype]").forEach((b) => {
    b.onclick = () => { state.activeWikiType = b.dataset.wtype; viewWiki(); };
  });
  document.querySelectorAll("[data-doc]").forEach((el) => { el.onclick = () => openDocPreview(el.dataset.doc); });
  const rc = document.getElementById("btn-recompile");
  if (rc) rc.onclick = async () => {
    rc.disabled = true; rc.textContent = "Recompiling...";
    try {
      const r = await apiFetch("/api/v1/wiki/recompile", { method: "POST" });
      toast(`Recompiled ${r.documents_processed} documents.`, "success");
      viewWiki();
    } catch (e) { toast(e.message, "error"); rc.disabled = false; rc.textContent = "Recompile Authorized Wiki"; }
  };
}

// ---------------------------------------------------------------------------
// 6. AI Chat & Research Assistant (SSE streaming + clickable citations)
// ---------------------------------------------------------------------------
async function viewChat() {
  document.getElementById("app").innerHTML = renderShell("AI Chat & Research Assistant", `<div class="muted">Loading conversations...</div>`);
  wireShellEvents();
  const convRes = await apiFetch("/api/v1/conversations");

  const renderMsgs = () => state.chatHistory.length
    ? state.chatHistory.map((m) => `
      <div class="msg ${m.role === 'user' ? 'msg-user' : 'msg-assistant'}">
        <div>${escapeHtml(m.content)}</div>
        ${m.meta ? `<div style="margin-top:8px;display:flex;gap:5px;flex-wrap:wrap;font-size:11px;">
          <span class="badge">${escapeHtml(m.meta.strategy)}</span>
          <span class="badge badge-neutral">${escapeHtml(m.meta.execution_mode)}</span>
          ${m.meta.cache_hit ? `<span class="badge badge-success">CACHE HIT</span>` : ""}
          <span class="badge badge-neutral">${m.meta.latency_ms} ms</span>
          <span class="badge badge-neutral">Actual: $${Number(m.meta.actual_cost_usd || 0).toFixed(4)}</span>
          ${m.meta.requires_approval ? `<span class="badge badge-warn">HITL Approval Queued</span>` : ""}
        </div>` : ""}
        ${(m.citations || []).length ? `<div style="margin-top:6px;">${m.citations.map((c) => `<span class="citation-pill" data-cite="${escapeHtml(c.document_id)}">[${escapeHtml(c.document_id)} p.${c.page_number}]</span>`).join("")}</div>` : ""}
      </div>`).join("")
    : `<div class="subtle" style="padding:30px;text-align:center;">Ask a BFSI compliance, risk, policy comparison, or regulatory question to run the LangGraph workflow with live SSE streaming.</div>`;

  document.getElementById("view-root").innerHTML = `
    <div class="chat-layout">
      <div class="card">
        <button class="btn btn-primary btn-sm" id="btn-new-chat" style="width:100%;margin-bottom:10px;">+ New Thread</button>
        <div class="subtle" style="margin-bottom:6px;">Recent Threads</div>
        <div style="display:flex;flex-direction:column;gap:5px;">
          ${convRes.conversations.map((cv) => `<button class="btn btn-sm" style="justify-content:flex-start;text-align:left;overflow:hidden;text-overflow:ellipsis;" data-conv="${escapeHtml(cv.id)}">${escapeHtml(cv.title.slice(0, 28))}</button>`).join("") || `<div class="subtle">No threads yet.</div>`}
        </div>
      </div>
      <div class="card">
        <div class="chat-messages" id="chat-box">${renderMsgs()}</div>
        <div id="live-trace" style="margin-bottom:10px;"></div>
        <form id="chat-form" style="display:flex;flex-direction:column;gap:8px;">
          <textarea class="input" id="chat-input" placeholder="e.g. Compare LCR and NSFR minimum ratios between version 1 and version 2 of the Basel III Liquidity policy." required></textarea>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <select id="chat-strategy" style="max-width:210px;">
              <option value="adaptive">Adaptive Router (default)</option>
              <option value="hybrid">Hybrid RRF + Rerank</option>
              <option value="pageindex">PageIndex Tree</option>
              <option value="graphrag">GraphRAG Multi-Hop</option>
              <option value="bm25">BM25 Keyword</option>
              <option value="vector">Dense SVD Vector</option>
              <option value="combined">Combined All</option>
            </select>
            <label style="font-size:12px;"><input type="checkbox" id="chat-allver" checked /> Include v1/old versions</label>
            <button class="btn btn-primary" type="submit" id="chat-send" style="margin-left:auto;">Send Query</button>
          </div>
        </form>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;">
          <button class="btn btn-sm" data-sample="Compare LCR and NSFR minimum ratios between version 1 and version 2 of the Basel III Liquidity policy.">Sample: Version Diff</button>
          <button class="btn btn-sm" data-sample="Which conflicting RTO and RPO values exist across DORA and Legacy Payment Gateway DR?">Sample: Contradiction</button>
          <button class="btn btn-sm" data-sample="Which regulations govern SWIFT and SEPA payments and connect to RTO controls?">Sample: Graph Multi-Hop</button>
          <button class="btn btn-sm" data-sample="What is the Project Sentinel wire structuring threshold?">Sample: ACL Test</button>
        </div>
      </div>
    </div>`;

  const bindCites = () => document.querySelectorAll("[data-cite]").forEach((el) => { el.onclick = () => openDocPreview(el.dataset.cite); });
  bindCites();

  document.querySelectorAll("[data-sample]").forEach((b) => {
    b.onclick = () => { document.getElementById("chat-input").value = b.dataset.sample; };
  });
  document.getElementById("btn-new-chat").onclick = () => { state.activeConversationId = ""; state.chatHistory = []; viewChat(); };
  document.querySelectorAll("[data-conv]").forEach((b) => {
    b.onclick = async () => {
      const c = await apiFetch(`/api/v1/conversations/${encodeURIComponent(b.dataset.conv)}`);
      state.activeConversationId = c.id;
      state.chatHistory = c.messages.map((m) => ({ role: m.role, content: m.content, citations: m.citations || [] }));
      viewChat();
    };
  });

  document.getElementById("chat-form").onsubmit = async (e) => {
    e.preventDefault();
    const query = document.getElementById("chat-input").value.trim();
    if (!query) return;
    const sendBtn = document.getElementById("chat-send");
    sendBtn.disabled = true; sendBtn.textContent = "Streaming...";
    state.chatHistory.push({ role: "user", content: query });
    const box = document.getElementById("chat-box");
    const traceEl = document.getElementById("live-trace");
    traceEl.innerHTML = "";
    const streamMsg = { role: "assistant", content: "", citations: [], meta: null };
    state.chatHistory.push(streamMsg);
    box.innerHTML = renderMsgs();
    box.scrollTop = box.scrollHeight;

    try {
      await streamChat({
        query,
        conversation_id: state.activeConversationId,
        strategy: document.getElementById("chat-strategy").value,
        include_non_latest: document.getElementById("chat-allver").checked,
      }, (ev, data) => {
        if (ev === "trace") {
          traceEl.innerHTML += `<span class="badge badge-neutral" style="margin-right:4px;margin-bottom:4px;">${escapeHtml(data.node)} (${data.duration_ms}ms)</span>`;
        } else if (ev === "delta") {
          streamMsg.content += data.text || "";
          box.lastElementChild.innerHTML = `<div>${escapeHtml(streamMsg.content)}</div>`;
          box.scrollTop = box.scrollHeight;
        } else if (ev === "final") {
          state.activeConversationId = data.conversation_id || state.activeConversationId;
          streamMsg.content = data.answer;
          streamMsg.citations = data.citations || [];
          streamMsg.meta = {
            strategy: data.strategy_selected,
            execution_mode: data.execution_mode,
            cache_hit: data.cache_hit,
            latency_ms: data.latency_ms,
            actual_cost_usd: data.actual_cost_usd,
            requires_approval: data.requires_approval,
          };
          box.innerHTML = renderMsgs();
          bindCites();
          box.scrollTop = box.scrollHeight;
        }
      });
      document.getElementById("chat-input").value = "";
    } catch (err) {
      streamMsg.content = `Error: ${err.message}`;
      box.innerHTML = renderMsgs();
      toast(err.message, "error");
    } finally {
      sendBtn.disabled = false; sendBtn.textContent = "Send Query";
    }
  };
}

// ---------------------------------------------------------------------------
// 7. Agent Execution Timeline & HITL Approvals
// ---------------------------------------------------------------------------
async function viewTimeline() {
  document.getElementById("app").innerHTML = renderShell("Agent Execution Timeline & HITL", `<div class="muted">Loading agent traces...</div>`);
  wireShellEvents();
  const data = await apiFetch("/api/v1/runs");
  const canApprove = ["admin", "compliance_analyst", "risk_officer"].includes(state.user?.role);

  document.getElementById("view-root").innerHTML = `
    <div style="display:flex;flex-direction:column;gap:14px;">
      ${data.runs.map((r) => `
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
            <div>
              <strong>${escapeHtml(r.query)}</strong>
              <div class="subtle">Run <code>${escapeHtml(r.id)}</code> · Thread <code>${escapeHtml(r.thread_id)}</code> · ${r.latency_ms} ms · ${r.tokens_used} est. tokens · Actual $${Number(r.actual_cost_usd || 0).toFixed(4)} · Modeled Ref $${Number(r.modeled_reference_cost_usd || 0).toFixed(5)}</div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <span class="badge">${escapeHtml(r.strategy)}</span>
              <span class="badge badge-neutral">${escapeHtml(r.execution_mode)}</span>
              <span class="badge ${r.status === 'completed' ? 'badge-success' : (r.status === 'blocked' ? 'badge-danger' : 'badge-warn')}">${escapeHtml(r.status)}</span>
              ${r.requires_approval && r.approval_status === 'pending' && canApprove ? `
                <button class="btn btn-sm btn-success" data-decide="approved" data-run="${escapeHtml(r.id)}">Approve</button>
                <button class="btn btn-sm btn-danger" data-decide="rejected" data-run="${escapeHtml(r.id)}">Reject</button>` : ""}
            </div>
          </div>
          ${(r.trace || []).map((step) => `
            <div class="trace-step">
              <div style="display:flex;justify-content:space-between;">
                <strong>Step ${step.step}: ${escapeHtml(step.node)}</strong>
                <span class="subtle">${escapeHtml(step.execution_mode)} · ${step.duration_ms} ms</span>
              </div>
              <div class="muted" style="font-size:12.5px;">${escapeHtml(step.summary)}</div>
            </div>`).join("")}
        </div>`).join("") || `<div class="card muted">No agent runs recorded yet. Submit a question in AI Chat & Research.</div>`}
    </div>`;

  document.querySelectorAll("[data-decide]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await apiFetch(`/api/v1/runs/${encodeURIComponent(btn.dataset.run)}/approve`, {
          method: "POST",
          body: JSON.stringify({ decision: btn.dataset.decide, comment: `Decided by ${state.user?.email}` }),
        });
        toast(`Run ${btn.dataset.decide}.`, "success");
        viewTimeline();
      } catch (err) { toast(err.message, "error"); }
    };
  });
}

// ---------------------------------------------------------------------------
// 8. Knowledge Graph Explorer
// ---------------------------------------------------------------------------
async function viewGraph() {
  document.getElementById("app").innerHTML = renderShell("Knowledge Graph Explorer", `<div class="muted">Loading authorized graph...</div>`);
  wireShellEvents();
  const g = await apiFetch("/api/v1/graph?limit_nodes=65");

  document.getElementById("view-root").innerHTML = `
    <div class="card" style="margin-bottom:16px;">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <div><strong>Backend:</strong> <span class="badge badge-teal">${escapeHtml(g.backend)}</span> &nbsp; ${g.total_nodes} authorized nodes · ${g.total_edges} edges</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;font-size:11px;">
          <span class="badge">regulation</span><span class="badge badge-teal">regulator</span><span class="badge badge-warn">metric_control</span><span class="badge badge-danger">risk</span><span class="badge badge-neutral">document</span>
        </div>
      </div>
      ${renderKnowledgeGraphSvg(g)}
      <div id="kg-node-info" class="subtle" style="margin-top:8px;">Click any node to highlight its connected edges.</div>
    </div>
    <div class="card">
      <h3 class="card-title">Multi-Hop GraphRAG Query</h3>
      <form id="kg-form" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        <input class="input" id="kg-q" value="Basel III LCR Federal Reserve PCI-DSS" style="flex:1;min-width:220px;" />
        <select id="kg-hops" style="max-width:110px;"><option value="1">1 hop</option><option value="2" selected>2 hops</option><option value="3">3 hops</option></select>
        <button class="btn btn-primary" type="submit">Traverse Graph</button>
      </form>
      <div id="kg-results"></div>
    </div>`;

  document.querySelectorAll(".kg-node").forEach((gEl) => {
    gEl.onclick = () => {
      const id = gEl.dataset.id;
      document.getElementById("kg-node-info").innerHTML = `Selected: <strong>${escapeHtml(gEl.dataset.label)}</strong> (${escapeHtml(gEl.dataset.type)}, degree ${gEl.dataset.degree})`;
      document.querySelectorAll(".kg-edge").forEach((edge) => {
        const hit = edge.dataset.src === id || edge.dataset.dst === id;
        edge.setAttribute("opacity", hit ? "1" : "0.1");
        edge.setAttribute("stroke-width", hit ? "2.6" : "0.8");
      });
    };
  });

  document.getElementById("kg-form").onsubmit = async (e) => {
    e.preventDefault();
    const res = await apiFetch("/api/v1/graph/query", {
      method: "POST",
      body: JSON.stringify({ query: document.getElementById("kg-q").value, max_hops: Number(document.getElementById("kg-hops").value) }),
    });
    document.getElementById("kg-results").innerHTML = `
      <div class="subtle" style="margin-bottom:6px;">Visited ${res.visited_node_count} nodes · Cypher preview:</div>
      <pre class="diff-box" style="max-height:90px;">${escapeHtml(res.neo4j_cypher_preview)}</pre>
      <div style="margin-top:8px;">${res.paths.map((p) => `<div class="trace-step">${escapeHtml(p)}</div>`).join("") || `<div class="subtle">No relational paths matched those terms.</div>`}</div>`;
  };
}

// ---------------------------------------------------------------------------
// 9. Document Comparison & Intelligence
// ---------------------------------------------------------------------------
async function viewCompare() {
  document.getElementById("app").innerHTML = renderShell("Document Comparison & Intelligence", `<div class="muted">Analyzing authorized documents...</div>`);
  wireShellEvents();
  const [docsRes, contraRes, freshRes] = await Promise.all([
    apiFetch("/api/v1/documents?include_non_latest=true"),
    apiFetch("/api/v1/intelligence/contradictions"),
    apiFetch("/api/v1/intelligence/freshness"),
  ]);
  const opts = docsRes.documents.map((d) => `<option value="${escapeHtml(d.id)}">${escapeHtml(d.title)} (${escapeHtml(d.id)})</option>`).join("");
  const overdue = freshRes.items.filter((i) => i.freshness_status === "overdue_review");

  document.getElementById("view-root").innerHTML = `
    <div class="card" style="margin-bottom:16px;">
      <h3 class="card-title">Version / Policy Comparison</h3>
      <form id="cmp-form" class="grid grid-3" style="align-items:end;">
        <div><label class="subtle">Document A</label><select id="cmp-a">${opts}</select></div>
        <div><label class="subtle">Document B</label><select id="cmp-b">${opts}</select></div>
        <div><button class="btn btn-primary" type="submit" style="width:100%;">Compare Documents</button></div>
      </form>
      <div id="cmp-out" style="margin-top:12px;"></div>
    </div>
    <div class="grid grid-2">
      <div class="card">
        <h3 class="card-title">Detected Cross-Doc Contradictions (${contraRes.count})</h3>
        ${contraRes.contradictions.slice(0, 8).map((c) => `
          <div class="trace-step" style="border-left-color:${c.severity === 'high' ? 'var(--danger)' : 'var(--amber)'};">
            <strong>${escapeHtml(c.topic.toUpperCase())}</strong> <span class="badge ${c.severity === 'high' ? 'badge-danger' : 'badge-warn'}">${escapeHtml(c.severity)}</span>
            <div class="subtle">Conflicting values: <strong>${escapeHtml(c.distinct_values.join(", "))} ${escapeHtml(c.unit)}</strong></div>
            ${c.evidence.slice(0, 3).map((ev) => `<div style="font-size:11.5px;margin-top:3px;"><span class="citation-pill" data-cdoc="${escapeHtml(ev.document_id)}">${escapeHtml(ev.document_id)}</span> ${escapeHtml(ev.value)}</div>`).join("")}
          </div>`).join("") || `<div class="subtle">No numeric contradictions detected.</div>`}
      </div>
      <div class="card">
        <h3 class="card-title">Overdue Review Freshness (${overdue.length})</h3>
        <div class="table-wrap"><table><thead><tr><th>Document</th><th>Review Due</th></tr></thead><tbody>
          ${overdue.slice(0, 12).map((o) => `<tr><td>${escapeHtml(o.title)}</td><td><span class="badge badge-warn">${escapeHtml(o.review_due_date)}</span></td></tr>`).join("") || `<tr><td colspan="2" class="subtle">All latest documents are current.</td></tr>`}
        </tbody></table></div>
        <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
        <form id="rpt-form" style="display:flex;gap:8px;">
          <input class="input" id="rpt-topic" placeholder="Report topic (e.g. Basel III Liquidity)" required />
          <button class="btn btn-sm btn-primary" type="submit">Generate Report</button>
        </form>
        <div id="rpt-out" style="margin-top:8px;"></div>
      </div>
    </div>`;

  const selA = document.getElementById("cmp-a");
  const selB = document.getElementById("cmp-b");
  if (selA.options.length > 1) selB.selectedIndex = 1;
  document.querySelectorAll("[data-cdoc]").forEach((el) => { el.onclick = () => openDocPreview(el.dataset.cdoc); });

  document.getElementById("cmp-form").onsubmit = async (e) => {
    e.preventDefault();
    const res = await apiFetch("/api/v1/intelligence/compare", {
      method: "POST",
      body: JSON.stringify({ doc_id_a: selA.value, doc_id_b: selB.value }),
    });
    const diffHtml = res.unified_diff.map((ln) => {
      const cls = ln.startsWith("+") ? "diff-add" : (ln.startsWith("-") ? "diff-del" : "");
      return `<div class="${cls}">${escapeHtml(ln)}</div>`;
    }).join("");
    document.getElementById("cmp-out").innerHTML = `
      <div style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
        <span class="badge">Similarity: ${Math.round(res.similarity_ratio * 100)}%</span>
        <span class="badge badge-success">+${res.added_lines} lines</span>
        <span class="badge badge-danger">-${res.removed_lines} lines</span>
      </div>
      ${res.numeric_changes.length ? `<div class="table-wrap" style="margin-bottom:10px;"><table><thead><tr><th>Topic</th><th>Doc A</th><th>Doc B</th></tr></thead><tbody>
        ${res.numeric_changes.map((n) => `<tr><td>${escapeHtml(n.topic)}</td><td>${escapeHtml(n.doc_a_value)}</td><td>${escapeHtml(n.doc_b_value)}</td></tr>`).join("")}
      </tbody></table></div>` : ""}
      <pre class="diff-box">${diffHtml || "No line differences."}</pre>`;
  };
  document.getElementById("rpt-form").onsubmit = async (e) => {
    e.preventDefault();
    const r = await apiFetch("/api/v1/intelligence/report", {
      method: "POST",
      body: JSON.stringify({ topic: document.getElementById("rpt-topic").value }),
    });
    document.getElementById("rpt-out").innerHTML = `<div class="trace-step"><strong>${escapeHtml(r.topic)}</strong> (${r.source_count} sources, ${r.contradictions_detected.length} contradictions)<div class="subtle">${r.sections.map((s) => `• ${escapeHtml(s.title)}`).join("<br/>")}</div></div>`;
  };
}

// ---------------------------------------------------------------------------
// 10. Retrieval Strategy Comparison
// ---------------------------------------------------------------------------
async function viewRetrieval() {
  document.getElementById("app").innerHTML = renderShell("Retrieval Strategy Comparison", `
    <div class="card" style="margin-bottom:16px;">
      <form id="ret-form" style="display:flex;gap:8px;flex-wrap:wrap;">
        <input class="input" id="ret-q" value="What is the minimum LCR threshold in Basel III Liquidity policy?" style="flex:1;min-width:260px;" required />
        <button class="btn btn-primary" type="submit">Compare All 6 Strategies</button>
      </form>
    </div>
    <div id="ret-out" class="subtle">Run a query above to inspect real side-by-side results across BM25, Vector, Hybrid, PageIndex, GraphRAG, and Adaptive routing.</div>`);
  wireShellEvents();

  const runCompare = async () => {
    const out = document.getElementById("ret-out");
    out.innerHTML = "Running all 6 retrieval strategies...";
    const res = await apiFetch("/api/v1/retrieve/compare", {
      method: "POST",
      body: JSON.stringify({ query: document.getElementById("ret-q").value, top_k: 4 }),
    });
    out.innerHTML = `<div class="grid grid-3">${res.comparisons.map((c) => `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <strong>${escapeHtml(c.strategy.toUpperCase())}</strong>
          <span class="badge badge-neutral">${c.latency_ms} ms</span>
        </div>
        <div class="subtle" style="margin-bottom:8px;">Selected: <code>${escapeHtml(c.strategy_selected)}</code> · Hits: ${c.hit_count}</div>
        ${c.top_results.map((r) => `
          <div style="padding:7px;background:var(--surface-alt);border-radius:6px;margin-bottom:6px;font-size:12px;">
            <div><span class="citation-pill" data-rdoc="${escapeHtml(r.document_id)}">${escapeHtml(r.document_id)} p.${r.page}</span> <strong>${Number(r.score).toFixed(3)}</strong></div>
            <div class="muted" style="margin-top:3px;">${escapeHtml(r.snippet)}</div>
          </div>`).join("") || `<div class="subtle">No hits.</div>`}
      </div>`).join("")}</div>`;
    out.querySelectorAll("[data-rdoc]").forEach((el) => { el.onclick = () => openDocPreview(el.dataset.rdoc); });
  };
  document.getElementById("ret-form").onsubmit = (e) => { e.preventDefault(); runCompare(); };
}

// ---------------------------------------------------------------------------
// 11. Evaluation Dashboard
// ---------------------------------------------------------------------------
async function viewEvaluation() {
  document.getElementById("app").innerHTML = renderShell("Evaluation & Benchmark Dashboard", `<div class="muted">Loading measured benchmark results...</div>`);
  wireShellEvents();
  const [runsRes, benchRes] = await Promise.all([
    apiFetch("/api/v1/evaluation/runs"),
    apiFetch("/api/v1/evaluation/benchmarks"),
  ]);
  const latest = benchRes.latest || runsRes.runs[0] || null;
  const rows = latest?.per_strategy || [];
  const opt = benchRes.optimization;
  const canRun = state.user?.role === "admin";

  document.getElementById("view-root").innerHTML = `
    <div class="card" style="margin-bottom:16px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
      <div>
        <h3 class="card-title" style="margin:0;">${escapeHtml(latest?.run_label || "No Benchmark Recorded Yet")}</h3>
        <div class="subtle">${latest ? `${latest.question_count} questions · ${latest.document_count} docs · Split: ${latest.split_name} · Actual cost: $0.00 (deterministic_local)` : "Run an evaluation to populate measured metrics."}</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        ${latest ? `<span class="badge ${(latest.gate?.status || latest.gate_status) === 'pass' ? 'badge-success' : 'badge-danger'}">CI Gate: ${escapeHtml((latest.gate?.status || latest.gate_status || '').toUpperCase())}</span>` : ""}
        ${canRun ? `<button class="btn btn-primary btn-sm" id="btn-run-eval">Run Held-Out Evaluation (60 Qs)</button>` : ""}
      </div>
    </div>
    ${rows.length ? `
    <div class="card" style="margin-bottom:16px;">
      <h3 class="card-title">Measured Retrieval Comparison (Recall@5, MRR, nDCG@5)</h3>
      ${renderGroupedBenchmarkSvg(rows)}
    </div>
    <div class="card" style="margin-bottom:16px;">
      <h3 class="card-title">Per-Strategy Measured Metrics Table</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>Strategy</th><th>R@5</th><th>R@10</th><th>P@5</th><th>MRR</th><th>nDCG@5</th><th>Cit Prec</th><th>Halluc</th><th>ACL Leaks</th><th>p50 ms</th><th>p95 ms</th><th>Ref $/Q</th></tr></thead>
        <tbody>
          ${rows.map((r) => `<tr>
            <td><strong>${escapeHtml(r.strategy)}</strong></td>
            <td>${r.recall_at_5}</td><td>${r.recall_at_10}</td><td>${r.precision_at_5}</td><td>${r.mrr}</td><td>${r.ndcg_at_5}</td>
            <td>${r.citation_precision}</td><td>${r.hallucination_rate}</td>
            <td><span class="badge ${r.acl_leak_count === 0 ? 'badge-success' : 'badge-danger'}">${r.acl_leak_count}</span></td>
            <td>${r.p50_latency_ms}</td><td>${r.p95_latency_ms}</td><td>$${r.modeled_ref_cost_per_query_usd}</td>
          </tr>`).join("")}
        </tbody>
      </table></div>
    </div>` : ""}
    ${opt ? `
    <div class="card">
      <h3 class="card-title">Measured Optimization Benchmark (Real CPU Timing)</h3>
      ${renderBarChart([
        { label: "Cold Index Build", value: opt.cold_index_avg_ms, display: `${opt.cold_index_avg_ms} ms`, color: "#b45309" },
        { label: "Warm In-Memory", value: opt.warm_index_avg_ms, display: `${opt.warm_index_avg_ms} ms (${opt.warm_vs_cold_speedup_x}x)`, color: "#2563eb" },
        { label: "ACL Cache Hit", value: opt.permission_cache_hit_avg_ms, display: `${opt.permission_cache_hit_avg_ms} ms (${opt.cache_vs_cold_speedup_x}x)`, color: "#15803d" },
      ], { height: 150 })}
    </div>` : ""}`;

  const runBtn = document.getElementById("btn-run-eval");
  if (runBtn) {
    runBtn.onclick = async () => {
      runBtn.disabled = true; runBtn.textContent = "Running Benchmark...";
      try {
        await apiFetch("/api/v1/evaluation/run", {
          method: "POST",
          body: JSON.stringify({ split: "held_out", label: "Live UI Held-Out Evaluation", max_questions: 60 }),
        });
        toast("Evaluation completed and persisted.", "success");
        viewEvaluation();
      } catch (e) { toast(e.message, "error"); runBtn.disabled = false; runBtn.textContent = "Run Held-Out Evaluation (60 Qs)"; }
    };
  }
}

// ---------------------------------------------------------------------------
// 12. Observability & Audit Dashboard
// ---------------------------------------------------------------------------
async function viewObservability() {
  document.getElementById("app").innerHTML = renderShell("Observability & Security Audit", `<div class="muted">Loading telemetry...</div>`);
  wireShellEvents();
  const spansRes = await apiFetch("/api/v1/observability/spans");
  let auditHtml = `<div class="subtle">Audit log requires <strong>admin</strong> role.</div>`;
  if (state.user?.role === "admin") {
    const aRes = await apiFetch("/api/v1/audit?limit=40");
    auditHtml = `<div class="table-wrap"><table><thead><tr><th>Time</th><th>User</th><th>Role</th><th>Action</th><th>Resource</th><th>Outcome</th></tr></thead><tbody>
      ${aRes.logs.map((l) => `<tr><td class="subtle">${escapeHtml(l.created_at.slice(0, 19))}</td><td>${escapeHtml(l.user_id)}</td><td>${escapeHtml(l.role)}</td><td><code>${escapeHtml(l.action)}</code></td><td>${escapeHtml(l.resource_id)}</td><td><span class="badge badge-success">${escapeHtml(l.outcome)}</span></td></tr>`).join("")}
    </tbody></table></div>`;
  }

  document.getElementById("view-root").innerHTML = `
    <div class="grid grid-3" style="margin-bottom:16px;">
      <div class="card"><div class="kpi-lbl">Prometheus</div><div style="margin-top:6px;"><a class="btn btn-sm" href="/metrics" target="_blank">View Raw /metrics</a></div></div>
      <div class="card"><div class="kpi-lbl">OpenTelemetry</div><div style="margin-top:6px;"><span class="badge badge-success">${escapeHtml(spansRes.integrations.opentelemetry)}</span></div></div>
      <div class="card"><div class="kpi-lbl">Langfuse Hook</div><div style="margin-top:6px;"><span class="badge badge-neutral">${escapeHtml(spansRes.integrations.langfuse)}</span></div></div>
    </div>
    <div class="card" style="margin-bottom:16px;">
      <h3 class="card-title">Recent OTel Spans (${spansRes.spans.length})</h3>
      <div class="table-wrap"><table><thead><tr><th>Span</th><th>Status</th><th>Duration</th><th>Attributes</th></tr></thead><tbody>
        ${spansRes.spans.slice(0, 20).map((s) => `<tr><td><code>${escapeHtml(s.name)}</code></td><td><span class="badge badge-success">${escapeHtml(s.status)}</span></td><td>${s.duration_ms} ms</td><td class="subtle">${escapeHtml(JSON.stringify(s.attributes))}</td></tr>`).join("") || `<tr><td colspan="4" class="subtle">No spans recorded yet.</td></tr>`}
      </tbody></table></div>
    </div>
    <div class="card"><h3 class="card-title">PII-Redacted Audit Log</h3>${auditHtml}</div>`;
}

// ---------------------------------------------------------------------------
// 13. Settings & Model Configuration
// ---------------------------------------------------------------------------
async function viewSettings() {
  document.getElementById("app").innerHTML = renderShell("Settings & Model Configuration", `<div class="muted">Loading settings...</div>`);
  wireShellEvents();
  const s = await apiFetch("/api/v1/settings");

  document.getElementById("view-root").innerHTML = `
    <div class="grid grid-2">
      <div class="card">
        <h3 class="card-title">LLM & Retrieval Runtime Settings</h3>
        <form id="set-form" style="display:flex;flex-direction:column;gap:10px;">
          <div><label class="subtle">LLM Mode</label>
            <select id="set-mode" ${s.can_edit ? "" : "disabled"}>
              <option value="deterministic_local" ${s.llm.configured_mode === 'deterministic_local' ? 'selected' : ''}>deterministic_local (Zero-Cost)</option>
              <option value="openai_compatible" ${s.llm.configured_mode === 'openai_compatible' ? 'selected' : ''}>openai_compatible (External Key Required)</option>
              <option value="bedrock" ${s.llm.configured_mode === 'bedrock' ? 'selected' : ''}>bedrock (AWS Credentials Required)</option>
            </select>
          </div>
          <div><label class="subtle">Model Name</label><input class="input" id="set-model" value="${escapeHtml(s.llm.configured_model)}" ${s.can_edit ? "" : "disabled"} /></div>
          <div><label class="subtle">Default Top-K</label><input class="input" id="set-topk" type="number" min="1" max="20" value="${s.top_k}" ${s.can_edit ? "" : "disabled"} /></div>
          <div><label class="subtle">Cache TTL (seconds)</label><input class="input" id="set-ttl" type="number" min="10" max="86400" value="${s.cache_ttl_seconds}" ${s.can_edit ? "" : "disabled"} /></div>
          ${s.can_edit ? `<button class="btn btn-primary" type="submit">Save Runtime Settings</button>` : `<span class="subtle">Only admin role can modify runtime settings.</span>`}
        </form>
      </div>
      <div class="card">
        <h3 class="card-title">Active Connectors & Infrastructure Status</h3>
        <div class="table-wrap"><table><tbody>
          <tr><td>Active Execution Mode</td><td><span class="badge badge-teal">${escapeHtml(s.llm.active_mode)}</span></td></tr>
          <tr><td>Database / Vector Store</td><td><code>${escapeHtml(s.optional_services.postgres_pgvector)}</code></td></tr>
          <tr><td>Knowledge Graph Backend</td><td><code>${escapeHtml(s.optional_services.neo4j)}</code></td></tr>
          <tr><td>Rate Limiter Backend</td><td><code>${escapeHtml(s.optional_services.redis)}</code></td></tr>
          <tr><td>Langfuse Trace Export</td><td><code>${escapeHtml(s.optional_services.langfuse)}</code></td></tr>
          <tr><td>Chunk Size / Overlap</td><td>${s.chunk_size} / ${s.chunk_overlap}</td></tr>
          <tr><td>Agent Step / Token Budget</td><td>${s.max_agent_steps} steps / ${s.token_budget} tokens</td></tr>
        </tbody></table></div>
      </div>
    </div>`;

  const form = document.getElementById("set-form");
  if (form && s.can_edit) {
    form.onsubmit = async (e) => {
      e.preventDefault();
      await apiFetch("/api/v1/settings", {
        method: "PATCH",
        body: JSON.stringify({
          llm_mode: document.getElementById("set-mode").value,
          llm_model: document.getElementById("set-model").value,
          top_k: Number(document.getElementById("set-topk").value),
          cache_ttl_seconds: Number(document.getElementById("set-ttl").value),
        }),
      });
      toast("Runtime settings updated.", "success");
      viewSettings();
    };
  }
}

async function render() {
  const routes = {
    landing: viewLanding,
    login: viewLogin,
    dashboard: viewDashboard,
    documents: viewDocuments,
    wiki: viewWiki,
    chat: viewChat,
    timeline: viewTimeline,
    graph: viewGraph,
    compare: viewCompare,
    retrieval: viewRetrieval,
    evaluation: viewEvaluation,
    observability: viewObservability,
    settings: viewSettings,
  };
  if (!getToken() && !["landing", "login"].includes(state.route)) {
    state.route = "login";
  }
  const fn = routes[state.route] || viewLanding;
  try {
    await fn();
  } catch (err) {
    toast(err.message, "error");
    document.getElementById("view-root")?.insertAdjacentHTML(
      "afterbegin",
      `<div class="card" style="border-color:var(--danger);color:var(--danger);margin-bottom:14px;">Error loading view: ${escapeHtml(err.message)}</div>`
    );
  }
}

// Initial boot
const initialHash = window.location.hash.replace(/^#\/?/, "").trim();
if (initialHash) state.route = initialHash;
else if (getToken()) state.route = "dashboard";
render();
