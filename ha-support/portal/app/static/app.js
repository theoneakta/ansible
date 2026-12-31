"use strict";
// Remote Support portal - plain DOM, no framework. Everything shown is built
// with el() (text nodes), never innerHTML, because box and member data come from customers.
// The server checks every permission; hiding a button here is only for a clean screen.

const $ = (s, root = document) => root.querySelector(s);
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "class") n.className = v;
    else if (k === "value") n.value = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) n.append(k instanceof Node ? k : String(k));
  return n;
}
const clear = (n) => { n.replaceChildren(); return n; };

async function api(method, path, body) {
  const opt = { method, headers: { "X-Requested-With": "portal" } };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch("/api" + path, opt);
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (r.status === 401 && path !== "/login" && path !== "/me/password") { showLogin(); throw new Error("sign in"); }
  if (!r.ok) { const e = new Error((data && data.error) || `${r.status}`); e.data = data; throw e; }
  return data;
}
const GET = (p) => api("GET", p), POST = (p, b) => api("POST", p, b ?? {}), DEL = (p) => api("DELETE", p);

// ---------------------------------------------------------------- modal + forms
let modalLocked = false;
function modal(title, body, actions, locked = false) {
  modalLocked = locked;
  const d = clear($("#dialog"));
  d.append(el("h2", {}, title), body, el("div", { class: "actions" }, actions || [el("button", { onclick: closeModal }, "Close")]));
  $("#modal").hidden = false;
}
function closeModal() { modalLocked = false; $("#modal").hidden = true; }
function secretModal(title, intro, secret, outro) {
  const copy = el("button", { class: "primary", onclick: async () => { await navigator.clipboard.writeText(secret); copy.textContent = "Copied"; } }, "Copy");
  modal(title, el("div", {}, el("p", {}, intro), el("code", { class: "secret" }, secret), outro ? el("p", { class: "note" }, outro) : null),
    [copy, el("button", { onclick: closeModal }, "Done")]);
}
function form(fields, submitLabel, onSubmit, opts = {}) {
  const err = el("div", { class: "err" });
  const f = el("form", { onsubmit: async (ev) => {
    ev.preventDefault(); err.textContent = "";
    const vals = Object.fromEntries(new FormData(f).entries());
    const btn = f.querySelector("button[type=submit]"); btn.disabled = true;
    try { await onSubmit(vals, f); } catch (e) { err.textContent = e.message; } finally { btn.disabled = false; }
  } }, fields, err, el("div", { class: "actions" }, opts.noCancel ? null : el("button", { type: "button", onclick: closeModal }, "Cancel"),
    el("button", { class: "primary", type: "submit" }, submitLabel)));
  return f;
}
const field = (label, input, hint) => el("label", {}, el("span", {}, label), input, hint ? el("div", { class: "note" }, hint) : null);
const select = (name, options, value) => el("select", { name }, options.map(([v, l]) => el("option", { value: v, selected: String(v) === String(value ?? "") || undefined }, l)));
function toast(msg) { modal("Done", el("p", {}, msg)); }
// Every action shows that it is running: the clicked button spins and is disabled until the answer is
// back; past 1.5 s a "Working…" message shows, then "Done" (unless the action says something itself).
let LAST_BTN = null, LAST_AT = 0, NOTICE_N = 0;
document.addEventListener("click", (e) => {
  const b = e.target && e.target.closest ? e.target.closest("button") : null;
  if (b) { LAST_BTN = b; LAST_AT = Date.now(); }
}, true);
async function act(fn, done) {
  const b = LAST_BTN && Date.now() - LAST_AT < 1000 && !LAST_BTN.disabled ? LAST_BTN : null;
  LAST_BTN = null;
  if (b) { b.disabled = true; b.classList.add("busy"); }
  let slowAt = 0;
  const timer = setTimeout(() => { notice("Working…"); slowAt = NOTICE_N; }, 1500);
  try {
    const r = await fn();
    clearTimeout(timer);
    if (done) await done(r);
    if (slowAt && NOTICE_N === slowAt) notice("Done", "ok");
    return r;
  } catch (e) {
    clearTimeout(timer);
    if (slowAt && NOTICE_N === slowAt) noticeIdle();
    if (e.message !== "sign in") modal("Something went wrong", el("p", { class: "bad" }, e.message));
  } finally {
    if (b && b.isConnected) { b.disabled = false; b.classList.remove("busy"); }
  }
}
const tbl = (heads, rows) => el("table", {}, el("thead", {}, el("tr", {}, heads.map((h) => el("th", {}, h)))), el("tbody", {}, rows));

// ---------------------------------------------------------------- money and dates
let CURRENCY = "CAD";
const money = (c, cur) => new Intl.NumberFormat("en-CA", { style: "currency", currency: cur || CURRENCY }).format((c || 0) / 100);
const ago = (t) => { if (!t) return ""; const s = (Date.now() - new Date(t)) / 1000; if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`; if (s < 129600) return `${Math.round(s / 3600)} h ago`; return `${Math.round(s / 86400)} days ago`; };
const STATUS_CLASS = { draft: "muted", sent: "warn", paid: "ok", void: "muted", open: "warn", closed: "muted",
  active: "ok", trial: "warn", paused: "warn", cancelled: "muted" };
const pill = (s, label) => el("span", { class: `pill ${STATUS_CLASS[s] || ""}` }, label || s);
const invStatus = (i) => i.overdue ? pill("open", "overdue") : pill(i.status, i.status === "sent" ? "due" : i.status);

// ---------------------------------------------------------------- shell
let ME = null;
const can = (lvl) => ME && ME.level !== null && ME.level !== undefined && ME.level >= lvl;
const isAdmin = () => ME && ME.role === "admin";
const STAFF_ROUTES = { boxes: viewBoxes, box: viewBox, billing: viewBilling,
  invoice: viewInvoice, users: viewUsers, netbird: viewNetbird, activity: viewActivity };

async function boot() {
  $("#logout").onclick = async () => { await POST("/logout").catch(() => {}); showLogin(); };
  $("#account").onclick = () => changePassword(false);
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal" && !modalLocked) closeModal(); });
  window.addEventListener("hashchange", route);
  try { ME = await GET("/me"); } catch { return; }
  if (ME.must_change) return changePassword(true);
  shell(); route();
}
function shell() {
  $("#top").hidden = false;
  document.title = `${ME.provider || "Domova"} Support`;
  $("#who").textContent = `${ME.full_name || ME.username} · ${ME.role_name}`;
  const items = [["boxes", "Boxes"]];
  if (isAdmin()) items.push(["billing", "Billing"], ["users", "Users"], ["netbird", "NetBird"]);
  if (ME.role !== "viewer") items.push(["activity", "Activity"]);
  clear($("#nav")).append(...items.map(([k, l]) => el("a", { href: `#${k}`, "data-k": k }, l)));
}
function route() {
  if (!ME) return;
  const [name, arg] = (location.hash.slice(1) || "boxes").split("/");
  const parent = { box: "boxes", invoice: "billing" }[name] || name;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.k === parent));
  const main = clear($("#main"));
  const view = STAFF_ROUTES[name] || viewBoxes;
  Promise.resolve(view(main, arg)).catch((e) => { if (e.message !== "sign in") main.append(el("p", { class: "bad" }, e.message)); });
}
function showLogin() {
  ME = null; $("#top").hidden = true; closeModal();
  const err = el("div", { class: "err" });
  const f = el("form", { class: "card", onsubmit: async (ev) => {
    ev.preventDefault(); err.textContent = "";
    const v = Object.fromEntries(new FormData(f).entries());
    try {
      const r = await POST("/login", v);
      ME = await GET("/me");
      if (r.must_change) return changePassword(true);
      shell(); route();
    } catch (e) { err.textContent = e.message; }
  } },
    field("User name or e-mail", el("input", { name: "username", autocomplete: "username", required: true, autofocus: true })),
    field("Password", el("input", { name: "password", type: "password", autocomplete: "current-password", required: true })),
    err, el("button", { class: "primary", type: "submit" }, "Sign in"));
  clear($("#main")).append(el("div", { class: "login" },
    el("div", { class: "login-logo" }, el("span", { class: "logo-chip" }, el("img", { src: "/static/domova-logo.png", alt: "Domova", class: "logo" }))),
    el("h1", {}, "Sign in to Domova Support"), f));
}
function changePassword(forced) {
  const body = form([
    forced ? el("p", {}, "Choose your own password before you continue.") : null,
    field("Current password", el("input", { name: "current", type: "password", autocomplete: "current-password", required: true })),
    field("New password (12 characters or more)", el("input", { name: "new", type: "password", autocomplete: "new-password", minlength: 12, required: true })),
    field("New password again", el("input", { name: "again", type: "password", autocomplete: "new-password", required: true })),
  ], "Change password", async (v) => {
    if (v.new !== v.again) throw new Error("the two new passwords differ");
    await POST("/me/password", { current: v.current, new: v.new });
    closeModal(); ME = await GET("/me"); shell(); route();
    if (!forced) toast("Your password is changed. Other sessions were signed out.");
  }, { noCancel: forced });
  if (forced) {
    $("#top").hidden = true;
    clear($("#main")).append(el("div", { class: "login" }, el("p", { class: "muted" }, "Signed in as ", ME.username, ". ",
      el("button", { class: "link", onclick: async () => { await POST("/logout").catch(() => {}); showLogin(); } }, "Sign out"))));
  }
  modal(forced ? "Set your password" : "Change password", body, [], forced);
}

// ================================================================ STAFF
function boxState(c) {
  if (!c.box) return el("span", { class: "muted" }, el("span", { class: "dot" }), "Not joined");
  if (c.box.online && c.box.agent_state === "waiting_for_agreement") return el("span", { class: "warn" }, el("span", { class: "dot" }), "Waiting for agreement");
  if (c.box.online && c.box.agent_state === "off") return el("span", { class: "warn" }, el("span", { class: "dot" }), "Support off");
  return c.box.online ? el("span", { class: "ok" }, el("span", { class: "dot" }), "Online")
    : el("span", { class: "bad" }, el("span", { class: "dot" }), "Offline");
}

