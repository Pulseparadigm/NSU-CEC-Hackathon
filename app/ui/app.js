/* NRW Command operator UI: vanilla JS, no build step, no external services.
   All API text goes through esc() before it is put into HTML. */
"use strict";

const S = {
  queue: null, cases: [], dmas: null, crews: [], page: "overview",
  selected: null, detail: null, reports: null, ready: null, resilience: null, lastIngest: null,
};
const $ = (sel) => document.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x) => `${Math.round((x ?? 0) * 100)}%`;
const actor = () => $("#actor").value;
const icon = (n) => `<svg class="ic"><use href="#i-${n}"/></svg>`;
const readOnly = () => !!S.queue?.served_from_snapshot;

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
  t._h = setTimeout(() => t.classList.add("hidden"), isError ? 7000 : 3800);
}

/* ---------- time ---------- */
const fmtTs = (ts) => (ts ? ts.replace("T", " ").replace(":00Z", "Z") : "-");
function localBD(ts) { // Bangladesh local time = UTC+6
  const d = ts ? new Date(ts) : null; if (!d || isNaN(d)) return "";
  return `(${new Date(d.getTime() + 6 * 3600e3).toISOString().slice(11, 16)} Dhaka)`;
}

/* ---------- plain-English vocabulary (technical wording stays in the details section) ---------- */
const PRIORITY = {
  critical: { label: "Critical", ic: "alert" }, high: { label: "High", ic: "warn" },
  medium: { label: "Medium", ic: "flag" }, low: { label: "Low", ic: "check" },
};
/* Display bands for the 0-1 priority score. Hand-set, display only; the ranking itself is unchanged. */
const bandOf = (score) => (score >= 0.5 ? "critical" : score >= 0.25 ? "high" : score >= 0.1 ? "medium" : "low");
const BAND_RANK = { critical: 3, high: 2, medium: 1, low: 0 };

const ISSUE = {
  suspected_physical_loss: "Suspected leak", billing_artifact: "Likely billing effect", report_cluster_unverified: "Many reports, unverified",
  demand_surge: "Demand surge", multi_cause: "Suspected leak and higher demand", pressure_stress: "Unusual pressure",
  normal: "Nothing unusual", insufficient_data: "Not enough data",
};
const REASON = {
  suspected_physical_loss: "Night-time water flow is higher than normal, and more water enters the area than is billed.",
  billing_artifact: "A jump in billed use looks like a billing-timing effect, not a leak.",
  report_cluster_unverified: "Many citizen reports, but the meter readings look normal. Please verify first.",
  demand_surge: "Water use is up across the whole area (for example hot weather). This is not a leak pattern.",
  multi_cause: "A possible leak together with higher demand.",
  pressure_stress: "Water pressure is unusual in this area.",
  normal: "Nothing unusual right now.",
  insufficient_data: "There is not enough data to judge this area.",
};
const issueOf = (it) => ISSUE[it.pattern] || it.pattern_label;
const reasonOf = (it) => REASON[it.pattern] || it.explanation_en;

const FRESH = {
  live: { cls: "good", ic: "check", short: "Up to date", long: "Pressure information is up to date." },
  stale: { cls: "warning", ic: "warn", short: "Outdated", long: "Pressure information is outdated. The system has limited confidence and the ranking is held at its last live value." },
  offline: { cls: "critical", ic: "alert", short: "Sensor offline", long: "The pressure sensor is offline. The system has limited confidence and the ranking is held at its last live value." },
  unknown: { cls: "neutral", ic: "flag", short: "No pressure sensor", long: "This area has no pressure sensor, so pressure cannot be checked." },
};
const fresh = (f) => FRESH[f] || FRESH.unknown;

const ROLE = {
  temporal: { name: "Water flow patterns", what: "Compares night-time flow and billed water with this area's own normal." },
  hydraulic: { name: "Pressure and repair work", what: "Pressure events, sensor feed and open repair work orders." },
  reports: { name: "Citizen reports", what: "What residents report, with repeated messages counted once." },
  impact: { name: "Who is affected", what: "Hospitals, schools, population, water lost and crew availability." },
};
const ROLE_STATUS = { ok: "Working", down: "Unavailable", no_data: "No recent data" };
const strength = (s) => (s >= 0.6 ? "Strong signal" : s >= 0.25 ? "Moderate signal" : "Weak signal");

const CASE_STATUS = { new: "New", assigned: "Assigned", acknowledged: "Acknowledged", in_progress: "Investigating", escalated: "Escalated", resolved: "Resolved", closed: "Closed" };
const caseBadgeCls = { escalated: "critical", in_progress: "warning", resolved: "good", closed: "neutral" };
const ACTION = {
  assign: { label: "Assign", title: "Assign this case to a team" },
  acknowledge: { label: "Acknowledge", title: "Acknowledge this case" },
  start: { label: "Start investigation", title: "Start the investigation" },
  escalate: { label: "Escalate", title: "Escalate this case" },
  resolve: { label: "Resolve", title: "Resolve this case" },
  close: { label: "Close", title: "Close this case" },
  reopen: { label: "Reopen", title: "Reopen this case" },
};
const RESOLUTION = {
  leak_repaired: "Leak found and repaired", no_leak_found: "No leak found", billing_artifact_confirmed: "Billing effect confirmed",
  meter_fault: "Meter fault", duplicate_reports: "Repeated reports only",
};
const LANG = { bn: "Bangla", en: "English", banglish: "Banglish", mixed: "Mixed" };

/* ---------- small renderers ---------- */
const priorityBadge = (it) => { const b = bandOf(it.priority_score), p = PRIORITY[b]; return `<span class="badge p-${b}" title="Priority score ${it.priority_score.toFixed(2)}">${icon(p.ic)}${p.label}</span>`; };
const freshBadge = (f) => { const x = fresh(f); return `<span class="badge ${x.cls}">${icon(x.ic)}${x.short}</span>`; };
const confBlock = (it) => `<div class="conf ${esc(it.confidence_band)}" title="How sure the system is about this reading"><span>${esc(cap(it.confidence_band))} (${pct(it.confidence)})</span><div class="bar"><i style="width:${Math.round(it.confidence * 100)}%"></i></div></div>`;
const verifyMark = (it) => (it.review_required ? `<div class="verify">${icon("flag")}Please verify this information</div>` : "");
const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : "");
const caseBadge = (st) => `<span class="badge ${caseBadgeCls[st] || "neutral"}">${esc(CASE_STATUS[st] || st)}</span>`;
const openCases = () => S.cases.filter((c) => !["resolved", "closed"].includes(c.status));
const caseFor = (dmaId) => S.cases.filter((c) => c.dma_id === dmaId).sort((a, b) => (a.status === "closed") - (b.status === "closed") || (b.updated_at || "").localeCompare(a.updated_at || ""))[0];
const dmaLabel = (id) => { const d = S.queue?.items.find((i) => i.dma_id === id); return d ? `${esc(d.dma_name)}<span>${esc(id)}</span>` : `${esc(id)}`; };
const shortId = (id) => (id || "").replace(/^DMA-/, "");

/* ================== LOADING ================== */
async function loadQueue() {
  S.queue = await api("/queue");
  try { S.cases = await api("/cases"); } catch { /* keep last known */ }
}

async function refreshAll({ manual = false, quiet = false } = {}) {
  const btn = $("#refreshBtn");
  btn.classList.add("spinning");
  const prev = S.queue?.generated_at, prevCases = JSON.stringify(S.cases);
  try { await loadQueue(); }
  catch (e) { toast("Could not reach the platform - " + e.message, true); setStatus({ cls: "critical", ic: "alert", text: "Platform not reachable" }); btn.classList.remove("spinning"); return; }
  const changed = manual || prev !== S.queue.generated_at || prevCases !== JSON.stringify(S.cases);
  renderChrome();
  // Never redraw while an operator is typing in a field on the page or in the drawer.
  if (changed && !(isEditing() && !manual)) { await renderPage(); if (S.selected) await refreshDetail(); }
  btn.classList.remove("spinning");
  if (manual && !quiet) toast("Refreshed");
}
function isEditing() {
  const a = document.activeElement;
  return !!a && (a.tagName === "TEXTAREA" || (a.tagName === "INPUT" && a.type !== "checkbox")) && !a.closest(".topbar");
}

/* ================== CHROME (top bar, banner, sidebar counts) ================== */
function setStatus({ cls, ic, text }) {
  const el = $("#sysStatus");
  el.className = `status-pill ${cls}`;
  el.innerHTML = `${icon(ic)}<span>${esc(text)}</span>`;
}

