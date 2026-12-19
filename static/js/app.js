// Deal Intelligence Agent — frontend application.

import { api } from "./api.js";
import {
  el, h, clear, icon, toast, copyText, fmtDateTime, fmtDate, fmtTime, fmtRelative, money,
  setBusy, openModal, closeModal, confirmDialog, skeletonBlock,
  tacticLabel, objectionLabel,
} from "./ui.js";

const DEMO_DEALS = ["D01", "D02"];
const VIEW_TITLES = {
  overview: "Overview",
  agent: "Pre-Call Brief",
  playbook: "Playbook",
  memory: "Memory",
  chat: "Ask Agent",
};
const CHAT_KEY = "dia_chat_v1";

const SUGGESTED_PROMPTS = [
  "What works when the CISO raises a security objection?",
  "Which tactic wins on price objections?",
  "What failed when a competitor was mentioned?",
  "Compare pilot_offer and soc2_case_study.",
];

const state = {
  view: "overview",
  deals: [],
  dealsLoaded: false,
  dealsPromise: null,
  suggestions: [],
  transcriptSeq: 0,
  playbookSeq: 0,
  briefInFlight: false,
  outcomeInFlight: false,
  askInFlight: false,
  memoryOn: false,
  ranking: [],
  playbookRecall: null,
  noMemory: false,
  objectionFilter: "",
  playbookMode: "ranking",
  compareIds: [],
  activityFilter: "all",
  activityEvents: [],
  stats: null,
  chat: loadChat(),
  chatSuggestions: SUGGESTED_PROMPTS.slice(),
  chatSuggestionsLoaded: false,
  lastBrief: null,
  memorySearchQuery: "",
  currentDealId: "",
  currentCallNumber: null,
  currentBuyerRole: "",
};

/* ==========================================================================
   Helpers
   ========================================================================== */

function currentDeal(dealId) {
  return (state.deals || []).find((d) => d.deal_id === dealId) || null;
}

function samplePct(label) {
  const m = /^(\d+)\s+of\s+(\d+)$/.exec(String(label || "").trim());
  if (!m) return null;
  const total = Number(m[2]);
  if (!total) return null;
  return Math.round((Number(m[1]) / total) * 100);
}

function emptyState(iconName, title, message, actionLabel, onAction) {
  return h("div", { class: "empty-state" },
    h("div", { class: "empty-ico" }, icon(iconName)),
    h("strong", { text: title }),
    message ? h("p", { text: message }) : null,
    actionLabel ? h("button", { class: "btn secondary sm", type: "button", onclick: onAction }, actionLabel) : null
  );
}

function errorState(message, retry) {
  return h("div", { style: { padding: "14px 18px" } },
    h("div", { class: "alert bad" }, icon("alert"), h("span", { text: message }),
      retry ? h("button", { class: "btn secondary sm", type: "button", style: { marginLeft: "auto" }, onclick: retry }, "Retry") : null
    )
  );
}

/* ==========================================================================
   Chat persistence
   ========================================================================== */