async function viewBoxes(main) {
  const list = el("div", { class: "card" }, el("p", { class: "muted" }, "Loading…"));
  main.append(el("div", { class: "bar" }, el("h1", { class: "grow" }, "Boxes"),
    isAdmin() ? el("button", { class: "primary", onclick: addCustomer }, "Add customer") : null), list);
  const waiting = el("div");
  list.before(waiting);
  joinRequests(waiting);
  const d = await GET("/customers");
  clear(list);
  if (d.netbird_error) list.append(el("p", { class: "bad" }, `NetBird: ${d.netbird_error}`));
  if (!d.customers.length) list.append(el("p", { class: "muted" }, "No customers yet. Add one to get an enrollment code for their box."));
  else list.append(tbl(["Customer", "Box", "Status", "Last seen", "Plan"], d.customers.map((c) => el("tr", { class: "click", onclick: () => (location.hash = `box/${c.id}`) },
    el("td", {}, el("strong", {}, c.name), c.email ? el("div", { class: "note" }, c.email) : null), el("td", {}, c.peer_name), el("td", {}, boxState(c), c.box && c.box.online && c.box.remote_support && c.box.remote_support.update_available
      ? el("div", { class: "note" }, `Remote Support ${c.box.remote_support.version} → ${c.box.remote_support.version_latest}`) : null),
    el("td", { class: "num muted" }, c.box ? (c.box.online ? "now" : ago(c.box.last_seen)) : c.code_issued ? `code issued ${c.code_issued}` : ""),
    el("td", {}, pill(c.sub_status), c.renews ? el("span", { class: "note" }, ` renews ${c.renews}`) : null)))));
  if (d.unmatched_boxes.length) list.append(el("h3", {}, "Boxes in NetBird without a customer"),
    el("ul", { class: "list-tight" }, d.unmatched_boxes.map((b) => el("li", {}, `${b.name} ${b.ip} ${b.online ? "(online)" : ""}`))));
}
// Boxes that asked to join from the add-on: the owner already accepted the agreement there. Approving makes
// the customer and its NetBird key; the box picks up its code by itself within a few seconds.
async function joinRequests(box) {
  let d;
  try { d = await GET("/join-requests"); } catch (e) { return; }
  clear(box);
  if (!d.requests.length) return;
  box.append(el("div", { class: "card" }, el("h3", {}, "Waiting to join"),
    el("p", { class: "note" }, "These boxes asked for support from the Remote Support add-on. Approve only if the customer sees the same check code."),
    tbl(["Name", "Check code", "Home Assistant", "Asked", ""], d.requests.map((r) => el("tr", {},
      el("td", {}, el("strong", {}, r.name), r.contact ? el("div", { class: "note" }, r.contact) : null),
      el("td", {}, el("code", { class: "secret", style: "font-size:1.15em;letter-spacing:.08em" }, r.check_code)),
      el("td", {}, r.ha_name || ""),
      el("td", { class: "num muted" }, ago(r.created)),
      el("td", {}, isAdmin() ? [
        el("button", { class: "primary", onclick: () => approveJoin(r) }, "Approve"), " ",
        el("button", { class: "danger", onclick: () => act(() => POST(`/join-requests/${r.id}/decline`), () => route()) }, "Decline")] : null))))));
}
function approveJoin(r) {
  modal(`Approve ${r.name}`, form([
    el("p", {}, "Check code ", el("code", { class: "secret", style: "font-size:1.3em;letter-spacing:.1em" }, r.check_code),
      " - the customer's Remote Support page must show the same code."),
    el("input", { type: "hidden", name: "check_code", value: r.check_code }),
    field("Customer name", el("input", { name: "name", required: true, value: r.name })),
    field("Box name in NetBird", el("input", { name: "peer_name", value: r.peer_name, pattern: "[a-z0-9][a-z0-9-]{1,40}" })),
    field("E-mail", el("input", { name: "email", type: "email" })),
    field("Phone or other contact", el("input", { name: "contact", value: r.contact || "" })),
  ], "Approve", async (v) => {
    await POST(`/join-requests/${r.id}/approve`, v);
    closeModal(); toast(`${v.name} approved. The box joins by itself within a minute.`); route();
  }), []);
}
function addCustomer() {
  modal("Add customer", form([
    field("Customer name", el("input", { name: "name", required: true })),
    field("E-mail", el("input", { name: "email", type: "email" })),
    field("Box name in NetBird", el("input", { name: "peer_name", placeholder: "made from the name, e.g. ha-smith-family", pattern: "[a-z0-9][a-z0-9-]{1,40}" })),
    field("Phone or other contact", el("input", { name: "contact" })),
    field("Notes", el("textarea", { name: "notes" })),
  ], "Add and create code", async (v) => { const r = await POST("/customers", v); showCode(r); route(); }), []);
}
function showCode(r) {
  secretModal("Enrollment code", "Give this code to the customer. In Home Assistant they install the Remote Support add-on, paste the code in its Configuration tab, start it, and accept the agreement in its panel.",
    r.enrollment_code, `The code works once and expires in ${r.key_days} days. It is not shown again; make a new one if it is lost.`);
}

// ---------------------------------------------------------------- one box
async function viewBox(main, id) {
  const d = await GET("/customers");
  const c = d.customers.find((x) => String(x.id) === id);
  if (!c) { main.append(el("p", {}, "Not found. "), el("a", { href: "#boxes" }, "Back")); return; }
  const agent = (method, p, b) => api(method, `/customers/${c.id}/agent/${p}`, b);
  main.append(el("div", { class: "bar" },
    el("div", { class: "grow" }, el("a", { href: "#boxes", class: "muted" }, "← Boxes"), el("h1", {}, c.name),
      el("div", { class: "muted" }, c.peer_name, " · ", boxState(c), c.box ? ` · ${c.box.ip} · NetBird ${c.box.netbird || "?"}` : "")),
    isAdmin() ? el("button", { onclick: () => act(() => POST(`/customers/${c.id}/code`), showCode) }, "New enrollment code") : null,
    isAdmin() ? el("button", { class: "danger", onclick: () => removeCustomer(c) }, "Remove") : null));

  const online = c.box && c.box.online;
  const offline = () => (b) => {
    clear(b).append(el("div", { class: "card" }, !c.box
      ? el("p", {}, "This box has not joined yet. The customer needs to paste the enrollment code in the add-on and accept the agreement.")
      : el("div", {}, el("p", { class: "bad" }, `Offline since ${ago(c.box.last_seen)}.`), el("p", { class: "note" }, "The add-on is stopped, support is paused, the owner has not accepted an updated agreement yet, or the box has no internet."))));
    return Promise.resolve();
  };
  // Connected, but the owner has not accepted the updated agreement (add-on 0.1.15+): only a reminder is possible.
  const waitingTab = (b) => {
    const ag = c.box.agreement || {};
    clear(b).append(el("div", { class: "card" }, el("h2", { class: "warn" }, "Waiting for the owner to accept the updated agreement"),
      el("p", {}, `The add-on was updated and its agreement changed${ag.accepted ? ` (they accepted version ${ag.accepted}; it is now version ${ag.current})` : ""}. Until the owner accepts it in Home Assistant, support can do nothing on this box.`),
      el("p", { class: "note" }, "The owner opens Settings → Add-ons → Remote Support → Open Web UI, reads the agreement and clicks Accept."),
      can(1) ? el("button", { class: "primary", onclick: () => act(() => agent("POST", "hello/remind"), () => notice("Reminder sent: the owner sees it as a Home Assistant notification.", "ok")) }, "Remind the owner") : null));
    return Promise.resolve();
  };
  const supportOff = (b) => {
    clear(b).append(el("div", { class: "card" }, el("h2", { class: "warn" }, "Support is off on this box"),
      el("p", {}, "The box is connected, but its add-on refuses support: the owner paused support, or an add-on older than 0.1.15 is waiting for the owner to accept an updated agreement.")));
    return Promise.resolve();
  };
  const state = online ? c.box.agent_state : null;
  const tabs = [];
  if (state === "waiting_for_agreement") tabs.push(["Box", waitingTab]);
  else if (state === "off") tabs.push(["Box", supportOff]);
  else if (online) {
    tabs.push(["Overview", tabOverview], ["Updates", tabUpdates], ["Integrations", tabIntegrations]);
    if (can(2)) tabs.push(["Add a device", tabSetup], ["Logs", tabLogs]);
    if (can(1)) tabs.push(["Household", tabHousehold]);
    if (can(1)) tabs.push(["Dashboards", tabDashboards]);
    tabs.push(["Jobs", tabJobs]);
  } else tabs.push(["Box", offline()]);
  tabs.push(["Account", tabAccount]);
  const body = el("div");
  const show = (fn) => { clear(body).append(el("p", { class: "muted" }, "Loading…")); fn(body, agent, c).catch((e) => clear(body).append(el("p", { class: "bad" }, e.message))); };
  const bar = el("div", { class: "tabs" }, tabs.map(([l, fn], i) => el("button", { class: i === 0 ? "on" : "", onclick: (ev) => {
    bar.querySelectorAll("button").forEach((b) => b.classList.remove("on")); ev.target.classList.add("on"); show(fn);
  } }, l)));
  main.append(bar, body);
  show(tabs[0][1]);
}
function removeCustomer(c) {
  modal("Remove customer", el("p", {}, `Remove ${c.name}, their logins, and the box ${c.peer_name} from NetBird? Customers with issued invoices cannot be removed; set their plan to cancelled instead.`),
    [el("button", { onclick: closeModal }, "Cancel"), el("button", { class: "danger", onclick: () => act(() => DEL(`/customers/${c.id}`), () => { closeModal(); location.hash = "boxes"; }) }, "Remove")]);
}
function jobStarted(j) { notice(`${cap(j.action)}: started. Follow it on the Jobs tab.`, "ok"); }
// Small status message, bottom of the screen; no click needed. kind: busy | ok | bad.
let noticeTimer;
function notice(text, kind = "busy") {
  let n = $("#notice");
  if (!n) { n = el("div", { id: "notice", role: "status", "aria-live": "polite" }); document.body.append(n); }
  clearTimeout(noticeTimer);
  NOTICE_N++;
  n.className = `notice ${kind}`;
  clear(n).append(kind === "busy" ? el("span", { class: "spin" }) : el("span", { class: "dot" }), el("span", {}, text));
  n.hidden = false;
  if (kind !== "busy") noticeTimer = setTimeout(() => { n.hidden = true; }, 8000);
}
const cap = (t) => t ? t[0].toUpperCase() + t.slice(1) : t;
// Jobs started from this page, by job id -> the item they belong to (works even when the box does not send a target).
const STARTED = new Map();
const ANNOUNCED = new Set();
// Say once how a job ended (it can end before the page ever sees it running).
function announce(j, gone) {
  if (ANNOUNCED.has(j.id)) return;
  ANNOUNCED.add(j.id);
  if (gone) notice(`${cap(j.action)}: the box restarted; check the new version`, "ok");
  else if (j.state === "done") notice(`${cap(j.action)}: done`, "ok");
  else notice(`${cap(j.action)}: failed${j.error ? ` (${j.error})` : ""}`, "bad");
}
function noticeIdle() { const n = $("#notice"); if (n && n.classList.contains("busy")) n.hidden = true; }

// target: the item the job belongs to, so its progress shows under that item.
function confirmJob(title, text, run, after, target) {
  const go = el("button", { class: "primary" }, "Start");
  go.onclick = () => { go.disabled = true; go.textContent = "Starting…"; act(run, async (j) => {
    closeModal();
    if (j && j.id) { if (target) STARTED.set(j.id, target); notice(`${cap(j.action || title)}: started`); }
    if (after) await after(); else jobStarted(j);
  }).finally(() => { go.disabled = false; go.textContent = "Start"; }); };
  modal(title, el("p", {}, text), [el("button", { onclick: closeModal }, "Cancel"), go]);
}

