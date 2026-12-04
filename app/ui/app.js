/* Operator UI: vanilla JS, no build step. All untrusted text goes through esc(). */
"use strict";

const S = { queue: null, selected: null, detail: null, crews: [], dmas: null, tab: "queue" };
const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x) => `${Math.round((x ?? 0) * 100)}%`;
const actor = () => $("#actor").value;

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const text = await res.text();
  let body; try { body = text ? JSON.parse(text) : null; } catch { body = text; }
  if (!res.ok) {
    const msg = body && body.detail ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : res.statusText;
    throw new Error(`${res.status}: ${msg}`);
  }
  return body;
}
const post = (path, data) => api(path, { method: "POST", body: JSON.stringify(data ?? {}) });

function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.add("hidden"), isError ? 7000 : 3500);
}

function fmtTs(ts) {
  if (!ts) return "-";
  return ts.replace("T", " ").replace(":00Z", "Z");
}
function localBD(ts) { // Bangladesh local time = UTC+6
  if (!ts) return "";
  const d = new Date(ts); if (isNaN(d)) return "";
  const l = new Date(d.getTime() + 6 * 3600e3);
  return `(${l.toISOString().slice(11, 16)} Dhaka)`;
}

/* ---------- status pills: icon + label, never colour alone ---------- */
function confPill(item) {
  const cls = { high: "good", medium: "warning", low: "critical" }[item.confidence_band] || "warning";
  const ico = { high: "&#9650;", medium: "&#9632;", low: "&#9660;" }[item.confidence_band] || "?";
  return `<span class="pill ${cls}" title="Confidence in the stated pattern"><span class="ico">${ico}</span>${esc(item.confidence_band)} ${pct(item.confidence)}</span>`;
}
function freshPill(f) {
  const map = { live: ["good", "&#9679;", "live feed"], stale: ["warning", "&#9888;", "stale feed"], offline: ["critical", "&#10005;", "offline feed"], unknown: ["", "&#9675;", "no sensor"] };
  const [cls, ico, label] = map[f] || map.unknown;
  return `<span class="pill ${cls}"><span class="ico">${ico}</span>${label}</span>`;
}
const reviewMark = (item) => item.review_required ? `<span class="review" title="A human must review before acting">&#9873; review required</span>` : "";

/* ---------- loading ---------- */
async function loadQueue(force = true) {
  const prev = S.queue?.generated_at;
  try {
    S.queue = await api("/queue");
  } catch (e) { toast("Queue unavailable - " + e.message, true); return; }
  if (!force && prev === S.queue.generated_at) return; // nothing changed: keep operator's typing intact
  renderHeader();
  renderQueue();
  renderMap();
  if (!S.selected && S.queue.items.length) select(S.queue.items[0].dma_id);
  else if (S.selected) refreshDetail();
}

function renderHeader() {
  const q = S.queue;
  $("#asOf").textContent = fmtTs(q.as_of);
  $("#asOfLocal").textContent = localBD(q.as_of);
  const rk = { fusion: ["good", "fusion policy"], builtin: ["warning", "built-in policy"], fallback: ["critical", "FALLBACK ranker"] }[q.ranker] || ["", q.ranker];
  $("#rankerBadge").className = `pill ${rk[0]}`;
  $("#rankerBadge").innerHTML = `<span class="ico">&#9881;</span>${esc(rk[1])}`;
  $("#versionBadge").textContent = `${q.policy_version} / ${q.model_version}`;
  const b = $("#banner");
  if (q.degraded) {
    const crit = q.served_from_snapshot || q.ranker === "fallback";
    b.className = "banner" + (crit ? " critical" : "");
    b.innerHTML = `<b>&#9888; Degraded mode</b> - ` + q.degraded_reasons.map(esc).join(" &middot; ") +
      `. Confidence is capped and affected items need human review.`;
  } else {
    b.className = "banner hidden";
  }
  document.querySelectorAll("[data-requires-db]").forEach((el) => (el.disabled = !!q.served_from_snapshot));
}