function loadChat() {
  try {
    const raw = window.localStorage.getItem(CHAT_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((m) => m && (m.role === "user" || m.role === "agent") && typeof m.text === "string");
  } catch (e) {
    return [];
  }
}

function saveChat() {
  try {
    window.localStorage.setItem(CHAT_KEY, JSON.stringify(state.chat.slice(-100)));
  } catch (e) {
    // storage may be unavailable; chat still works for this session
  }
}

/* ==========================================================================
   Connection status
   ========================================================================== */

function setConnection(ok, text) {
  const box = el("connStatus");
  const label = el("connText");
  if (!box || !label) return;
  box.classList.toggle("ok", ok === true);
  box.classList.toggle("bad", ok === false);
  label.textContent = text || (ok ? "Connected" : "Offline");
}

/* ==========================================================================
   Navigation
   ========================================================================== */

function hydrateIcons() {
  document.querySelectorAll("[data-icon]").forEach((node) => {
    if (!node.firstChild) node.appendChild(icon(node.dataset.icon));
  });
}

function parseHash() {
  const raw = (window.location.hash || "").replace(/^#\/?/, "").trim();
  return VIEW_TITLES[raw] ? raw : "overview";
}

function navigate(view, { push = true } = {}) {
  if (!VIEW_TITLES[view]) view = "overview";
  state.view = view;
  document.querySelectorAll(".view").forEach((section) => {
    section.classList.toggle("active", section.id === "view-" + view);
  });
  document.querySelectorAll(".nav-item").forEach((btn) => {
    const active = btn.dataset.view === view;
    btn.classList.toggle("active", active);
    if (active) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  });
  el("viewTitle").textContent = VIEW_TITLES[view];
  el("topBriefBtn").hidden = view === "agent";
  document.title = VIEW_TITLES[view] + " · Deal Intelligence Agent";
  if (push && parseHash() !== view) window.history.pushState({}, "", "#/" + view);
  closeSidebar();
  window.scrollTo({ top: 0 });
  loadViewData(view);
}

function loadViewData(view) {
  if (view === "overview") refreshOverview();
  else if (view === "playbook") loadPlaybook();
  else if (view === "memory") refreshMemoryView();
  else if (view === "agent") ensureDeals();
  else if (view === "chat") {
    renderChat();
    if (!state.chatSuggestionsLoaded) loadChatSuggestions();
  }
}

function openSidebar() {
  el("sidebar").classList.add("open");
  el("scrim").classList.add("show");
  el("menuBtn").setAttribute("aria-expanded", "true");
}
function closeSidebar() {
  el("sidebar").classList.remove("open");
  el("scrim").classList.remove("show");
  el("menuBtn").setAttribute("aria-expanded", "false");
}

/* ==========================================================================
   Overview / dashboard
   ========================================================================== */

async function refreshOverview() {
  loadStats();
  loadActivity();
  loadRisks();
  loadLeaders();
}

async function loadStats() {
  const grid = el("overviewStats");
  const flow = el("memoryFlow");
  if (!grid) return;
  if (!state.stats) {
    clear(grid);
    for (let i = 0; i < 6; i += 1) grid.appendChild(h("div", { class: "skeleton sk-card" }));
    if (flow) clear(flow).appendChild(h("div", { class: "skeleton sk-card", style: { gridColumn: "1 / -1" } }));
  }
  try {
    const s = await api.stats();
    state.stats = s;
    setConnection(true, "Connected");
    renderStats(s);
    renderMemoryFlow(s);
    renderNextActions(s);
    updatePendingUi(s);
  } catch (e) {
    setConnection(false, "API offline");
    if (grid) clear(grid).appendChild(
      h("div", { class: "alert bad", style: { gridColumn: "1 / -1" } }, icon("alert"), h("span", { text: "Could not load stats: " + e.message }))
    );
    if (flow) clear(flow).appendChild(h("div", { class: "alert bad", style: { gridColumn: "1 / -1" } }, icon("alert"), h("span", { text: "Stats unavailable: " + e.message })));
  }
}

function statCard({ label, value, foot, iconName, tone, small, onClick, actionLabel }) {
  const isButton = typeof onClick === "function";
  return h(
    isButton ? "button" : "div",
    {
      class: "stat-card",
      type: isButton ? "button" : undefined,
      onclick: isButton ? onClick : undefined,
      "aria-label": isButton ? `${label}: ${value}. ${actionLabel || ""}` : undefined,
    },
    h("div", { class: "stat-top" },
      h("span", { class: "stat-ico " + (tone || "") }, icon(iconName)),
      h("span", { text: label }),
      isButton ? h("span", { class: "stat-arrow" }, icon("arrowRight")) : null
    ),
    h("div", { class: "stat-num" + (small ? " small" : ""), text: value == null ? "—" : String(value) }),
    foot ? h("div", { class: "stat-foot", text: foot }) : null
  );
}

function renderStats(s) {
  const grid = el("overviewStats");
  if (!grid) return;
  clear(grid);
  const cards = [
    {
      label: "Deals", value: s.deals, foot: "Tracked in the pipeline", iconName: "layers",
      onClick: () => navigate("agent"), actionLabel: "Open pre-call brief",
    },
    {
      label: "Calls saved", value: s.calls,
      foot: `${s.synced_calls ?? 0} synced to Hindsight`, iconName: "phone", tone: "teal",
      onClick: () => navigate("memory"), actionLabel: "Open memory",
    },
    {
      label: "Outcomes logged", value: s.outcomes,
      foot: `${s.synced_outcomes ?? 0} synced to Hindsight`, iconName: "target", tone: "green",
      onClick: () => navigate("playbook"), actionLabel: "Open playbook ranking",
    },
    {
      label: "Pending sync", value: s.pending_sync,
      foot: s.pending_sync ? "Rows waiting for Hindsight" : "Everything is synced", iconName: "refresh", tone: "amber",
      onClick: () => navigate("memory"), actionLabel: "Open memory sync",
    },
    {
      label: "At-risk deals", value: s.at_risk, foot: "Flagged by the risk rules", iconName: "alert", tone: "red",
      onClick: () => {
        const target = el("risksList");
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      },
      actionLabel: "Jump to at-risk deals",
    },
    {
      label: "Top tactic", value: s.top_tactic ? tacticLabel(s.top_tactic) : "—",
      foot: s.top_tactic ? `Sample: ${s.top_tactic_label}` : "No logged outcomes yet",
      iconName: "trend", small: true,
      onClick: () => navigate("playbook"), actionLabel: "Open playbook ranking",
    },
  ];
  cards.forEach((c) => grid.appendChild(statCard(c)));
}

function renderMemoryFlow(s) {
  const flow = el("memoryFlow");
  if (!flow) return;
  clear(flow);
  const steps = [
    {
      tone: "",
      iconName: "database",
      kicker: "Source of truth · SQLite",
      value: `${s.calls} calls · ${s.outcomes} outcomes`,
      desc: `${s.synced_calls ?? 0} calls and ${s.synced_outcomes ?? 0} outcomes synced`,
    },
    {
      tone: "mem",
      iconName: "memory",
      kicker: "Long-term memory · Hindsight",
      value: s.pending_sync === 0 ? "Fully synced" : `${s.pending_sync} pending sync`,
      desc: "Banks: deal-<id> and playbook-outcomes",
    },
    {
      tone: "rank",
      iconName: "trend",
      kicker: "Ranking · used outcomes",
      value: s.top_tactic ? tacticLabel(s.top_tactic) : "—",
      desc: s.top_tactic ? `Sample: ${s.top_tactic_label}` : "No used outcomes yet",
    },
  ];
  steps.forEach((step) => {
    flow.appendChild(
      h("div", { class: "flow-step " + step.tone },
        h("span", { class: "flow-step-ico" }, icon(step.iconName)),
        h("div", {},
          h("div", { class: "flow-kicker", text: step.kicker }),
          h("div", { class: "flow-value", text: step.value }),
          h("div", { class: "flow-desc", text: step.desc })
        )
      )
    );
  });
}

function renderNextActions(s) {
  const box = el("nextActions");
  if (!box) return;
  clear(box);
  const items = [];
  if (s.pending_sync > 0) {
    items.push({
      tone: "warn", iconName: "refresh",
      title: `Sync ${s.pending_sync} pending memor${s.pending_sync === 1 ? "y" : "ies"}`,
      desc: "Rows saved in SQLite are waiting for Hindsight.",
      label: "Open sync", onClick: () => navigate("memory"),
    });
  }
  if (s.at_risk > 0) {
    items.push({
      tone: "warn", iconName: "alert",
      title: `Review ${s.at_risk} at-risk deal${s.at_risk === 1 ? "" : "s"}`,
      desc: "Check stale contacts, open objections, and competitors.",
      label: "View list", onClick: () => {
        const target = el("risksList");
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      },
    });
  }
  if (s.top_tactic) {
    items.push({
      tone: "", iconName: "trend",
      title: `Lead with ${tacticLabel(s.top_tactic)}`,
      desc: `Top SQLite tactic · sample ${s.top_tactic_label || "—"}.`,
      label: "Open playbook", onClick: () => navigate("playbook"),
    });
  }
  items.push({
    tone: "mem", iconName: "spark",
    title: "Build a pre-call brief",
    desc: "Recall deal memory and playbook outcomes before the next call.",
    label: "New brief", onClick: () => navigate("agent"),
  });
  items.push({
    tone: "", iconName: "chat",
    title: "Ask the playbook agent",
    desc: "Reflect over real outcomes and failure reasons.",
    label: "Open chat", onClick: () => navigate("chat"),
  });
  items.forEach((it) => {
    box.appendChild(
      h("div", { class: "action-item" },
        h("span", { class: "action-ico " + it.tone }, icon(it.iconName)),
        h("div", { class: "action-main" },
          h("div", { class: "action-title", text: it.title }),
          h("div", { class: "action-desc", text: it.desc })
        ),
        h("button", { class: "btn secondary sm", type: "button", onclick: it.onClick }, it.label)
      )
    );
  });
}

async function loadActivity() {
  const box = el("activityList");
  if (!box) return;
  clear(box).appendChild(skeletonBlock(4));
  try {
    const events = await api.activity();
    state.activityEvents = events || [];
    renderActivity();
  } catch (e) {
    clear(box).appendChild(errorState("Could not load recent activity: " + e.message, () => loadActivity()));
  }
}

function renderActivity() {
  const box = el("activityList");
  if (!box) return;
  clear(box);
  const all = state.activityEvents || [];
  const events = state.activityFilter === "all" ? all : all.filter((ev) => ev.kind === state.activityFilter);
  if (!all.length) {
    box.appendChild(emptyState("inbox", "No activity yet", "Generate a brief or log an outcome to see recent interactions here.", "Generate a brief", () => navigate("agent")));
    return;
  }
  if (!events.length) {
    box.appendChild(emptyState("inbox", "Nothing in this filter", "Try another filter to see recent calls or outcomes."));
    return;
  }
  const list = h("ul", { class: "activity-list" });
  events.slice(0, 12).forEach((ev) => {
    const isOutcome = ev.kind === "outcome";
    list.appendChild(
      h("li", { class: "activity-item" },
        h("span", { class: "activity-ico" + (isOutcome ? " outcome" : "") }, icon(isOutcome ? "target" : "phone")),
        h("div", { class: "activity-main" },
          h("div", { class: "activity-title", text: ev.title }),
          h("div", { class: "activity-detail", text: ev.detail }),
          h("div", { class: "activity-meta" },
            h("span", { text: `${ev.deal_id} · ${ev.company}` }),
            h("span", { text: fmtRelative(ev.timestamp), title: fmtDateTime(ev.timestamp) }),
            h("span", { class: "badge " + (ev.synced ? "ok" : "warn"), text: ev.synced ? "in Hindsight" : "pending sync" })
          )
        ),
        h("button", {
          class: "btn ghost sm", type: "button",
          title: `Open brief for ${ev.deal_id}`,
          "aria-label": `Open pre-call brief for ${ev.deal_id}`,
          onclick: () => openBriefForDeal(ev.deal_id),
        }, "Brief")
      )
    );
  });
  box.appendChild(list);
}

async function loadRisks() {
  const box = el("risksList");
  if (!box) return;
  clear(box).appendChild(skeletonBlock(4));
  try {
    const risks = await api.risks();
    clear(box);
    if (!risks || !risks.length) {
      box.appendChild(emptyState("shield", "No at-risk deals", "No active deal matches the risk rules right now."));
      return;
    }
    risks.forEach((r) => {
      box.appendChild(
        h("div", { class: "risk-item" },
          h("div", { class: "risk-main" },
            h("div", { class: "risk-title", text: `${r.deal_id} — ${r.company}` }),
            h("div", { class: "risk-reasons" },
              (r.reasons || []).map((reason) => h("span", { class: "reason-chip", text: reason }))
            )
          ),
          h("div", { class: "risk-actions" },
            r.stage ? h("span", { class: "badge bad", text: r.stage }) : null,
            h("button", {
              class: "btn secondary sm", type: "button",
              "aria-label": `Open brief for ${r.deal_id} ${r.company}`,
              onclick: () => openBriefForDeal(r.deal_id),
            }, "Brief")
          )
        )
      );
    });
  } catch (e) {
    clear(box).appendChild(errorState("Could not load at-risk deals: " + e.message, () => loadRisks()));
  }
}

async function loadLeaders() {
  const box = el("leadersList");
  if (!box) return;
  clear(box).appendChild(skeletonBlock(4));
  try {
    const res = await api.playbook();
    renderLeaders(res.ranking || []);
  } catch (e) {
    clear(box).appendChild(errorState("Could not load playbook: " + e.message, () => loadLeaders()));
  }
}

function renderLeaders(ranking) {
  const box = el("leadersList");
  if (!box) return;
  clear(box);
  const top = ranking.filter((t) => t.total > 0).slice(0, 4);
  if (!top.length) {
    box.appendChild(emptyState("playbook", "No ranking yet", "Log outcomes on suggestions to build the ranking."));
    return;
  }
  top.forEach((t, i) => {
    const pct = t.success_rate == null ? null : Math.round(t.success_rate * 100);
    box.appendChild(
      h("div", { class: "tactic-item" },
        h("div", { class: "tactic-rank", text: String(i + 1) }),
        h("div", { class: "tactic-main" },
          h("div", { class: "tactic-top" },
            h("span", { class: "tactic-name", text: tacticLabel(t.tactic_id) }),
            t.thin_evidence ? h("span", { class: "badge warn", text: "thin evidence" }) : null
          ),
          h("div", { class: "tactic-sub", text: t.tactic_id }),
          h("div", { class: "tactic-stats" },
            h("div", { class: "bar-track" }, h("div", { class: "bar-fill", style: { width: (pct || 0) + "%" } })),
            h("span", { class: "tactic-rate", text: pct == null ? "No data" : pct + "%" }),
            h("span", { class: "tiny", text: `${t.sample_label} used outcomes` })
          )
        )
      )
    );
  });
  box.appendChild(
    h("div", { style: { padding: "10px 18px 14px" } },
      h("button", { class: "btn secondary sm", type: "button", onclick: () => navigate("playbook") }, "Open full ranking")
    )
  );
}

/* ==========================================================================
   Deals + transcript + deal context
   ========================================================================== */

function sortDeals(deals) {
  return deals.slice().sort((a, b) => {
    const ai = DEMO_DEALS.indexOf(a.deal_id);
    const bi = DEMO_DEALS.indexOf(b.deal_id);
    if (ai !== -1 && bi !== -1) return ai - bi;
    if (ai !== -1) return -1;
    if (bi !== -1) return 1;
    return a.deal_id.localeCompare(b.deal_id);
  });
}

function dealLabel(d) {
  const demo = DEMO_DEALS.includes(d.deal_id) ? " — security demo" : "";
  return `${d.deal_id} — ${d.company} (${d.stage})${demo}`;
}

async function ensureDeals() {
  if (state.dealsLoaded) return;
  await loadDeals();
}

async function loadDeals() {
  if (state.dealsPromise) return state.dealsPromise;
  state.dealsPromise = doLoadDeals();
  try {
    await state.dealsPromise;
  } finally {
    state.dealsPromise = null;
  }
}

async function doLoadDeals() {
  const sel = el("dealSelect");
  const memSel = el("memDealSelect");
  if (!sel) return;
  clear(sel).appendChild(h("option", { value: "", text: "Loading deals…" }));
  try {
    const deals = sortDeals(await api.deals());
    state.deals = deals;
    state.dealsLoaded = true;
    setConnection(true, "Connected");

    clear(sel);
    if (memSel) clear(memSel);
    deals.forEach((d) => {
      sel.appendChild(h("option", { value: d.deal_id, text: dealLabel(d) }));
      if (memSel) memSel.appendChild(h("option", { value: d.deal_id, text: dealLabel(d) }));
    });
    if (!deals.length) {
      sel.appendChild(h("option", { value: "", text: "(no deals seeded)" }));
      if (memSel) memSel.appendChild(h("option", { value: "", text: "(no deals seeded)" }));
      toast("No deals found. Run reset.py to seed demo data.", "bad");
      renderDealContext("");
      return;
    }
    const demo = deals.find((d) => DEMO_DEALS.includes(d.deal_id));
    const initial = demo ? demo.deal_id : deals[0].deal_id;
    sel.value = initial;
    if (memSel) memSel.value = initial;
    renderDealContext(initial);
    await loadTranscript(initial);
  } catch (e) {
    state.dealsLoaded = false;
    setConnection(false, "API offline");
    clear(sel).appendChild(h("option", { value: "", text: "Could not load deals" }));
    toast("Could not load deals: " + e.message, "bad");
    showBriefError("Could not load deals: " + e.message);
  }
}

async function openBriefForDeal(dealId) {
  navigate("agent");
  await ensureDeals();
  const sel = el("dealSelect");
  if (dealId && sel && sel.value !== dealId) {
    sel.value = dealId;
    const memSel = el("memDealSelect");
    if (memSel && memSel.value !== dealId) memSel.value = dealId;
    await loadTranscript(dealId);
  }
}

async function openMemoryForDeal(dealId) {
  navigate("memory");
  await ensureDeals();
  const memSel = el("memDealSelect");
  if (memSel && dealId && memSel.value !== dealId) memSel.value = dealId;
  if (memSel && memSel.value) await loadMemoryData();
}

async function loadTranscript(dealId) {
  if (!dealId) return;
  const seq = ++state.transcriptSeq;
  state.currentDealId = dealId;
  state.currentCallNumber = null;
  state.currentBuyerRole = "";
  el("transcript").value = "";
  el("buyerRole").value = "";
  updateTranscriptCount();
  state.suggestions = [];
  renderSuggestions();
  el("outcomeDealId").value = dealId;
  setTranscriptFieldInvalid(false);
  showBriefError("");
  renderDealContext(dealId);
  try {
    const data = await api.transcript(dealId);
    if (seq !== state.transcriptSeq) return;
    state.currentCallNumber = data.call_number || null;
    state.currentBuyerRole = data.buyer_role || "";
    el("transcript").value = data.transcript || "";
    el("buyerRole").value = data.buyer_role || "";
    el("outcomeDealId").value = dealId;
    updateTranscriptCount();
    state.suggestions = data.suggestions || [];
    renderSuggestions();
    renderDealContext(dealId, data);
  } catch (e) {
    if (seq !== state.transcriptSeq) return;
    toast("Could not load transcript: " + e.message, "bad");
    showBriefError("Could not load transcript for " + dealId + ": " + e.message);
  }
}

function renderDealContext(dealId, transcriptData) {
  const box = el("dealContext");
  if (!box) return;
  clear(box);
  const deal = currentDeal(dealId);
  if (!deal) {
    box.appendChild(
      h("div", { class: "deal-ctx-head" },
        h("div", {},
          h("div", { class: "deal-kicker", text: "Deal context" }),
          h("div", { class: "deal-company", text: "Select a deal" })
        )
      )
    );
    box.appendChild(h("p", { class: "subtle", style: { marginTop: "8px" }, text: "Deal details and open suggestions will appear here." }));
    return;
  }
  const info = transcriptData || (dealId === state.currentDealId
    ? { call_number: state.currentCallNumber, buyer_role: state.currentBuyerRole }
    : null);
  const callNumber = info ? info.call_number : null;
  const buyerRole = info ? info.buyer_role : "";
  const openCount = state.suggestions.length;

  box.appendChild(
    h("div", { class: "deal-ctx-head" },
      h("div", {},
        h("div", { class: "deal-kicker", text: `Deal context · ${deal.deal_id}` }),
        h("div", { class: "deal-company", text: deal.company })
      ),
      h("div", { class: "chip-row" },
        deal.stage ? h("span", { class: "badge accent", text: deal.stage }) : null,
        openCount ? h("span", { class: "badge warn", text: `${openCount} open suggestion${openCount === 1 ? "" : "s"}` }) : null
      )
    )
  );

  const cells = [
    { label: "Deal value", value: money(deal.value_usd ?? deal.deal_value_usd) },
    { label: "Last contact", value: fmtDate(deal.last_contact_at) },
    { label: "Buyer role", value: buyerRole || "—" },
    { label: "Latest call", value: callNumber ? `Call #${callNumber}` : "No calls yet" },
  ];
  box.appendChild(
    h("div", { class: "deal-meta-grid" },
      cells.map((c) => h("div", { class: "meta-cell" },
        h("div", { class: "meta-label", text: c.label }),
        h("div", { class: "meta-value", text: c.value })
      ))
    )
  );

  const chips = [];
  if (deal.competitor_mentioned) {
    chips.push(h("span", { class: "badge bad", text: `Competitor: ${deal.competitor_mentioned}` }));
  }
  (state.suggestions || []).forEach((s) => {
    chips.push(h("span", { class: "badge", text: `${objectionLabel(s.objection_type)} → ${tacticLabel(s.tactic_id)}` }));
  });
  if (chips.length) box.appendChild(h("div", { class: "chip-row" }, chips));

  box.appendChild(
    h("div", { class: "row", style: { marginTop: "12px" } },
      h("button", { class: "btn secondary sm", type: "button", onclick: () => openMemoryForDeal(dealId) }, icon("memory"), "View deal memory"),
      h("button", { class: "btn ghost sm", type: "button", onclick: () => navigate("chat") }, icon("chat"), "Ask the agent")
    )
  );
}

function updateTranscriptCount() {
  const len = el("transcript").value.length;
  el("transcriptCount").textContent = `${len.toLocaleString()} character${len === 1 ? "" : "s"}`;
}

function setTranscriptFieldInvalid(invalid) {
  el("transcriptField").classList.toggle("invalid", invalid);
}

function renderSuggestions() {
  const box = el("suggestionsBox");
  if (!box) return;
  clear(box);
  if (!state.suggestions || !state.suggestions.length) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.appendChild(h("div", { class: "brief-block-title", text: `Open suggestions for this deal (${state.suggestions.length})` }));
  state.suggestions.forEach((s) => {
    box.appendChild(
      h("div", { class: "suggestion-item" },
        h("span", { class: "suggestion-text" },
          h("span", { class: "mono", text: s.suggestion_id }),
          " · ",
          `${objectionLabel(s.objection_type)} → ${tacticLabel(s.tactic_id)}`
        ),
        h("button", {
          class: "btn secondary sm",
          type: "button",
          onclick: () => openOutcomeModal({
            suggestion_id: s.suggestion_id,
            deal_id: s.deal_id || el("dealSelect").value,
            objection_type: s.objection_type,
            tactic_id: s.tactic_id,
          }),
        }, "Log outcome")
      )
    );
  });
}

/* ==========================================================================
   Brief
   ========================================================================== */

function showBriefError(message) {
  const box = el("briefError");
  if (!box) return;
  box.textContent = message || "";
  box.hidden = !message;
}

function renderBriefEmpty() {
  const out = clear(el("briefResult"));
  out.appendChild(
    h("div", { class: "card" },
      emptyState(
        "spark",
        "Your brief will appear here",
        "The agent extracts objections, recalls Hindsight memories when Memory is ON, and drafts rebuttals from SQLite rankings.",
        "Reload transcript",
        async () => {
          await ensureDeals();
          if (el("dealSelect").value) loadTranscript(el("dealSelect").value);
        }
      )
    )
  );
}

function renderBriefThinking() {
  const out = clear(el("briefResult"));
  out.appendChild(
    h("div", { class: "card card-pad" },
      h("div", { class: "thinking" },
        h("span", { class: "thinking-dots" }, h("i"), h("i"), h("i")),
        h("div", {},
          h("div", { style: { fontWeight: "600" }, text: "The agent is thinking…" }),
          h("div", { class: "tiny", text: "Extracting objections, recalling memory, drafting rebuttals. This can take up to 2 minutes." })
        )
      )
    )
  );
}

function briefToText(res) {
  const b = res.brief;
  const lines = [];
  lines.push(`Pre-call brief — ${b.deal_id} ${b.company} (${b.deal_stage}, ${money(b.deal_value_usd)})`);
  lines.push(`Next call focus: ${b.next_call_focus || "—"}`);
  lines.push(`Call summary: ${b.transcript_summary || "—"}`);
  if (b.objections && b.objections.length) {
    lines.push("", "Objections:");
    b.objections.forEach((o) => lines.push(`- ${o.objection_type}: "${o.buyer_phrasing}" (${o.confidence})`));
  }
  if (b.rebuttals && b.rebuttals.length) {
    lines.push("", "Rebuttals:");
    b.rebuttals.forEach((r) => {
      lines.push(`- ${r.objection_type} → ${r.tactic_id} (${r.sample_label}${r.thin_evidence ? ", thin evidence" : ""})`);
      lines.push(`  ${r.rebuttal}`);
      lines.push(`  Why it matters: ${r.why_it_matters}`);
    });
  }
  if (res.evidence_used && res.evidence_used.length) {
    lines.push("", "Evidence used:");
    res.evidence_used.forEach((e) => lines.push(`- ${e}`));
  }
  return lines.join("\n");
}

function appendRecallGroup(container, title, items) {
  const group = h("div", { class: "recall-group" });
  group.appendChild(h("div", { class: "recall-title", text: `${title} (${items ? items.length : 0})` }));
  if (!items || !items.length) {
    group.appendChild(h("p", { class: "tiny", style: { marginTop: "4px" }, text: "No memories recalled." }));
  } else {
    items.forEach((m) => {
      group.appendChild(
        h("div", { class: "memory-card" },
          h("div", { text: m.text || "(empty memory)" }),
          m.document_id ? h("div", { class: "doc", text: "memory id: " + m.document_id }) : null
        )
      );
    });
  }
  container.appendChild(group);
}

function renderBrief(res) {
  state.lastBrief = res;
  const out = clear(el("briefResult"));
  if (!res.brief) {
    out.appendChild(
      h("div", { class: "alert bad", role: "alert" },
        icon("alert"),
        h("span", { text: res.error || "Brief was not returned." })
      )
    );
    return;
  }
  const b = res.brief;
  const dealCount = (res.deal_recall || []).length;
  const playbookCount = (res.playbook_recall || []).length;
  const totalRecalled = dealCount + playbookCount;

  const copyBtn = h("button", { class: "btn secondary sm", type: "button", onclick: () => copyText(briefToText(res)) },
    icon("copy"), "Copy"
  );

  const header = h("div", { class: "brief-head" },
    h("div", { class: "brief-title-row" },
      h("div", { style: { flex: "1", minWidth: "0" } },
        h("h3", { text: "Pre-call brief" }),
        h("div", { class: "subtle", text: `${b.deal_id} · ${b.company} · ${b.deal_stage} · ${money(b.deal_value_usd)}` })
      ),
      copyBtn
    )
  );

  const body = h("div", { class: "brief-body" });

  body.appendChild(
    h("div", { class: "row" },
      h("span", { class: "badge " + (res.memory_mode === "on" ? "mem" : "accent"), text: `Memory ${res.memory_mode === "on" ? "ON" : "OFF"}` }),
      res.no_memory
        ? h("span", { class: "badge warn", text: "Hindsight unavailable" })
        : totalRecalled > 0
          ? h("span", { class: "badge mem", text: `${totalRecalled} recalled memor${totalRecalled === 1 ? "y" : "ies"} used` })
          : res.memory_mode === "on"
            ? h("span", { class: "badge", text: "No matching memories recalled" })
            : null
    )
  );

  if (res.no_memory) {
    body.appendChild(
      h("div", { class: "alert warn" }, icon("alert"),
        h("span", { text: "Memory unavailable. This brief is built from SQLite data only." })
      )
    );
  } else if (res.memory_mode === "on" && totalRecalled > 0) {
    body.appendChild(
      h("div", { class: "alert mem" }, icon("spark"),
        h("span", { text: `This response was influenced by ${dealCount} deal memor${dealCount === 1 ? "y" : "ies"} and ${playbookCount} playbook memor${playbookCount === 1 ? "y" : "ies"} recalled from Hindsight.` })
      )
    );
  }

  body.appendChild(
    h("div", { class: "focus-box" },
      h("div", { class: "brief-block-title", text: "Next call focus" }),
      h("p", { text: b.next_call_focus || "(not given)" })
    )
  );

  body.appendChild(
    h("div", {},
      h("div", { class: "brief-block-title", text: "Call summary" }),
      h("p", { style: { fontSize: "13.5px" }, text: b.transcript_summary || "(not given)" })
    )
  );

  const objBlock = h("div", {});
  objBlock.appendChild(h("div", { class: "brief-block-title", text: `Objections extracted (${(b.objections || []).length})` }));
  if (b.objections && b.objections.length) {
    const grid = h("div", { class: "objection-grid" });
    b.objections.forEach((o) => {
      grid.appendChild(
        h("div", { class: "objection-row" },
          h("span", { class: "objection-type", text: objectionLabel(o.objection_type) }),
          h("span", { class: "objection-quote", text: `“${o.buyer_phrasing}”` }),
          h("span", { class: "badge", text: o.confidence })
        )
      );
    });
    objBlock.appendChild(grid);
  } else {
    objBlock.appendChild(h("p", { class: "subtle", text: "No objections were extracted from this transcript." }));
  }
  body.appendChild(objBlock);

  const rebBlock = h("div", {});
  rebBlock.appendChild(h("div", { class: "brief-block-title", text: `Rebuttals (${(b.rebuttals || []).length})` }));
  if (b.rebuttals && b.rebuttals.length) {
    b.rebuttals.forEach((r) => {
      const matched = (res.suggestions || []).find(
        (s) => s.objection_type === r.objection_type && s.tactic_id === r.tactic_id
      );
      const pct = samplePct(r.sample_label);
      rebBlock.appendChild(
        h("div", { class: "rebuttal" },
          h("div", { class: "rebuttal-top" },
            h("span", { class: "badge accent", text: objectionLabel(r.objection_type) }),
            h("span", { class: "badge", text: tacticLabel(r.tactic_id) }),
            r.thin_evidence ? h("span", { class: "badge warn", text: "thin evidence" }) : null,
            h("span", { class: "sample-meter" },
              h("div", { class: "bar-track", role: "img", "aria-label": pct == null ? "No sample data" : `${pct}% win rate on ${r.sample_label}` },
                h("div", { class: "bar-fill" + (pct != null && pct < 50 ? " warn" : ""), style: { width: (pct || 0) + "%" } })
              ),
              h("span", { class: "sample-label", text: r.sample_label || "—" })
            )
          ),
          h("div", { class: "rebuttal-reply", text: r.rebuttal || "(no rebuttal given)" }),
          h("div", { class: "rebuttal-why", text: "Why it matters: " + (r.why_it_matters || "(not given)") }),
          matched
            ? h("div", { class: "rebuttal-actions" },
                h("button", {
                  class: "btn secondary sm", type: "button",
                  onclick: () => openOutcomeModal({
                    suggestion_id: matched.suggestion_id,
                    deal_id: matched.deal_id || b.deal_id,
                    objection_type: matched.objection_type,
                    tactic_id: matched.tactic_id,
                  }),
                }, "Log outcome")
              )
            : null
        )
      );
    });
  } else {
    rebBlock.appendChild(h("p", { class: "subtle", text: "No rebuttals were returned." }));
  }
  body.appendChild(rebBlock);

  if (res.saved_call) {
    const sc = res.saved_call;
    if (sc.duplicate) {
      body.appendChild(
        h("div", { class: "alert" }, icon("check"),
          h("span", { text: `Call #${sc.call_number} is already saved. No duplicate was created.` })
        )
      );
    } else if (sc.synced) {
      body.appendChild(
        h("div", { class: "alert ok" }, icon("check"),
          h("span", { text: `Call #${sc.call_number} saved to SQLite and remembered in Hindsight. ${sc.suggestions_created} suggestion(s) ready to log.` })
        )
      );
    } else {
      body.appendChild(
        h("div", { class: "alert warn" }, icon("alert"),
          h("span", { text: `Call #${sc.call_number} saved to SQLite. Hindsight retain failed, so it stays pending for sync retry.` })
        )
      );
    }
  }

  if (res.evidence_used && res.evidence_used.length) {
    const ul = h("ul", { class: "evidence-list" });
    res.evidence_used.forEach((e) => ul.appendChild(h("li", { text: e })));
    const details = h("details", { class: "disclosure" },
      h("summary", {}, `Evidence used (${res.evidence_used.length})`),
      h("div", { class: "disclosure-body" }, ul)
    );
    body.appendChild(details);
  }

  if (res.memory_mode === "on" && (res.deal_recall || res.playbook_recall)) {
    const wrap = h("div", { class: "evidence-groups" });
    appendRecallGroup(wrap, "Deal memories recalled", res.deal_recall);
    appendRecallGroup(wrap, "Playbook memories recalled", res.playbook_recall);
    const details = h("details", { class: "disclosure", open: totalRecalled > 0 },
      h("summary", {}, `Recalled from Hindsight (${totalRecalled})`),
      h("div", { class: "disclosure-body" }, wrap)
    );
    body.appendChild(details);
  }

  body.appendChild(
    h("div", { class: "row" },
      h("button", { class: "btn secondary sm", type: "button", onclick: () => openMemoryForDeal(b.deal_id) }, icon("memory"), "Deal memory"),
      h("button", { class: "btn ghost sm", type: "button", onclick: () => navigate("playbook") }, icon("playbook"), "Playbook"),
      h("span", { class: "tiny", style: { marginLeft: "auto" }, text: `Memory mode: ${res.memory_mode}${res.no_memory ? " · Hindsight unavailable" : ""}` })
    )
  );

  const card = h("div", { class: "card brief-card" }, header, body);
  out.appendChild(card);
}

async function handleBriefSubmit(e) {
  e.preventDefault();
  if (state.briefInFlight) return;
  const dealId = el("dealSelect").value;
  const transcript = el("transcript").value.trim();
  showBriefError("");
  if (!dealId) {
    toast("No deal selected. Seed the demo data first.", "bad");
    return;
  }
  if (!transcript) {
    setTranscriptFieldInvalid(true);
    el("transcript").focus();
    toast("Add a transcript before generating a brief.", "bad");
    return;
  }
  setTranscriptFieldInvalid(false);

  state.briefInFlight = true;
  const btn = el("briefBtn");
  setBusy(btn, true, "Thinking…");
  renderBriefThinking();

  try {
    const body = {
      deal_id: dealId,
      transcript,
      memory_on: state.memoryOn,
      buyer_role: el("buyerRole").value.trim(),
    };
    const res = await api.brief(body);
    state.ranking = res.ranking || [];
    state.playbookRecall = res.playbook_recall || null;
    state.noMemory = !!res.no_memory;
    state.suggestions = res.suggestions || state.suggestions || [];
    renderBrief(res);
    renderSuggestions();
    if (el("buyerRole").value.trim()) state.currentBuyerRole = el("buyerRole").value.trim();
    if (res.saved_call) state.currentCallNumber = res.saved_call.call_number || state.currentCallNumber;
    renderDealContext(dealId, { call_number: state.currentCallNumber, buyer_role: state.currentBuyerRole });
    if (res.brief) {
      toast(res.no_memory ? "Brief ready (Hindsight unavailable)" : "Brief ready", res.no_memory ? "info" : "ok");
    } else {
      toast("Brief failed: " + (res.error || "no brief returned"), "bad");
      if (res.error) showBriefError(res.error);
    }
    loadStats();
    loadActivity();
    loadPlaybook();
    if (el("memDealSelect").value === dealId && state.view === "memory") loadMemoryData();
  } catch (err) {
    const msg = "Brief failed: " + err.message;
    showBriefError(msg);
    clear(el("briefResult")).appendChild(
      h("div", { class: "alert bad", role: "alert" }, icon("alert"), h("span", { text: msg }))
    );
    toast(msg, "bad");
  } finally {
    setBusy(btn, false);
    state.briefInFlight = false;
  }
}

/* ==========================================================================
   Outcome modal
   ========================================================================== */

function clearOutcomeErrors() {
  el("outcomeError").hidden = true;
  el("outcomeError").textContent = "";
  el("outSuggestionField").classList.remove("invalid");
  el("outDealField").classList.remove("invalid");
}

function openOutcomeModal(prefill) {
  clearOutcomeErrors();
  const p = prefill || {};
  el("outcomeSuggestionId").value = p.suggestion_id || "";
  el("outcomeDealId").value = p.deal_id || el("dealSelect").value || el("memDealSelect").value || "";
  el("outcomeObjection").value = p.objection_type || "security";
  el("outcomeTactic").value = p.tactic_id || "soc2_case_study";
  el("outcomeUsed").value = p.used === false ? "false" : "true";
  el("outcomeResult").value = "advanced";
  el("outcomeNote").value = "";
  el("outcomeIntro").textContent = p.suggestion_id
    ? `Logging outcome for ${p.suggestion_id}. The ranking updates from SQLite and the outcome is retained in Hindsight.`
    : "The outcome updates the SQLite ranking and is retained in Hindsight. The suggestion must already exist.";
  openModal(el("outcomeModal"), "#outcomeSuggestionId");
}

function closeOutcomeModal() {
  if (state.outcomeInFlight) return;
  closeModal(el("outcomeModal"));
}

async function handleOutcomeSubmit(e) {
  e.preventDefault();
  if (state.outcomeInFlight) return;
  clearOutcomeErrors();
  const suggestionId = el("outcomeSuggestionId").value.trim();
  const dealId = el("outcomeDealId").value.trim();
  let invalid = false;
  if (!suggestionId) {
    el("outSuggestionField").classList.add("invalid");
    invalid = true;
  }
  if (!dealId) {
    el("outDealField").classList.add("invalid");
    invalid = true;
  }
  if (invalid) {
    (suggestionId ? el("outcomeDealId") : el("outcomeSuggestionId")).focus();
    return;
  }

  state.outcomeInFlight = true;
  const btn = el("outcomeBtn");
  setBusy(btn, true, "Saving…");
  el("outcomeCancelBtn").disabled = true;

  try {
    const body = {
      suggestion_id: suggestionId,
      deal_id: dealId,
      objection_type: el("outcomeObjection").value,
      tactic_id: el("outcomeTactic").value,
      used: el("outcomeUsed").value === "true",
      result: el("outcomeResult").value,
      note: el("outcomeNote").value.trim(),
    };
    const res = await api.outcome(body);
    state.ranking = res.ranking || [];
    state.suggestions = state.suggestions.filter((s) => s.suggestion_id !== suggestionId);
    renderSuggestions();
    closeModal(el("outcomeModal"));
    toast(
      res.synced
        ? `Outcome logged for ${suggestionId} and synced to Hindsight.`
        : `Outcome logged for ${suggestionId}. Saved to SQLite; Hindsight sync will retry later.`,
      res.synced ? "ok" : "info"
    );
    loadPlaybook();
    loadStats();
    loadActivity();
    loadRisks();
    if (state.view === "overview") loadLeaders();
    if (el("dealSelect").value) renderDealContext(el("dealSelect").value);
    if (el("memDealSelect").value && state.view === "memory") loadMemoryData();
  } catch (err) {
    const box = el("outcomeError");
    box.textContent = "Outcome failed: " + err.message;
    box.hidden = false;
    toast("Outcome failed: " + err.message, "bad");
  } finally {
    setBusy(btn, false);
    el("outcomeCancelBtn").disabled = false;
    state.outcomeInFlight = false;
  }
}

/* ==========================================================================
   Playbook
   ========================================================================== */

async function loadPlaybook() {
  const seq = ++state.playbookSeq;
  const list = el("tacticsList");
  const card = list.closest(".card");
  if (card && state.playbookMode === "ranking") {
    clear(list).appendChild(skeletonBlock(5));
  }
  try {
    const res = await api.playbook(state.objectionFilter);
    if (seq !== state.playbookSeq) return;
    state.ranking = res.ranking || [];
    state.playbookRecall = res.playbook_recall || null;
    state.noMemory = !!res.no_memory;
    renderTactics();
    renderPlaybookMemories();
  } catch (e) {
    if (seq !== state.playbookSeq) return;
    clear(list).appendChild(errorState("Could not load tactics: " + e.message, () => loadPlaybook()));
    clear(el("playbookMemories")).appendChild(
      h("div", { class: "alert bad" }, icon("alert"), h("span", { text: "Recalled memories unavailable: " + e.message }))
    );
  }
}

function renderTactics() {
  const list = clear(el("tacticsList"));
  el("rankingTitle").textContent = state.objectionFilter
    ? `Winning tactics — ${objectionLabel(state.objectionFilter)}`
    : "Winning tactics";
  el("rankingHint").textContent = state.ranking.length
    ? `${state.ranking.length} tactics · ranked by success rate`
    : "Ranked by success rate";

  if (!state.ranking.length) {
    list.appendChild(emptyState("playbook", "No outcome data yet", "Run the seed data or log outcomes to populate rankings."));
    return;
  }
  if (state.playbookMode === "compare") {
    renderCompare(list);
    return;
  }

  state.ranking.forEach((t, index) => {
    const pct = t.success_rate == null ? null : Math.round(t.success_rate * 100);
    const issues = t.failure_reasons || [];
    list.appendChild(
      h("div", { class: "tactic-item" },
        h("div", { class: "tactic-rank", text: String(index + 1) }),
        h("div", { class: "tactic-main" },
          h("div", { class: "tactic-top" },
            h("span", { class: "tactic-name", text: tacticLabel(t.tactic_id) }),
            t.thin_evidence ? h("span", { class: "badge warn", text: "thin evidence" }) : null,
            pct == null ? h("span", { class: "badge", text: "no data" }) : null
          ),
          h("div", { class: "tactic-sub", text: t.tactic_id }),
          h("div", { class: "tactic-stats" },
            h("div", { class: "bar-track", role: "img", "aria-label": pct == null ? "No data" : `${pct}% success rate` },
              h("div", { class: "bar-fill" + (pct != null && pct < 50 ? " warn" : ""), style: { width: (pct || 0) + "%" } })
            ),
            h("span", { class: "tactic-rate", text: pct == null ? "No data" : pct + "%" }),
            h("span", { class: "tiny", text: `${t.sample_label} used outcomes · ${t.wins} win${t.wins === 1 ? "" : "s"}` })
          ),
          issues.length
            ? h("details", { class: "disclosure", style: { marginTop: "10px" } },
                h("summary", { style: { padding: "6px 10px" } }, `Known issues (${issues.length})`),
                h("div", { class: "disclosure-body" },
                  h("ul", { class: "evidence-list" }, issues.map((reason) => h("li", { text: reason })))
                )
              )
            : null,
          h("div", { class: "tactic-actions" },
            h("button", {
              class: "btn ghost sm", type: "button",
              onclick: () => {
                state.playbookMode = "compare";
                syncPlaybookMode();
                if (!state.compareIds.includes(t.tactic_id)) {
                  state.compareIds = [...state.compareIds.slice(-1), t.tactic_id];
                }
                renderTactics();
              },
            }, icon("compare"), "Compare")
          )
        )
      )
    );
  });
}

function syncPlaybookMode() {
  document.querySelectorAll("#playbookMode .seg").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === state.playbookMode);
  });
}