// Live progress under the item a job works on. Job targets: core, os, supervisor, backup, addon:<slug>,
// entity:<update.x>. Polls the box while a job runs; when one ends, the tab re-renders (new versions, result line).
function jobTracker(body, agent, jobs, rerender) {
  const gen = body.dataset.gen = String(Number(body.dataset.gen || 0) + 1);
  const slots = [];
  let lost = false;
  const targetOf = (j) => j.target || STARTED.get(j.id);
  const latest = (t) => jobs.find((j) => targetOf(j) === t);
  const fresh = (j) => j && (j.state === "running" || Date.now() - Date.parse(j.finished || j.started) < 15 * 60e3);
  const elapsed = (t) => { const m = Math.max(0, Math.round((Date.now() - Date.parse(t)) / 60e3)); return m < 1 ? "just started" : `${m} min`; };
  function paint() {
    for (const [t, n] of slots) {
      if (!n.isConnected) continue;
      const j = latest(t);
      n.hidden = !fresh(j);
      if (n.hidden) continue;
      if (j.state === "running") {
        const pct = typeof j.progress === "number" ? Math.max(0, Math.min(100, j.progress)) : null;
        const fill = el("span");
        if (pct !== null) fill.style.width = `${pct}%`;
        clear(n).append(
          el("div", { class: "jobline" }, el("span", { class: "spin" }),
            el("span", {}, lost ? "The box is not answering (it may be restarting). Waiting…" : j.step || "Working…"),
            pct !== null ? el("strong", { class: "num" }, `${Math.round(pct)}%`) : null,
            el("span", { class: "muted" }, elapsed(j.started))),
          el("div", { class: "meter" + (pct === null ? " busy" : "") }, fill));
      } else {
        clear(n).append(el("div", { class: "jobline " + (j.state === "done" ? "ok" : "bad") },
          j.state === "done" ? `Done at ${j.finished.slice(11, 16)}` : `Failed: ${j.error || "unknown error"}`));
      }
    }
  }
  function status() {
    const run = jobs.find((j) => j.state === "running");
    if (!run) return;
    if (lost) return notice(`${cap(run.action)}: the box is restarting, waiting…`);
    const pct = typeof run.progress === "number" ? ` ${Math.round(run.progress)}%` : "";
    notice(`${cap(run.action)}: ${run.step ? run.step.toLowerCase() : "working"}…${pct}`);
  }
  async function tick() {
    if (!body.isConnected || body.dataset.gen !== gen) return;
    const before = jobs.filter((j) => j.state === "running");
    try { jobs = await agent("GET", "jobs"); lost = false; } catch { lost = true; }
    if (body.dataset.gen !== gen) return;
    const ended = lost ? [] : before.filter((b) => !jobs.some((j) => j.id === b.id && j.state === "running"));
    if (ended.length) {
      const j = jobs.find((x) => x.id === ended[0].id);
      announce(j || ended[0], !j);
      return rerender();
    }
    status();
    paint();
    if (lost || jobs.some((j) => j.state === "running")) setTimeout(tick, 2500);
  }
  return {
    slot(t) { const n = el("div", { class: "jobprog", hidden: true }); slots.push([t, n]); return n; },
    busy: (t) => latest(t)?.state === "running",
    paint,
    watch() {
      paint();
      if (jobs.some((j) => j.state === "running")) { status(); setTimeout(tick, 2000); return; }
      const quick = jobs.find((j) => STARTED.has(j.id) && !ANNOUNCED.has(j.id));
      if (quick) announce(quick); else noticeIdle();
    },
  };
}
const ver = (x) => x ? `${x.version || "?"}${x.update_available ? ` → ${x.version_latest}` : ""}` : "?";

// Remote Support itself (add-on 0.8.0+ reports it): installs a waiting version now, when the owner allows it.
// The add-on restarts during its update, so there is no job to follow: the box drops off for a few minutes.
function selfUpdate(rs, agent, after) {
  if (!rs || !rs.update_available) return null;
  if (!rs.allowed) return el("span", { class: "note" }, "the owner updates this one");
  if (!can(1)) return el("span", { class: "warn" }, "Update waiting");
  return el("button", { class: "primary small", onclick: () => confirmJob("Update Remote Support",
    `Install Remote Support ${rs.version_latest} on this box now? The add-on restarts: the box is off the portal for a few minutes, then back on the new version.`,
    () => agent("POST", "update/self"), () => { notice(`Remote Support is updating to ${rs.version_latest}. Reload this page in a few minutes.`, "ok"); return after && after(); }) }, "Update now");
}

async function tabOverview(body, agent) {
  const [s, backups, jobs] = await Promise.all([agent("GET", "status"), agent("GET", "backups").catch(() => []), agent("GET", "jobs").catch(() => [])]);
  const up = s.permissions.updates && can(1);
  const again = () => tabOverview(body, agent);
  // A box still on an older NetBird server name: one click moves it (it goes back on its own if that fails).
  const host = (u) => { try { return new URL(u).hostname; } catch { return ""; } };
  const moveBox = isAdmin() && ME.nb_management && s.management_url && host(s.management_url) !== host(ME.nb_management)
    ? el("div", { class: "card" }, el("p", { class: "warn" }, `This box uses the NetBird server name ${host(s.management_url)}; the current one is ${host(ME.nb_management)}.`),
        el("button", { class: "primary", onclick: () => confirmJob("Move the private link",
          `Move this box to ${host(ME.nb_management)}? It reconnects in about a minute. If it cannot reach the new name within 3 minutes, it goes back on its own.`,
          () => agent("POST", "link/server", { management_url: ME.nb_management }), () => notice("The box is switching; reload in a minute.", "ok")) }, "Move to the current server"))
    : null;
  const T = jobTracker(body, agent, jobs, again);
  const card = (label, x, target, what) => el("div", { class: "card stat" }, el("div", { class: "label" }, label),
    el("div", { class: "value" }, ver(x)), x && x.error ? el("div", { class: "bad" }, x.error) : null,
    T.busy(target) ? null : x && x.update_available ? (up ? el("button", { class: "primary small", onclick: () => confirmJob(`Update ${what}`,
      `Update ${what} to ${x.version_latest}?${target === "core" ? " A backup is taken first." : ""} Home Assistant is unavailable for a few minutes.`,
      () => agent("POST", `update/${target}`, { backup: true }), again, target) }, "Update") : el("span", { class: "warn" }, "Update waiting"))
      : x && !x.error ? el("span", { class: "ok" }, "Up to date") : null, T.slot(target));
  const gb = (b) => b ? `${Math.round(b * 10) / 10} GB` : "?";
  const res = s.resolution || {};
  clear(body).append(moveBox,
    el("div", { class: "grid" }, card("Home Assistant Core", s.core, "core", "Core"), card("Home Assistant OS", s.os, "os", "the OS"),
      card("Supervisor", s.supervisor, "supervisor", "Supervisor"),
      el("div", { class: "card stat" }, el("div", { class: "label" }, "Remote Support"), el("div", { class: "value" }, s.remote_support ? ver(s.remote_support) : s.agent),
        s.remote_support ? el("div", { class: "muted" }, s.remote_support.auto_update ? "Updates itself automatically" : "Automatic updates off") : el("div", { class: "muted" }, "Older add-on: the owner updates it"),
        selfUpdate(s.remote_support, agent, null) || (s.remote_support ? el("span", { class: "ok" }, "Up to date") : null)),
      el("div", { class: "card stat" }, el("div", { class: "label" }, "Box"), el("div", { class: "value" }, s.os?.board || s.machine || "?"),
        el("div", { class: "muted" }, `Disk ${gb(s.host?.disk_used)} of ${gb(s.host?.disk_total)} used`),
        s.load && s.load.cpu_percent !== undefined ? el("div", { class: "muted" }, `CPU ${Math.round(s.load.cpu_percent)}% (${s.load.cores} cores, load ${s.load.load[0]})`) : null,
        s.load && s.load.mem_total ? el("div", { class: "muted" }, `RAM ${gb(s.load.mem_used / 1e9)} of ${gb(s.load.mem_total / 1e9)} used`) : null, el("div", { class: "muted" }, s.host?.operating_system || ""))),
    el("div", { class: "card" }, el("h2", {}, "Health"),
      (res.unsupported || []).length || (res.unhealthy || []).length || (res.issues || []).length ? el("div", {},
        (res.unhealthy || []).length ? el("p", { class: "bad" }, "Unhealthy: ", res.unhealthy.join(", ")) : null,
        (res.unsupported || []).length ? el("p", { class: "warn" }, "Unsupported: ", res.unsupported.join(", ")) : null,
        (res.issues || []).map((i) => el("div", {}, `Issue: ${i.type} (${i.context}${i.reference ? " " + i.reference : ""}) `,
          can(1) && i.uuid ? el("button", { class: "small", title: "Remove this note, for example once the problem was fixed", onclick: () => act(() => agent("POST", `resolution/issue/${i.uuid}/dismiss`), () => { notice("Issue dismissed", "ok"); return again(); }) }, "Dismiss") : null)),
        (res.suggestions || []).map((g) => el("div", {}, `Suggested fix: ${g.type} ${g.reference || ""} `,
          s.permissions.updates && can(2) ? el("button", { class: "small", onclick: () => confirmJob("Apply fix", `Apply ${g.type}?`, () => agent("POST", `resolution/${g.uuid}`), again, "health") }, "Apply") : null))) :
        el("p", { class: "ok" }, "No reported problems."),
      el("div", { class: "actions" },
        can(1) ? el("button", { onclick: (ev) => { const b = ev.currentTarget; b.disabled = true; b.textContent = "Checking…";
          act(() => agent("POST", "resolution/check"), (r) => { const n = (r.issues || []).length + (r.unhealthy || []).length + (r.unsupported || []).length;
            notice(n ? `Checks done: ${n} still reported.` : "Checks done: no problems reported.", n ? "bad" : "ok"); return again(); })
            .finally(() => { b.disabled = false; b.textContent = "Run checks again"; }); } }, "Run checks again") : null,
        can(1) ? el("button", { onclick: () => act(() => agent("POST", "core/check"), () => toast("The configuration is valid.")) }, "Check configuration") : null,
        s.permissions.restart && can(2) ? el("button", { onclick: () => confirmJob("Restart Home Assistant", "Restart Home Assistant Core now? It takes a minute or two.", () => agent("POST", "core/restart"), again, "health") }, "Restart Home Assistant") : null,
        s.permissions.restart && can(2) ? el("button", { class: "danger", onclick: () => confirmJob("Reboot", "Reboot the whole box now? It is offline for a few minutes.", () => agent("POST", "host/reboot"), again, "health") }, "Reboot box") : null),
      T.slot("health")),
    el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, "Backups"),
      up && !T.busy("backup") ? el("button", { onclick: () => confirmJob("Full backup", "Take a full backup now? It stays on the box.", () => agent("POST", "backups"), again, "backup") }, "Take backup") : null),
      T.slot("backup"),
      backups.length ? tbl([], backups.slice(0, 8).map((b) => el("tr", {}, el("td", {}, b.name), el("td", { class: "num muted" }, (b.date || "").slice(0, 16).replace("T", " ")),
        el("td", { class: "num muted" }, `${b.size} MB`), el("td", { class: "muted" }, b.type)))) : el("p", { class: "muted" }, "No backups.")),
    el("div", { class: "card" }, el("h2", {}, "What the owner allows"),
      el("div", { class: "chips" }, Object.entries(s.permissions).map(([k, v]) => el("span", { class: v ? "ok" : "muted" }, `${k.replace("_", " ")}: ${v ? "yes" : "no"}`))),
      el("p", { class: "note" }, "Never touched: ", s.blocked_integrations.join(", "), ". Your role: ", ME.role_name, ".")));
  T.watch();
}