function renderChrome() {
  const q = S.queue;
  $("#asOf").textContent = fmtTs(q.as_of);
  $("#asOfLocal").textContent = localBD(q.as_of);
  $("#navQueueCount").textContent = q.items.filter((i) => bandOf(i.priority_score) !== "low" || i.review_required).length || "";
  $("#navCaseCount").textContent = openCases().length || "";
  const stale = q.items.filter((i) => i.freshness === "stale" || i.freshness === "offline");
  const b = $("#banner");

  if (q.served_from_snapshot) setStatus({ cls: "critical", ic: "alert", text: "Read-only: showing saved data" });
  else if (q.ranker === "fallback") setStatus({ cls: "critical", ic: "alert", text: "Backup prioritisation in use" });
  else if (q.degraded) setStatus({ cls: "warning", ic: "warn", text: stale.length ? "Some data is outdated" : "Running with limited information" });
  else setStatus({ cls: "good", ic: "check", text: "All systems normal" });

  if (q.degraded) {
    const crit = q.served_from_snapshot || q.ranker === "fallback";
    const msgs = [];
    if (q.served_from_snapshot) msgs.push("The database is unavailable. You are seeing the last saved queue and cannot make changes.");
    if (q.ranker === "fallback") msgs.push("Backup prioritisation is being used because the main ranking is unavailable. Every item needs a person to verify it.");
    if (stale.length) msgs.push(`Pressure information is outdated or offline for ${stale.map((i) => esc(shortId(i.dma_id))).join(", ")}. The system has limited confidence there and holds their ranking.`);
    if (q.disabled_roles?.length) msgs.push(`Some analysis is switched off (${q.disabled_roles.map((r) => esc(ROLE[r]?.name || r)).join(", ")}), so confidence is lower.`);
    if (!msgs.length) msgs.push("Some information is unavailable, so confidence is limited.");
    b.className = "banner" + (crit ? " critical" : "");
    b.innerHTML = `${icon(crit ? "alert" : "warn")}<div><b>${crit ? "The system is in a degraded state" : "Please take care with some of these results"}</b>${msgs.map((m) => `<div>${m}</div>`).join("")}
      <details style="margin-top:4px"><summary class="small" style="cursor:pointer">Technical detail</summary><span class="small">${(q.degraded_reasons || []).map(esc).join(" &middot; ")}</span></details></div>`;
  } else b.className = "banner hidden";
  $$("[data-requires-db]").forEach((el) => (el.disabled = readOnly()));
}