function renderCompare(list) {
  const ids = state.ranking.map((t) => t.tactic_id);
  let selected = (state.compareIds || []).filter((id) => ids.includes(id));
  if (selected.length < 2) {
    const preferred = state.ranking.filter((t) => t.total > 0).map((t) => t.tactic_id);
    selected = preferred.slice(0, 2);
    if (selected.length < 2) selected = ids.slice(0, 2);
  }
  state.compareIds = selected;

  const picker = h("div", { class: "compare-picker", role: "group", "aria-label": "Choose tactics to compare" },
    h("span", { class: "hint", text: "Pick up to 3 tactics to compare side by side. All numbers come from SQLite used outcomes." })
  );
  state.ranking.forEach((t) => {
    const isSelected = state.compareIds.includes(t.tactic_id);
    const disabled = !isSelected && state.compareIds.length >= 3;
    picker.appendChild(
      h("button", {
        class: "compare-chip" + (isSelected ? " selected" : ""),
        type: "button",
        "aria-pressed": String(isSelected),
        disabled,
        onclick: () => {
          if (isSelected) {
            if (state.compareIds.length <= 1) return;
            state.compareIds = state.compareIds.filter((id) => id !== t.tactic_id);
          } else if (state.compareIds.length < 3) {
            state.compareIds = [...state.compareIds, t.tactic_id];
          }
          renderTactics();
        },
      }, isSelected ? icon("check") : icon("plus"), tacticLabel(t.tactic_id))
    );
  });
  list.appendChild(picker);

  const chosen = state.compareIds
    .map((id) => state.ranking.find((t) => t.tactic_id === id))
    .filter(Boolean);

  const grid = h("div", { class: "compare-grid" });
  chosen.forEach((t) => {
    const pct = t.success_rate == null ? null : Math.round(t.success_rate * 100);
    const issues = t.failure_reasons || [];
    grid.appendChild(
      h("div", { class: "compare-card" },
        h("div", { class: "compare-card-head" },
          h("strong", { text: tacticLabel(t.tactic_id) }),
          t.thin_evidence ? h("span", { class: "badge warn", text: "thin evidence" }) : h("span", { class: "badge ok", text: "evidence" })
        ),
        h("div", { class: "tactic-sub", text: t.tactic_id }),
        h("div", { class: "compare-big", text: pct == null ? "—" : String(pct), style: { color: pct == null ? "var(--muted)" : (pct < 50 ? "var(--warn)" : "var(--text)") } },
          pct == null ? null : h("small", { text: "% success" })
        ),
        h("div", { class: "bar-track", style: { maxWidth: "none" }, role: "img", "aria-label": pct == null ? "No data" : `${pct}% success rate` },
          h("div", { class: "bar-fill" + (pct != null && pct < 50 ? " warn" : ""), style: { width: (pct || 0) + "%" } })
        ),
        h("div", { class: "compare-metrics" },
          h("div", { class: "compare-metric" },
            h("div", { class: "meta-label", text: "Sample" }),
            h("div", { class: "meta-value", text: `${t.sample_label} used` })
          ),
          h("div", { class: "compare-metric" },
            h("div", { class: "meta-label", text: "Wins" }),
            h("div", { class: "meta-value", text: `${t.wins} of ${t.total}` })
          )
        ),
        h("div", { class: "compare-failures" },
          h("div", { class: "meta-label", text: `Failure reasons (${issues.length})` }),
          issues.length
            ? h("ul", {}, issues.map((reason) => h("li", { text: reason })))
            : h("p", { class: "tiny", style: { marginTop: "4px" }, text: "No failed outcomes logged for this tactic." })
        )
      )
    );
  });
  list.appendChild(grid);
}