async function tabUpdates(body, agent, c, which) {
  const [u, jobs, st] = await Promise.all([agent("GET", "updates"), agent("GET", "jobs").catch(() => []), agent("GET", "status").catch(() => null)]);
  // Marketplace (community, formerly HACS) items need the owner's "Allow Marketplace updates" option (agent 0.1.7+).
  const mpAllowed = !!(st && st.permissions && st.permissions.marketplace);
  const isMp = (e) => ["marketplace", "hacs"].includes(e.platform);
  const again = () => tabUpdates(body, agent, c, which);
  const T = jobTracker(body, agent, jobs, again);
  const sys = u.system || (st ? { core: st.core, os: st.os, supervisor: st.supervisor } : {});
  const kindOf = (e) => e.kind || (/^update\.(home_assistant_|hassos_)/.test(e.entity_id) ? null : /firmware/i.test(`${e.title} ${e.entity_id}`) ? "firmware" : "other");
  const ents = u.entities.map((e) => ({ ...e, kind: kindOf(e) })).filter((e) => e.kind);
  const fw = ents.filter((e) => e.kind === "firmware"), mp = ents.filter((e) => e.kind === "other" && isMp(e)),
    other = ents.filter((e) => e.kind === "other" && !isMp(e));
  const up = can(1);
  const waiting = (xs) => xs.filter((x) => x.update_available).length;
  const sysList = [["Home Assistant Core", sys.core, "core", "Core"], ["Home Assistant OS", sys.os, "os", "the OS"], ["Supervisor", sys.supervisor, "supervisor", "Supervisor"]];
  const counts = { system: sysList.filter(([, x]) => x && x.update_available).length, apps: waiting(u.addons), firmware: waiting(fw), marketplace: waiting(mp), other: waiting(other) };

  const views = {
    system: () => el("div", { class: "card" }, el("h2", {}, "System"), tbl(["Component", "Installed", "Latest", ""], sysList.map(([label, x, target, what]) => el("tr", {},
      el("td", {}, el("strong", {}, label), target === "os" && x?.board ? el("div", { class: "note" }, x.board) : null, T.slot(target)),
      el("td", { class: "num" }, x?.version || "?"), el("td", { class: "num" + (x?.update_available ? " warn" : "") }, x?.version_latest || ""),
      el("td", {}, T.busy(target) ? null : x?.update_available ? (up ? el("button", { class: "small primary", onclick: () => confirmJob(`Update ${what}`,
        `Update ${what} to ${x.version_latest}?${target === "core" ? " A backup is taken first." : ""} Home Assistant is unavailable for a few minutes.`,
        () => agent("POST", `update/${target}`, { backup: true }), again, target) }, "Update") : el("span", { class: "warn" }, "waiting")) : el("span", { class: "ok" }, "Up to date"))))),
      el("p", { class: "note" }, "Update in this order when several are waiting: Supervisor, then OS, then Core.")),
    apps: () => el("div", {}, el("div", { class: "card" }, el("h2", {}, "Apps (add-ons)"), u.addons.length ? tbl(["App", "Installed", "Latest", "State", "", ""], u.addons.map((a) => el("tr", {},
      el("td", {}, el("strong", {}, a.name), el("div", { class: "note" }, a.slug), T.slot(`addon:${a.slug}`)), el("td", { class: "num" }, a.version),
      el("td", { class: "num" + (a.update_available ? " warn" : "") }, a.update_available ? a.version_latest : ""), el("td", { class: "muted" }, a.state),
      el("td", {}, T.busy(`addon:${a.slug}`) ? null : a.update_available && up && !a.slug.endsWith("remote_support") ? el("button", { class: "small primary", onclick: () => confirmJob(`Update ${a.name}`, `Update ${a.name} to ${a.version_latest}? A backup of the app is taken first.`, () => agent("POST", `update/addon/${a.slug}`, { backup: true }), again, `addon:${a.slug}`) }, "Update")
        : a.update_available && a.slug.endsWith("remote_support") ? (st && st.remote_support ? selfUpdate(st.remote_support, agent, null) : el("span", { class: "note" }, "the owner updates this one")) : null),
      el("td", {}, isAdmin() && !a.slug.endsWith("remote_support") && !T.busy(`addon:${a.slug}`) ? el("button", { class: "small danger", onclick: () => removeApp(a) }, "Remove") : null)))) : el("p", { class: "muted" }, "No apps installed.")), reposCard()),
    firmware: () => entityCard("Device firmware", fw, "No devices report firmware updates. ESPHome, Zigbee (ZHA / Zigbee2MQTT), Shelly, Matter and others show up here when they do."),
    marketplace: () => entityCard("Marketplace (community)", mp, "No Marketplace items.",
      mpAllowed ? null : el("p", { class: "note warn" }, "Marketplace updates are not available on this box yet: it needs Remote Support 0.1.9 or later, with the updated agreement accepted, and the owner may have turned off “Allow Marketplace updates”.")),
    other: () => entityCard("Other software", other, "Nothing else."),
  };
  // Admins only (the portal refuses others too). The box backs the app up first; the backup stays on the box.
  function removeApp(a) {
    const wipe = el("input", { type: "checkbox" });
    confirmJob(`Remove ${a.name}`, [`Remove ${a.name} from this box? A backup of the app is taken first and stays on the box. Devices and automations that rely on it stop working.`,
      el("label", { class: "check" }, wipe, " Also delete its settings")],
      () => agent("POST", `addons/${a.slug}/uninstall`, { remove_config: wipe.checked }), again, `addon:${a.slug}`);
  }
  // Add-on repositories (stores). Admins remove the ones no installed app comes from.
  function reposCard() {
    const card = el("div", { class: "card" }, el("h2", {}, "Add-on repositories"), el("p", { class: "muted" }, "Loading…"));
    agent("GET", "store/repositories").then((repos) => {
      clear(card).append(el("h2", {}, "Add-on repositories"), tbl(["Repository", "Apps installed from it", ""], repos.map((r) => el("tr", {},
        el("td", {}, el("strong", {}, r.name || r.slug), el("div", { class: "note" }, r.source || r.slug)),
        el("td", { class: "muted" }, r.installed.length ? r.installed.join(", ") : "none"),
        el("td", {}, r.ours ? el("span", { class: "note" }, "Remote Support") : isAdmin() && !r.installed.length && r.source && /^https?:/.test(r.source)
          ? el("button", { class: "small danger", onclick: () => confirmJob(`Remove ${r.name || r.slug}`, `Remove the repository ${r.source} from this box? No installed app comes from it.`,
              () => agent("POST", `store/repositories/${r.slug}/remove`), () => { notice("Repository removed", "ok"); return again(); }) }, "Remove") : null)))),
        el("p", { class: "note" }, "A repository can be removed once no installed app comes from it. Built-in ones stay."));
    }).catch(() => card.remove());
    return card;
  }
  function entityCard(title, list, empty, banner) {
    // Pending first, then up to date, then the ones with no update source (e.g. Zigbee devices without an OTA image).
    const rank = (e) => (e.update_available ? 0 : e.latest ? 1 : 2);
    const rows = [...list].sort((a, b) => rank(a) - rank(b) || (a.title || a.entity_id).localeCompare(b.title || b.entity_id));
    const state = (e) => T.busy(`entity:${e.entity_id}`) ? null : e.in_progress ? el("span", { class: "muted" }, "installing…")
      : e.update_available && isMp(e) && !mpAllowed ? el("span", { class: "muted", title: "Needs the owner's “Allow Marketplace updates” option" }, "owner must allow")
      : e.update_available ? (up ? el("button", { class: "small primary", onclick: () => confirmJob(`Install ${e.title || e.entity_id}`, `Install ${e.latest}?${e.kind === "firmware" ? " The device restarts while it updates." : ""}`, () => agent("POST", `update/entity/${e.entity_id}`), again, `entity:${e.entity_id}`) }, "Install") : el("span", { class: "warn" }, "waiting"))
      : e.latest ? el("span", { class: "ok" }, "Up to date")
      : el("span", { class: "muted", title: "The integration has no newer firmware to offer for this device." }, "No update offered");
    const none = rows.filter((e) => !e.update_available && !e.latest).length;
    return el("div", { class: "card" }, el("h2", {}, title), banner || null, rows.length ? tbl(["Item", "Installed", "Latest", "", ""], rows.map((e) => el("tr", {},
      el("td", {}, el("strong", {}, e.title || e.entity_id), el("div", { class: "note" }, e.platform ? `${e.platform} · ` : "", e.entity_id), T.slot(`entity:${e.entity_id}`)),
      el("td", { class: "num" }, e.installed || ""), el("td", { class: "num" + (e.update_available ? " warn" : "") }, e.latest || "—"),
      el("td", {}, state(e)),
      el("td", {}, e.release_url ? el("a", { href: e.release_url, target: "_blank", rel: "noopener noreferrer", class: "note" }, "release notes") : null)))) : el("p", { class: "muted" }, empty),
      none ? el("p", { class: "note" }, "“No update offered”: the integration has no newer firmware for that device. Zigbee (ZHA) only offers one when the maker publishes an OTA image for it.") : null);
  }
  const names = [["system", "System"], ["apps", "Apps"], ["firmware", "Firmware"]];
  if (mp.length) names.push(["marketplace", "Marketplace"]);
  if (other.length) names.push(["other", "Other"]);
  which = which && views[which] ? which : (names.find(([k]) => counts[k]) || names[0])[0];
  const pane = el("div");
  const sub = el("div", { class: "subtabs" }, names.map(([k, l]) => el("button", { class: k === which ? "on" : "", onclick: (ev) => {
    which = k; sub.querySelectorAll("button").forEach((b) => b.classList.remove("on")); ev.currentTarget.classList.add("on"); clear(pane).append(views[k]()); T.paint();
  } }, l, counts[k] ? el("span", { class: "count" }, counts[k]) : null)));
  pane.append(views[which]());
  clear(body).append(el("div", { class: "bar" }, sub, el("div", { class: "grow" }),
    up ? el("button", { onclick: () => act(() => agent("POST", "updates/refresh"), again) }, "Check for updates") : null), pane);
  T.watch();
}

async function tabIntegrations(body, agent) {
  const [ints, flows] = await Promise.all([agent("GET", "integrations"), agent("GET", "flows")]);
  const again = () => tabIntegrations(body, agent);
  const offCount = (i) => i.blocked ? (i.health.unavailable_count || 0) : (i.health.unavailable || []).length + (i.health.hidden_unavailable || 0);
  // Only real problems count: failing setups. Leftovers (not loaded, no entities) and devices that are just off are listed apart.
  const FAILING = ["setup_error", "setup_retry", "migration_error", "failed_unload", "setup_in_progress"];
  const failing = ints.filter((i) => FAILING.includes(i.state));
  const unused = ints.filter((i) => i.state === "not_loaded" && !i.health.entities);
  const offline = ints.filter((i) => i.state === "loaded" && offCount(i));
  const removable = (i) => isAdmin() && !i.blocked;
  const remove = (list) => {
    const names = list.map((i) => `${i.title} (${i.domain})`);
    confirmJob(list.length === 1 ? `Remove ${list[0].title}` : `Remove ${list.length} integrations`,
      [`Remove from this box: ${names.join(", ")}? A backup of the Home Assistant configuration is taken first and stays on the box.`],
      () => agent("POST", "integrations/remove", { entry_ids: list.map((i) => i.entry_id) }), again, "integrations");
  };
  const unusedOk = unused.filter(removable);
  const summary = [`${ints.length} integrations`, failing.length ? `${failing.length} failing` : null, unused.length ? `${unused.length} unused` : null,
    offline.length ? `${offline.length} with devices off or offline` : null].filter(Boolean).join(" · ");
  const T = jobTracker(body, agent, await agent("GET", "jobs").catch(() => []), again);
  const stateCell = (i) => el("td", { class: i.state === "loaded" ? "ok" : FAILING.includes(i.state) ? "bad" : "muted" },
    i.state === "not_loaded" ? (i.disabled_by ? "disabled" : "not loaded") : i.state.replace(/_/g, " "), i.reason ? el("div", { class: "note" }, i.reason) : null);
  clear(body).append(
    flows.length ? el("div", { class: "card" }, el("h2", {}, "Discovered, waiting for setup"), tbl([], flows.map((f) => el("tr", {},
      el("td", {}, el("strong", {}, f.name || f.handler)), el("td", { class: "muted" }, `${f.handler} · found by ${f.source}`),
      el("td", {}, can(2) ? el("button", { class: "small primary", onclick: () => runFlow(agent, f.flow_id, null) }, "Set up") : null))))) : null,
    el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, summary),
        unusedOk.length ? el("button", { class: "danger", onclick: () => remove(unusedOk) }, `Remove unused (${unusedOk.length})`) : null),
      T.slot("integrations"),
      tbl(["Integration", "State", "Entities", "Offline", ""], ints.map((i) => {
        const off = i.health.unavailable || [];
        const n = offCount(i);
        return el("tr", {}, el("td", {}, el("strong", {}, i.title), el("div", { class: "note" }, i.domain, i.blocked ? " · blocked" : "")),
          stateCell(i),
          el("td", { class: "num" }, i.health.entities),
          el("td", { class: n ? "warn" : "muted" }, n || "", off.length ? el("details", {}, el("summary", {}, "show"), el("ul", { class: "list-tight" }, off.map((x) => el("li", {}, x)))) : null),
          el("td", {}, el("div", { class: "row-actions" },
            i.blocked || !can(2) || i.state === "not_loaded" ? null : el("button", { class: "small", onclick: () => act(() => agent("POST", `integrations/${i.entry_id}/reload`), () => notice(`${i.title} reloaded`, "ok")) }, "Reload"),
            removable(i) ? el("button", { class: "small danger", onclick: () => remove([i]) }, "Remove") : null)));
      })),
      el("p", { class: "note" }, "Failing: set up but cannot connect. Unused: not loaded and no entities (old pairings, disabled entries). Devices off or offline are often just switched off, so they are not counted as problems. Camera and alarm integrations are blocked for support.")));
  T.watch();
}

