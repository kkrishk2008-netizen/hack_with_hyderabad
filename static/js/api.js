// API client for the Deal Intelligence Agent backend (same origin).

async function request(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch (e) {
    throw new Error("Cannot reach the server. Check that main.py is running.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    let detail = body && body.detail ? body.detail : `HTTP ${res.status}`;
    if (Array.isArray(detail)) {
      detail = detail.map((d) => (d && d.msg ? d.msg : JSON.stringify(d))).join("; ");
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return body;
}

const jsonPost = (body) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  deals: () => request("/deals"),
  transcript: (dealId) => request(`/deals/${encodeURIComponent(dealId)}/transcript`),
  brief: (payload) => request("/brief", jsonPost(payload)),
  outcome: (payload) => request("/outcome", jsonPost(payload)),
  playbook: (objectionType) =>
    request("/playbook" + (objectionType ? `?objection_type=${encodeURIComponent(objectionType)}` : "")),
  ask: (query) => request("/ask", jsonPost({ query })),
  risks: () => request("/risks"),
  memory: (dealId) => request(`/memory/${encodeURIComponent(dealId)}`),
  memorySearch: (q) => request(`/memory/search?q=${encodeURIComponent(q)}`),
  stats: () => request("/stats"),
  activity: () => request("/activity"),
  syncRetry: () => request("/sync/retry", { method: "POST" }),
};