function renderPlaybookMemories() {
  const box = clear(el("playbookMemories"));
  if (state.noMemory) {
    box.appendChild(
      h("div", { class: "alert warn" }, icon("alert"),
        h("span", { text: "Hindsight memory unavailable. SQLite ranking is still shown." })
      )
    );
    return;
  }
  if (!state.playbookRecall || !state.playbookRecall.length) {
    box.appendChild(emptyState("memory", "No playbook memories recalled yet", "Outcomes retained to playbook-outcomes will appear here."));
    return;
  }
  appendRecallGroup(box, "Playbook outcome memories", state.playbookRecall);
}

/* ==========================================================================
   Memory view
   ========================================================================== */

function updatePendingUi(s) {
  const navCount = el("navPendingCount");
  if (navCount) {
    navCount.hidden = !s.pending_sync;
    navCount.textContent = String(s.pending_sync || 0);
  }
  const pendingText = el("pendingText");
  if (pendingText) {
    pendingText.textContent = s.pending_sync
      ? `${s.pending_sync} row(s) pending sync · ${s.calls} calls and ${s.outcomes} outcomes in SQLite`
      : `Everything is synced · ${s.calls} calls and ${s.outcomes} outcomes in SQLite`;
  }
  const bar = el("syncBarFill");
  if (bar) {
    const total = (s.calls || 0) + (s.outcomes || 0);
    const synced = (s.synced_calls || 0) + (s.synced_outcomes || 0);
    bar.style.width = total ? Math.round((synced / total) * 100) + "%" : "0%";
  }
}