function tabSetup(body, agent) {
  const inp = el("input", { placeholder: "integration domain, e.g. esphome, zha, mqtt, shelly, hue", required: true, pattern: "[a-z0-9_]+" });
  const f = el("form", { onsubmit: (ev) => { ev.preventDefault(); runFlow(agent, null, inp.value.trim().toLowerCase()); } },
    field("Integration to add", inp), el("button", { class: "primary", type: "submit" }, "Start setup"));
  clear(body).append(el("div", { class: "card" }, el("h2", {}, "Add a device or integration"), f,
    el("p", { class: "note" }, "This runs the same setup steps as Settings → Devices & services → Add integration. Devices that Home Assistant found on its own are listed on the Integrations tab.")));
  return Promise.resolve();
}

// Config flow runner: renders HA's data_schema generically.
async function runFlow(agent, flowId, handler) {
  let step;
  try { step = flowId ? await agent("GET", `flows/${flowId}`) : await agent("POST", "flows", { handler }); }
  catch (e) { return modal("Setup", el("p", { class: "bad" }, e.message)); }
  showStep(agent, step);
}
function schemaInput(s) {
  const sel = s.selector || {};
  const key = Object.keys(sel)[0];
  const conf = (key && sel[key]) || {};
  const def = s.default ?? s.description?.suggested_value;
  const req = s.required ? true : undefined;
  const opts = (raw) => (raw || []).map((o) => Array.isArray(o) ? { value: o[0], label: o[1] } : typeof o === "object" ? o : { value: o, label: o });
  if (s.type === "boolean" || key === "boolean") return el("input", { type: "checkbox", name: s.name, checked: def ? true : undefined, "data-kind": "bool" });
  if (s.type === "select" || key === "select") {
    const list = opts(s.type === "select" ? s.options : conf.options);
    if (conf.multiple) return el("select", { name: s.name, multiple: true, "data-kind": "multi" }, list.map((o) => el("option", { value: o.value, selected: (def || []).includes(o.value) || undefined }, o.label)));
    return el("select", { name: s.name, required: req }, req ? null : el("option", { value: "" }, ""), list.map((o) => el("option", { value: o.value, selected: o.value === def || undefined }, o.label)));
  }
  if (s.type === "integer" || s.type === "float" || key === "number")
    return el("input", { type: "number", name: s.name, value: def ?? "", required: req, step: s.type === "integer" ? "1" : (conf.step ?? "any"), min: conf.min, max: conf.max, "data-kind": "num" });
  if (s.type === "constant") return el("input", { name: s.name, value: s.value ?? def ?? "", disabled: true });
  const type = conf.type === "password" || /pass|secret|key|token/i.test(s.name) ? "password" : conf.type === "email" ? "email" : "text";
  if (conf.multiline) return el("textarea", { name: s.name, required: req, value: def ?? "" });
  return el("input", { type, name: s.name, value: def ?? "", required: req, autocomplete: "off" });
}
function readForm(f, schema) {
  const out = {};
  for (const s of schema) {
    const n = f.elements[s.name];
    if (!n || n.disabled) continue;
    const kind = n.dataset?.kind;
    if (kind === "bool") out[s.name] = n.checked;
    else if (kind === "multi") out[s.name] = [...n.selectedOptions].map((o) => o.value);
    else if (n.value === "" && !s.required) continue;
    else if (kind === "num") out[s.name] = s.type === "integer" ? parseInt(n.value, 10) : parseFloat(n.value);
    else out[s.name] = n.value;
  }
  return out;
}
function showStep(agent, step) {
  const title = `Set up ${step.handler || ""}`;
  const abort = el("button", { onclick: () => { if (step.flow_id && step.type !== "create_entry" && step.type !== "abort") agent("DELETE", `flows/${step.flow_id}`).catch(() => {}); closeModal(); } }, "Cancel");
  const ph = step.description_placeholders || {};
  const desc = Object.keys(ph).length ? el("p", { class: "note" }, Object.entries(ph).map(([k, v]) => `${k}: ${v}`).join(" · ")) : null;
  const next = async (data) => {
    try { showStep(agent, await agent("POST", `flows/${step.flow_id}`, data)); }
    catch (e) { modal(title, el("p", { class: "bad" }, e.message)); }
  };
  if (step.type === "create_entry") return modal("Added", el("p", { class: "ok" }, `${step.title || step.handler} was added.`));
  if (step.type === "abort") return modal(title, el("p", {}, `Stopped: ${step.reason}`));
  if (step.type === "menu") {
    const opts = Array.isArray(step.menu_options) ? step.menu_options.map((o) => [o, o]) : Object.entries(step.menu_options || {});
    return modal(title, el("div", {}, desc, opts.map(([k, l]) => el("div", {}, el("button", { class: "link", onclick: () => next({ next_step_id: k }) }, l)))), [abort]);
  }
  if (step.type === "progress" || step.type === "external") {
    modal(title, el("p", {}, step.type === "external" ? "This step needs the owner to sign in somewhere else. Ask them to finish it in Home Assistant." : `Working: ${step.progress_action || step.step_id}…`), [abort]);
    if (step.type === "progress") setTimeout(async () => { if (!$("#modal").hidden) showStep(agent, await agent("GET", `flows/${step.flow_id}`).catch(() => step)); }, 3000);
    return;
  }
  const schema = step.data_schema || [];
  const errs = step.errors || {};
  const f = el("form", { onsubmit: (ev) => { ev.preventDefault(); next(readForm(f, schema)); } },
    desc, errs.base ? el("p", { class: "bad" }, errs.base) : null,
    schema.map((s) => {
      const input = schemaInput(s);
      if (input.type === "checkbox") return el("label", { class: "inline" }, input, el("span", {}, s.name));
      return el("label", {}, el("span", {}, s.name + (s.required ? " *" : "")), input, errs[s.name] ? el("div", { class: "bad" }, errs[s.name]) : null);
    }),
    el("div", { class: "actions" }, abort, el("button", { class: "primary", type: "submit" }, step.last_step === false ? "Next" : "Submit")));
  modal(`${title} - ${step.step_id}`, f, []);
}

async function tabLogs(body, agent) {
  const src = el("select", {}, [["core", "Home Assistant Core"], ["supervisor", "Supervisor"], ["host", "Host / OS"]].map(([v, l]) => el("option", { value: v }, l)));
  const addon = el("input", { placeholder: "or add-on slug, e.g. core_mosquitto" });
  const lines = el("select", {}, [200, 500, 1000, 2000].map((n) => el("option", { value: n }, `${n} lines`)));
  const out = el("pre", { class: "log" }, "");
  const load = async () => {
    out.textContent = "Loading…";
    const s = addon.value.trim() ? `addon:${addon.value.trim()}` : src.value;
    try { out.textContent = await agent("GET", `logs/${encodeURIComponent(s)}?lines=${lines.value}`) || "(empty)"; out.scrollTop = out.scrollHeight; }
    catch (e) { out.textContent = e.message; }
  };
  clear(body).append(el("div", { class: "bar" }, el("div", { class: "grow" }, src), addon, lines, el("button", { class: "primary", onclick: load }, "Show")), out,
    el("p", { class: "note" }, "Passwords, tokens and e-mail addresses are masked on the box before the log is sent."));
  await load();
}

async function tabJobs(body, agent) {
  const jobs = await agent("GET", "jobs");
  clear(body).append(el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, "Jobs on this box"), el("button", { onclick: () => tabJobs(body, agent) }, "Refresh")),
    jobs.length ? tbl(["Started", "Action", "State", "Detail"], jobs.map((j) => el("tr", {}, el("td", { class: "num muted" }, j.started.slice(0, 16).replace("T", " ")), el("td", {}, j.action),
      el("td", { class: j.state === "done" ? "ok" : j.state === "failed" ? "bad" : "warn" }, j.state), el("td", { class: "muted" }, j.error || (j.state === "running" ? [j.step, typeof j.progress === "number" ? `${Math.round(j.progress)}%` : null].filter(Boolean).join(" · ") : j.finished?.slice(11, 16)) || "")))) :
      el("p", { class: "muted" }, "No jobs since the add-on last started.")));
  if (jobs.some((j) => j.state === "running")) setTimeout(() => { if (body.isConnected) tabJobs(body, agent).catch(() => {}); }, 5000);
}

// ---------------------------------------------------------------- dashboards tab (add-on 0.5.0+): the same editor as the owner's panel
// Names, types and rooms only: the box never sends states or readings.
async function tabDashboards(body, agent) {
  const box = el("div");
  clear(body).append(el("div", { class: "card" }, el("h2", {}, "Family dashboards"),
    el("p", { class: "muted" }, "Simple Home Assistant dashboards in English and French: a home page, a page per kind of device and one per floor. "
      + "The owner edits the same list on the box's Dashboards page. Publishing changes only dashboards Remote Support made, and the owner gets a notification.")), box);
  const wrap = (fn) => async (...a) => {
    try { return await fn(...a); }
    catch (e) {
      const m = e.message || "";
      throw new Error(m.includes("(404)") ? "This box's add-on is older than 0.5.0. The owner updates Remote Support in Home Assistant first."
        : m.includes("(403)") ? `Not available on this box: ${m.replace(/^.*?\(403\):\s*/, "")}.` : m);
    }
  };
  window.DashEditor.mount(box, {
    get: wrap(() => agent("GET", "dashboards")),
    save: wrap((spec) => agent("POST", "dashboards", { spec })),
    preview: wrap((spec) => agent("POST", "dashboards/preview", { spec })),
    publish: wrap((spec) => agent("POST", "dashboards/publish", { spec })),
  });
}