function factorChips(item) {
  const down = item.role_outputs.filter((r) => r.status === "down").map((r) => `<span class="chip down" title="role down">${esc(r.role)}</span>`);
  const chips = item.factors.filter((f) => f.weight > 0).sort((a, b) => b.contribution - a.contribution)
    .map((f) => `<span class="chip" title="${esc(f.detail || "")} (weight ${f.weight}, raw ${f.raw})">${esc(f.name)} <b>+${f.contribution.toFixed(2)}</b></span>`);
  return chips.concat(down).join("");
}

function renderQueue() {
  const items = S.queue.items;
  $("#queueCount").textContent = `${items.length} DMAs - ${items.filter((i) => i.review_required).length} need review`;
  $("#queue").innerHTML = items.map((it) => `
    <li class="qitem ${it.dma_id === S.selected ? "selected" : ""}" data-dma="${esc(it.dma_id)}" tabindex="0">
      <div class="qrow">
        <span class="rank">#${it.rank}</span>
        <div style="flex:1;min-width:0">
          <div class="qname">${esc(it.dma_id)} <span class="muted small">${esc(it.dma_name)}</span></div>
          <div class="qsub">${esc(it.pattern_label)}</div>
        </div>
        <span class="muted small" title="Priority score">${it.priority_score.toFixed(2)}</span>
      </div>
      <div class="scorebar"><i style="width:${Math.round(it.priority_score * 100)}%"></i></div>
      <div class="qrow" style="flex-wrap:wrap;gap:6px">
        ${confPill(it)} ${freshPill(it.freshness)} ${reviewMark(it)}
        ${it.rank_frozen_at ? `<span class="pill warning"><span class="ico">&#10052;</span>rank frozen ${esc(fmtTs(it.rank_frozen_at).slice(11))}</span>` : ""}
        ${it.case_id ? `<span class="pill"><span class="ico">&#128100;</span>${esc(it.case_id)} ${esc(it.case_status)} - ${esc(it.case_owner)}</span>` : ""}
      </div>
      <div class="chips">${factorChips(it)}</div>
    </li>`).join("");
  document.querySelectorAll(".qitem").forEach((el) => {
    el.onclick = () => select(el.dataset.dma);
    el.onkeydown = (e) => { if (e.key === "Enter") select(el.dataset.dma); };
  });
}

/* ---------- map (offline SVG: centroids + the 2 known polygons + critical sites) ---------- */
async function renderMap() {
  if (!S.dmas) { try { S.dmas = await api("/dma"); } catch { return; } }
  const svg = $("#map");
  const W = 360, H = 300, pad = 34;
  const pts = S.dmas.dmas;
  const lats = pts.map((d) => d.centroid_lat), lons = pts.map((d) => d.centroid_lon);
  const [la0, la1, lo0, lo1] = [Math.min(...lats), Math.max(...lats), Math.min(...lons), Math.max(...lons)];
  const sx = (lon) => pad + ((lon - lo0) / (lo1 - lo0 || 1)) * (W - 2 * pad);
  const sy = (lat) => H - pad - ((lat - la0) / (la1 - la0 || 1)) * (H - 2 * pad);
  const byId = Object.fromEntries((S.queue?.items || []).map((i) => [i.dma_id, i]));
  const seq = (s) => s > 0.6 ? "var(--seq-300)" : s > 0.3 ? "var(--seq-450)" : "var(--seq-650)";
  let out = "";
  for (const d of pts) if (d.geometry) {
    const g = JSON.parse(d.geometry);
    const ring = g.coordinates[0].map(([lo, la]) => `${sx(lo).toFixed(1)},${sy(la).toFixed(1)}`).join(" ");
    out += `<polygon points="${ring}" fill="rgba(51,140,237,.12)" stroke="var(--seq-450)" stroke-width="1"/>`;
  }
  for (const s of S.dmas.critical_sites) {
    out += `<rect x="${sx(s.lon) - 3}" y="${sy(s.lat) - 3}" width="6" height="6" transform="rotate(45 ${sx(s.lon)} ${sy(s.lat)})" fill="var(--text-primary)" data-tip="${esc(s.name)} (${esc(s.site_type)})"/>`;
  }
  for (const d of pts) {
    const it = byId[d.dma_id] || { priority_score: 0, freshness: "unknown", rank: "?" };
    const r = 7 + it.priority_score * 16, x = sx(d.centroid_lon), y = sy(d.centroid_lat);
    const sel = d.dma_id === S.selected;
    if (it.freshness === "stale" || it.freshness === "offline") {
      out += `<circle cx="${x}" cy="${y}" r="${r + 5}" fill="none" stroke="var(--${it.freshness === "stale" ? "warning" : "critical"})" stroke-width="2" stroke-dasharray="${it.freshness === "stale" ? "4 3" : "1.5 3"}"/>`;
    }
    out += `<circle class="mapdot" data-dma="${esc(d.dma_id)}" cx="${x}" cy="${y}" r="${r}" fill="${seq(it.priority_score)}" stroke="${sel ? "var(--text-primary)" : "var(--surface-1)"}" stroke-width="2" style="cursor:pointer"
      data-tip="#${it.rank} ${esc(d.dma_id)} ${esc(d.name)}&#10;priority ${it.priority_score.toFixed(2)} - ${esc(it.pattern_label || "")}&#10;feed: ${esc(it.freshness)}"/>`;
    out += `<text x="${x}" y="${y - r - 4}" text-anchor="middle" font-size="10" fill="var(--text-secondary)" pointer-events="none">${esc(d.zone_code)}-${esc(d.dma_id.slice(-3))}</text>`;
  }
  svg.innerHTML = out;
  svg.querySelectorAll(".mapdot").forEach((c) => (c.onclick = () => select(c.dataset.dma)));
  bindTips(svg);
}

/* ---------- tooltips ---------- */
function bindTips(root) {
  const tip = $("#tooltip");
  root.querySelectorAll("[data-tip]").forEach((el) => {
    el.addEventListener("mouseenter", () => { tip.textContent = el.getAttribute("data-tip"); tip.style.whiteSpace = "pre-line"; tip.classList.remove("hidden"); });
    el.addEventListener("mousemove", (e) => { tip.style.left = e.clientX + 14 + "px"; tip.style.top = e.clientY + 12 + "px"; });
    el.addEventListener("mouseleave", () => tip.classList.add("hidden"));
  });
}

/* ---------- detail ---------- */
async function select(dmaId) {
  S.selected = dmaId;
  document.querySelectorAll(".qitem").forEach((el) => el.classList.toggle("selected", el.dataset.dma === dmaId));
  renderMap();
  await refreshDetail();
}

async function refreshDetail() {
  if (!S.selected) return;
  try { S.detail = await api(`/dma/${encodeURIComponent(S.selected)}`); }
  catch (e) {
    // DB down: show what the cached queue snapshot has
    const it = S.queue?.items.find((i) => i.dma_id === S.selected);
    S.detail = it ? { dma: { dma_id: it.dma_id, name: it.dma_name }, queue_item: it, metrics: [], reports: [], work_orders: [], pressure_events: [], cases: [], sensors: [], critical_sites: [] } : null;
  }
  if (S.queue?.served_from_snapshot && S.detail) {
    S.detail.queue_item = S.queue.items.find((i) => i.dma_id === S.selected) || S.detail.queue_item;
  }
  renderDetail();
  renderCasePanel();
}

function renderDetail() {
  const d = S.detail, it = d?.queue_item;
  if (!d || !it) { $("#detail").innerHTML = `<div class="empty">No data for this DMA.</div>`; return; }
  const roles = it.role_outputs.map((r) => `<tr>
      <td><b>${esc(r.role)}</b></td><td>${r.status === "down" ? "<span class='review'>DOWN</span>" : esc(r.status)}</td>
      <td>${r.score.toFixed(2)}</td><td>${pct(r.confidence)}</td><td>${esc(r.freshness)}</td>
      <td class="muted">${esc(r.pattern || "")}</td></tr>`).join("");
  const factors = it.factors.filter((f) => f.weight > 0).map((f) => `
    <div class="factor-row"><span>${esc(f.name)}</span>
      <div class="factor-bar" data-tip="${esc(f.name)}: raw ${f.raw} x weight ${f.weight} = ${f.contribution}"><i style="width:${Math.min(100, f.contribution / 0.4 * 100)}%"></i></div>
      <span class="muted">+${f.contribution.toFixed(3)} (w ${f.weight})</span></div>`).join("");
  const evidence = it.evidence.map((e) => `<tr><td>${esc(e.label)}</td><td><b>${esc(e.value)}</b> ${esc(e.unit || "")}</td><td class="muted">${esc(e.source || "")}</td><td class="muted">${esc(e.note || "")}</td></tr>`).join("");
  const list = (arr) => arr.length ? `<ul class="plain">${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="muted small">none</p>`;
  const reports = d.reports.slice(0, 12).map((r) => `<tr><td class="muted">${esc(fmtTs(r.ts).slice(5))}</td><td>${esc(r.channel)}</td><td>${esc(r.text)}</td><td class="muted">${r.duplicate_of ? "dup of " + esc(r.duplicate_of) : ""}</td></tr>`).join("");
  const wos = d.work_orders.map((w) => `<tr><td>${esc(w.wo_id)}</td><td>${esc(w.type)}</td><td>${esc(w.status)}</td><td>${esc(w.assignee_role || "unassigned")}</td><td class="muted">opened ${esc(fmtTs(w.opened_at))}${w.closed_at ? ", closed " + esc(fmtTs(w.closed_at)) : ""}</td></tr>`).join("");
  $("#detail").innerHTML = `
    <div class="panel-head">
      <div><h2 style="font-size:17px">#${it.rank} ${esc(it.dma_id)} - ${esc(it.dma_name)}</h2>
        <div class="muted">${esc(it.pattern_label)}</div></div>
      <div style="text-align:right">${confPill(it)} ${freshPill(it.freshness)}<br>${reviewMark(it)}</div>
    </div>
    <p class="explain">${esc(it.explanation_en)}</p>
    <div class="next-step"><b>Next safe step:</b> ${esc(it.next_step)}<br><span class="muted small">Suggested crew: ${esc(it.recommended_crew || "-")}</span></div>
    ${it.caveats.length ? `<ul class="caveats">${it.caveats.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}
    <h3>Ranking factors (priority ${it.priority_score.toFixed(3)})</h3>${factors}
    <h3>Trend vs own baseline</h3>
    <div class="charts">${chart(d.metrics, "night_flow_kl_h", "Night flow (kL/h)", "var(--series-1)")}${chart(d.metrics, "apparent_loss_kl", "Apparent loss = inflow - metered (kL/day)", "var(--series-2)")}</div>
    <div class="chart-legend"><span>&#9679; original</span><span>&#9675; generated</span><span>&#9670; scenario</span><span>&#9633; flags only (stale carry-forward)</span></div>
    <h3>Intelligence roles</h3>
    <table class="table"><tr><th>role</th><th>status</th><th>score</th><th>confidence</th><th>freshness</th><th>pattern</th></tr>${roles}</table>
    <h3>Evidence</h3>
    <table class="table"><tr><th>signal</th><th>value</th><th>source</th><th>note</th></tr>${evidence}</table>
    <div class="grid2" style="margin-top:6px">
      <div><h3>Alternatives considered</h3>${list(it.alternatives)}</div>
      <div><h3>Humans still decide</h3>${list(it.human_decisions)}</div>
    </div>
    ${it.alert_bn ? `<h3>Bangla alert (sample)</h3><div class="bn" lang="bn">${esc(it.alert_bn)}</div>` : ""}
    <h3>Citizen reports (${d.reports.length})</h3>
    ${reports ? `<table class="table">${reports}</table>` : `<p class="muted small">none mapped to this DMA</p>`}
    <h3>Work orders</h3>
    ${wos ? `<table class="table">${wos}</table>` : `<p class="muted small">none</p>`}`;
  bindTips($("#detail"));
}

/* Single-series line chart, one y-axis, hover tooltips on every point. */
function chart(metrics, key, title, color) {
  const pts = metrics.filter((m) => m[key] !== null && m[key] !== undefined);
  if (pts.length < 1) return `<div class="chart"><div class="chart-title">${esc(title)}</div><p class="muted small">no data</p></div>`;
  const W = 300, H = 130, l = 36, r = 8, t = 8, b = 20;
  const xs = pts.map((p) => new Date(p.ts).getTime());
  const ys = pts.map((p) => p[key]);
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (y0 === y1) { y0 -= 1; y1 += 1; }
  const padY = (y1 - y0) * 0.12; y0 -= padY; y1 += padY;
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = (v) => l + (x1 === x0 ? (W - l - r) / 2 : ((v - x0) / (x1 - x0)) * (W - l - r));
  const Y = (v) => t + (1 - (v - y0) / (y1 - y0)) * (H - t - b);
  const ticks = [y0 + padY, (y0 + y1) / 2, y1 - padY];
  let g = ticks.map((v) => `<line x1="${l}" x2="${W - r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${l - 4}" y="${Y(v) + 3}" text-anchor="end" font-size="9" fill="var(--text-secondary)">${v.toFixed(v < 100 ? 1 : 0)}</text>`).join("");
  if (y0 < 0 && y1 > 0) g += `<line x1="${l}" x2="${W - r}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--text-secondary)" stroke-dasharray="2 2"/>`;
  const line = pts.filter((p) => p.source !== "overlay_flags").map((p, i) => `${i ? "L" : "M"}${X(new Date(p.ts).getTime()).toFixed(1)},${Y(p[key]).toFixed(1)}`).join("");
  g += `<path d="${line}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>`;
  g += `<text x="${l}" y="${H - 5}" font-size="9" fill="var(--text-secondary)">${esc(pts[0].ts.slice(5, 10))}</text>`;
  g += `<text x="${W - r}" y="${H - 5}" font-size="9" text-anchor="end" fill="var(--text-secondary)">${esc(pts[pts.length - 1].ts.slice(5, 10))}</text>`;
  for (const p of pts) {
    const cx = X(new Date(p.ts).getTime()), cy = Y(p[key]);
    const tip = `${fmtTs(p.ts)}\n${title.split(" (")[0]}: ${p[key]}\nsource: ${p.source}\nflags: ${p.data_quality_flags}` + (p.observed_at && p.observed_at !== p.ts ? `\nreading observed ${fmtTs(p.observed_at)}` : "");
    let mark;
    if (p.source === "generated") mark = `<circle cx="${cx}" cy="${cy}" r="3.5" fill="var(--surface-2)" stroke="${color}" stroke-width="2"/>`;
    else if (p.source === "overlay_flags") mark = `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8" fill="var(--surface-2)" stroke="var(--warning)" stroke-width="2"/>`;
    else if (p.source.startsWith("scenario")) mark = `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8" transform="rotate(45 ${cx} ${cy})" fill="${color}" stroke="var(--surface-2)" stroke-width="2"/>`;
    else mark = `<circle cx="${cx}" cy="${cy}" r="4" fill="${color}" stroke="var(--surface-2)" stroke-width="2"/>`;
    g += `<g data-tip="${esc(tip)}">${mark}<circle cx="${cx}" cy="${cy}" r="10" fill="transparent"/></g>`;
  }
  return `<div class="chart"><div class="chart-title">${esc(title)}</div><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(title)}">${g}</svg></div>`;
}

/* ---------- case panel ---------- */
const ACTION_LABEL = { assign: "Assign / reassign", acknowledge: "Acknowledge", start: "Start work", escalate: "Escalate", resolve: "Resolve", close: "Close", reopen: "Reopen" };

async function renderCasePanel() {
  const d = S.detail, el = $("#casePanel");
  if (!d) { el.innerHTML = ""; return; }
  const it = d.queue_item;
  const ro = !!S.queue?.served_from_snapshot;
  const open = (d.cases || []).find((c) => !["closed"].includes(c.status)) || (d.cases || [])[0];
  if (!S.crews.length) { try { S.crews = await api("/crews"); } catch {} }
  const crewOpts = S.crews.map((c) => `<option value="${esc(c.crew_id)}">${esc(c.crew_id)} - ${esc(c.crew_type)} (${esc(c.status)})</option>`).join("");
  if (!open) {
    const woOpts = d.work_orders.filter((w) => w.status !== "closed").map((w) => `<option value="${esc(w.wo_id)}">${esc(w.wo_id)} ${esc(w.type)}</option>`).join("");
    el.innerHTML = `
      <div class="panel-head"><h2>Open a case - ${esc(d.dma.dma_id)}</h2></div>
      <p class="muted small">A human opens and owns every case. The platform suggests; it never dispatches.</p>
      <form id="caseForm" class="form">
        <label>Owner (accountable)<input name="owner" value="${esc(actor())}" required maxlength="80"></label>
        <label>Send to (crew / role)<select name="assignee"><option value="">- not yet -</option>${crewOpts}</select></label>
        <label>Next step<input name="next_step" value="${esc(it?.next_step || "")}" maxlength="300"></label>
        <label>Priority<select name="priority"><option ${it && it.rank <= 2 ? "selected" : ""}>high</option><option ${it && it.rank > 2 && it.rank <= 4 ? "selected" : ""}>medium</option><option ${it && it.rank > 4 ? "selected" : ""}>low</option></select></label>
        <label>Link work order<select name="linked_wo_id"><option value="">- none -</option>${woOpts}</select></label>
        <label>Notes<input name="notes" maxlength="1000" placeholder="why this case"></label>
        <button class="btn primary" type="submit" data-requires-db ${ro ? "disabled" : ""}>Open case</button>
      </form>`;
    $("#caseForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(e.target).entries());
      for (const k of Object.keys(f)) if (f[k] === "") f[k] = null;
      try {
        const c = await post("/cases", { ...f, dma_id: d.dma.dma_id, actor: actor(), title: `${it?.pattern_label || "Investigate"} - ${d.dma.dma_id}` });
        toast(`${c.case_id} opened, owner ${c.owner}`);
        await loadQueue();
      } catch (err) { toast(err.message, true); }
    };
    return;
  }
  let audit = [];
  try { audit = (await api(`/cases/${encodeURIComponent(open.case_id)}`)).audit || []; } catch {}
  const acts = open.allowed_actions.map((a) => `<button class="btn small" data-act="${a}" data-requires-db ${ro ? "disabled" : ""}>${ACTION_LABEL[a] || a}</button>`).join("");
  el.innerHTML = `
    <div class="panel-head"><h2>${esc(open.case_id)} - ${esc(open.dma_id)}</h2><span class="pill">${esc(open.status)}</span></div>
    <dl class="kv">
      <dt>Owner</dt><dd><b>${esc(open.owner)}</b></dd>
      <dt>Sent to</dt><dd>${esc(open.assignee || "not assigned")}</dd>
      <dt>Next step</dt><dd>${esc(open.next_step || "-")}</dd>
      <dt>Priority</dt><dd>${esc(open.priority)}</dd>
      <dt>Work order</dt><dd>${esc(open.linked_wo_id || "-")}</dd>
      ${open.resolution_code ? `<dt>Resolution</dt><dd>${esc(open.resolution_code)}</dd>` : ""}
      <dt>Rank when opened</dt><dd>${open.snapshot?.rank ? `#${open.snapshot.rank}, confidence ${pct(open.snapshot.confidence)} (as-of ${esc(fmtTs(open.snapshot.as_of))})` : "-"}</dd>
    </dl>
    <div class="form" style="margin-top:8px">
      <label>Reason / notes<input id="actReason" maxlength="1000" placeholder="required for escalate"></label>
      <label>Send to (for assign)<select id="actAssignee"><option value="">-</option>${crewOpts}</select></label>
      <label>Field outcome (required to resolve)<select id="actResolution"><option value="">-</option><option value="leak_confirmed">leak confirmed</option><option value="no_leak_found">no leak found</option><option value="billing_error">billing error</option><option value="false_alarm">false alarm</option></select></label>
    </div>
    <div class="actions">${acts || `<span class="muted small">no further actions</span>`}</div>
    <h3>Audit trail</h3>
    <ul class="timeline">${audit.map((a) => `<li><b>${esc(a.action)}</b> ${a.from_status ? esc(a.from_status) + " &rarr; " : ""}${esc(a.to_status || "")} <span class="muted">by ${esc(a.actor)} &middot; ${esc(fmtTs(a.ts))} (data ${esc(fmtTs(a.as_of))})</span>${a.details?.reason ? `<br><span class="muted">${esc(a.details.reason)}</span>` : ""}</li>`).join("")}</ul>`;
  el.querySelectorAll("[data-act]").forEach((b) => (b.onclick = async () => {
    const body = { action: b.dataset.act, actor: actor(), reason: $("#actReason").value || null,
      assignee: $("#actAssignee").value || null, resolution_code: $("#actResolution").value || null };
    try {
      const c = await post(`/cases/${encodeURIComponent(open.case_id)}/transition`, body);
      toast(`${c.case_id}: ${body.action} -> ${c.status}`);
      await loadQueue();
    } catch (err) { toast(err.message, true); }
  }));
}

/* ---------- other tabs ---------- */
async function loadCases() {
  const rows = await api("/cases");
  $("#casesTable").innerHTML = `<tr><th>case</th><th>DMA</th><th>status</th><th>owner</th><th>sent to</th><th>next step</th><th>priority</th><th>WO</th><th>updated</th></tr>` +
    (rows.map((c) => `<tr class="click" data-dma="${esc(c.dma_id)}"><td>${esc(c.case_id)}</td><td>${esc(c.dma_id)}</td><td><span class="pill">${esc(c.status)}</span></td><td><b>${esc(c.owner)}</b></td><td>${esc(c.assignee || "-")}</td><td>${esc(c.next_step || "-")}</td><td>${esc(c.priority)}</td><td>${esc(c.linked_wo_id || "-")}</td><td class="muted">${esc(fmtTs(c.updated_at))}</td></tr>`).join("") || `<tr><td colspan="9" class="muted">No cases yet - open one from the queue.</td></tr>`);
  document.querySelectorAll("#casesTable tr.click").forEach((tr) => (tr.onclick = () => { showTab("queue"); select(tr.dataset.dma); }));
}

async function loadAudit() {
  const et = $("#auditFilter").value;
  const qs = et ? `?entity_type=${encodeURIComponent(et)}` : "";
  $("#auditExport").href = `/audit?format=csv${et ? "&entity_type=" + encodeURIComponent(et) : ""}`;
  const rows = await api("/audit" + qs);
  $("#auditTable").innerHTML = `<tr><th>#</th><th>wall clock</th><th>data as-of</th><th>actor</th><th>entity</th><th>action</th><th>status</th><th>details</th></tr>` +
    rows.map((a) => `<tr><td>${a.audit_id}</td><td class="muted">${esc(fmtTs(a.ts))}</td><td class="muted">${esc(fmtTs(a.as_of))}</td><td>${esc(a.actor)}</td><td>${esc(a.entity_type)} ${esc(a.entity_id)}</td><td><b>${esc(a.action)}</b></td><td>${esc(a.from_status || "")}${a.to_status ? " &rarr; " + esc(a.to_status) : ""}</td><td class="mono small">${esc(JSON.stringify(a.details))}</td></tr>`).join("");
}

async function loadData() {
  const [rej, review, wos, crews] = await Promise.all([api("/ingest/rejects"), api("/reports/review"), api("/work_orders"), api("/crews")]);
  $("#rejectsTable").innerHTML = `<tr><th>when</th><th>kind</th><th>source</th><th>row</th><th>reason</th></tr>` +
    rej.map((r) => `<tr><td class="muted">${esc(fmtTs(r.ts))}</td><td>${esc(r.kind)}</td><td>${esc(r.source)}</td><td>${r.row_number}</td><td>${esc(r.reason)}</td></tr>`).join("");
  $("#reviewTable").innerHTML = `<tr><th>report</th><th>text</th><th>landmark</th></tr>` +
    (review.map((r) => `<tr><td>${esc(r.report_id)}</td><td>${esc(r.text)}</td><td>${esc(r.landmark || "-")}</td></tr>`).join("") || `<tr><td colspan="3" class="muted">none</td></tr>`);
  $("#woTable").innerHTML = `<tr><th>WO</th><th>DMA</th><th>type</th><th>status</th><th>owner</th><th>SLA h</th></tr>` +
    wos.map((w) => `<tr><td>${esc(w.wo_id)}</td><td>${esc(w.dma_id)}</td><td>${esc(w.type)}</td><td>${esc(w.status)}</td><td>${esc(w.assignee_role || "unassigned")}</td><td>${esc(w.sla_hours_remaining ?? "-")}</td></tr>`).join("");
  $("#crewTable").innerHTML = `<tr><th>crew</th><th>type</th><th>shift (UTC)</th><th>status</th><th>max jobs</th></tr>` +
    crews.map((c) => `<tr><td>${esc(c.crew_id)}</td><td>${esc(c.crew_type)}</td><td>${esc(fmtTs(c.shift_start).slice(5))} - ${esc(fmtTs(c.shift_end).slice(5))}</td><td>${esc(c.status)}</td><td>${esc(c.max_jobs_per_shift)}</td></tr>`).join("");
}

async function loadOps() {
  const [sc, res, ready, ver] = await Promise.all([api("/scenarios"), api("/admin/resilience"), fetch("/ready").then((r) => r.json()), api("/version")]);
  $("#scenarioList").innerHTML = sc.map((s) => `<div class="qrow" style="margin:6px 0"><button class="btn small" data-replay="${s.id}">Replay ${s.id}</button><span>${esc(s.description)}</span><span class="muted small">${s.replayed_at ? "replayed " + esc(fmtTs(s.replayed_at)) : ""}</span></div>`).join("");
  bindReplay($("#scenarioList"));
  $("#roleToggles").innerHTML = res.roles.map((r) => `<label class="check"><input type="checkbox" data-role="${r}" ${res.disabled_roles.includes(r) ? "" : "checked"}> ${r}</label>`).join("");
  $("#fusionDown").checked = res.fusion_down;
  $("#dbReadonly").checked = res.db_readonly;
  document.querySelectorAll("#roleToggles input").forEach((i) => (i.onchange = saveResilience));
  $("#healthOut").textContent = JSON.stringify({ ready, version: ver }, null, 2);
}

async function saveResilience() {
  const disabled = [...document.querySelectorAll("#roleToggles input")].filter((i) => !i.checked).map((i) => i.dataset.role);
  try {
    await post("/admin/resilience", { disabled_roles: disabled, fusion_down: $("#fusionDown").checked, db_readonly: $("#dbReadonly").checked });
    toast("Resilience settings applied");
    await loadQueue();
  } catch (e) { toast(e.message, true); }
}

function bindReplay(root) {
  root.querySelectorAll("[data-replay]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await post(`/scenarios/${b.dataset.replay}/replay`);
      const acc = r.reports.reduce((s, x) => s + x.accepted, 0), rej = r.reports.reduce((s, x) => s + x.rejected, 0);
      toast(`Scenario ${r.scenario} replayed: ${acc} accepted, ${rej} rejected. As-of ${fmtTs(r.as_of)}`);
      if ($("#replayResult")) $("#replayResult").textContent = JSON.stringify(r, null, 2);
      S.dmas = null;
      await loadQueue();
      if (S.tab !== "queue") await loadTab(S.tab);
    } catch (e) { toast(e.message, true); }
    b.disabled = false;
  }));
}