function refreshMemoryView() {
  ensureDeals().then(() => {
    if (el("memDealSelect").value) loadMemoryData();
  });
  loadStats();
}

function pill(text, cls) {
  return h("span", { class: "badge " + (cls || ""), text });
}

function renderMemoryPipeline(data) {
  const box = el("memoryPipeline");
  if (!box) return;
  clear(box);
  const dealId = data.deal ? data.deal.deal_id : el("memDealSelect").value;
  const dealCount = (data.deal_recall || []).length;
  const playbookCount = (data.playbook_recall || []).length;
  const nodes = [
    {
      tone: "", iconName: "database",
      title: "Stored · SQLite",
      value: `${(data.calls || []).length} calls · ${(data.outcomes || []).length} outcomes`,
      sub: `${(data.suggestions || []).length} suggestions · ${data.pending_sync || 0} pending sync`,
    },
    {
      tone: "mem", iconName: "memory",
      title: `Deal bank · deal-${dealId}`,
      value: data.no_memory ? "Recall unavailable" : `${dealCount} recalled item${dealCount === 1 ? "" : "s"}`,
      sub: "Calls, buyer roles, objections and outcomes",
    },
    {
      tone: "mem", iconName: "spark",
      title: "Playbook bank · playbook-outcomes",
      value: data.no_memory ? "Recall unavailable" : `${playbookCount} recalled item${playbookCount === 1 ? "" : "s"}`,
      sub: "Tactic outcomes and failure reasons",
    },
  ];
  nodes.forEach((n, i) => {
    if (i > 0) {
      box.appendChild(h("div", { class: "pipe-arrow", "aria-hidden": "true" }, icon("arrowRight")));
    }
    box.appendChild(
      h("div", { class: "pipe-node " + n.tone },
        h("span", { class: "pipe-ico" }, icon(n.iconName)),
        h("div", { style: { minWidth: "0" } },
          h("div", { class: "pipe-title", text: n.title }),
          h("div", { class: "pipe-value", text: n.value }),
          h("div", { class: "pipe-sub", text: n.sub })
        )
      )
    );
  });
}