// ---------------------------------------------------------------- household tab (the family's own sign-ins, add-on 0.3.0+)
// Names and settings only: the box never sends device states or what anyone did.
async function tabHousehold(body, agent) {
  let H;
  try { H = await agent("GET", "household"); }
  catch (e) {
    const m = e.message || "";
    clear(body).append(el("div", { class: "card" }, el("h2", {}, "Household"), el("p", { class: "muted" },
      m.includes("(404)") ? "This box's add-on is older than 0.3.0. The owner updates Remote Support in Home Assistant first."
        : m.includes("(403)") ? `Not available on this box: ${m.replace(/^.*?\(403\):\s*/, "")}.` : m)));
    return;
  }
  const again = () => tabHousehold(body, agent);
  const areaName = Object.fromEntries(H.areas.map((a) => [a.id, a.name]));
  const rooms = (p) => p.areas.includes("*") ? "Every room" : p.areas.map((a) => areaName[a] || a).join(", ") || "none";
  const status = (p) => p.disabled ? pill("cancelled", "off") : !p.active ? pill("paused", "access ended") : p.locked ? pill("open", "locked") : pill("active", "on");
  const row = (p) => el("tr", {},
    el("td", {}, el("strong", {}, p.name)), el("td", {}, p.role === "kid" ? "Kid (PIN)" : "Adult (password)"),
    el("td", {}, rooms(p)), el("td", {}, status(p), p.expires ? el("div", { class: "note" }, `until ${p.expires}`) : null),
    el("td", { class: "num" }, p.sessions),
    el("td", {}, el("div", { class: "row-actions" },
      el("button", { class: "small", onclick: () => personEditor(H, agent, again, p) }, "Edit"),
      el("button", { class: "small", onclick: () => personSecret(agent, p) }, p.role === "kid" ? "New PIN" : "New password"),
      el("button", { class: "small", onclick: () => act(() => agent("POST", `household/people/${p.id}/signout`), () => { notice(`${p.name} is signed out everywhere`, "ok"); again(); }) }, "Sign out"),
      el("button", { class: "small", onclick: () => act(() => agent("POST", `household/people/${p.id}`, { disabled: !p.disabled }), again) }, p.disabled ? "Enable" : "Disable"),
      can(2) ? el("button", { class: "small danger", onclick: () => modal(`Delete ${p.name}`, el("p", {}, `Delete ${p.name} from this household? They are signed out on every device. This cannot be undone.`),
        [el("button", { onclick: closeModal }, "Cancel"), el("button", { class: "danger", onclick: () => act(() => agent("DELETE", `household/people/${p.id}`), () => { closeModal(); again(); }) }, "Delete")]) }, "Delete") : null)));
  clear(body).append(el("div", { class: "card" },
    el("div", { class: "bar" }, el("h2", { class: "grow" }, "Household people"),
      el("button", { onclick: again }, "Refresh"), " ", el("button", { class: "primary", onclick: () => personEditor(H, agent, again, null) }, "Add person")),
    H.people.length ? tbl(["Name", "Kind", "Rooms", "Status", "Devices", ""], H.people.map(row))
      : el("p", { class: "muted" }, "Nobody yet. Add the adults and kids who live there.")),
    el("div", { class: "card" }, el("h2", {}, "Where the family signs in"),
      el("p", {}, "Family members don't get a Home Assistant account. They open the household app, a web page served by the box, "
        + "tap their name and enter their PIN (kids) or password (adults). On a phone, \"Add to Home Screen\" makes it an app."),
      el("dl", { class: "dl" },
        el("dt", {}, "At home"), el("dd", {}, H.urls && H.urls.lan ? el("code", {}, H.urls.lan) : el("span", { class: "muted" }, "off (port 8100 cleared in the add-on's Network tab)")),
        el("dt", {}, "Away (NetBird phones)"), el("dd", {}, H.urls && H.urls.remote ? el("code", {}, H.urls.remote) : el("span", { class: "muted" }, "once phone access is set up"))),
      el("p", { class: "note" }, "Kids never get locks, alarms or cameras. Every change here shows up on the owner's Household page and as a Home Assistant notification. "
        + "The owner adds phones in Home Assistant: Remote Support → Your phones → Add a phone.")));
}
function easyPin(p) { return new Set(p).size === 1 || "0123456789".includes(p) || "9876543210".includes(p); }
function makeSecret(kid) {
  const r = new Uint32Array(16); crypto.getRandomValues(r);
  if (kid) { let p; do { crypto.getRandomValues(r); p = Array.from(r.slice(0, 6), (x) => x % 10).join(""); } while (easyPin(p)); return p; }
  const abc = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  return Array.from(r.slice(0, 12), (x) => abc[x % abc.length]).join("");
}
function secretInput(kid) {
  const inp = el("input", { name: "secret", required: true, autocomplete: "off", inputmode: kid ? "numeric" : undefined,
    pattern: kid ? "\\d{4,6}" : undefined, minlength: kid ? undefined : 8 });
  return el("div", { class: "bar" }, el("div", { class: "grow" }, inp), el("button", { type: "button", onclick: () => { inp.value = makeSecret(kid); } }, "Generate"));
}
function personSecret(agent, p) {
  const kid = p.role === "kid";
  modal(kid ? `New PIN for ${p.name}` : `New password for ${p.name}`, form([
    field(kid ? "PIN (4 to 6 digits)" : "Password (8 characters or more)", secretInput(kid), "Give it to them yourself. They are signed out on every device.")],
    "Save", async (v) => { await agent("POST", `household/people/${p.id}/secret`, kid ? { pin: v.secret } : { password: v.secret }); closeModal(); notice("Saved. Signed out everywhere.", "ok"); }));
}
function personEditor(H, agent, after, p) {
  const isNew = !p;
  let role = p ? p.role : "kid";
  const allow = new Set(p ? p.allow : []), deny = new Set(p ? p.deny : []);
  let typed = "";
  const box = el("div");
  const draw = () => {
    const kid = role === "kid";
    const doms = p && p.role === role ? p.domains : (kid ? H.kid_default : H.domains.map((d) => d.id));
    const every = p ? p.areas.includes("*") : !kid;
    const roomBoxes = H.areas.map((a) => el("label", { class: "inline" }, el("input", { type: "checkbox", name: "area", value: a.id, checked: !every && p && p.areas.includes(a.id) || undefined }), a.name));
    const everyBox = el("input", { type: "checkbox", name: "every", checked: every || undefined, onchange: (ev) => roomBoxes.forEach((l) => { l.firstChild.disabled = ev.target.checked; }) });
    if (every) roomBoxes.forEach((l) => { l.firstChild.disabled = true; });
    const domBoxes = H.domains.map((d) => { const never = kid && d.kid_never;
      return el("label", { class: "inline", title: never ? "Never for kids" : undefined }, el("input", { type: "checkbox", name: "dom", value: d.id, disabled: never || undefined, checked: !never && doms.includes(d.id) || undefined }), d.label + (never ? " (never for kids)" : "")); });
    const exList = el("div", { class: "chips" });
    const drawEx = () => clear(exList).append([...allow].map((e) => el("span", {}, `Allow ${name(e)} `, el("a", { href: "#", onclick: (ev) => { ev.preventDefault(); allow.delete(e); drawEx(); } }, "×"))),
      [...deny].map((e) => el("span", {}, `Block ${name(e)} `, el("a", { href: "#", onclick: (ev) => { ev.preventDefault(); deny.delete(e); drawEx(); } }, "×"))));
    const name = (e) => (H.entities.find((x) => x.entity_id === e) || {}).name || e;
    drawEx();
    const pick = el("select", {}, el("option", { value: "" }, "Pick a device…"),
      H.entities.filter((x) => !(kid && H.domains.find((d) => d.id === x.domain && d.kid_never))).map((x) => el("option", { value: x.entity_id }, `${x.name} (${x.area ? H.areas.find((a) => a.id === x.area)?.name || x.area : "no room"})`)));
    const addEx = (set, other) => () => { if (!pick.value) return; other.delete(pick.value); set.add(pick.value); pick.value = ""; drawEx(); };
    clear(box).append(
      el("div", { class: "row" }, field("Name", el("input", { name: "name", required: true, maxlength: 32, value: p ? p.name : typed })),
        isNew ? field("Kind", el("select", { name: "role", onchange: (ev) => { typed = box.querySelector("[name=name]").value; role = ev.target.value; draw(); } },
          el("option", { value: "kid", selected: kid || undefined }, "Kid (PIN)"), el("option", { value: "adult", selected: !kid || undefined }, "Adult (password)"))) : null),
      isNew ? field(kid ? "PIN (4 to 6 digits)" : "Password (8 characters or more)", secretInput(kid), "Give it to them yourself.") : null,
      el("div", {}, el("span", { class: "label" }, el("strong", {}, "Rooms")), el("label", { class: "inline" }, everyBox, "Every room"), el("div", { class: "chips" }, roomBoxes)),
      el("div", {}, el("strong", {}, "Kinds of devices"), el("div", { class: "chips" }, domBoxes)),
      el("div", {}, el("strong", {}, "Exceptions"), el("div", { class: "note" }, "Allow one device outside their rooms, or block one inside them."),
        el("div", { class: "bar" }, el("div", { class: "grow" }, pick), el("button", { type: "button", onclick: addEx(allow, deny) }, "Allow"), " ", el("button", { type: "button", onclick: addEx(deny, allow) }, "Block")), exList),
      el("div", { class: "row" }, field("Access ends", el("input", { type: "date", name: "expires", value: p && p.expires ? p.expires : "" }), "Empty: no end. For a babysitter or a guest."),
        field("Dashboard", select("dashboard", [["", "Automatic (a section per room)"], ...H.dashboards.map((d) => [d.id, d.name])], p ? p.dashboard : ""))));
  };
  draw();
  const f = form(box, isNew ? "Add" : "Save", async (_v, fe) => {
    const fd = new FormData(fe);
    const b = { name: fd.get("name").trim(), areas: fe.querySelector("[name=every]").checked ? ["*"] : fd.getAll("area"),
      domains: fd.getAll("dom"), allow: [...allow], deny: [...deny], expires: fd.get("expires") || null, dashboard: fd.get("dashboard") || null };
    if (isNew) { b.role = role; if (role === "kid") b.pin = fd.get("secret"); else b.password = fd.get("secret"); }
    await agent("POST", isNew ? "household/people" : `household/people/${p.id}`, b);
    closeModal(); notice(isNew ? `${b.name} added` : "Saved", "ok"); await after();
  });
  modal(isNew ? "Add a person" : `Edit ${p.name}`, f, []);
}