/* ================== ROUTING ================== */
const PAGES = {
  overview: ["Overview", renderOverview], queue: ["Priority Queue", renderQueuePage], map: ["DMA Map", renderMapPage],
  cases: ["Cases", renderCasesPage], reports: ["Citizen Reports", renderReportsPage], data: ["Data & Ingestion", renderDataPage],
  audit: ["Audit Logs", renderAuditPage], health: ["System Health", renderHealthPage],
};
function route() {
  const name = (location.hash || "#overview").slice(1);
  S.page = PAGES[name] ? name : "overview";
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${S.page}`));
  $$("#nav a").forEach((a) => { const on = a.dataset.page === S.page; a.classList.toggle("active", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  $("#pageTitle").textContent = PAGES[S.page][0];
  document.title = `${PAGES[S.page][0]} - NRW Command`;
  document.body.classList.remove("nav-open");
  if (S.queue) renderPage();
}
async function renderPage() {
  try { await PAGES[S.page][1](); } catch (e) { toast(e.message, true); }
  $$("[data-requires-db]").forEach((el) => (el.disabled = readOnly()));
  bindDma(document);
}
/* any element with data-dma opens the detail drawer */
function bindDma(root) {
  $$("[data-dma]", root).forEach((el) => {
    if (el._b) return; el._b = true;
    const go = (e) => { if (e.target.closest("button,a,select,input")) return; openDrawer(el.dataset.dma); };
    el.addEventListener("click", go);
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(e); } });
  });
}

/* ================== OVERVIEW ================== */
function metricCard(title, value, note, tone = "") { return `<div class="metric ${tone}"><div class="m-title">${esc(title)}</div><div class="m-value">${value}</div><div class="m-note">${esc(note)}</div></div>`; }

function queueRows(items) {
  if (!items.length) return `<tbody><tr><td class="empty-row" colspan="7">Nothing to show here.</td></tr></tbody>`;
  const head = `<thead><tr><th>Priority</th><th>Area</th><th>Issue</th><th>Confidence</th><th>Main reason</th><th>Status</th><th>Action</th></tr></thead>`;
  const rows = items.map((it) => {
    const c = caseFor(it.dma_id);
    const frozen = it.rank_frozen_at ? `<div class="verify">${icon("warn")}Ranking held since ${esc(fmtTs(it.rank_frozen_at).slice(11))}</div>` : "";
    return `<tr class="click" data-dma="${esc(it.dma_id)}" tabindex="0" aria-label="Open details for ${esc(it.dma_name)}">
      <td>${priorityBadge(it)}</td>
      <td class="dma-cell"><b>${esc(it.dma_name)}</b><span>${esc(it.dma_id)}</span></td>
      <td>${esc(issueOf(it))}</td>
      <td>${confBlock(it)}</td>
      <td class="wrap">${esc(reasonOf(it))}${verifyMark(it)}${frozen}</td>
      <td>${c ? caseBadge(c.status) : `<span class="muted">Not yet investigated</span>`}<div>${freshBadge(it.freshness)}</div></td>
      <td><button class="btn sm ${c || bandOf(it.priority_score) === "low" ? "" : "primary"}" data-open-case="${esc(it.dma_id)}">${c ? "View case" : "Open case"}</button></td></tr>`;
  }).join("");
  return head + `<tbody>${rows}</tbody>`;
}
function bindCaseButtons(root) {
  $$("[data-open-case]", root).forEach((b) => (b.onclick = (e) => { e.stopPropagation(); openDrawer(b.dataset.openCase, { focusCase: true }); }));
}

function renderOverview() {
  const items = S.queue.items;
  const attention = items.filter((i) => bandOf(i.priority_score) !== "low" || i.review_required);
  const critical = items.filter((i) => bandOf(i.priority_score) === "critical");
  const top = items[0];
  $("#overviewLead").innerHTML = top && bandOf(top.priority_score) !== "low"
    ? `<b>${esc(top.dma_name)}</b> (${esc(top.dma_id)}) is first in line: ${esc(reasonOf(top).toLowerCase().replace(/^./, (c) => c))} These are <b>suspected</b> problems that need field checking, not confirmed leaks.`
    : "Nothing needs urgent attention right now.";
  $("#metrics").innerHTML =
    metricCard("Areas monitored", items.length, "District metered areas (DMAs) being watched") +
    metricCard("Areas needing attention", attention.length, `${items.filter((i) => i.review_required).length} of them need a person to verify the information`, attention.length ? "warn" : "") +
    metricCard("Critical priority", critical.length, critical.length ? "Highest-priority areas to check first" : "No area is at critical level", critical.length ? "crit" : "") +
    metricCard("Open investigations", openCases().length, `${S.cases.length} cases in total`);
  $("#ovQueue").innerHTML = queueRows(items.slice(0, 5));
  bindCaseButtons($("#ovQueue"));
  renderLive("small");
  $$("[data-legend]").forEach((l) => (l.innerHTML = legendHtml()));
  renderHealthList();
}

async function renderHealthList() {
  await ensureHealth();
  const q = S.queue, r = S.resilience, rd = S.ready;
  const row = (cls, ic, title, sub) => `<li><span class="badge ${cls}">${icon(ic)}</span><div class="grow"><b>${esc(title)}</b><small>${esc(sub)}</small></div></li>`;
  const stale = q.items.filter((i) => i.freshness === "stale" || i.freshness === "offline");
  const down = (r?.disabled_roles || []);
  $("#ovHealth").innerHTML =
    row(q.served_from_snapshot ? "critical" : "good", q.served_from_snapshot ? "alert" : "check", q.served_from_snapshot ? "Database: read-only" : "Database: working", q.served_from_snapshot ? "Showing the last saved queue" : "All changes are being saved") +
    row(q.ranker === "fusion" ? "good" : "warning", q.ranker === "fusion" ? "check" : "warn", q.ranker === "fusion" ? "Prioritisation: normal" : "Prioritisation: backup in use", q.ranker === "fusion" ? "All analysis is combined" : "A simpler ranking is being used") +
    row(down.length ? "warning" : "good", down.length ? "warn" : "check", down.length ? `${down.length} analysis part(s) switched off` : "All analysis parts available", down.length ? down.map((x) => ROLE[x]?.name || x).join(", ") : "Flow, pressure, reports and impact") +
    row(stale.length ? "warning" : "good", stale.length ? "warn" : "check", stale.length ? `${stale.length} sensor(s) outdated` : "Pressure sensors up to date", stale.length ? stale.map((i) => shortId(i.dma_id)).join(", ") : `${rd?.dma_count ?? q.items.length} areas`);
}
async function ensureHealth() {
  try { [S.ready, S.resilience] = await Promise.all([fetch("/ready").then((r) => r.json()), api("/admin/resilience")]); } catch { /* keep old */ }
}

/* ================== QUEUE PAGE ================== */
function renderQueuePage() {
  const f = $("#queueFilter").value;
  let items = S.queue.items;
  if (f === "attention") items = items.filter((i) => bandOf(i.priority_score) !== "low" || i.review_required);
  if (f === "review") items = items.filter((i) => i.review_required);
  if (f === "case") items = items.filter((i) => openCases().some((c) => c.dma_id === i.dma_id));
  $("#queueLead").textContent = `Areas are listed from most to least urgent. ${S.queue.items.filter((i) => i.review_required).length} need a person to verify the information. Click an area for the full explanation.`;
  $("#queueTable").innerHTML = queueRows(items);
  bindCaseButtons($("#queueTable"));
}

/* ================== MAP (offline SVG: centroids, known polygons, critical sites) ================== */
const COLOR = { critical: "#d92d20", high: "#ea7a1a", medium: "#e8a317", low: "#5a8ee0" };
function legendHtml() {
  return `<span><i style="background:${COLOR.critical}"></i>Critical</span><span><i style="background:${COLOR.high}"></i>High</span>
    <span><i style="background:${COLOR.medium}"></i>Medium</span><span><i style="background:${COLOR.low}"></i>Low</span>
    <span><i class="ring"></i>Pressure info outdated</span><span><i class="ring off"></i>Sensor offline</span><span><i class="sq"></i>Critical site (hospital, clinic, school)</span>`;
}
/* Schematic outline of Bangladesh [lon, lat], simplified and drawn from memory for orientation only
   (not survey-accurate). Bundled in the page so the map works fully offline. */
const BD_OUTLINE = [[88.08,26.20],[88.30,26.48],[88.50,26.62],[88.72,26.45],[88.95,26.25],[89.30,26.18],[89.55,26.25],[89.80,26.00],[89.85,25.30],
  [90.20,25.20],[90.65,25.15],[91.00,25.17],[91.45,25.15],[91.90,25.17],[92.20,25.05],[92.35,24.90],[92.10,24.45],[91.90,24.15],[91.70,23.65],
  [91.45,23.05],[91.60,22.80],[92.10,23.20],[92.40,22.90],[92.30,22.50],[92.25,21.95],[92.15,21.50],[92.33,20.75],[92.30,20.60],[92.00,21.20],
  [91.85,22.10],[91.60,22.60],[91.20,22.70],[90.80,22.30],[90.40,21.85],[90.00,21.80],[89.60,21.80],[89.30,21.82],[89.05,22.00],[89.00,22.30],
  [88.90,22.55],[88.85,22.95],[88.70,23.25],[88.60,23.60],[88.40,23.95],[88.15,24.45],[88.05,24.65],[88.35,24.95],[88.50,25.25],[88.15,25.60],[88.30,25.85],[88.00,26.00]];
const DHAKA = [90.4125, 23.8103];

function projector(boxLon, boxLat, W, H, pad) {   // uniform scale (cos-latitude corrected) so shapes and distances stay honest
  const latC = (boxLat[0] + boxLat[1]) / 2, cx = Math.cos(latC * Math.PI / 180);
  const wU = (boxLon[1] - boxLon[0]) * cx, hU = boxLat[1] - boxLat[0];
  const k = Math.min((W - pad.l - pad.r) / (wU || 1), (H - pad.t - pad.b) / (hU || 1));
  const ox = pad.l + ((W - pad.l - pad.r) - wU * k) / 2, oy = pad.t + ((H - pad.t - pad.b) - hU * k) / 2;
  return { k, cx, x: (lon) => ox + (lon - boxLon[0]) * cx * k, y: (lat) => oy + (boxLat[1] - lat) * k };
}

function countryInset(pos, w, big) {   // small Bangladesh map with the service area marked
  const H = Math.round(w * 1.33), P = projector([88.0, 92.7], [20.55, 26.7], w, H, { l: 6, r: 6, t: big ? 16 : 6, b: 6 });
  const d = BD_OUTLINE.map(([lo, la], i) => `${i ? "L" : "M"}${P.x(lo).toFixed(1)},${P.y(la).toFixed(1)}`).join("") + "Z";
  const [dx, dy] = [P.x(DHAKA[0]), P.y(DHAKA[1])];
  return `<svg class="inset" style="${pos}" width="${w}" height="${H}" viewBox="0 0 ${w} ${H}" role="img" aria-label="Location of the service area in Bangladesh">
    <path d="${d}" fill="#e8f0fd" stroke="#8aa7d8" stroke-width="1.2" stroke-linejoin="round"/>
    <circle cx="${dx}" cy="${dy}" r="${big ? 9 : 6}" fill="rgba(217,45,32,.15)" stroke="#d92d20" stroke-width="1.5"/>
    <circle cx="${dx}" cy="${dy}" r="2.5" fill="#d92d20"/>
    ${big ? `<text x="${w / 2}" y="11" text-anchor="middle" font-size="9" font-weight="700" fill="#33415c">BANGLADESH</text>
    <text x="${dx + 12}" y="${dy + 3}" font-size="9" font-weight="600" fill="#b42318">Dhaka</text>` : ""}</svg>`;
}

const PIN = "M0,0 C-3,-5 -9,-9 -9,-15 A9,9 0 1 1 9,-15 C9,-9 3,-5 0,0Z";
async function renderMap(sel) {
  if (!S.dmas) { try { S.dmas = await api("/dma"); } catch { return; } }
  const svg = $(sel), big = sel === "#mapBig";
  const [W, H] = big ? [760, 680] : [380, 300];
  const pts = S.dmas.dmas;
  const lats = [...pts.map((d) => d.centroid_lat), ...S.dmas.critical_sites.map((s) => s.lat)];
  const lons = [...pts.map((d) => d.centroid_lon), ...S.dmas.critical_sites.map((s) => s.lon)];
  const m = 0.006;   // margin in degrees around the outermost point
  const lon0 = Math.min(...lons) - m, lon1 = Math.max(...lons) + m, lat0 = Math.min(...lats) - m, lat1 = Math.max(...lats) + m;
  const pad = big ? { l: 150, r: 150, t: 36, b: 46 } : { l: 14, r: 40, t: 40, b: 30 };
  const P = projector([lon0, lon1], [lat0, lat1], W, H, pad);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const byId = Object.fromEntries(S.queue.items.map((i) => [i.dma_id, i]));
  const gid = big ? "gridB" : "gridS";
  let out = `<defs><pattern id="${gid}" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#e8ecf2" stroke-width="1"/></pattern></defs><rect width="${W}" height="${H}" fill="url(#${gid})"/>`;
  for (const d of pts) if (d.geometry) {
    const g = JSON.parse(d.geometry);
    out += `<polygon points="${g.coordinates[0].map(([lo, la]) => `${P.x(lo).toFixed(1)},${P.y(la).toFixed(1)}`).join(" ")}" fill="rgba(29,95,209,.10)" stroke="#6f97db" stroke-width="1.2" stroke-dasharray="4 3"/>`;
  }
  // scale bar (1 km) and north arrow
  const km = 1 / 111 * P.k, sbx = big ? 40 : 14, sby = H - (big ? 20 : 12);
  out += `<g pointer-events="none"><path d="M${sbx},${sby - 4}V${sby}H${sbx + km}V${sby - 4}" fill="none" stroke="#33415c" stroke-width="1.5"/><text x="${sbx + km / 2}" y="${sby - 7}" text-anchor="middle" font-size="9" fill="#33415c">1 km</text>
    <g transform="translate(${W - (big ? 36 : 22)},${big ? 56 : 52})"><path d="M0,-14L6,6L0,2L-6,6Z" fill="#33415c"/><text y="20" text-anchor="middle" font-size="9" font-weight="700" fill="#33415c">N</text></g></g>`;
  const halo = `paint-order="stroke" stroke="#fff" stroke-width="3" stroke-linejoin="round"`;
  // pins; highest priority drawn last so it stays on top
  const order = [...pts].sort((a, b) => (byId[a.dma_id]?.priority_score ?? 0) - (byId[b.dma_id]?.priority_score ?? 0));
  for (const d of order) {
    const it = byId[d.dma_id]; if (!it) continue;
    const band = bandOf(it.priority_score), sc = (big ? 1.25 : 0.9) * (0.8 + it.priority_score * 0.9), x = P.x(d.centroid_lon), y = P.y(d.centroid_lat);
    const isSel = d.dma_id === S.selected;
    if (it.freshness === "stale" || it.freshness === "offline") {
      const off = it.freshness === "offline";
      out += `<circle cx="${x}" cy="${y - 8 * sc}" r="${15 * sc}" fill="none" stroke="${off ? "#d92d20" : "#e8a317"}" stroke-width="2.2" stroke-dasharray="${off ? "1.5 3" : "5 3"}"/>`;
    }
    const tip = `${d.name} (${d.dma_id})\nPriority: ${PRIORITY[band].label}\nPressure information: ${fresh(it.freshness).short}\nClick for details`;
    out += `<g transform="translate(${x},${y}) scale(${sc})"><path class="mapdot" data-dma="${esc(d.dma_id)}" tabindex="0" role="button" aria-label="${esc(d.name)}: ${PRIORITY[band].label} priority" d="${PIN}" fill="${COLOR[band]}" stroke="${isSel ? "#0f1f3d" : "#fff"}" stroke-width="${isSel ? 2.4 : 1.6}" data-tip="${esc(tip)}"/><circle cy="-15" r="3.4" fill="#fff" pointer-events="none"/></g>`;
    out += `<text x="${x + 11 * sc}" y="${y - 10 * sc}" font-size="${big ? 11.5 : 9}" font-weight="650" fill="#0f1f3d" ${halo} pointer-events="none">${esc(big ? d.name : shortId(d.dma_id))}</text>`;
    if (big && (band !== "low" || it.freshness === "stale" || it.freshness === "offline")) out += `<text x="${x + 11 * sc}" y="${y - 10 * sc + 12}" font-size="9.5" fill="#6b7a93" ${halo} pointer-events="none">${esc(PRIORITY[band].label)} priority${it.freshness === "stale" ? " · pressure outdated" : it.freshness === "offline" ? " · sensor offline" : ""}</text>`;
  }
  // critical sites (targets): hospitals, clinics, schools
  for (const s of S.dmas.critical_sites) {
    const x = P.x(s.lon), y = P.y(s.lat);
    out += `<g data-tip="${esc(s.name)} (${esc(s.site_type)}), a critical site"><rect x="${x - 4.5}" y="${y - 4.5}" width="9" height="9" transform="rotate(45 ${x} ${y})" fill="#0f1f3d" stroke="#fff" stroke-width="1.5"/><circle cx="${x}" cy="${y}" r="11" fill="transparent"/></g>`;
    if (big) out += `<text x="${x - 9}" y="${y + 3.5}" text-anchor="end" font-size="9.5" fill="#33415c" ${halo} pointer-events="none">${esc(cap(s.site_type))}</text>`;
  }
  svg.innerHTML = out;
  bindTips(svg);
  svg._b = false; $$(".mapdot", svg).forEach((c) => (c._b = false));
  bindDma(svg);
  const wrap = svg.parentElement;
  if (wrap?.classList.contains("map-wrap")) {
    const old = wrap.querySelector(".inset"); if (old) old.outerHTML = "";
    wrap.insertAdjacentHTML("beforeend", countryInset(big ? "left:12px;top:12px" : "left:8px;top:8px", big ? 112 : 66, big));
  }
}