async function loadMemoryData() {
  const dealId = el("memDealSelect").value;
  const timeline = el("memTimeline");
  const recall = el("memRecall");
  if (!dealId) return;
  clear(timeline).appendChild(skeletonBlock(4));
  clear(recall).appendChild(skeletonBlock(4));
  try {
    const data = await api.memory(dealId);
    clear(timeline);
    clear(recall);
    renderMemoryPipeline(data);
    renderMemoryDealMeta(data);

    timeline.appendChild(h("div", { class: "tiny", style: { marginBottom: "10px" }, text: `${data.calls.length} call(s), ${data.suggestions.length} suggestion(s), ${data.outcomes.length} outcome(s) · ${data.pending_sync} pending sync` }));

    const callsList = h("ul", { class: "timeline" });
    (data.calls || []).forEach((c) => {
      const transcript = c.transcript || "";
      callsList.appendChild(
        h("li", {},
          h("div", { class: "timeline-head" },
            h("span", { text: `Call #${c.call_number} — ${c.buyer_role || "Buyer"}` }),
            pill(c.synced ? "in Hindsight" : "pending sync", c.synced ? "ok" : "warn")
          ),
          h("div", { class: "timeline-meta", text: `${fmtDateTime(c.timestamp)} · objections: ${(c.objections || []).join(", ") || "none"}` }),
          h("div", { class: "timeline-snippet", text: transcript.slice(0, 140) + (transcript.length > 140 ? "…" : "") }),
          transcript.length > 140
            ? h("details", {}, h("summary", { text: "Show full transcript" }), h("p", { text: transcript }))
            : null
        )
      );
    });
    if (!(data.calls || []).length) {
      callsList.appendChild(h("li", { class: "subtle", text: "No calls saved for this deal yet." }));
    }
    timeline.appendChild(h("div", { class: "brief-block-title", style: { marginTop: "6px" }, text: `Calls (${(data.calls || []).length})` }));
    timeline.appendChild(callsList);

    const sugList = h("ul", { class: "timeline" });
    (data.suggestions || []).forEach((s) => {
      const success = s.result === "won" || s.result === "advanced";
      sugList.appendChild(
        h("li", { class: s.has_outcome ? "outcome" : "" },
          h("div", { class: "timeline-head" },
            h("span", { text: `${objectionLabel(s.objection_type)} → ${tacticLabel(s.tactic_id)}` }),
            s.has_outcome
              ? pill(`${s.result}${s.used ? "" : " (not used)"}`, success ? "ok" : "bad")
              : pill("open", "warn")
          ),
          h("div", { class: "timeline-meta", text: `${s.suggestion_id} · ${fmtDateTime(s.timestamp)}${s.note ? " · " + s.note : ""}` })
        )
      );
    });
    if (!(data.suggestions || []).length) {
      sugList.appendChild(h("li", { class: "subtle", text: "No suggestions recorded yet." }));
    }
    timeline.appendChild(h("div", { class: "brief-block-title", text: `Suggestions & outcomes (${(data.suggestions || []).length})` }));
    timeline.appendChild(sugList);

    if (data.no_memory) {
      recall.appendChild(
        h("div", { class: "alert warn" }, icon("alert"),
          h("span", { text: "Hindsight memory unavailable. " + (data.errors || []).join(" | ") })
        )
      );
    } else {
      const hasAny = (data.deal_recall || []).length || (data.playbook_recall || []).length;
      if (!hasAny) {
        recall.appendChild(emptyState("memory", "No memories recalled", "Hindsight returned no items for this deal's query yet."));
      }
      appendRecallGroup(recall, `Deal bank deal-${dealId}`, data.deal_recall);
      appendRecallGroup(recall, "Playbook bank playbook-outcomes", data.playbook_recall);
    }
  } catch (e) {
    clear(timeline).appendChild(h("div", { class: "alert bad" }, icon("alert"), h("span", { text: "Memory view unavailable: " + e.message })));
    clear(recall);
  }
}