// ---------------------------------------------------------------- account tab (customer, plan, logins, invoices)
async function tabAccount(body, _agent, c) {
  clear(body);
  const info = el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, "Customer"),
    isAdmin() ? el("button", { onclick: () => editCustomer(c) }, "Edit") : null),
    el("dl", { class: "dl" }, [["E-mail", c.email], ["Contact", c.contact], ["Address", c.address], ["Notes", c.notes], ["Customer since", c.created]]
      .filter(([, v]) => v).map(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])));
  body.append(info);
  if (c.phone && c.phone.enabled) body.append(phoneCard(c));
  if (!isAdmin()) return;
  const [plans, invoices] = await Promise.all([GET("/plans"), GET(`/invoices?customer_id=${c.id}`)]);
  const plan = plans.find((p) => p.id === c.plan_id);
  body.append(
    el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, "Plan"),
      plan ? el("button", { onclick: () => act(() => POST(`/customers/${c.id}/invoice-plan`), (inv) => { location.hash = `invoice/${inv.id}`; }) }, "Invoice next period") : null),
      plan ? el("p", {}, el("strong", {}, plan.name), ` · ${money(plan.price_cents)} / ${plan.period} · `, pill(c.sub_status),
        c.plan_start ? ` · since ${c.plan_start}` : "", c.renews ? ` · next period starts ${c.renews}` : "")
        : el("p", { class: "muted" }, "No plan. Use Edit to choose one.")),
    el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, "Invoices"),
      el("button", { onclick: () => editInvoice(null, c.id) }, "New invoice")), invoiceTable(invoices, false)));
}
function phoneCard(c) {
  const p = c.phone;
  const card = el("div", { class: "card" }, el("div", { class: "bar" }, el("h2", { class: "grow" }, "Phone access"),
    isAdmin() && p.name ? el("button", { onclick: () => act(() => POST(`/customers/${c.id}/phones`, { renew: true }), (r) => { notice(r.error ? r.error : "Certificate renewed", r.error ? "bad" : "ok"); route(); }) }, "Renew certificate") : null, " ",
    isAdmin() ? el("button", { onclick: () => setPhoneName(c) }, p.name ? "Change name" : "Set up now") : null, " ",
    isAdmin() && p.name ? el("button", { class: "primary", onclick: () => act(() => POST(`/customers/${c.id}/phones/code`), (r) => phoneCodeModal(r)) }, p.code_issued ? "New phone code" : "Phone code") : null),
    p.name ? el("dl", { class: "dl" },
      el("dt", {}, "Address"), el("dd", {}, el("strong", {}, p.url)),
      el("dt", {}, "Certificate"), el("dd", { class: p.cert_ok ? "ok" : "warn" }, p.cert_ok ? `valid until ${p.cert_expires}, renewed automatically` : "not issued yet (retried automatically)"),
      el("dt", {}, "Phone code"), el("dd", {}, p.code_issued ? "issued (phones that joined stay connected)" : "none yet"),
      p.error ? [el("dt", {}, "Last problem"), el("dd", { class: "bad" }, p.error)] : null)
    : el("p", { class: "muted" }, `Set up automatically within a few minutes: a random name under ${p.domain}, then the certificate once the box has joined and the owner accepted the agreement.`));
  return card;
}
function setPhoneName(c) {
  modal("Phone access name", form([
    field("Name", el("input", { name: "name", value: c.phone.name || "", pattern: "[a-z0-9]([a-z0-9\\-]{0,38}[a-z0-9])?" }), `The owner's phones open https://<name>.${c.phone.domain}. Leave empty for a new random name. The name is public (DNS and certificate logs), so never use the customer's name.`),
  ], "Save and set up", async (v) => {
    const r = await POST(`/customers/${c.id}/phones`, v); closeModal();
    notice(r.error ? `Saved; ${r.error}` : r.cert_ok ? `${r.url} is ready` : "Saved", r.error ? "bad" : "ok"); route();
  }), []);
}
function phoneCodeModal(r) {
  secretModal("Phone code", "In the NetBird app on the owner's phone: Settings → Advanced → Server: " + r.management_url + ", then \"Use setup key\" and paste this code. Phones that join this way are never signed out. Then turn on Always-on VPN for NetBird in Android's VPN settings (iPhone: Connect On Demand).",
    r.key, `The code works for ${r.days} days and for any number of the owner's phones; a new code replaces it. Home Assistant app address: ${r.url || "(set the name first)"}`);
}
function editCustomer(c) {
  GET("/plans").then((plans) => modal("Edit customer", form([
    field("Customer name", el("input", { name: "name", value: c.name, required: true })),
    field("E-mail (for invoices)", el("input", { name: "email", type: "email", value: c.email || "" })),
    field("Phone or other contact", el("input", { name: "contact", value: c.contact || "" })),
    field("Billing address", el("textarea", { name: "address", value: c.address || "" })),
    field("Plan", select("plan_id", [["", "No plan"], ...plans.filter((p) => p.active || p.id === c.plan_id).map((p) => [p.id, `${p.name} - ${money(p.price_cents)} / ${p.period}`])], c.plan_id)),
    field("Plan status", select("sub_status", [["trial", "Trial"], ["active", "Active"], ["paused", "Paused"], ["cancelled", "Cancelled"]], c.sub_status)),
    field("Plan started", el("input", { name: "plan_start", type: "date", value: c.plan_start || "" })),
    field("Next period starts", el("input", { name: "renews", type: "date", value: c.renews || "" }), "\"Invoice next period\" bills from this date and moves it on by one period."),
    field("Notes (staff only)", el("textarea", { name: "notes", value: c.notes || "" })),
  ], "Save", async (v) => { await POST(`/customers/${c.id}`, v); closeModal(); route(); }), []));
}
function userButtons(u, after) {
  return [
    el("button", { class: "small", onclick: () => act(() => POST(`/users/${u.id}`, { reset_password: true }), (r) => secretModal("Temporary password", `Give this to ${u.username}. They choose their own at the next sign-in.`, r.temporary_password)) }, "Reset password"), " ",
    el("button", { class: "small", onclick: () => act(() => POST(`/users/${u.id}`, { disabled: !u.disabled }), after) }, u.disabled ? "Enable" : "Disable"), " ",
    el("button", { class: "small danger", onclick: () => modal("Delete login", el("p", {}, `Delete ${u.username}?`), [el("button", { onclick: closeModal }, "Cancel"),
      el("button", { class: "danger", onclick: () => act(() => DEL(`/users/${u.id}`), () => { closeModal(); after(); }) }, "Delete")]) }, "Delete")];
}

// ---------------------------------------------------------------- billing (admin)
function invoiceTable(rows, withCustomer) {
  if (!rows.length) return el("p", { class: "muted" }, "No invoices.");
  return tbl(["Invoice", withCustomer ? "Customer" : null, "Issued", "Due", "Total", "Status"].filter(Boolean),
    rows.map((i) => el("tr", { class: "click", onclick: () => (location.hash = `invoice/${i.id}`) },
      el("td", {}, el("strong", {}, i.number || "Draft")), withCustomer ? el("td", {}, i.customer.name) : null,
      el("td", { class: "num" }, i.issued || ""), el("td", { class: "num" }, i.due || ""),
      el("td", { class: "num" }, money(i.total_cents, i.currency)), el("td", {}, invStatus(i)))));
}
async function viewBilling(main) {
  const body = el("div");
  const tabs = [["Invoices", billInvoices], ["Plans", billPlans], ["Settings", billSettings]];
  const bar = el("div", { class: "tabs" }, tabs.map(([l, fn], i) => el("button", { class: i === 0 ? "on" : "", onclick: (ev) => {
    bar.querySelectorAll("button").forEach((b) => b.classList.remove("on")); ev.target.classList.add("on"); clear(body); fn(body).catch((e) => body.append(el("p", { class: "bad" }, e.message)));
  } }, l)));
  main.append(el("div", { class: "bar" }, el("h1", {}, "Billing")), bar, body);
  const s = await GET("/settings"); CURRENCY = s.currency || "CAD";
  await billInvoices(body);
}
async function billInvoices(body) {
  const st = el("select", { onchange: () => load() }, [["", "All"], ["draft", "Drafts"], ["sent", "Due"], ["paid", "Paid"], ["void", "Void"]].map(([v, l]) => el("option", { value: v }, l)));
  const list = el("div", { class: "card" });
  const summary = el("div", { class: "grid" });
  body.append(summary, el("div", { class: "bar" }, el("div", { class: "grow" }, st), el("button", { class: "primary", onclick: () => editInvoice(null, null) }, "New invoice")), list);
  const load = async () => {
    const rows = await GET(`/invoices${st.value ? `?status=${st.value}` : ""}`);
    clear(list).append(invoiceTable(rows, true));
    if (!st.value) {
      const due = rows.filter((i) => i.status === "sent"), over = due.filter((i) => i.overdue);
      const month = new Date().toISOString().slice(0, 7);
      const paid = rows.filter((i) => i.status === "paid" && (i.paid_at || "").startsWith(month));
      const stat = (label, value, sub) => el("div", { class: "card stat" }, el("div", { class: "label" }, label), el("div", { class: "value" }, value), el("div", { class: "muted" }, sub));
      clear(summary).append(stat("Outstanding", money(due.reduce((a, i) => a + i.total_cents, 0)), `${due.length} invoices`),
        stat("Overdue", money(over.reduce((a, i) => a + i.total_cents, 0)), `${over.length} invoices`),
        stat("Paid this month", money(paid.reduce((a, i) => a + i.total_cents, 0)), `${paid.length} invoices`));
    }
  };
  await load();
}
async function editInvoice(inv, customerId) {
  const [customers, plans] = await Promise.all([GET("/customers"), GET("/plans")]);
  const rows = el("tbody");
  const addRow = (l = {}) => rows.append(el("tr", {},
    el("td", {}, el("input", { "data-f": "description", value: l.description || "", required: true, placeholder: "Description" })),
    el("td", { class: "w-qty" }, el("input", { "data-f": "qty", type: "number", step: "any", value: l.qty ?? 1, required: true })),
    el("td", { class: "w-amt" }, el("input", { "data-f": "unit", type: "number", step: "0.01", value: l.unit_cents !== undefined ? (l.unit_cents / 100).toFixed(2) : "", required: true, placeholder: "0.00" })),
    el("td", {}, el("button", { type: "button", class: "small", onclick: (ev) => ev.target.closest("tr").remove() }, "×"))));
  (inv ? inv.lines : [{}]).forEach(addRow);
  const quick = plans.filter((p) => p.active);
  const fields = [
    inv ? el("p", {}, "Customer: ", el("strong", {}, inv.customer.name)) :
      field("Customer", select("customer_id", customers.customers.map((c) => [c.id, c.name]), customerId)),
    el("table", { class: "lines" }, el("thead", {}, el("tr", {}, ["Description", "Qty", "Unit price", ""].map((h) => el("th", {}, h)))), rows),
    el("div", { class: "actions left" }, el("button", { type: "button", class: "small", onclick: () => addRow() }, "Add line"),
      quick.map((p) => el("button", { type: "button", class: "small", onclick: () => addRow({ description: p.name, qty: 1, unit_cents: p.price_cents }) }, `+ ${p.name}`))),
    field("Notes on the invoice", el("textarea", { name: "notes", value: inv?.notes || "" })),
    el("p", { class: "note" }, "Taxes from Billing → Settings are added when the invoice is saved. Drafts are not visible to the customer."),
  ];
  modal(inv ? "Edit draft" : "New invoice", form(fields, "Save draft", async (v, f) => {
    const lines = [...f.querySelectorAll("tbody tr")].map((tr) => Object.fromEntries([...tr.querySelectorAll("input")].map((i) => [i.dataset.f, i.value])));
    const r = inv ? await POST(`/invoices/${inv.id}`, { lines, notes: v.notes }) : await POST("/invoices", { customer_id: v.customer_id, lines, notes: v.notes });
    closeModal(); location.hash = `invoice/${r.id}`; route();
  }), []);
}
async function viewInvoice(main, id) {
  const inv = await GET(`/invoices/${id}`);
  CURRENCY = inv.currency;
  const act2 = (body) => act(() => POST(`/invoices/${inv.id}`, body), route);
  const buttons = [];
  if (inv.status === "draft") buttons.push(el("button", { onclick: () => editInvoice(inv) }, "Edit"),
    el("button", { class: "primary", onclick: () => modal("Issue invoice", form([
      field("Issue date", el("input", { name: "issued", type: "date", value: new Date().toISOString().slice(0, 10) })),
      field("Due date", el("input", { name: "due", type: "date" }), "Empty: the default payment terms from settings."),
    ], "Issue", async (v) => { await POST(`/invoices/${inv.id}`, { action: "send", ...v }); closeModal(); route(); }), []) }, "Issue"),
    el("button", { class: "danger", onclick: () => act(() => DEL(`/invoices/${inv.id}`), () => { location.hash = "billing"; }) }, "Delete draft"));
  if (inv.status === "sent") buttons.push(el("button", { class: "primary", onclick: () => modal("Record payment", form([
    field("Paid on", el("input", { name: "paid_at", type: "date", value: new Date().toISOString().slice(0, 10) })),
    field("Note (e.g. e-Transfer reference)", el("input", { name: "paid_note" })),
  ], "Record", async (v) => { await POST(`/invoices/${inv.id}`, { action: "paid", ...v }); closeModal(); route(); }), []) }, "Record payment"));
  if (inv.status === "paid") buttons.push(el("button", { onclick: () => act2({ action: "unpaid" }) }, "Undo payment"));
  if (inv.status === "sent" || inv.status === "paid") buttons.push(el("button", { class: "danger", onclick: () => modal("Void invoice",
    el("p", {}, `Void ${inv.number}? It stays on record, marked void.`), [el("button", { onclick: closeModal }, "Cancel"), el("button", { class: "danger", onclick: () => { closeModal(); act2({ action: "void" }); } }, "Void")]) }, "Void"));
  main.append(el("div", { class: "bar noprint" }, el("div", { class: "grow" }, el("a", { href: "#billing", class: "muted" }, "← Billing"), " · ",
    el("a", { href: `#box/${inv.customer_id}`, class: "muted" }, inv.customer.name)), ...buttons, el("button", { onclick: () => window.print() }, "Print / PDF")),
    invoiceDoc(inv));
}
function invoiceDoc(inv) {
  const f = inv.from || {};
  const lines = inv.lines.map((l) => el("tr", {}, el("td", {}, l.description), el("td", { class: "num" }, l.qty), el("td", { class: "num" }, money(l.unit_cents, inv.currency)), el("td", { class: "num" }, money(l.amount_cents, inv.currency))));
  const tot = (label, c, strong) => el("tr", { class: strong ? "total" : "" }, el("td", { colspan: 3 }, label), el("td", { class: "num" }, money(c, inv.currency)));
  return el("div", { class: "card invoice" },
    el("div", { class: "inv-head" },
      el("div", {}, el("div", { class: "inv-from" }, f.business_name || ""), el("div", { class: "pre muted" }, f.business_address || ""),
        f.business_email ? el("div", { class: "muted" }, f.business_email) : null, f.tax_number ? el("div", { class: "muted" }, "Tax numbers: ", f.tax_number) : null),
      el("div", { class: "inv-meta" }, el("div", { class: "inv-title" }, inv.status === "draft" ? "DRAFT" : "INVOICE"),
        el("div", {}, inv.number || ""), inv.issued ? el("div", { class: "muted" }, "Issued ", inv.issued) : null, inv.due ? el("div", { class: "muted" }, "Due ", inv.due) : null,
        el("div", {}, invStatus(inv), inv.paid_at ? el("span", { class: "note" }, ` paid ${inv.paid_at}`) : null))),
    el("div", { class: "inv-to" }, el("div", { class: "note" }, "Bill to"), el("strong", {}, inv.customer.name), el("div", { class: "pre muted" }, inv.customer.address || ""), el("div", { class: "muted" }, inv.customer.email || "")),
    el("table", { class: "inv-lines" }, el("thead", {}, el("tr", {}, ["Description", "Qty", "Unit price", "Amount"].map((h, i) => el("th", { class: i ? "num" : "" }, h)))), el("tbody", {}, lines),
      el("tfoot", {}, tot("Subtotal", inv.subtotal_cents), inv.taxes.map((t) => tot(`${t.name} (${t.rate}%)`, t.cents)), tot(`Total ${inv.currency}`, inv.total_cents, true))),
    inv.notes ? el("p", { class: "pre" }, inv.notes) : null,
    f.payment_instructions && inv.status !== "paid" && inv.status !== "void" ? el("div", { class: "inv-pay" }, el("div", { class: "note" }, "How to pay"), el("div", { class: "pre" }, f.payment_instructions)) : null);
}
async function billPlans(body) {
  const plans = await GET("/plans");
  const card = el("div", { class: "card" }, plans.length ? tbl(["Plan", "Price", "Status", ""], plans.map((p) => el("tr", {},
    el("td", {}, el("strong", {}, p.name), p.description ? el("div", { class: "note" }, p.description) : null),
    el("td", { class: "num" }, `${money(p.price_cents)} / ${p.period}`), el("td", {}, p.active ? pill("active", "offered") : pill("cancelled", "retired")),
    el("td", {}, el("button", { class: "small", onclick: () => planForm(p) }, "Edit"))))) : el("p", { class: "muted" }, "No plans yet."));
  body.append(el("div", { class: "bar" }, el("div", { class: "grow note" }, "Plans are what customers subscribe to. Retired plans stay on existing customers."),
    el("button", { class: "primary", onclick: () => planForm(null) }, "Add plan")), card);
}
function planForm(p) {
  modal(p ? "Edit plan" : "Add plan", form([
    field("Name", el("input", { name: "name", required: true, value: p?.name || "", placeholder: "e.g. Care - monthly" })),
    field("Description", el("textarea", { name: "description", value: p?.description || "" })),
    field("Price (before tax)", el("input", { name: "price", type: "number", step: "0.01", required: true, value: p ? (p.price_cents / 100).toFixed(2) : "" })),
    field("Billed every", select("period", [["month", "Month"], ["year", "Year"]], p?.period)),
    p ? el("label", { class: "inline" }, el("input", { type: "checkbox", name: "active", checked: p.active || undefined }), el("span", {}, "Offered to new customers")) : null,
  ], "Save", async (v) => {
    if (p) await POST(`/plans/${p.id}`, { ...v, active: v.active === "on" }); else await POST("/plans", v);
    closeModal(); route(); location.hash = "billing";
  }), []);
}
async function billSettings(body) {
  const s = await GET("/settings");
  const taxRows = el("div");
  const addTax = (t = {}) => taxRows.append(el("div", { class: "row tax" }, el("input", { "data-f": "name", value: t.name || "", placeholder: "GST" }),
    el("input", { "data-f": "rate", type: "number", step: "0.001", value: t.rate ?? "", placeholder: "5" }), el("span", {}, "%"),
    el("button", { type: "button", class: "small", onclick: (ev) => ev.target.closest(".row").remove() }, "×")));
  s.taxes.forEach(addTax);
  const f = el("form", { class: "card", onsubmit: async (ev) => {
    ev.preventDefault();
    const v = Object.fromEntries(new FormData(f).entries());
    v.taxes = [...taxRows.querySelectorAll(".row")].map((r) => ({ name: r.querySelector("[data-f=name]").value, rate: r.querySelector("[data-f=rate]").value || 0 }));
    await act(() => POST("/settings", v), () => toast("Saved. New invoices use these settings; issued ones keep theirs."));
  } },
    field("Business name", el("input", { name: "business_name", value: s.business_name })),
    field("Business address", el("textarea", { name: "business_address", value: s.business_address })),
    field("Billing e-mail", el("input", { name: "business_email", type: "email", value: s.business_email })),
    field("Tax numbers shown on invoices", el("input", { name: "tax_number", value: s.tax_number, placeholder: "GST 123456789 RT0001 · QST 1234567890 TQ0001" })),
    el("div", { class: "row" }, field("Currency", el("input", { name: "currency", value: s.currency, maxlength: 3 })),
      field("Invoice number prefix", el("input", { name: "invoice_prefix", value: s.invoice_prefix })),
      field("Payment terms (days)", el("input", { name: "due_days", type: "number", value: s.due_days }))),
    el("label", {}, el("span", {}, "Taxes"), taxRows, el("button", { type: "button", class: "small", onclick: () => addTax() }, "Add tax")),
    field("How to pay (shown on invoices)", el("textarea", { name: "payment_instructions", value: s.payment_instructions, placeholder: "Interac e-Transfer to billing@… with the invoice number" })),
    el("div", { class: "actions" }, el("button", { class: "primary", type: "submit" }, "Save")));
  body.append(f);
}