/* ---------- LIVE MAP (Leaflet, bundled in vendor/). Street tiles come from OpenStreetMap when online;
   offline, the map still zooms and pans with all pins on a plain background.
   Two instances share this code: the full "DMA Map" page ("big") and the Overview card ("small"). ---------- */
const TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const LM = { big: null, small: null };   // per-map state: { map, layer, pins, fitted, el }
const LM_EL = { big: "liveMap", small: "liveMapSmall" };

const pinIcon = (color, scale, selected) => {
  const w = Math.round(30 * scale), h = Math.round(40 * scale);
  return L.divIcon({
    className: "pin-icon", iconSize: [w, h], iconAnchor: [w / 2, h], tooltipAnchor: [0, -h + 6],
    html: `<svg viewBox="-12 -34 24 36" width="${w}" height="${h}" aria-hidden="true"><path d="M0,0 C-3,-5 -10,-10 -10,-17 A10,10 0 1 1 10,-17 C10,-10 3,-5 0,0Z" fill="${color}" stroke="${selected ? "#0f1f3d" : "#fff"}" stroke-width="${selected ? 2.4 : 1.8}"/><circle cy="-17" r="3.8" fill="#fff"/></svg>`,
  });
};
const siteIcon = L.divIcon({ className: "site-icon", iconSize: [16, 16], iconAnchor: [8, 8], html: `<i></i>` });