function renderMemoryDealMeta(data) {
  const box = el("memDealMeta");
  if (!box) return;
  clear(box);
  const d = data.deal || {};
  const items = [
    ["Company", d.company || "—"],
    ["Stage", d.stage || "—"],
    ["Value", money(d.value_usd ?? d.deal_value_usd)],
    ["Last contact", fmtDate(d.last_contact_at)],
  ];
  if (d.competitor_mentioned) items.push(["Competitor", d.competitor_mentioned]);
  items.forEach(([label, value]) => {
    box.appendChild(h("span", { class: "deal-meta-chip" }, `${label}: `, h("strong", { text: value })));
  });
}

function renderSearchResults(query, results) {
  const box = clear(el("memorySearchResults"));
  if (!results.length) {
    box.appendChild(emptyState("search", `No stored memories match “${query}”`, "Try another word from a transcript, objection type, tactic ID, or deal company."));
    return;
  }
  box.appendChild(h("div", { class: "tiny", text: `${results.length} result(s) for “${query}”` }));
  results.forEach((r) => {
    box.appendChild(
      h("div", { class: "search-result" },
        h("div", { class: "search-result-head" },
          h("span", { class: "badge " + (r.kind === "call" ? "accent" : "ok"), text: r.kind === "call" ? "Call" : "Outcome" }),
          h("span", { class: "search-result-title", text: r.title }),
          h("span", { class: "badge " + (r.synced ? "ok" : "warn"), style: { marginLeft: "auto" }, text: r.synced ? "in Hindsight" : "pending sync" })
        ),
        h("div", { class: "search-result-snippet", text: r.snippet || "" }),
        h("div", { class: "search-result-meta", text: `${r.deal_id} · ${r.company} · ${fmtDateTime(r.timestamp)} · ${r.meta || ""}` })
      )
    );
  });
}

async function handleMemorySearch(e) {
  e.preventDefault();
  const input = el("memorySearchInput");
  const query = input.value.trim();
  const box = clear(el("memorySearchResults"));
  if (!query) {
    box.appendChild(h("div", { class: "alert warn" }, icon("alert"), h("span", { text: "Type a keyword to search stored memories." })));
    input.focus();
    return;
  }
  const btn = el("memorySearchBtn");
  setBusy(btn, true, "Searching…");
  try {
    const results = await api.memorySearch(query);
    state.memorySearchQuery = query;
    renderSearchResults(query, results);
  } catch (err) {
    box.appendChild(h("div", { class: "alert bad" }, icon("alert"), h("span", { text: "Search failed: " + err.message })));
    toast("Search failed: " + err.message, "bad");
  } finally {
    setBusy(btn, false);
  }
}

async function handleSync() {
  const btn = el("syncBtn");
  setBusy(btn, true, "Syncing…");
  try {
    const res = await api.syncRetry();
    const s = res.summary || {};
    if (s.ok) {
      toast(`Synced ${s.calls_synced || 0} call(s) and ${s.outcomes_synced || 0} outcome(s). Pending: ${s.pending ?? 0}.`, "ok");
    } else {
      toast(`Partial sync. Synced ${s.calls_synced || 0} call(s) and ${s.outcomes_synced || 0} outcome(s). Pending: ${s.pending ?? "?"}. ${s.error || ""}`.trim(), "bad");
    }
    loadStats();
    loadPlaybook();
    if (el("memDealSelect").value) loadMemoryData();
    loadActivity();
    loadRisks();
  } catch (e) {
    toast("Sync failed: " + e.message, "bad");
  } finally {
    setBusy(btn, false);
  }
}

/* ==========================================================================
   Chat
   ========================================================================== */

async function loadChatSuggestions() {
  state.chatSuggestionsLoaded = true;
  try {
    const res = await api.playbook();
    const ranking = (res.ranking || []).filter((t) => t.total > 0);
    const prompts = [];
    if (ranking.length >= 2) {
      prompts.push(`Compare ${tacticLabel(ranking[0].tactic_id)} and ${tacticLabel(ranking[1].tactic_id)}.`);
    } else if (ranking.length === 1) {
      prompts.push(`What does the playbook say about ${tacticLabel(ranking[0].tactic_id)}?`);
    }
    const withIssues = ranking.find((t) => (t.failure_reasons || []).length);
    if (withIssues) {
      prompts.push(`Why did ${tacticLabel(withIssues.tactic_id)} fail?`);
    }
    prompts.push("What works when the CISO raises a security objection?");
    prompts.push("What failed when a competitor was mentioned?");
    if (prompts.length) {
      state.chatSuggestions = prompts.slice(0, 4);
      renderChatSuggestions();
      renderChatAsidePrompts();
    }
  } catch (e) {
    // keep the default prompts
  }
}

function renderChatSuggestions() {
  const box = el("chatSuggestions");
  if (!box) return;
  clear(box);
  state.chatSuggestions.forEach((prompt) => {
    box.appendChild(
      h("button", {
        class: "sugg-chip",
        type: "button",
        onclick: () => {
          if (state.askInFlight) return;
          sendChat(prompt);
        },
      }, prompt)
    );
  });
}

function renderChatAsidePrompts() {
  const box = el("chatAsidePrompts");
  if (!box) return;
  clear(box);
  state.chatSuggestions.forEach((prompt) => {
    box.appendChild(
      h("button", {
        class: "aside-prompt",
        type: "button",
        onclick: () => {
          if (state.askInFlight) return;
          sendChat(prompt);
        },
      }, prompt)
    );
  });
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function inlineMarkdown(text) {
  return text
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|\s)\*([^*\n]+)\*/g, "$1<em>$2</em>");
}

function markdownToHtml(text) {
  const lines = escapeHtml(text).replace(/\r\n/g, "\n").split("\n");
  const out = [];
  let list = null;
  const closeList = () => {
    if (list) {
      out.push(list === "ol" ? "</ol>" : "</ul>");
      list = null;
    }
  };
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    if (heading) {
      closeList();
      out.push(`<h4>${inlineMarkdown(heading[1])}</h4>`);
    } else if (bullet || numbered) {
      const kind = numbered ? "ol" : "ul";
      if (list !== kind) {
        closeList();
        out.push(kind === "ol" ? "<ol>" : "<ul>");
        list = kind;
      }
      out.push(`<li>${inlineMarkdown((bullet || numbered)[1])}</li>`);
    } else {
      closeList();
      out.push(`<p>${inlineMarkdown(line)}</p>`);
    }
  }
  closeList();
  return out.join("");
}

