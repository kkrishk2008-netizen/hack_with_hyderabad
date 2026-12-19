// Deal Intelligence Agent — frontend application.

import { api } from "./api.js";
import {
  el, h, clear, icon, toast, copyText, fmtDateTime, fmtTime, fmtRelative, money,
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
  stats: null,
  chat: loadChat(),
  lastBrief: null,
  memorySearchQuery: "",
};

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
  else if (view === "chat") renderChat();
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
  if (!state.stats) {
    clear(grid);
    for (let i = 0; i < 6; i += 1) grid.appendChild(h("div", { class: "skeleton sk-card" }));
    clear(flow).appendChild(h("div", { class: "skeleton sk-card", style: { gridColumn: "1 / -1" } }));
  }
  try {
    const s = await api.stats();
    state.stats = s;
    setConnection(true, "Connected");
    renderStats(s);
    renderMemoryFlow(s);
    updatePendingUi(s);
  } catch (e) {
    setConnection(false, "API offline");
    clear(grid).appendChild(
      h("div", { class: "alert bad", style: { gridColumn: "1 / -1" } }, icon("alert"), h("span", { text: "Could not load stats: " + e.message }))
    );
    clear(flow).appendChild(h("div", { class: "alert bad", style: { gridColumn: "1 / -1" } }, icon("alert"), h("span", { text: "Stats unavailable: " + e.message })));
  }
}

function statCard({ label, value, foot, iconName, tone, small, onClick, actionLabel }) {
  const isButton = typeof onClick === "function";
  const node = h(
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
  return node;
}

function renderStats(s) {
  const grid = el("overviewStats");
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
        const target = el("risksList").closest(".card");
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
  const flow = clear(el("memoryFlow"));
  const steps = [
    {
      kicker: "Source of truth · SQLite",
      value: `${s.calls} calls · ${s.outcomes} outcomes`,
      desc: `${s.synced_calls ?? 0} calls and ${s.synced_outcomes ?? 0} outcomes synced`,
    },
    {
      kicker: "Long-term memory · Hindsight",
      value: s.pending_sync === 0 ? "Fully synced" : `${s.pending_sync} pending sync`,
      desc: "Banks: deal-<id> and playbook-outcomes",
    },
    {
      kicker: "Ranking · used outcomes",
      value: s.top_tactic ? tacticLabel(s.top_tactic) : "—",
      desc: s.top_tactic ? `Sample: ${s.top_tactic_label}` : "No used outcomes yet",
    },
  ];
  steps.forEach((step) => {
    flow.appendChild(
      h("div", { class: "flow-step" },
        h("div", { class: "flow-kicker", text: step.kicker }),
        h("div", { class: "flow-value", text: step.value }),
        h("div", { class: "flow-desc", text: step.desc })
      )
    );
  });
}

async function loadActivity() {
  const box = el("activityList");
  clear(box).appendChild(skeletonBlock(4));
  try {
    const events = await api.activity();
    clear(box);
    if (!events.length) {
      box.appendChild(emptyState("inbox", "No activity yet", "Generate a brief or log an outcome to see recent interactions here."));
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
          )
        )
      );
    });
    box.appendChild(list);
  } catch (e) {
    clear(box).appendChild(errorState("Could not load recent activity: " + e.message));
  }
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
  const node = h("div", { style: { padding: "14px 18px" } },
    h("div", { class: "alert bad" }, icon("alert"), h("span", { text: message }),
      retry ? h("button", { class: "btn secondary sm", type: "button", style: { marginLeft: "auto" }, onclick: retry }, "Retry") : null
    )
  );
  return node;
}

async function loadRisks() {
  const box = el("risksList");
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
            h("div", { class: "risk-reasons", text: (r.reasons || []).join("; ") })
          ),
          r.stage ? h("span", { class: "badge bad", text: r.stage }) : null
        )
      );
    });
  } catch (e) {
    clear(box).appendChild(errorState("Could not load at-risk deals: " + e.message));
  }
}

async function loadLeaders() {
  const box = el("leadersList");
  clear(box).appendChild(skeletonBlock(4));
  try {
    const res = await api.playbook();
    renderLeaders(res.ranking || []);
  } catch (e) {
    clear(box).appendChild(errorState("Could not load playbook: " + e.message));
  }
}

function renderLeaders(ranking) {
  const box = el("leadersList");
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
   Deals + transcript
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
  clear(sel).appendChild(h("option", { value: "", text: "Loading deals…" }));
  try {
    const deals = sortDeals(await api.deals());
    state.deals = deals;
    state.dealsLoaded = true;
    setConnection(true, "Connected");

    clear(sel);
    clear(memSel);
    deals.forEach((d) => {
      sel.appendChild(h("option", { value: d.deal_id, text: dealLabel(d) }));
      memSel.appendChild(h("option", { value: d.deal_id, text: dealLabel(d) }));
    });
    if (!deals.length) {
      sel.appendChild(h("option", { value: "", text: "(no deals seeded)" }));
      memSel.appendChild(h("option", { value: "", text: "(no deals seeded)" }));
      toast("No deals found. Run reset.py to seed demo data.", "bad");
      return;
    }
    const demo = deals.find((d) => DEMO_DEALS.includes(d.deal_id));
    const initial = demo ? demo.deal_id : deals[0].deal_id;
    sel.value = initial;
    memSel.value = initial;
    await loadTranscript(initial);
  } catch (e) {
    state.dealsLoaded = false;
    setConnection(false, "API offline");
    clear(sel).appendChild(h("option", { value: "", text: "Could not load deals" }));
    toast("Could not load deals: " + e.message, "bad");
    showBriefError("Could not load deals: " + e.message);
  }
}