function showTab(name) {
  S.tab = name;
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${name}`));
  loadTab(name);
}
async function loadTab(name) {
  try {
    if (name === "cases") await loadCases();
    else if (name === "audit") await loadAudit();
    else if (name === "data") await loadData();
    else if (name === "ops") await loadOps();
  } catch (e) { toast(e.message, true); }
}

/* ---------- init ---------- */
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));
bindReplay(document.querySelector(".quick"));
$("#resetBtn").onclick = async () => {
  if (!confirm("Wipe the database (cases and audit included) and reload the Data_Pack baseline?")) return;
  try { await post("/admin/reset"); S.selected = null; S.dmas = null; toast("Baseline reloaded"); await loadQueue(); if (S.tab !== "queue") loadTab(S.tab); }
  catch (e) { toast(e.message, true); }
};
$("#fusionDown").onchange = saveResilience;
$("#dbReadonly").onchange = saveResilience;
$("#auditFilter").onchange = loadAudit;
$("#actor").onchange = () => renderCasePanel();
$("#uploadForm").onsubmit = async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target);
  const kind = fd.get("kind"); fd.delete("kind");
  try {
    const res = await fetch(`/ingest/${encodeURIComponent(kind)}?source=ui_upload`, { method: "POST", body: fd });
    const body = await res.json();
    $("#uploadResult").textContent = JSON.stringify(body, null, 2);
    toast(res.ok ? `${body.accepted} accepted, ${body.rejected} rejected` : body.detail, !res.ok);
    await loadData(); await loadQueue();
  } catch (err) { toast(err.message, true); }
};

loadQueue();
setInterval(() => { if (S.tab === "queue") loadQueue(false); }, 15000);