function messageNode(msg) {
  const isUser = msg.role === "user";
  const bubble = h("div", { class: "msg-bubble" + (msg.error ? " error" : "") + (isUser || msg.error ? "" : " md") });
  if (isUser || msg.error) bubble.textContent = msg.text;
  else bubble.innerHTML = markdownToHtml(msg.text);
  const meta = h("div", { class: "msg-meta" },
    h("span", { text: fmtTime(msg.ts) }),
    !isUser
      ? h("button", {
          class: "msg-copy",
          type: "button",
          "aria-label": "Copy response",
          onclick: () => copyText(msg.text),
        }, icon("copy"), "Copy")
      : null
  );
  return h("div", { class: "msg " + (isUser ? "user" : "agent") },
    h("div", { class: "msg-avatar", "aria-hidden": "true", text: isUser ? "You" : "AI" }),
    h("div", {}, bubble, meta)
  );
}

function renderChat() {
  const box = el("chatMessages");
  if (!box) return;
  const wasNearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  clear(box);
  if (!state.chat.length) {
    box.appendChild(
      messageNode({
        role: "agent",
        text: "Hi — I'm your playbook agent. Ask me what worked or failed in past deals. My answers come from Hindsight reflect over the playbook memory bank.",
        ts: new Date().toISOString(),
      })
    );
  } else {
    state.chat.forEach((m) => box.appendChild(messageNode(m)));
  }
  if (state.askInFlight) {
    box.appendChild(
      h("div", { class: "msg agent" },
        h("div", { class: "msg-avatar", "aria-hidden": "true", text: "AI" }),
        h("div", { style: { display: "flex", flexDirection: "column", gap: "5px" } },
          h("div", { class: "msg-bubble", style: { display: "flex", alignItems: "center", gap: "8px" } },
            h("span", { class: "thinking-dots" }, h("i"), h("i"), h("i")),
            h("span", { class: "tiny", text: "Reflecting over Hindsight memories…" })
          )
        )
      )
    );
  }
  updateChatSendState();
  if (state.chat.length || state.askInFlight) {
    box.scrollTop = wasNearBottom || state.askInFlight ? box.scrollHeight : box.scrollTop;
  }
}

function updateChatSendState() {
  const input = el("chatInput");
  const btn = el("chatSend");
  if (!input || !btn) return;
  btn.disabled = state.askInFlight || !input.value.trim();
}

async function sendChat(text) {
  const query = (text || "").trim();
  if (!query || state.askInFlight) return;
  state.askInFlight = true;
  state.chat.push({ role: "user", text: query, ts: new Date().toISOString() });
  saveChat();
  el("chatInput").value = "";
  autoGrowChatInput();
  renderChat();
  try {
    const res = await api.ask(query);
    if (res.answer) {
      state.chat.push({ role: "agent", text: res.answer, ts: new Date().toISOString() });
    } else {
      const message = res.no_memory
        ? "Hindsight memory is unavailable, so I can't answer from the playbook right now." + (res.error ? " (" + res.error + ")" : "")
        : res.error || "No answer was returned.";
      state.chat.push({ role: "agent", text: message, ts: new Date().toISOString(), error: true });
      toast(res.no_memory ? "Hindsight memory unavailable" : "Agent could not answer", "bad");
    }
  } catch (e) {
    state.chat.push({ role: "agent", text: "Request failed: " + e.message, ts: new Date().toISOString(), error: true });
    toast("Request failed: " + e.message, "bad");
  } finally {
    state.askInFlight = false;
    saveChat();
    renderChat();
    el("chatInput").focus();
  }
}

function autoGrowChatInput() {
  const ta = el("chatInput");
  ta.style.height = "auto";
  ta.style.height = Math.min(ta.scrollHeight, 140) + "px";
}

async function handleNewChat() {
  if (state.askInFlight) {
    toast("Wait for the current answer before starting a new conversation.", "info");
    return;
  }
  if (!state.chat.length) {
    toast("This conversation is already empty.", "info");
    return;
  }
  const ok = await confirmDialog({
    title: "Start a new conversation?",
    message: "This clears the chat messages saved in this browser. Your persistent memories in SQLite and Hindsight are not deleted.",
    confirmText: "Clear conversation",
    cancelText: "Keep conversation",
    danger: true,
  });
  if (!ok) return;
  state.chat = [];
  try {
    window.localStorage.removeItem(CHAT_KEY);
  } catch (e) {
    // ignore storage errors
  }
  renderChat();
  toast("Started a new conversation", "ok");
  el("chatInput").focus();
}

/* ==========================================================================
   Wiring
   ========================================================================== */

function wireEvents() {
  // nav
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => navigate(btn.dataset.view));
  });
  window.addEventListener("hashchange", () => {
    const view = parseHash();
    if (view !== state.view) navigate(view, { push: false });
  });

  // mobile sidebar
  el("menuBtn").addEventListener("click", () => {
    if (el("sidebar").classList.contains("open")) closeSidebar();
    else openSidebar();
  });
  el("scrim").addEventListener("click", closeSidebar);

  // top/overview buttons
  el("topBriefBtn").addEventListener("click", () => navigate("agent"));
  el("topOutcomeBtn").addEventListener("click", () => openOutcomeModal({
    deal_id: el("dealSelect").value || el("memDealSelect").value || "",
  }));
  el("overviewBriefBtn").addEventListener("click", () => navigate("agent"));
  el("overviewChatBtn").addEventListener("click", () => navigate("chat"));
  el("memoryGoAskBtn").addEventListener("click", () => navigate("chat"));
  el("chatGoMemoryBtn").addEventListener("click", () => navigate("memory"));

  // activity filters
  el("activityFilter").addEventListener("click", (e) => {
    const seg = e.target.closest(".seg");
    if (!seg) return;
    state.activityFilter = seg.dataset.kind || "all";
    document.querySelectorAll("#activityFilter .seg").forEach((s) => s.classList.toggle("active", s === seg));
    renderActivity();
  });

  // agent form
  el("briefForm").addEventListener("submit", handleBriefSubmit);
  el("transcript").addEventListener("input", () => {
    updateTranscriptCount();
    if (el("transcript").value.trim()) setTranscriptFieldInvalid(false);
  });
  el("dealSelect").addEventListener("change", () => {
    const dealId = el("dealSelect").value;
    loadTranscript(dealId);
    if (el("memDealSelect").value !== dealId) el("memDealSelect").value = dealId;
    if (state.view === "memory") loadMemoryData();
  });
  el("memoryToggle").addEventListener("click", () => {
    state.memoryOn = !state.memoryOn;
    el("memoryToggle").setAttribute("aria-checked", String(state.memoryOn));
    el("memoryToggleTitle").textContent = "Memory: " + (state.memoryOn ? "ON" : "OFF");
  });
  el("openOutcomeBtn").addEventListener("click", () => openOutcomeModal(null));

  // outcome modal
  el("outcomeForm").addEventListener("submit", handleOutcomeSubmit);
  el("outcomeCloseBtn").addEventListener("click", closeOutcomeModal);
  el("outcomeCancelBtn").addEventListener("click", closeOutcomeModal);
  el("outcomeModal").addEventListener("mousedown", (e) => {
    if (e.target === el("outcomeModal")) closeOutcomeModal();
  });

  // playbook
  el("objectionFilter").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    state.objectionFilter = chip.dataset.objection || "";
    document.querySelectorAll("#objectionFilter .chip").forEach((c) => c.classList.toggle("active", c === chip));
    loadPlaybook();
  });
  el("playbookMode").addEventListener("click", (e) => {
    const seg = e.target.closest(".seg");
    if (!seg) return;
    state.playbookMode = seg.dataset.mode === "compare" ? "compare" : "ranking";
    syncPlaybookMode();
    renderTactics();
  });
  el("playbookRefreshBtn").addEventListener("click", () => {
    loadPlaybook().then(() => toast("Playbook refreshed", "ok"));
  });

  // memory
  el("memDealSelect").addEventListener("change", loadMemoryData);
  el("memorySearchForm").addEventListener("submit", handleMemorySearch);
  el("memorySearchClear").addEventListener("click", () => {
    el("memorySearchInput").value = "";
    clear(el("memorySearchResults"));
    el("memorySearchInput").focus();
  });
  el("syncBtn").addEventListener("click", handleSync);

  // chat
  el("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    sendChat(el("chatInput").value);
  });
  el("chatInput").addEventListener("input", () => {
    autoGrowChatInput();
    updateChatSendState();
  });
  el("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendChat(el("chatInput").value);
    }
  });
  el("newChatBtn").addEventListener("click", handleNewChat);

  // global Escape
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const confirmBackdrop = el("confirmModal");
    if (!confirmBackdrop.hidden) {
      const cancelBtn = el("confirmCancel");
      if (cancelBtn) cancelBtn.click();
      return;
    }
    if (!el("outcomeModal").hidden) closeOutcomeModal();
    if (el("sidebar").classList.contains("open")) closeSidebar();
  });

  // refresh when tab/app regains focus
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.view === "overview") refreshOverview();
  });
}

function init() {
  hydrateIcons();
  renderBriefEmpty();
  renderChatSuggestions();
  renderChatAsidePrompts();
  renderDealContext("");
  wireEvents();
  updateTranscriptCount();
  updateChatSendState();
  renderChat();
  navigate(parseHash(), { push: false });
  loadDeals();
  loadChatSuggestions();
}

init();