async function loadTranscript(dealId) {
  if (!dealId) return;
  const seq = ++state.transcriptSeq;
  el("transcript").value = "";
  el("buyerRole").value = "";
  updateTranscriptCount();
  state.suggestions = [];
  renderSuggestions();
  el("outcomeDealId").value = dealId;
  setTranscriptFieldInvalid(false);
  try {
    const data = await api.transcript(dealId);
    if (seq !== state.transcriptSeq) return;
    el("transcript").value = data.transcript || "";
    el("buyerRole").value = data.buyer_role || "";
    el("outcomeDealId").value = dealId;
    updateTranscriptCount();
    state.suggestions = data.suggestions || [];
    renderSuggestions();
  } catch (e) {
    if (seq !== state.transcriptSeq) return;
    toast("Could not load transcript: " + e.message, "bad");
    showBriefError("Could not load transcript for " + dealId + ": " + e.message);
  }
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
        "The agent extracts objections, recalls Hindsight memories when Memory is ON, and drafts rebuttals from SQLite rankings."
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
      h("span", { class: "badge accent", text: `Memory ${res.memory_mode === "on" ? "ON" : "OFF"}` }),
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
      h("div", { class: "alert accent" }, icon("spark"),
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
    b.objections.forEach((o) => {
      objBlock.appendChild(
        h("div", { class: "objection-row" },
          h("span", { class: "objection-type", text: objectionLabel(o.objection_type) }),
          h("span", { class: "objection-quote", text: `“${o.buyer_phrasing}”` }),
          h("span", { class: "badge", text: o.confidence })
        )
      );
    });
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
      rebBlock.appendChild(
        h("div", { class: "rebuttal" },
          h("div", { class: "rebuttal-top" },
            h("span", { class: "badge accent", text: objectionLabel(r.objection_type) }),
            h("span", { class: "badge", text: tacticLabel(r.tactic_id) }),
            h("span", { class: "badge", text: `sample: ${r.sample_label}` }),
            r.thin_evidence ? h("span", { class: "badge warn", text: "thin evidence" }) : null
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
    const wrap = h("div", { class: "disclosure-body", style: { padding: "0" } });
    appendRecallGroup(wrap, "Deal memories recalled", res.deal_recall);
    appendRecallGroup(wrap, "Playbook memories recalled", res.playbook_recall);
    const details = h("details", { class: "disclosure", open: totalRecalled > 0 },
      h("summary", {}, `Recalled from Hindsight (${totalRecalled})`),
      h("div", { class: "disclosure-body" }, wrap)
    );
    body.appendChild(details);
  }

  body.appendChild(
    h("div", { class: "tiny", text: `Memory mode: ${res.memory_mode}${res.no_memory ? " · Hindsight unavailable" : ""}` })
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
    if (res.brief) {
      toast(res.no_memory ? "Brief ready (Hindsight unavailable)" : "Brief ready", res.no_memory ? "info" : "ok");
    } else {
      toast("Brief failed: " + (res.error || "no brief returned"), "bad");
      if (res.error) showBriefError(res.error);
    }
    loadStats();
    loadActivity();
    loadPlaybook();
    if (el("memDealSelect").value) loadMemoryData();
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
    if (el("memDealSelect").value) loadMemoryData();
    if (state.lastBrief && state.lastBrief.brief && state.lastBrief.brief.deal_id === dealId) {
      // Keep the visible brief unchanged; ranking panels refresh from the server.
    }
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
  if (card) {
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
    ? `${state.ranking.length} tactics`
    : "Ranked by success rate";

  if (!state.ranking.length) {
    list.appendChild(emptyState("playbook", "No outcome data yet", "Run the seed data or log outcomes to populate rankings."));
    return;
  }

  state.ranking.forEach((t, index) => {
    const pct = t.success_rate == null ? null : Math.round(t.success_rate * 100);
    const issues = t.failure_reasons || [];
    const item = h("div", { class: "tactic-item" },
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
          : null
      )
    );
    list.appendChild(item);
  });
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
  } catch (e) {
    toast("Sync failed: " + e.message, "bad");
  } finally {
    setBusy(btn, false);
  }
}

/* ==========================================================================
   Chat
   ========================================================================== */

function renderChatSuggestions() {
  const box = clear(el("chatSuggestions"));
  SUGGESTED_PROMPTS.forEach((prompt) => {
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

function messageNode(msg) {
  const isUser = msg.role === "user";
  const bubble = h("div", { class: "msg-bubble" + (msg.error ? " error" : ""), text: msg.text });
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
  el("overviewBriefBtn").addEventListener("click", () => navigate("agent"));
  el("overviewChatBtn").addEventListener("click", () => navigate("chat"));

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
  wireEvents();
  updateTranscriptCount();
  updateChatSendState();
  renderChat();
  navigate(parseHash(), { push: false });
  loadDeals();
}

init();