function ensureLiveMap(key) {
  if (LM[key]) return LM[key];
  const el = $("#" + LM_EL[key]);
  const m = L.map(el, { attributionControl: false, zoomControl: true, minZoom: 6, maxZoom: 19, zoomSnap: 0.5,
    scrollWheelZoom: key === "big" });
  const tiles = L.tileLayer(TILE_URL, { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors' });
  L.control.attribution({ prefix: '<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>' }).addTo(m);
  tiles.addTo(m);
  const note = (txt) => { const n = $(key === "big" ? "#mapNote" : "#mapNoteSmall"); if (n) n.textContent = txt; };
  let loaded = 0, failed = 0;
  tiles.on("tileload", () => { loaded++; note(""); });
  tiles.on("tileerror", () => { failed++; if (!loaded && failed >= 2) note("Street map unavailable (no internet). Pins, zoom and pan still work."); });
  window.addEventListener("offline", () => note("Street map unavailable (no internet). Pins, zoom and pan still work."));
  window.addEventListener("online", () => { tiles.redraw(); note(""); });
  if (key === "small") {   // do not hijack page scrolling: wheel zoom only after the map is clicked
    m.on("focus", () => m.scrollWheelZoom.enable());
    m.on("blur", () => m.scrollWheelZoom.disable());
  }
  m.setView([DHAKA[1], DHAKA[0]], 12);
  const st = { map: m, layer: L.layerGroup().addTo(m), pins: {}, fitted: false, el, key };
  // keep the map correct whenever its box changes size (page shown, window resized, sidebar collapsed)
  if (window.ResizeObserver) new ResizeObserver(() => { m.invalidateSize(); if (!st.userMoved) fitLive(st); }).observe(el);
  // once the operator touches the map (drag, wheel, buttons, pin), stop auto-fitting so refreshes never undo their zoom
  for (const ev of ["wheel", "pointerdown", "keydown"]) el.addEventListener(ev, () => { st.userMoved = true; }, { passive: true });
  LM[key] = st;
  return st;
}

function drawLiveMarkers(st) {
  const byId = Object.fromEntries(S.queue.items.map((i) => [i.dma_id, i]));
  st.layer.clearLayers();
  st.pins = {};
  const small = st.key === "small";
  for (const d of S.dmas.dmas) if (d.geometry) {
    L.geoJSON(JSON.parse(d.geometry), { style: { color: "#1d5fd1", weight: 1.5, dashArray: "5 4", fillColor: "#1d5fd1", fillOpacity: 0.08 }, interactive: false }).addTo(st.layer);
  }
  for (const s of S.dmas.critical_sites) {
    L.marker([s.lat, s.lon], { icon: siteIcon, keyboard: false, zIndexOffset: -500 }).addTo(st.layer)
      .bindTooltip(`<b>${esc(s.name)}</b><br>${esc(cap(s.site_type))} (critical site)`, { direction: "top" });
  }
  const order = [...S.dmas.dmas].sort((a, b) => (byId[a.dma_id]?.priority_score ?? 0) - (byId[b.dma_id]?.priority_score ?? 0));
  for (const d of order) {
    const it = byId[d.dma_id]; if (!it) continue;
    const band = bandOf(it.priority_score), ll = [d.centroid_lat, d.centroid_lon];
    const scale = (small ? 0.65 : 0.8) + it.priority_score * 0.7, isSel = d.dma_id === S.selected;
    if (it.freshness === "stale" || it.freshness === "offline") {
      const off = it.freshness === "offline";
      L.circleMarker(ll, { radius: 22 * scale, color: off ? "#d92d20" : "#e8a317", weight: 2.5, dashArray: off ? "2 5" : "6 4", fill: false, interactive: false }).addTo(st.layer);
    }
    const mk = L.marker(ll, { icon: pinIcon(COLOR[band], scale, isSel), zIndexOffset: Math.round(it.priority_score * 1000) + (isSel ? 2000 : 0), title: `${d.name}: ${PRIORITY[band].label} priority`, alt: d.name }).addTo(st.layer);
    mk.bindTooltip(`<b>${esc(d.name)}</b><br>${esc(PRIORITY[band].label)} priority${it.review_required ? " &middot; please verify" : ""}<br>Pressure: ${esc(fresh(it.freshness).short)}<br><span class="muted">Click for details</span>`, { direction: "top" });
    if (!small) {
      L.marker(ll, { interactive: false, keyboard: false, zIndexOffset: Math.round(it.priority_score * 1000) + 1500,
        icon: L.divIcon({ className: "pin-label-wrap", iconSize: null, iconAnchor: [-Math.round(16 * scale), Math.round(30 * scale)], html: `<span class="pin-label">${esc(d.name)}</span>` }) }).addTo(st.layer);
    }
    mk.on("click", () => openDrawer(d.dma_id));
    st.pins[d.dma_id] = ll;
  }
}

function fitLive(st) {
  const pts = Object.values(st.pins || {}); if (!pts.length) return;
  const size = st.map.getSize(); if (!size.x || !size.y) return;   // hidden: fit again when it is shown
  st.map.fitBounds(L.latLngBounds(pts).pad(st.key === "small" ? 0.35 : 0.25), { maxZoom: 15, animate: false });
  st.fitted = true;
}
const fitLiveMap = () => { const st = LM.big; if (st) { st.userMoved = false; fitLive(st); } };
function flyToDma(id, zoom = 15.5) {
  const st = LM.big, ll = st?.pins?.[id]; if (!ll || S.page !== "map") return;
  st.userMoved = true;
  st.map.flyTo(ll, Math.max(st.map.getZoom(), zoom), { duration: 0.8 });
}

async function renderLive(key) {
  const big = key === "big";
  const live = !!window.L;
  const wrapId = big ? "#liveWrap" : "#liveWrapSmall", svgWrapId = big ? "#svgWrap" : "#svgWrapSmall";
  $(wrapId).classList.toggle("hidden", !live);
  $(svgWrapId).classList.toggle("hidden", live);
  if (big) $("#mapTools").classList.toggle("hidden", !live);
  if (!live) { renderMap(big ? "#mapBig" : "#mapSmall"); return; }   // library missing: use the offline SVG map
  if (!S.dmas) { try { S.dmas = await api("/dma"); } catch { return; } }
  const st = ensureLiveMap(key);
  st.map.invalidateSize();
  drawLiveMarkers(st);
  if (!st.userMoved) fitLive(st);
  requestAnimationFrame(() => { st.map.invalidateSize(); if (!st.userMoved) fitLive(st); });
}
const renderLiveMap = () => renderLive("big");

function renderMapPage() {
  renderLiveMap();
  $$("[data-legend]").forEach((l) => (l.innerHTML = legendHtml()));
  sensorList("#sensorList");
}
function sensorList(sel) {
  const items = [...S.queue.items].sort((a, b) => ["offline", "stale", "unknown", "live"].indexOf(a.freshness) - ["offline", "stale", "unknown", "live"].indexOf(b.freshness));
  $(sel).innerHTML = items.map((it) => `<li class="click" data-dma="${esc(it.dma_id)}" tabindex="0">${freshBadge(it.freshness)}<div class="grow"><b>${esc(it.dma_name)}</b><small>${esc(it.dma_id)}${it.rank_frozen_at ? " &middot; ranking held since " + esc(fmtTs(it.rank_frozen_at).slice(11)) : ""}</small></div></li>`).join("");
}
function bindTips(root) {
  const tip = $("#tooltip");
  $$("[data-tip]", root).forEach((el) => {
    el.addEventListener("mouseenter", () => { tip.textContent = el.getAttribute("data-tip"); tip.classList.remove("hidden"); });
    el.addEventListener("mousemove", (e) => { tip.style.left = Math.min(e.clientX + 14, innerWidth - 310) + "px"; tip.style.top = e.clientY + 12 + "px"; });
    el.addEventListener("mouseleave", () => tip.classList.add("hidden"));
  });
}

/* ================== DETAIL DRAWER ================== */
async function openDrawer(dmaId, { focusCase = false } = {}) {
  S.selected = dmaId;
  $("#drawer").classList.remove("hidden"); $("#drawerScrim").classList.remove("hidden");
  await refreshDetail();
  if (S.page === "map") { await renderLiveMap(); flyToDma(dmaId); }
  else if (S.page === "overview") renderLive("small");
  if (focusCase) $("#caseSection")?.scrollIntoView({ block: "start" });
  else $("#drawer").scrollTop = 0;
  $("#drawer").focus({ preventScroll: true });
}
function closeDrawer() {
  S.selected = null; S.detail = null;
  $("#drawer").classList.add("hidden"); $("#drawerScrim").classList.add("hidden");
  if (S.queue && S.page === "map") renderLiveMap();
  else if (S.queue && S.page === "overview") renderLive("small");
}
async function refreshDetail() {
  if (!S.selected) return;
  try { S.detail = await api(`/dma/${encodeURIComponent(S.selected)}`); }
  catch {
    const it = S.queue?.items.find((i) => i.dma_id === S.selected); // database down: use cached queue
    S.detail = it ? { dma: { dma_id: it.dma_id, name: it.dma_name }, queue_item: it, metrics: [], reports: [], work_orders: [], pressure_events: [], cases: [], sensors: [], critical_sites: [] } : null;
  }
  if (readOnly() && S.detail) S.detail.queue_item = S.queue.items.find((i) => i.dma_id === S.selected) || S.detail.queue_item;
  if (!S.crews.length) { try { S.crews = await api("/crews"); } catch { /* optional */ } }
  renderDrawer();
}

function renderDrawer() {
  const d = S.detail, it = d?.queue_item;
  const body = $("#drawerBody");
  if (!d || !it) { body.innerHTML = `<div class="d-head"><h2>No data for this area</h2></div>`; return; }
  const keepScroll = $("#drawer").scrollTop;
  const dm = d.dma;
  const techOpen = $("#drawerBody details.fold")?.open;
  const where = [dm.zone_code && `Zone ${dm.zone_code}`, dm.population_est && `about ${Number(dm.population_est).toLocaleString()} residents`, dm.pipe_km_est && `${dm.pipe_km_est} km of pipe`].filter(Boolean).join(" · ");
  const fx = fresh(it.freshness);
  const list = (arr) => arr?.length ? `<ul class="plain">${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="muted small">None noted.</p>`;
  const roleCards = it.role_outputs.map((r) => {
    const meta = ROLE[r.role] || { name: r.role, what: "" };
    const down = r.status === "down";
    const notes = down ? [] : (r.evidence || []).map((e) => e.note).filter(Boolean);
    return `<div class="role-card ${down ? "down" : ""}"><div class="role-top"><b>${esc(meta.name)}</b>
        <span>${down ? `<span class="badge critical">${icon("alert")}Unavailable</span>` : `<span class="badge neutral">${esc(strength(r.score))}</span> <span class="badge neutral">Confidence ${pct(r.confidence)}</span>`}</span></div>
      <div class="muted small">${down ? "This part of the analysis is switched off or has failed. The result uses the remaining parts and has lower confidence." : esc(meta.what)}</div>
      ${notes.length ? `<ul>${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div>`;
  }).join("");

  body.innerHTML = `
    <div class="d-head">
      <h2>${esc(dm.name)}</h2>
      <div class="where">${esc(dm.dma_id)}${where ? " · " + esc(where) : ""}</div>
      <div class="d-badges">${priorityBadge(it)}<span class="badge ${it.confidence_band === "high" ? "good" : it.confidence_band === "low" ? "critical" : "warning"}">Confidence: ${esc(cap(it.confidence_band))} (${pct(it.confidence)})</span>${freshBadge(it.freshness)}</div>
    </div>

    ${it.review_required ? `<div class="d-sec"><div class="callout warn"><div class="row">${icon("flag")}<div><b>Please verify this information.</b> The system is not sure enough to act on this alone. A person should check it before anything is done.</div></div></div></div>` : ""}

    <div class="d-sec"><h3>Why the system flagged this area</h3>
      <p style="font-size:15px;margin-bottom:6px"><b>${esc(issueOf(it))}.</b> ${esc(reasonOf(it))}</p>
      <p class="muted small">This is a <b>suspected</b> pattern from the data, not a confirmed leak. It needs checking in the field.</p>
      <div class="score-row"><div><span class="lbl">Priority score</span><b>${it.priority_score.toFixed(2)}</b></div><div><span class="lbl">Rank</span><b>#${it.rank} of ${S.queue.items.length}</b></div></div>
    </div>

    <div class="d-sec"><h3>Recommended next step</h3>
      <div class="callout next"><b>${esc(it.next_step)}</b><div class="small" style="margin-top:4px">Suggested crew: ${esc(it.recommended_crew || "none suggested")}. A person decides whether to send them.</div></div>
      ${it.caveats?.length ? `<div class="callout warn" style="margin-top:8px"><b>Things to keep in mind</b>${list(it.caveats)}</div>` : ""}
    </div>

    <div class="d-sec"><h3>Evidence</h3>${roleCards}</div>

    ${it.alert_bn ? `<div class="d-sec"><h3>Sample public alert (Bangla)</h3>
      <div class="bn" lang="bn">${esc(it.alert_bn)}</div>
      <p class="small muted" style="margin-top:6px">A draft for a person to review before anything is sent. The system never sends alerts by itself, and the wording says "verify", not "confirmed".</p></div>` : ""}

    <div class="d-sec"><h3>Data freshness</h3>
      <div class="fresh-row">${freshBadge(it.freshness)}<span>${esc(fx.long)}</span></div>
      ${it.rank_frozen_at ? `<p class="small muted" style="margin-top:6px">Ranking held at its last live value since ${esc(fmtTs(it.rank_frozen_at))}.</p>` : ""}
      <p class="small muted" style="margin-top:6px">Data as of ${esc(fmtTs(S.queue.as_of))} ${esc(localBD(S.queue.as_of))}</p>
    </div>

    <div class="d-sec"><h3>Other explanations considered</h3>${list(it.alternatives)}
      <h3 style="margin-top:12px">Decisions that stay with people</h3>${list(it.human_decisions)}</div>

    <div class="d-sec" id="caseSection"><h3>Case</h3><div id="drawerCase"></div></div>

    <details class="fold"><summary>Technical details</summary>
      <h3>How the ranking was calculated</h3>${factorRows(it)}
      <h3 style="margin-top:14px">Trend against this area's own normal</h3>
      <div class="charts">${chart(d.metrics, "night_flow_kl_h", "Night-time flow (kL/h)", "#1d5fd1")}${chart(d.metrics, "apparent_loss_kl", "Water entering minus water billed (kL/day)", "#c2410c")}</div>
      <div class="chart-legend"><span>&#9679; recorded</span><span>&#9675; generated history</span><span>&#9670; scenario</span><span>&#9633; held reading (stale)</span></div>
      <h3 style="margin-top:14px">Analysis roles (raw)</h3>
      <div class="table-wrap"><table class="table"><thead><tr><th>Role</th><th>Status</th><th>Score</th><th>Confidence</th><th>Freshness</th><th>Pattern</th></tr></thead><tbody>${it.role_outputs.map((r) => `<tr><td>${esc(r.role)}</td><td>${esc(r.status)}</td><td>${r.score.toFixed(2)}</td><td>${pct(r.confidence)}</td><td>${esc(r.freshness)}</td><td>${esc(r.pattern || "")}</td></tr>`).join("")}</tbody></table></div>
      <h3 style="margin-top:14px">Raw evidence</h3>
      <div class="table-wrap"><table class="table"><thead><tr><th>Signal</th><th>Value</th><th>Source</th><th>Note</th></tr></thead><tbody>${it.evidence.map((e) => `<tr><td>${esc(e.label)}</td><td>${esc(e.value ?? "")} ${esc(e.unit || "")}</td><td>${esc(e.source || "")}</td><td class="wrap">${esc(e.note || "")}</td></tr>`).join("")}</tbody></table></div>
      <p class="small muted" style="margin-top:8px">Pattern: <span class="mono">${esc(it.pattern)}</span></p>
      <h3 style="margin-top:14px">Work orders</h3>${woTable(d.work_orders)}
      <h3 style="margin-top:14px">Citizen reports (${d.reports.length})</h3>${d.reports.length ? `<div class="table-wrap"><table class="table"><tbody>${d.reports.slice(0, 12).map((r) => `<tr><td class="muted">${esc(fmtTs(r.ts).slice(5))}</td><td class="wrap">${esc(r.text)}</td><td class="muted">${r.duplicate_of ? "repeat of " + esc(r.duplicate_of) : ""}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted small">None matched to this area.</p>`}
    </details>`;
  if (techOpen) $("#drawerBody details.fold").open = true;
  bindTips(body);
  renderDrawerCase();
  $("#drawer").scrollTop = keepScroll;
}
const woTable = (wos) => wos.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Order</th><th>Type</th><th>Status</th><th>Owner</th><th>Opened</th></tr></thead><tbody>${wos.map((w) => `<tr><td>${esc(w.wo_id)}</td><td>${esc(w.type)}</td><td>${esc(w.status)}</td><td>${esc(w.assignee_role || "unassigned")}</td><td class="muted">${esc(fmtTs(w.opened_at))}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted small">None.</p>`;
function factorRows(it) {
  return it.factors.filter((f) => f.weight > 0).map((f) => `<div class="factor-row"><span>${esc(f.name)}</span>
    <div class="factor-bar" data-tip="${esc(f.detail || "")}"><i style="width:${Math.min(100, f.contribution / 0.4 * 100)}%"></i></div>
    <span class="muted">+${f.contribution.toFixed(3)} (weight ${f.weight})</span></div>`).join("");
}

/* trend chart: single series, one y-axis, hover on every point */
function chart(metrics, key, title, color) {
  const pts = metrics.filter((m) => m[key] !== null && m[key] !== undefined);
  if (pts.length < 1) return `<div class="chart"><div class="chart-title">${esc(title)}</div><p class="muted small">No data</p></div>`;
  const W = 300, H = 140, l = 36, r = 8, t = 8, b = 20;
  const xs = pts.map((p) => new Date(p.ts).getTime()), ys = pts.map((p) => p[key]);
  let y0 = Math.min(...ys), y1 = Math.max(...ys);
  if (y0 === y1) { y0 -= 1; y1 += 1; }
  const padY = (y1 - y0) * 0.12; y0 -= padY; y1 += padY;
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const X = (v) => l + (x1 === x0 ? (W - l - r) / 2 : ((v - x0) / (x1 - x0)) * (W - l - r));
  const Y = (v) => t + (1 - (v - y0) / (y1 - y0)) * (H - t - b);
  let g = [y0 + padY, (y0 + y1) / 2, y1 - padY].map((v) => `<line x1="${l}" x2="${W - r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#e8ecf2"/><text x="${l - 4}" y="${Y(v) + 3}" text-anchor="end" font-size="9" fill="#6b7a93">${v.toFixed(v < 100 ? 1 : 0)}</text>`).join("");
  if (y0 < 0 && y1 > 0) g += `<line x1="${l}" x2="${W - r}" y1="${Y(0)}" y2="${Y(0)}" stroke="#6b7a93" stroke-dasharray="2 2"/>`;
  g += `<path d="${pts.filter((p) => p.source !== "overlay_flags").map((p, i) => `${i ? "L" : "M"}${X(new Date(p.ts).getTime()).toFixed(1)},${Y(p[key]).toFixed(1)}`).join("")}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>`;
  g += `<text x="${l}" y="${H - 5}" font-size="9" fill="#6b7a93">${esc(pts[0].ts.slice(5, 10))}</text><text x="${W - r}" y="${H - 5}" font-size="9" text-anchor="end" fill="#6b7a93">${esc(pts[pts.length - 1].ts.slice(5, 10))}</text>`;
  for (const p of pts) {
    const cx = X(new Date(p.ts).getTime()), cy = Y(p[key]);
    const tip = `${fmtTs(p.ts)}\n${title.split(" (")[0]}: ${p[key]}\nsource: ${p.source}\nflags: ${p.data_quality_flags}` + (p.observed_at && p.observed_at !== p.ts ? `\nreading observed ${fmtTs(p.observed_at)}` : "");
    let mark;
    if (p.source === "generated") mark = `<circle cx="${cx}" cy="${cy}" r="3.5" fill="#fff" stroke="${color}" stroke-width="2"/>`;
    else if (p.source === "overlay_flags") mark = `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8" fill="#fff" stroke="#e8a317" stroke-width="2"/>`;
    else if (p.source.startsWith("scenario")) mark = `<rect x="${cx - 4}" y="${cy - 4}" width="8" height="8" transform="rotate(45 ${cx} ${cy})" fill="${color}" stroke="#fff" stroke-width="2"/>`;
    else mark = `<circle cx="${cx}" cy="${cy}" r="4" fill="${color}" stroke="#fff" stroke-width="2"/>`;
    g += `<g data-tip="${esc(tip)}">${mark}<circle cx="${cx}" cy="${cy}" r="10" fill="transparent"/></g>`;
  }
  return `<div class="chart"><div class="chart-title">${esc(title)}</div><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${esc(title)}">${g}</svg></div>`;
}

/* ---------- case section inside the drawer ---------- */
async function renderDrawerCase() {
  const d = S.detail, el = $("#drawerCase"); if (!d || !el) return;
  const c = (d.cases || []).find((x) => x.status !== "closed") || (d.cases || [])[0];
  if (!c) {
    el.innerHTML = `<p class="muted small">No case yet. A person opens and owns every case; the system never does it automatically.</p>
      <button class="btn primary" id="openCaseBtn" data-requires-db ${readOnly() ? "disabled" : ""}>Open a case for this area</button>`;
    $("#openCaseBtn").onclick = () => openCaseModal(d);
    return;
  }
  let audit = [];
  try { audit = (await api(`/cases/${encodeURIComponent(c.case_id)}`)).audit || []; } catch { /* offline */ }
  if (S.detail !== d) return;
  el.innerHTML = `<div class="callout"><div class="role-top"><b>${esc(c.case_id)}</b>${caseBadge(c.status)}</div>
    <dl class="kv"><dt>Owner</dt><dd><b>${esc(c.owner)}</b></dd><dt>Assigned team</dt><dd>${esc(c.assignee || "Not assigned yet")}</dd>
    <dt>Next step</dt><dd>${esc(c.next_step || "-")}</dd><dt>Priority</dt><dd>${esc(cap(c.priority))}</dd>
    ${c.resolution_code ? `<dt>Outcome</dt><dd>${esc(RESOLUTION[c.resolution_code] || c.resolution_code)}</dd>` : ""}
    <dt>Last updated</dt><dd>${esc(fmtTs(c.updated_at))}</dd></dl></div>
    <div class="cell-actions" style="margin:10px 0">${caseActions(c)}</div>
    <h3 style="margin-top:14px">History</h3>
    <ul class="timeline">${audit.map((a) => `<li><b>${esc(ACTION[a.action]?.label || a.action)}</b>${a.to_status ? " &rarr; " + esc(CASE_STATUS[a.to_status] || a.to_status) : ""}<br><span class="muted">${esc(a.actor)} &middot; ${esc(fmtTs(a.ts))}</span>${a.details?.reason ? `<br><span class="muted">Reason: ${esc(a.details.reason)}</span>` : ""}</li>`).join("")}</ul>`;
  bindCaseActions(el);
}

/* ================== CASES (actions shared by the drawer and the Cases page) ================== */
function caseActions(c) {
  return (c.allowed_actions || []).map((a) => `<button class="btn sm ${a === "escalate" ? "danger" : ""}" data-case-act="${a}" data-case="${esc(c.case_id)}" data-requires-db ${readOnly() ? "disabled" : ""}>${esc(ACTION[a]?.label || a)}</button>`).join("") || `<span class="muted small">No further actions</span>`;
}
function bindCaseActions(root) {
  $$("[data-case-act]", root).forEach((b) => (b.onclick = (e) => {
    e.stopPropagation();
    const c = S.cases.find((x) => x.case_id === b.dataset.case) || (S.detail?.cases || []).find((x) => x.case_id === b.dataset.case);
    if (c) actionModal(c, b.dataset.caseAct);
  }));
}

function renderCasesPage() {
  const rows = [...S.cases].sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""));
  $("#casesTable").innerHTML = `<thead><tr><th>Case</th><th>Area</th><th>Assigned team</th><th>Status</th><th>Priority</th><th>Last updated</th><th>Actions</th></tr></thead><tbody>` +
    (rows.map((c) => `<tr class="click" data-dma="${esc(c.dma_id)}" tabindex="0">
      <td><b>${esc(c.case_id)}</b><div class="muted small">Owner: ${esc(c.owner)}</div></td>
      <td class="dma-cell">${dmaLabel(c.dma_id)}</td>
      <td>${esc(c.assignee || "Not assigned")}</td><td>${caseBadge(c.status)}</td><td>${esc(cap(c.priority))}</td>
      <td class="muted">${esc(fmtTs(c.updated_at))}</td><td><div class="cell-actions">${caseActions(c)}</div></td></tr>`).join("")
      || `<tr><td colspan="7" class="empty-row">No cases yet. Open one from the Priority Queue.</td></tr>`) + `</tbody>`;
  bindCaseActions($("#casesTable"));
}

/* ---------- modal ---------- */
let modalCtx = null, modalCancelCb = null;
function showModal(title, bodyHtml, okLabel, onSubmit, { danger = false, onCancel = null } = {}) {
  $("#modalTitle").textContent = title;
  $("#modalBody").innerHTML = bodyHtml + `<div class="form-error hidden" id="modalError" role="alert"></div>`;
  const ok = $("#modalOk"); ok.textContent = okLabel; ok.className = "btn " + (danger ? "danger" : "primary");
  modalCtx = onSubmit; modalCancelCb = onCancel;
  $("#modal").classList.remove("hidden");
  const first = $("#modalBody").querySelector("input,select,textarea"); (first || ok).focus();
}
function closeModal(done = false) {
  const cb = modalCancelCb; modalCtx = null; modalCancelCb = null;
  $("#modal").classList.add("hidden");
  if (!done && cb) cb();
}
function modalError(msg) { const e = $("#modalError"); e.textContent = msg; e.classList.remove("hidden"); }

function crewOptions(sel = "") {
  return `<option value="">Choose a team...</option>` + S.crews.map((c) => `<option value="${esc(c.crew_id)}" ${c.crew_id === sel ? "selected" : ""}>${esc(c.crew_id)} - ${esc(c.crew_type)} (${esc(c.status)})</option>`).join("");
}
async function actionModal(c, action) {
  if (!S.crews.length) { try { S.crews = await api("/crews"); } catch { /* optional */ } }
  const info = ACTION[action] || { label: action, title: action };
  let fields = `<p class="muted small">${esc(c.case_id)} - ${esc(c.dma_id)}. Status now: ${esc(CASE_STATUS[c.status] || c.status)}.</p>`;
  if (action === "assign") fields += `<label><span class="req">Assign to team</span><select name="assignee" required>${crewOptions(c.assignee)}</select></label>`;
  if (action === "resolve") fields += `<label><span class="req">How was it resolved?</span><select name="resolution_code" required><option value="">Choose an outcome...</option>${Object.entries(RESOLUTION).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("")}</select></label>`;
  if (action === "escalate") fields += `<label><span class="req">Reason for escalating</span><textarea name="reason" required maxlength="1000" placeholder="Why does this need to go higher?"></textarea></label>`;
  else fields += `<label>Note <small>(optional)</small><textarea name="reason" maxlength="1000" placeholder="Add a note for the history"></textarea></label>`;
  showModal(info.title, fields, info.label, async (f) => {
    const r = await post(`/cases/${encodeURIComponent(c.case_id)}/transition`, { action, actor: actor(), reason: f.reason || null, assignee: f.assignee || null, resolution_code: f.resolution_code || null });
    toast(`${r.case_id}: ${info.label.toLowerCase()} done. Status is now ${CASE_STATUS[r.status] || r.status}.`);
  }, { danger: action === "escalate" });
}
function openCaseModal(d) {
  const it = d.queue_item;
  const wos = d.work_orders.filter((w) => w.status !== "closed");
  showModal(`Open a case - ${d.dma.name}`, `
    <p class="muted small">You will be the accountable owner. The system suggests; it never dispatches.</p>
    <label><span class="req">Owner</span><input name="owner" value="${esc(actor())}" required maxlength="80"></label>
    <label>Send to <small>(optional)</small><select name="assignee">${crewOptions()}</select></label>
    <label>Next step<input name="next_step" value="${esc(it?.next_step || "")}" maxlength="300"></label>
    <label>Priority<select name="priority"><option value="high" ${it.rank <= 2 ? "selected" : ""}>High</option><option value="medium" ${it.rank > 2 && it.rank <= 4 ? "selected" : ""}>Medium</option><option value="low" ${it.rank > 4 ? "selected" : ""}>Low</option></select></label>
    <label>Linked work order <small>(optional)</small><select name="linked_wo_id"><option value="">None</option>${wos.map((w) => `<option value="${esc(w.wo_id)}">${esc(w.wo_id)} - ${esc(w.type)}</option>`).join("")}</select></label>
    <label>Notes <small>(optional)</small><input name="notes" maxlength="1000" placeholder="Why open this case?"></label>`,
    "Open case", async (f) => {
      for (const k of Object.keys(f)) if (f[k] === "") f[k] = null;
      const c = await post("/cases", { ...f, dma_id: d.dma.dma_id, actor: actor(), title: `${it?.pattern_label || "Investigate"} - ${d.dma.dma_id}` });
      toast(`${c.case_id} opened. Owner: ${c.owner}.`);
    });
}
$("#modalForm").onsubmit = async (e) => {
  e.preventDefault();
  if (!modalCtx) return;
  const f = Object.fromEntries(new FormData(e.target).entries());
  const ok = $("#modalOk"); ok.disabled = true;
  try { await modalCtx(f); closeModal(true); await refreshAll({ manual: true, quiet: true }); }
  catch (err) { modalError(err.message.replace(/^\d+:\s*/, "")); }
  ok.disabled = false;
};
$("#modalCancel").onclick = () => closeModal(); $("#modalClose").onclick = () => closeModal();
$("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(); });

/* ================== CITIZEN REPORTS ================== */
async function loadReports() {
  const [review, ...perDma] = await Promise.all([api("/reports/review"), ...S.queue.items.map((i) => api(`/dma/${encodeURIComponent(i.dma_id)}`).then((d) => d.reports.map((r) => ({ ...r, matched: i.dma_id }))))]);
  const map = new Map();
  perDma.flat().forEach((r) => map.set(r.report_id, r));
  review.forEach((r) => { if (!map.has(r.report_id)) map.set(r.report_id, { ...r, matched: null, review_flag: 1, language: r.language || null }); });
  S.reports = [...map.values()].sort((a, b) => (b.ts || "").localeCompare(a.ts || ""));
}
async function renderReportsPage() {
  try { await loadReports(); } catch (e) { toast("Reports unavailable - " + e.message, true); return; }
  const f = $("#reportFilter").value;
  const needsCheck = (r) => !r.matched || r.review_flag;
  let rows = S.reports;
  if (f === "review") rows = rows.filter(needsCheck);
  if (f === "dup") rows = rows.filter((r) => r.duplicate_of);
  const nCheck = S.reports.filter(needsCheck).length, nDup = S.reports.filter((r) => r.duplicate_of).length;
  $("#reportsLead").textContent = `${S.reports.length} reports: ${nDup} repeat an earlier message, ${nCheck} need a person to check the location.`;
  $("#reportsTable").innerHTML = `<thead><tr><th>Report</th><th>Text</th><th>Language</th><th>Matched area</th><th>Repeated?</th><th>Review</th></tr></thead><tbody>` +
    (rows.map((r) => `<tr ${r.matched ? `class="click" data-dma="${esc(r.matched)}" tabindex="0"` : ""}>
      <td><b>${esc(r.report_id)}</b><div class="muted small">${esc(fmtTs(r.ts))}</div></td>
      <td class="wrap">${esc(r.text)}${r.landmark ? `<div class="muted small">Place mentioned: ${esc(r.landmark)}</div>` : ""}</td>
      <td>${esc(LANG[r.language] || (r.language ? cap(r.language) : "Not stated"))}</td>
      <td>${r.matched ? `<span class="dma-cell"><b>${esc(S.queue.items.find((i) => i.dma_id === r.matched)?.dma_name || r.matched)}</b><span>${esc(r.matched)}</span></span>` : `<span class="badge warning">${icon("warn")}Could not be matched</span>`}</td>
      <td>${r.duplicate_of ? `<span class="badge neutral">Repeat of ${esc(r.duplicate_of)}</span>` : `<span class="muted">Original</span>`}</td>
      <td>${needsCheck(r) ? `<span class="badge warning">${icon("flag")}Please check</span>` : `<span class="badge good">${icon("check")}Matched</span>`}</td></tr>`).join("")
      || `<tr><td colspan="6" class="empty-row">No reports in this view.</td></tr>`) + `</tbody>`;
}

/* ================== DATA & INGESTION ================== */
async function renderDataPage() {
  const [rej, wos, crews] = await Promise.all([api("/ingest/rejects"), api("/work_orders"), api("/crews")]);
  await ensureHealth();
  const reasons = {};
  rej.forEach((r) => { const k = r.reason.replace(/^[^:]*:\s*/, ""); (reasons[k] ||= []).push(r); });
  const ing = await ingestedCounts();
  $("#dataMetrics").innerHTML =
    metricCard("Records accepted", ing.accepted === null ? "-" : ing.accepted.toLocaleString(), ing.note) +
    metricCard("Records rejected", rej.length, rej.length ? "Kept with the reason, never silently dropped" : "Nothing rejected", rej.length ? "warn" : "") +
    metricCard("History generated", S.ready?.history_rows_generated ?? "-", S.ready?.warning ? S.ready.warning : "Rows used to learn each area's normal, labelled as generated") +
    metricCard("Ingestion status", S.ready ? cap(S.ready.global_ingest_status || "ok") : "-", `Data as of ${fmtTs(S.ready?.as_of || S.queue.as_of)}`);
  $("#rejectReasons").innerHTML = Object.entries(reasons).map(([k, v]) => `<li><span>${esc(k)}</span><span class="badge neutral">${v.length} row${v.length > 1 ? "s" : ""}</span></li>`).join("") || `<li class="muted">No rejected records.</li>`;
  $("#rejectsTable").innerHTML = `<thead><tr><th>When</th><th>Type</th><th>File</th><th>Row</th><th>Reason</th></tr></thead><tbody>` +
    (rej.map((r) => `<tr><td class="muted">${esc(fmtTs(r.ts))}</td><td>${esc(r.kind)}</td><td>${esc(r.source)}</td><td>${esc(r.row_number)}</td><td class="wrap">${esc(r.reason)}</td></tr>`).join("") || `<tr><td colspan="5" class="empty-row">None</td></tr>`) + `</tbody>`;
  $("#woTable").innerHTML = `<thead><tr><th>Order</th><th>Area</th><th>Type</th><th>Status</th><th>Owner</th><th>SLA hours left</th></tr></thead><tbody>` +
    wos.map((w) => `<tr><td>${esc(w.wo_id)}</td><td>${esc(shortId(w.dma_id))}</td><td>${esc(w.type)}</td><td>${esc(w.status)}</td><td>${esc(w.assignee_role || "unassigned")}</td><td>${esc(w.sla_hours_remaining ?? "-")}</td></tr>`).join("") + `</tbody>`;
  $("#crewTable").innerHTML = `<thead><tr><th>Crew</th><th>Type</th><th>Shift (UTC)</th><th>Status</th><th>Max jobs</th></tr></thead><tbody>` +
    crews.map((c) => `<tr><td>${esc(c.crew_id)}</td><td>${esc(c.crew_type)}</td><td>${esc(fmtTs(c.shift_start).slice(5))} - ${esc(fmtTs(c.shift_end).slice(5))}</td><td>${esc(c.status)}</td><td>${esc(c.max_jobs_per_shift)}</td></tr>`).join("") + `</tbody>`;
}
/* accepted rows come from the Prometheus counter (this server run) when available */
async function ingestedCounts() {
  try {
    const text = await fetch("/metrics").then((r) => r.text());
    let n = 0, any = false;
    for (const line of text.split("\n")) {
      const m = line.match(/^ingest_rows_total\{[^}]*result="accepted"[^}]*\}\s+([\d.e+]+)/);
      if (m) { n += parseFloat(m[1]); any = true; }
    }
    if (any) return { accepted: Math.round(n), note: "Counted since the server started" };
  } catch { /* fall through */ }
  return { accepted: null, note: "Count appears after data is loaded in this server run" };
}
$("#uploadForm").onsubmit = async (e) => {
  e.preventDefault();
  const fd = new FormData(e.target), kind = fd.get("kind"); fd.delete("kind");
  const box = $("#uploadResult");
  try {
    const res = await fetch(`/ingest/${encodeURIComponent(kind)}?source=ui_upload`, { method: "POST", body: fd });
    const body = await res.json();
    box.classList.remove("hidden");
    box.innerHTML = res.ok
      ? `<b>${body.accepted} accepted, ${body.rejected} rejected.</b>${body.rejected ? " Rejected rows are listed on the left with their reason." : ""}`
      : `<b class="form-error">${esc(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail))}</b>`;
    toast(res.ok ? `${body.accepted} accepted, ${body.rejected} rejected` : "Upload failed", !res.ok);
    S.dmas = null; await refreshAll({ manual: false }); await renderDataPage();
  } catch (err) { toast(err.message, true); }
};

/* ================== AUDIT ================== */
async function renderAuditPage() {
  const et = $("#auditFilter").value;
  $("#auditExport").href = `/audit?format=csv${et ? "&entity_type=" + encodeURIComponent(et) : ""}`;
  const rows = await api("/audit" + (et ? `?entity_type=${encodeURIComponent(et)}` : ""));
  $("#auditTable").innerHTML = `<thead><tr><th>#</th><th>When</th><th>Data as of</th><th>Who</th><th>What</th><th>Action</th><th>Change</th><th>Details</th></tr></thead><tbody>` +
    (rows.map((a) => `<tr><td class="muted">${a.audit_id}</td><td class="muted">${esc(fmtTs(a.ts))}</td><td class="muted">${esc(fmtTs(a.as_of))}</td><td>${esc(a.actor)}</td>
      <td>${esc(cap(a.entity_type.replace("_", " ")))} ${esc(a.entity_id)}</td><td><b>${esc(ACTION[a.action]?.label || a.action)}</b></td>
      <td>${a.from_status ? esc(CASE_STATUS[a.from_status] || a.from_status) + " &rarr; " : ""}${esc(CASE_STATUS[a.to_status] || a.to_status || "")}</td>
      <td class="mono small wrap">${esc(Object.keys(a.details || {}).length ? JSON.stringify(a.details) : "")}</td></tr>`).join("") || `<tr><td colspan="8" class="empty-row">No entries yet.</td></tr>`) + `</tbody>`;
}

/* ================== SYSTEM HEALTH + resilience controls ================== */
async function renderHealthPage() {
  const [sc, ver] = await Promise.all([api("/scenarios"), api("/version"), ensureHealth()]);
  const q = S.queue, r = S.resilience, rd = S.ready;
  const stale = q.items.filter((i) => i.freshness === "stale" || i.freshness === "offline");
  const cell = (label, cls, ic, text, sub) => `<div class="hg"><span class="lbl">${label}</span><b><span class="badge ${cls}">${icon(ic)}</span>${esc(text)}</b><p>${esc(sub)}</p></div>`;
  $("#healthGrid").innerHTML =
    cell("Database", q.served_from_snapshot ? "critical" : "good", q.served_from_snapshot ? "alert" : "check", q.served_from_snapshot ? "Read-only" : "Working", q.served_from_snapshot ? "Showing the last saved queue" : `${rd?.dma_count ?? "-"} areas loaded`) +
    cell("Prioritisation", q.ranker === "fusion" ? "good" : q.ranker === "fallback" ? "critical" : "warning", q.ranker === "fusion" ? "check" : "warn", q.ranker === "fusion" ? "Normal" : q.ranker === "fallback" ? "Backup in use" : "Built-in policy", q.ranker === "fusion" ? "All analysis is combined" : "A simpler ranking is being used; every item needs verifying") +
    cell("Pressure sensors", stale.length ? "warning" : "good", stale.length ? "warn" : "check", stale.length ? `${stale.length} outdated` : "Up to date", stale.length ? stale.map((i) => shortId(i.dma_id)).join(", ") : "All feeds are fresh") +
    cell("Data clock", "neutral", "check", fmtTs(q.as_of), "All freshness is judged against this time");
  sensorList("#healthSensors");
  const down = r.disabled_roles;
  $("#roleList").innerHTML = r.roles.map((x) => {
    const off = down.includes(x);
    return `<li><span class="badge ${off ? "critical" : "good"}">${icon(off ? "alert" : "check")}${off ? "Unavailable" : "Available"}</span><div class="grow"><b>${esc(ROLE[x]?.name || x)}</b><small>${esc(ROLE[x]?.what || "")}</small></div></li>`;
  }).join("");
  // resilience controls (re-rendered only when the page renders; changes need confirmation)
  $("#ctrlRoles").innerHTML = `<div class="ctrl-title">Analysis parts</div><p class="muted small">Switch a part off to simulate an outage. The rest keeps working with lower confidence.</p>` +
    r.roles.map((x) => `<div class="role-toggle"><span>${esc(ROLE[x]?.name || x)}</span><label class="switch pos"><input type="checkbox" data-role="${x}" ${down.includes(x) ? "" : "checked"} aria-label="${esc(ROLE[x]?.name || x)} available"><span class="track"></span></label></div>`).join("");
  $("#fusionDown").checked = r.fusion_down; $("#fusionDownLabel").textContent = r.fusion_down ? "On: backup in use" : "Off";
  $("#dbReadonly").checked = r.db_readonly; $("#dbReadonlyLabel").textContent = r.db_readonly ? "On: read-only" : "Off";
  $$("#ctrlRoles input").forEach((i) => (i.onchange = () => confirmResilience(i, `${i.checked ? "Switch ON" : "Switch OFF"}: ${ROLE[i.dataset.role]?.name}`, i.checked ? "The analysis part becomes available again." : "This simulates an outage of this part. The queue will be recalculated with lower confidence and people will need to verify more items.")));
  $("#scenarioList").innerHTML = sc.map((s) => `<div class="scenario-row"><button class="btn sm" data-replay="${s.id}">Replay ${s.id}</button><div class="grow">${esc(s.description)}</div><span class="muted small">${s.replayed_at ? "Replayed " + esc(fmtTs(s.replayed_at)) : ""}</span></div>`).join("");
  bindReplay($("#scenarioList"));
  $("#healthOut").textContent = JSON.stringify({ ready: rd, version: ver, resilience: r }, null, 2);
}
function currentResilience() {
  return { disabled_roles: $$("#ctrlRoles input").filter((i) => !i.checked).map((i) => i.dataset.role), fusion_down: $("#fusionDown").checked, db_readonly: $("#dbReadonly").checked };
}
function confirmResilience(input, title, text) {
  const revert = () => { input.checked = !input.checked; };
  showModal(title, `<p>${esc(text)}</p><p class="muted small">This affects everyone using the system until you change it back.</p>`, "Yes, change it", async () => {
    try { await post("/admin/resilience", currentResilience()); } catch (e) { revert(); throw e; }
    toast("System setting changed");
  }, { danger: true, onCancel: revert });
}
$("#fusionDown").onchange = (e) => confirmResilience(e.target, e.target.checked ? "Switch to backup prioritisation?" : "Return to normal prioritisation?",
  e.target.checked ? "The main ranking service will be treated as failed. A simpler backup ranking is used and every item needs a person to verify it." : "The main ranking service will be used again.");
$("#dbReadonly").onchange = (e) => confirmResilience(e.target, e.target.checked ? "Simulate a database problem?" : "Restore the database?",
  e.target.checked ? "The last saved queue is shown and every action that changes data (cases, uploads) is blocked until you switch this off." : "Actions that change data are allowed again.");

function bindReplay(root) {
  $$("[data-replay]", root).forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try {
      const r = await post(`/scenarios/${b.dataset.replay}/replay`);
      const acc = r.reports.reduce((s, x) => s + x.accepted, 0), rej = r.reports.reduce((s, x) => s + x.rejected, 0);
      toast(`Scenario ${r.scenario} replayed: ${acc} records added, ${rej} rejected. Data as of ${fmtTs(r.as_of)}`);
      S.dmas = null; await refreshAll({ manual: true, quiet: true });
    } catch (e) { toast(e.message, true); }
    b.disabled = false;
  }));
}
$("#resetBtn").onclick = () => showModal("Reset all data?", `<p>This wipes the database, including all cases and the audit log, and reloads the starting data from the Data_Pack.</p><p class="muted small">This cannot be undone.</p>`, "Yes, reset everything", async () => {
  await post("/admin/reset"); closeDrawer(); S.dmas = null; toast("Baseline reloaded");
}, { danger: true });

/* ================== INIT ================== */
$("#queueFilter").onchange = renderQueuePage;
$("#mapFitBtn").onclick = fitLiveMap;
$("#mapTopBtn").onclick = () => { const t = S.queue?.items[0]; if (t) { flyToDma(t.dma_id, 16); openDrawer(t.dma_id); } };
$("#reportFilter").onchange = renderReportsPage;
$("#auditFilter").onchange = renderAuditPage;
$("#actor").onchange = () => { if (S.detail) renderDrawerCase(); };
$("#refreshBtn").onclick = () => refreshAll({ manual: true });
$("#drawerClose").onclick = closeDrawer; $("#drawerScrim").onclick = closeDrawer;
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("#modal").classList.contains("hidden")) closeModal(); else if (!$("#drawer").classList.contains("hidden")) closeDrawer();
});
$("#menuBtn").onclick = () => document.body.classList.add("nav-open");
$("#scrim").onclick = () => document.body.classList.remove("nav-open");
$("#collapseBtn").onclick = () => { const c = $("#app").classList.toggle("collapsed"); localStorage.setItem("nrw.collapsed", c ? "1" : ""); };
if (localStorage.getItem("nrw.collapsed")) $("#app").classList.add("collapsed");
window.addEventListener("hashchange", route);

(async function init() {
  try { await loadQueue(); } catch (e) { toast("Could not reach the platform - " + e.message, true); setStatus({ cls: "critical", ic: "alert", text: "Platform not reachable" }); }
  if (S.queue) renderChrome();
  route();
  setInterval(() => { if (!document.hidden) refreshAll(); }, 15000);
})();