// ---------------------------------------------------------------- users (admin)
const STAFF_ROLE_HELP = { viewer: "Viewer - sees boxes, versions and health", support1: "Support L1 - also updates and backups",
  support2: "Support L2 - also device setup, logs, restarts and repairs", admin: "Admin - everything, incl. users, billing, NetBird" };
async function viewUsers(main) {
  const body = el("div");
  main.append(el("div", { class: "bar" }, el("h1", {}, "Users")), body);
  await usersStaff(body);
}
async function usersStaff(body) {
  const users = await GET("/users?kind=staff");
  body.append(el("div", { class: "bar" }, el("div", { class: "grow note" }, Object.values(STAFF_ROLE_HELP).join(" · ")), el("button", { class: "primary", onclick: addUser }, "Add staff user")),
    el("div", { class: "card" }, tbl(["User", "Role", "Status", "Last sign-in", ""], users.map((u) => {
      const self = u.username === ME.username;
      return el("tr", {}, el("td", {}, el("strong", {}, u.username), u.full_name ? el("div", { class: "note" }, u.full_name) : null, self ? el("span", { class: "muted" }, " (you)") : null),
        el("td", {}, self ? u.role_name : el("select", { onchange: (ev) => act(() => POST(`/users/${u.id}`, { role: ev.target.value }), route) },
          Object.keys(STAFF_ROLE_HELP).map((r) => el("option", { value: r, selected: r === u.role || undefined }, STAFF_ROLE_HELP[r].split(" - ")[0])))),
        el("td", { class: u.disabled ? "bad" : u.must_change ? "warn" : "ok" }, u.disabled ? "Disabled" : u.must_change ? "Must set password" : "Active"),
        el("td", { class: "num muted" }, u.last_login || "never"), el("td", {}, self ? null : userButtons(u, route)));
    }))));
}
function addUser() {
  modal("Add staff user", form([
    field("User name", el("input", { name: "username", required: true, pattern: "[A-Za-z0-9._@+\\-]{2,80}", autocomplete: "off" })),
    field("Full name", el("input", { name: "full_name" })),
    field("Role", select("role", Object.entries(STAFF_ROLE_HELP), "support1")),
  ], "Add", async (v) => {
    const r = await POST("/users", v);
    secretModal("Temporary password", `Give this to ${v.username}. They choose their own at first sign-in.`, r.temporary_password); route();
  }), []);
}

// ---------------------------------------------------------------- NetBird
async function viewNetbird(main) {
  const card = el("div", { class: "card" });
  main.append(el("div", { class: "bar" }, el("h1", { class: "grow" }, "NetBird"),
    el("button", { class: "primary", onclick: () => act(() => POST("/netbird/apply"), (r) => { toast(r.changes.length ? r.changes.join("; ") : "Already in place."); route(); }) }, "Apply enrollment config")), card);
  const n = await GET("/netbird");
  card.append(el("p", {}, "Management URL in enrollment codes: ", el("strong", {}, n.management_url || "(not set)")),
    el("h3", {}, "Groups"), el("ul", { class: "list-tight" }, Object.entries(n.groups).map(([k, g]) => el("li", { class: g.exists ? "" : "bad" }, `${k}: ${g.exists ? `${g.peers ?? 0} peers` : "missing"}`))),
    el("h3", {}, "Policies"),
    tbl(["Policy", "Rules", "Enabled", ""], n.policies.map((p) => el("tr", {},
      el("td", {}, el("strong", {}, p.name), p.name === n.policy_name ? el("div", { class: "note" }, "managed by this portal") : p.name === "Default" ? el("div", { class: "warn" }, "lets every peer reach every other peer") : null),
      el("td", { class: "muted" }, p.rules.map((r) => el("div", {}, `${r.from.join(", ")} ${r.bidirectional ? "↔" : "→"} ${r.to.join(", ")} ${r.protocol}${r.ports ? " " + r.ports.join(",") : ""}`))),
      el("td", { class: p.enabled ? "ok" : "muted" }, p.enabled ? "yes" : "no"),
      el("td", {}, p.name === n.policy_name ? null : el("button", { class: "small", onclick: () => act(() => POST(`/netbird/policies/${p.id}`, { enabled: !p.enabled }), route) }, p.enabled ? "Disable" : "Enable"))))),
    el("p", { class: "note" }, `Boxes join ${Object.keys(n.groups)[0]} through one-off setup keys. Only ${Object.keys(n.groups)[1]} may reach them, on TCP ${n.agent_port}.`));
}

async function viewActivity(main) {
  const rows = await GET("/audit");
  main.append(el("div", { class: "bar" }, el("h1", {}, "Activity")), el("div", { class: "card" }, rows.length ? tbl(["When", "User", "Action", "Detail"],
    rows.map((r) => el("tr", {}, el("td", { class: "num muted" }, r.at), el("td", {}, r.user), el("td", {}, r.action), el("td", { class: "muted" }, r.detail)))) :
    el("p", { class: "muted" }, "Nothing yet.")));
}

boot();
