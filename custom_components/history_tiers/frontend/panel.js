const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const num = (n) => Math.round(n).toLocaleString();
const KINDS = { entity: "Entity", device: "Device", area: "Room", integration: "Integration", kind: "Category" };
const PRESETS = [[7, "7 days"], [30, "30 days"], [60, "60 days"], [90, "90 days"], [180, "6 months"], [365, "1 year"], [730, "2 years"], [1095, "3 years"], [1825, "5 years"], [3650, "10 years"], [null, "Forever"]];
const ALL = 36500, DAYS = [30, 60, 90, 180, 365, 730, 1095, 1825, 3650, ALL];  // for what always has a number of days: the rest, events, averages
const size = (b) => (b < 1e6 ? (b > 0 ? "under 1 MB" : "0 MB") : b >= 1e9 ? `${(b / 1e9).toFixed(b < 1e10 ? 1 : 0)} GB` : `${Math.round(b / 1e6)} MB`);
const SHADES = ["var(--primary-color)", "#00897b", "#8e24aa", "#ef6c00", "#5d4037", "#c2185b", "#546e7a"];
const until = (d) => (d == null ? "" : d > 3650 ? "more than 10 years" : d > 730 ? `about ${Math.round(d / 365)} years` : d > 60 ? `about ${Math.round(d / 30)} months` : `about ${Math.round(d)} days`);
const span = (d) => { const p = PRESETS.find((x) => x[0] === d); return p ? p[1] : typeof d !== "number" ? "Forever" : d % 365 === 0 ? `${d / 365} years` : `${d} days`; };

const CSS = `
:host{display:block;min-height:100%;background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--ha-font-family-body,Roboto,sans-serif);font-size:14px;line-height:1.45}
*{box-sizing:border-box}
header{display:flex;align-items:center;gap:8px;height:56px;padding:0 12px;background:var(--app-header-background-color,var(--primary-color));color:var(--app-header-text-color,#fff);position:sticky;top:0;z-index:3}
header h1{font-size:20px;font-weight:400;margin:0;flex:1}
main{max-width:1200px;margin:0 auto;padding:16px;display:grid;gap:16px}
.cols{display:grid;grid-template-columns:minmax(280px,360px) minmax(0,1fr);gap:16px;align-items:start}
@media(max-width:860px){.cols{grid-template-columns:minmax(0,1fr)}}
.card{background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:12px;padding:16px}
h2{font-size:16px;font-weight:500;margin:0 0 4px}
.sub{color:var(--secondary-text-color);font-size:13px}
.row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.grow{flex:1;min-width:0}
.card.row>.grow{flex:1 1 260px}
button{font:inherit;min-height:36px;padding:6px 14px;border-radius:18px;border:1px solid var(--divider-color);background:transparent;color:var(--primary-color);cursor:pointer}
button.main{background:var(--primary-color);border-color:var(--primary-color);color:var(--text-primary-color,#fff)}
button.icon{border:0;padding:6px;min-width:36px;color:inherit}
button:focus-visible,select:focus-visible,input:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px}
select,input{font:inherit;color:inherit;background:var(--secondary-background-color);border:1px solid var(--divider-color);border-radius:8px;padding:7px 10px;min-height:36px;max-width:100%}
.group{border-top:1px solid var(--divider-color);padding:12px 0}
.group:first-of-type{border-top:0}
.group input.name{border-color:transparent;background:transparent;font-weight:500;padding-left:0;width:100%}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.chip{display:inline-flex;align-items:center;gap:4px;background:var(--secondary-background-color);border-radius:14px;padding:3px 4px 3px 10px;font-size:13px;max-width:100%;overflow-wrap:anywhere}
.chip button{border:0;min-height:24px;min-width:24px;padding:0;color:var(--secondary-text-color)}
.tabs button[aria-pressed=true]{background:var(--primary-color);color:var(--text-primary-color,#fff);border-color:var(--primary-color)}
.item{display:grid;grid-template-columns:minmax(0,1fr) 150px 190px;gap:12px;align-items:center;border-top:1px solid var(--divider-color);padding:8px 0;min-height:52px}
@media(max-width:620px){.item{grid-template-columns:minmax(0,1fr)}}
.item .name{overflow-wrap:anywhere}
.item .open{border:0;padding:0;text-align:left;color:var(--primary-text-color);font-weight:500;min-height:32px;border-radius:4px}
.bar{height:6px;border-radius:3px;background:var(--secondary-background-color);overflow:hidden}.bar i{display:block;height:100%;background:var(--primary-color)}
.note{border-radius:12px;padding:12px 16px;border:1px solid var(--warning-color);background:var(--card-background-color)}
.note.bad{border-color:var(--error-color)}
.no{color:var(--error-color)}
.crumbs button{border:0;padding:4px 6px;min-height:32px}
table{width:100%;border-collapse:collapse;font-size:13px}td{padding:4px 0;border-top:1px solid var(--divider-color);overflow-wrap:anywhere}td:last-child{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.disk{display:flex;height:22px;border-radius:6px;overflow:hidden;background:var(--secondary-background-color);margin:12px 0 8px;position:relative;gap:1px}.disk i{display:block;height:100%;min-width:2px}.disk b{position:absolute;top:0;bottom:0;width:2px;background:var(--error-color)}
.key{display:inline-flex;align-items:center;gap:6px;margin-right:14px;font-size:13px}.key i{width:10px;height:10px;border-radius:3px;display:inline-block}
.mode{display:inline-flex;border:1px solid currentColor;border-radius:18px;overflow:hidden}.mode button{border:0;border-radius:0;color:inherit;min-height:32px;padding:4px 14px}.mode button[aria-pressed=true]{background:var(--app-header-text-color,#fff);color:var(--app-header-background-color,var(--primary-color))}
.easy{max-width:860px}
.pick{display:grid;grid-template-columns:28px minmax(0,1fr) 190px;gap:12px;align-items:center;border-top:1px solid var(--divider-color);padding:10px 0}.pick ha-icon{color:var(--secondary-text-color)}.pick select{width:100%}
.pick.off ha-icon,.pick.off .t{color:var(--secondary-text-color)}.t{font-weight:500}
@media(max-width:520px){.pick{grid-template-columns:28px minmax(0,1fr)}.pick select{grid-column:2}}
.figs{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin:12px 0 4px}.figs b{display:block;font-size:22px;font-weight:400;line-height:1.25}.link{border:0;padding:0;min-height:28px}.key i.line{width:2px;height:12px;border-radius:0;background:var(--error-color)}
.pick .t button{border:0;padding:0;min-height:28px;color:inherit;font-weight:500;text-align:left;border-radius:4px}
.inside{margin:0 0 12px 40px;border-left:2px solid var(--divider-color);padding-left:14px}@media(max-width:520px){.inside{margin-left:0}}
.dev{display:grid;grid-template-columns:minmax(0,1fr) 190px;gap:12px;align-items:center;padding:6px 0;border-top:1px solid var(--divider-color)}.dev:first-of-type{border-top:0}.dev select{width:100%}.dev .name{overflow-wrap:anywhere}.dev.head .name{font-weight:500}
@media(max-width:520px){.dev{grid-template-columns:minmax(0,1fr)}}
.foot .sub{flex:1 1 180px}
.foot{position:sticky;bottom:0;background:var(--card-background-color);border-top:1px solid var(--divider-color);padding:12px 16px;display:flex;gap:8px;align-items:center;justify-content:flex-end;flex-wrap:wrap;z-index:2}
.veil{position:fixed;inset:0;background:rgba(0,0,0,.55);display:grid;place-items:center;padding:12px;z-index:6}
progress{width:100%;height:8px;appearance:none;border:0;border-radius:4px;overflow:hidden;background:var(--divider-color)}progress::-webkit-progress-bar{background:var(--divider-color)}progress::-webkit-progress-value{background:var(--primary-color);transition:width .5s}progress::-moz-progress-bar{background:var(--primary-color)}
.ask{background:var(--card-background-color);border-radius:16px;width:100%;max-width:680px;max-height:calc(100vh - 24px);max-height:calc(100dvh - 24px);display:flex;flex-direction:column;outline:0}
.ask>div{padding:20px 20px 4px;overflow:auto}.ask h2{font-size:20px}.ask h3{font-size:14px;font-weight:500;margin:16px 0 4px}.ask details{margin:12px 0}.ask summary{cursor:pointer;min-height:28px}.ask .note{margin-top:12px}.ask b{font-weight:500}.ask td:last-child{padding-left:12px}
.ask .ends{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap;padding:12px 20px 16px;border-top:1px solid var(--divider-color)}
button:disabled{opacity:.5;cursor:default}
`;

class HistoryTiersPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    try { this.mode = localStorage.getItem("history-tiers-mode"); } catch {} this.mode = this.mode === "advanced" ? "advanced" : "simple"; this.tab = "kind"; this.opened = null; this.iq = ""; this.ilimit = 30; this.by = "area"; this.path = []; this.q = ""; this.preview = null; this.msg = ""; this.limit = 60;
    this.shadowRoot.addEventListener("click", (e) => this.act(e, "click"));
    this.shadowRoot.addEventListener("change", (e) => this.act(e, "change"));
    this.shadowRoot.addEventListener("input", (e) => this.act(e, "input"));
    this.shadowRoot.addEventListener("keydown", (e) => { if (e.key === "Escape" && this.ask && !this.ask.saving) this.back(); });
  }
  set hass(h) { const first = !this._hass; this._hass = h; if (first) this.load(); const m = this.shadowRoot.querySelector("ha-menu-button"); if (m) m.hass = h; }
  set narrow(n) { this._narrow = n; const m = this.shadowRoot.querySelector("ha-menu-button"); if (m) m.narrow = n; }
  set panel(p) {  // Home Assistant says which script belongs to the page. The first one it named is this one; another one later is an update
    const url = p?.config?._panel_custom?.module_url; if (!url) return;
    HistoryTiersPanel.mine ??= url; this.old = url !== HistoryTiersPanel.mine; if (this.old && this.d) this.render();
  }
  set route(_r) {}

  ws(type, extra = {}) { return this._hass.connection.sendMessagePromise({ type: `history_tiers/${type}`, ...extra }); }
  async load(refresh = false, keep = refresh) {
    const had = this.msg; this.busy = refresh ? "Counting rows…" : "Loading…"; if (refresh) this.working = true; this.render();  // an edit doesn't end a count
    try { this.take(await this.ws("overview", refresh ? { refresh } : {}), keep && this.dirty); if (refresh && this.msg === had) this.msg = ""; } catch (e) { this.msg = e.message; }
    if (refresh) this.working = false;
    this.busy = ""; await this.resolve();
  }
  take(d, keep) { this.d = d; const now = JSON.stringify(d.policy); if (!keep) { this.p = structuredClone(d.policy); this.from = now; } if (now === this.from) this.base = d.rev; /* the number can move without the settings: accepting held history, for example */ this.saved = JSON.stringify(d.policy); this.ent = new Map(d.entities.map((e) => [e.id, e])); }
  get dirty() { return this.d && JSON.stringify(this.p) !== this.saved; }
  async resolve() {
    if (!this.p) return this.render();
    const mine = (this.seq = (this.seq || 0) + 1);
    try { const r = await this.ws("resolve", { policy: this.clean() }); if (mine !== this.seq) return; this.r = r; this.rerr = ""; } catch (e) { this.rerr = e.message; }
    this.render();
  }
  draft() { return JSON.stringify({ ...this.clean(), enabled: true }); }
  async look() {
    const mine = this.draft(); if (this.looking === mine || this.working || this.previewing || this.counting) return; this.looking = mine; this.previewing = true; this.preview = null; this.busy = "Checking what would be deleted…"; this.msg = ""; this.render(); const seen = { since: Date.now() }; this.follow(seen);
    let res = null; try { res = await this.ws("preview", { policy: this.clean() }); } catch (x) { if (mine === this.draft()) this.msg = x.message; }
    seen.res = true; this.previewing = false; if (this.looking === mine) this.looking = null;
    if (mine !== this.draft()) { this.busy = ""; return this.render(); } // something was changed meanwhile, so these numbers belong to other settings
    this.preview = res; this.busy = ""; this.render(); this.shadowRoot.querySelector("#preview")?.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  // Save asks first: the server counts what would go, then a person says yes. Nothing is changed before that.
  async review() {
    const key = `${this.base}:${this.draft()}`;
    if ((this.counting && this.counting.key !== key) || this.previewing) { this.msg = "A count is still running. Try again when it's done."; return this.render(); }
    const mine = (this.ask = { since: Date.now() }); this.msg = ""; this.render(); this.shadowRoot.querySelector(".ask")?.focus();
    this.follow(mine);
    if (this.counting?.key !== key) this.counting = { key, run: this.ws("preview", { policy: this.clean() }) }; // pressed again while it counts the same: wait for that one
    const count = this.counting;
    try { mine.res = await count.run; } catch (x) { mine.err = x?.message || "The connection to Home Assistant was lost."; } finally { if (this.counting === count) this.counting = null; }
    if (this.ask !== mine) return; // went back meanwhile
    this.render(); this.shadowRoot.querySelector(".ask")?.focus();
  }
  took(ms) { const s = Math.round(ms / 1000); return s < 60 ? `${s} seconds` : `${Math.floor(s / 60)} min ${s % 60} s`; }
  // How far the count is, asked every 2 seconds. Its answer is also the sign of life: without one for 15 seconds, that is said.
  follow(a) {
    clearInterval(this.clock); a.heard = Date.now(); let asked = false;
    const tick = async () => {
      if (a.res || a.err || (this.ask && this.ask !== a)) return clearInterval(this.clock);
      this.told(a); if (asked) return; asked = true;
      try { const r = await this.ws("progress"); a.heard = Date.now(); if (r?.progress) a.step = r.progress; } catch {} finally { asked = false; }
      if (!a.res && !a.err) this.told(a);
    };
    this.clock = setInterval(tick, 2000); tick();
  }
  told(a) {
    const bar = this.shadowRoot.querySelector("#bar"), el = this.shadowRoot.querySelector("#waited"), step = this.shadowRoot.querySelector("#step"); if (el) el.textContent = this.waited(a);
    if (step) step.textContent = a.step?.text || "Getting ready"; if (bar && a.step) bar.value = a.step.percent;
    const foot = this.previewing && this.shadowRoot.querySelector("#pct"); if (foot) foot.textContent = ` ${a.step ? `${a.step.percent}%, ` : ""}${this.waited(a)}`;
  }
  waited(a) { const quiet = Date.now() - (a.heard || Date.now()); return `${this.took(Date.now() - a.since)}. ${quiet > 15000 ? `Home Assistant hasn't answered for ${this.took(quiet)}.` : "Still working."}`; }
  back() { this.ask = null; this.render(); this.shadowRoot.querySelector('.foot [data-a="save"]')?.focus(); }
  changed() { this.preview = null; if (!this.working && !this.previewing && !this.counting) this.busy = ""; this.msg = ""; this.resolve(); }  // a count still running stays said  // what the server is doing goes on

  label(m) {
    if (m.type === "area") return this.d.areas[m.value] || m.value;
    if (m.type === "device") return this.d.devices[m.value]?.name || m.value;
    if (m.type === "kind") return this.d.kinds.find((k) => k[0] === m.value)?.[1] || m.value;
    if (m.type === "integration") return this.d.integrations[m.value] || m.value;
    if (m.type === "entity") return this.ent.get(m.value)?.name ? `${this.ent.get(m.value).name} (${m.value})` : m.value;
    return m.value;
  }
  assign(type, value, gid) {
    for (const g of this.p.groups) g.members = g.members.filter((m) => !(m.type === type && m.value === value));
    if (gid) this.p.groups.find((g) => g.id === gid)?.members.push({ type, value });
    this.changed();
  }
  direct(type, value) { return this.p.groups.find((g) => g.members.some((m) => m.type === type && m.value === value))?.id || ""; }

  async act(e, ev) {
    const t = e.target.closest("[data-a]"); if (!t) return;
    const a = t.dataset.a, v = t.value;
    const on = t.matches("select,input") ? (t.matches("[data-live]") ? "input" : "change") : "click";
    if (ev !== on) return;
    const g = t.dataset.g && this.p.groups.find((x) => x.id === t.dataset.g);
    if (a === "mode") { this.mode = t.dataset.v; try { localStorage.setItem("history-tiers-mode", this.mode); } catch {} this.render(); this.scrollIntoView(); }
    else if (a === "tab") { this.tab = t.dataset.v; this.render(); }
    else if (a === "peek") { this.opened = this.opened === t.dataset.v ? null : t.dataset.v; this.iq = ""; this.ilimit = 30; this.render(); }
    else if (a === "iq") { this.iq = v; this.ilimit = 30; clearTimeout(this.it); this.it = setTimeout(() => this.render(), 150); }
    else if (a === "imore") { this.ilimit += 60; this.render(); }
    else if (a === "move") { if (!v) return; const ids = t.dataset.t === "device" ? this.movable.get(t.dataset.v) : [t.dataset.v]; for (const id of ids) { const auto = this.ent.get(id).kind; if (v === "auto" || v === auto) delete this.p.moved[id]; else this.p.moved[id] = v; } this.changed(); }
    else if (a === "bucket") this.bucketSet(t.dataset.t, t.dataset.v, v);
    else if (a === "by") { this.by = t.dataset.v; this.path = []; this.q = ""; this.limit = 60; this.render(); }
    else if (a === "open") { this.path.push({ type: t.dataset.t, value: t.dataset.v }); this.limit = 60; this.render(); }
    else if (a === "crumb") { this.path.length = +t.dataset.v; this.render(); }
    else if (a === "more") { this.limit += 100; this.render(); }
    else if (a === "q") { this.q = v; this.limit = 60; clearTimeout(this.qt); this.qt = setTimeout(() => this.render(), 150); }
    else if (a === "assign") this.assign(t.dataset.t, t.dataset.v, v);
    else if (a === "chip") this.assign(t.dataset.t, t.dataset.v, "");
    else if (a === "name") { g.name = v; this.changed(); }
    else if (a === "days") { if (v === "custom") { g.custom = true; if (typeof g.days === "number") this.render(); else { g.days = 365; this.changed(); } } else { delete g.custom; g.days = v === "" ? null : +v; this.changed(); } }
    else if (a === "sp") { const k = t.dataset.k; this.p.space[k] = t.type === "number" ? +v : v; this.changed(); }
    else if (a === "untested") { this.p.trim_untested = t.checked; this.changed(); }
    else if (a === "daysn") { g.days = +v; this.changed(); }
    else if (a === "def") { this.p.default_days = +v; this.changed(); }
    else if (a === "shared") { this.p.events_days = +v; this.p.stats_days = +v; this.changed(); }
    else if (a === "evdays") { this.p.events_days = +v; this.changed(); }  // apart in Advanced
    else if (a === "stdays") { this.p.stats_days = +v; this.changed(); }
    else if (a === "time") { this.p.time = v; this.changed(); }
    else if (a === "addg") { this.newGroup(); this.changed(); }
    else if (a === "delg") { this.p.groups = this.p.groups.filter((x) => x !== g); this.changed(); }
    else if (a === "refresh") { if (this.busy || this.working || this.previewing || this.counting) return; this.load(true); }  // one count at a time
    else if (a === "undo") { this.take(this.d, false); this.changed(); }
    else if (a === "preview") this.look();
    else if (a === "save") { if (this.previewing || this.working) return; this.review(); }  // not next to a preview's count; review() waits for its own
    else if (a === "askno") this.back();
    else if (a === "enable" || a === "keepoff" || a === "disable") {
      const ask = a === "disable" ? null : this.ask; if (ask ? ask.saving || !ask.res : a !== "disable") return; // never without the answer on screen
      const p = a === "disable" ? structuredClone(this.d.policy) : this.clean(), keepDraft = a === "disable" && this.dirty ? this.clean() : null, old = this.from === JSON.stringify(this.d.policy) ? null : [this.from, this.base]; /* a draft made before another tab saved, or before a rename that came in meanwhile, stays outdated */ p.enabled = a === "enable"; const was = [this.from, this.base];
      if (ask) { ask.saving = true; this.render(); }
      try { this.take(await this.ws("save", { policy: p, rev: a === "disable" ? this.d.rev : this.base, ...(p.enabled ? { preview: ask.res.digest } : {}) })); if (keepDraft) { this.p = { ...keepDraft, enabled: false }; if (old || JSON.stringify(this.d.policy) !== JSON.stringify(p)) [this.from, this.base] = old || was; } this.preview = this.ask = null; this.msg = ""; }
      catch (x) { const why = x?.message || "The connection to Home Assistant was lost, so it isn't sure this was saved. Load the page again."; if (ask && !/Load/.test(why)) { ask.saving = false; ask.res = null; ask.err = why; ask.refused = true; } else { this.ask = null; this.msg = why; } this.render(); return; }
      await this.resolve();
    }
    else if (a === "run") { if (this.working || this.previewing || this.counting) return; this.working = true; this.busy = "Handing the work to the recorder…"; this.render(); let bad = ""; try { await this.ws("run", { rev: this.d.rev }); } catch (x) { bad = x.message; } this.busy = ""; this.working = false; this.preview = null; await this.load(false, true); this.msg = bad; this.render(); }
    else if (a === "testalert") { this.tested = "Sending…"; this.render(); try { await this.ws("test_alert", { to: this.p.space.alert_to }); this.tested = "Sent. If it didn't arrive, check that service."; } catch (x) { this.tested = x.message; } this.render(); }
    else if (a === "newpage") location.reload();
    else if (a === "reload") { this.msg = ""; this.preview = null; this.p = structuredClone(this.d.policy); await this.load(); }
    else if (a === "held") {
      const shown = this.d.held.map(({ id, promised, now }) => ({ id, promised, now })), key = JSON.stringify(shown);
      if (this.busy || this.working || this.previewing || this.counting) return;  // one count at a time: on a large database it takes minutes
      const working = (text) => { this.working = true; this.busy = text; this.render(); };
      if (this.cost?.key !== key) { working("Counting what would go. On a large database this can take a few minutes…"); try { this.cost = { key, ...(await this.ws("held_cost", { ids: shown.map((x) => x.id) })) }; } catch (x) { this.msg = x.message; } this.working = false; this.busy = ""; return this.render(); }
      const { answer } = this.cost; this.cost = null; working("Saving…"); try { this.take(await this.ws("accept_held", { shown, answer }), this.dirty); this.msg = ""; } catch (x) { this.msg = x.message; try { this.take(await this.ws("overview"), this.dirty); } catch {} } this.working = false; this.busy = ""; this.resolve();
    }
    else if (a === "keepheld") { this.cost = null; this.render(); }
  }
  clean() { const p = structuredClone(this.p); p.groups.forEach((g) => delete g.custom); return p; }
  newGroup() { let n = 1; while (this.p.groups.some((x) => x.id === `group_${n}`)) n++; this.p.groups.push({ id: `group_${n}`, name: this.freeName(`Group ${n}`), days: 365, members: [] }); return `group_${n}`; }
  freeName(name) { let n = 1, x = name; while (this.p.groups.some((g) => g.name === x)) x = `${name} (${++n})`; return x; }

  // Simple view: one keep time per category or integration. Behind it are ordinary groups, so both views show the same settings.
  bucketSet(type, value, v) {
    for (const g of this.p.groups) g.members = g.members.filter((m) => !(m.type === type && m.value === value));
    if (v !== "") {
      const days = v === "forever" ? null : +v, plain = (x) => x.days === days;
      let g = this.p.groups.find((x) => plain(x) && x.members.every((m) => m.type === "kind" || m.type === "integration")) || this.p.groups.find(plain);
      if (!g) { g = { id: `b_${v}`, name: this.freeName(span(days)), days, members: [] }; while (this.p.groups.some((x) => x.id === g.id)) g.id += "x"; this.p.groups.push(g); }
      g.members.push({ type, value });
    }
    this.p.groups = this.p.groups.filter((g) => g.members.length || !g.id.startsWith("b_"));
    this.changed();
  }
  kindOf(e) { return this.p.moved[e.id] || e.kind; }
  // What is in one category, busiest first, grouped by device, each with a way out
  inside(kind) {
    const name = (k) => this.d.kinds.find((x) => x[0] === k)[1], q = this.iq.trim().toLowerCase();
    let list = this.d.entities.filter((e) => this.kindOf(e) === kind); const total = list.length;
    if (q) list = list.filter((e) => [e.id, e.name, this.d.devices[e.device]?.name].some((x) => x && x.toLowerCase().includes(q)));
    const away = this.d.entities.filter((e) => e.kind === kind && this.kindOf(e) !== kind);
    const opts = (e) => `<option value="">Move to…</option>${this.d.kinds.filter(([k]) => k !== kind).map(([k, n]) => `<option value="${k}">${esc(n)}${e && k === e.kind ? " (automatic)" : ""}</option>`).join("")}`;
    const groups = new Map(); for (const e of list) { const k = e.device || e.id; (groups.get(k) || groups.set(k, []).get(k)).push(e); }
    const sorted = [...groups].map(([k, l]) => [k, l.sort((a, b) => b.day_bytes - a.day_bytes), l.reduce((n, e) => n + e.day_bytes, 0)]).sort((a, b) => b[2] - a[2]);
    let left = this.ilimit, shown = 0, html = ""; this.movable = new Map([...groups].map(([k, l]) => [k, l.map((e) => e.id)]));  // what "Move all" says is what it moves, also in a search
    for (const [k, l] of sorted) {
      if (left <= 0) break;
      const dev = this.d.devices[k]?.name;
      if (dev && l.length > 1) html += `<div class="dev head"><div class="name">${esc(dev)}<div class="sub">${l.length} entities</div></div><select data-a="move" data-t="device" data-v="${esc(k)}" aria-label="Move all ${l.length} of ${esc(dev)}">${opts().replace("Move to…", `Move all ${l.length} to…`)}</select></div>`;
      for (const e of l.slice(0, left)) { html += `<div class="dev"><div class="name">${esc(e.name)}<div class="sub">${dev && l.length === 1 ? `${esc(dev)} · ` : ""}${esc(e.id)}${this.p.moved[e.id] ? ` · <span style="color:var(--primary-text-color)">moved here by you</span>` : ""}${e.gone ? " · no longer exists" : ""}</div></div><select data-a="move" data-t="entity" data-v="${esc(e.id)}" aria-label="Move ${esc(e.name)}">${opts(e)}</select></div>`; shown++; }
      left -= l.length;
    }
    return `<div class="inside">${total > 12 || q ? `<input type="search" data-a="iq" data-live placeholder="Search in ${esc(name(kind).toLowerCase())}" aria-label="Search in this category" value="${esc(this.iq)}" style="width:100%;margin-bottom:6px">` : ""}${html || `<div class="sub">${q ? "Nothing matches." : "Nothing in here."}</div>`}${shown < list.length ? `<button data-a="imore" style="margin-top:8px">Show more (${num(list.length - shown)})</button>` : ""}
    ${away.length ? `<div class="sub" style="margin-top:8px;border-top:1px solid var(--divider-color);padding-top:8px">You moved ${away.length} out of here: ${away.slice(0, 6).map((e) => `${esc(e.name)} <button style="min-height:24px;padding:0 8px" data-a="move" data-t="entity" data-v="${esc(e.id)}" value="auto" aria-label="Bring back ${esc(e.name)}">Bring back</button>`).join(" ")}${away.length > 6 ? "…" : ""}</div>` : ""}</div>`;
  }
  easy() {
    const ICON = { location: "map-marker", doors: "door", climate: "thermometer", energy: "flash", cameras: "cctv", lights: "lightbulb", media: "speaker", routines: "robot", other: "dots-horizontal", noise: "signal" };
    const s = this.d.space, all = this.d.entities, agg = new Map();
    for (const e of all) { const k = this.tab === "kind" ? this.kindOf(e) : e.integration; if (!k) continue; const a = agg.get(k) || agg.set(k, { n: 0, b: 0, d: new Set(), h: new Set() }).get(k); a.n++; if (this.r?.[e.id] && e.id !== this.d.own) { a.d.add(this.r[e.id][1]); a.h.add(this.keptDays(e.id)); } a.b += e.day_bytes; }
    const pickd = (type, k) => this.p.groups.find((g) => g.members.some((m) => m.type === type && m.value === k));
    for (const [k] of this.tab === "kind" ? this.d.kinds : []) if (!agg.has(k)) agg.set(k, { n: 0, b: 0, d: new Set(), h: new Set() });
    const rows = this.tab === "kind" ? this.d.kinds.filter(([k]) => agg.get(k).n || this.opened === k || pickd("kind", k) || all.some((e) => e.kind === k)).map(([k, n, ex]) => [k, n, ex, ICON[k]]) : [...agg].sort((a, b) => b[1].b - a[1].b).map(([k]) => [k, this.d.integrations[k] || k, "", "puzzle"]);
    const opt = [30, 60, 90, 180, 365, 730, 1095, 1825, 3650, null];
    const sel = (type, k, name) => { const g = pickd(type, k), list = g && !opt.includes(g.days) ? [...opt, g.days] : opt; return `<select data-a="bucket" data-t="${type}" data-v="${esc(k)}" aria-label="Keep ${esc(name)} for"><option value="">${[...agg.get(k).d].some((d) => d !== this.p.default_days) && !g ? "Not picked here" : `Like the rest (${span(this.p.default_days)})`}</option>${list.map((d) => `<option value="${d === null ? "forever" : d}" ${g && g.days === d ? "selected" : ""}>${span(d)}</option>`).join("")}</select>`; };
    const len = (d) => (typeof d === "number" ? d : Infinity);
    const real = (k) => { const g = pickd(this.tab, k), ds = [...agg.get(k).h].sort((a, b) => len(a) - len(b)); if (!ds.length || (ds.length === 1 && ds[0] === (g ? g.days : this.p.default_days))) return ""; return ` · <span style="color:var(--primary-text-color)">kept ${ds.length > 1 ? `${span(ds[0]).toLowerCase()} to ${span(ds.at(-1)).toLowerCase()}` : span(ds[0]).toLowerCase()}</span>`; };
    const extra = this.p.groups.reduce((n, g) => n + g.members.filter((m) => m.type !== "kind" && m.type !== "integration").length, 0);
    // Size in five years if nothing changes: what each entity writes a day, for as long as it is kept
    // plus what is there today and stays, and what isn't entities: averages and events
    let five = 0, known = 0; for (const e of all) { const x = this.keptDays(e.id), d = typeof x === "number" ? x : Infinity, age = e.oldest ? Math.max(1, Date.now() / 864e5 - e.oldest / 86400) : 1; known += e.bytes; five += e.day_bytes * Math.min(1825, d) + e.bytes * Math.min(1, Math.max(0, (d - 1825) / age)); }
    for (const [what, name, days] of [["events", "!events", this.p.events_days], ["stats", "!stats", this.p.stats_days], ["hourly", "", Infinity]]) {
      const e = this.d.shared?.[what]; if (!e) continue;
      const h = this.d.held.find((x) => x.id === name)?.promised[0], d = h === undefined ? days : h ?? Infinity, age = e.oldest ? Math.max(1, Date.now() / 864e5 - e.oldest / 86400) : 1;
      known += e.bytes; five += e.day_bytes * Math.min(1825, d) + e.bytes * Math.min(1, Math.max(0, (d - 1825) / age));
    }
    five += Math.max(0, (s.size?.live || 0) - known);
    const other = this.tab === "kind" ? this.p.groups.some((g) => g.members.some((m) => m.type === "integration")) : true;
    return `${this.figures(five)}
    <div class="card easy"><h2>What do you want to look back on?</h2><div class="sub">${this.p.default_days < ALL ? "Pick how long to keep what matters to you. Everything else goes after a while, so your disk doesn't fill up." : "Everything is kept for 100 years until you choose otherwise. Set a shorter time for the rest, for one category, or both."} Tap a name to see what's in it.</div>
    <div class="pick" style="border-top:0;margin-top:8px"><ha-icon icon="mdi:history"></ha-icon><div><div class="t">The rest</div><div class="sub">Anything you don't pick below</div></div><select data-a="def" aria-label="Keep the rest for">${[...new Set([...DAYS, this.p.default_days])].sort((a, b) => a - b).map((d) => `<option value="${d}" ${d === this.p.default_days ? "selected" : ""}>${span(d)}</option>`).join("")}</select></div>
    <div class="pick"><ha-icon icon="mdi:notebook-outline"></ha-icon><div><div class="t">Events and 5-minute averages</div><div class="sub">All recorded events, the logbook's included. One time for everything, also for what you keep for years. Hourly averages are never deleted.</div></div>${this.sharedPick()}</div>
    <div class="row tabs" style="margin:12px 0 8px" role="group" aria-label="Choose by"><button data-a="tab" data-v="kind" aria-pressed="${this.tab === "kind"}">By what it is</button><button data-a="tab" data-v="integration" aria-pressed="${this.tab === "integration"}">By integration</button></div>
    ${this.tab === "integration" ? `<div class="sub" style="margin-bottom:8px">If something is in both lists, the longer time counts. ${pickd("kind", "noise") ? "Technical noise keeps its own time either way." : `Technical noise (signal strength, last seen) is kept as long as the rest of its integration, until you pick a time for it under "By what it is".`}</div>` : ""}
    ${rows.map(([k, n, ex, ic]) => `<div class="pick ${pickd(this.tab, k) ? "" : "off"}"><ha-icon icon="mdi:${ic}"></ha-icon><div><div class="t">${this.tab === "kind" ? `<button data-a="peek" data-v="${k}" aria-expanded="${this.opened === k}">${esc(n)} ${this.opened === k ? "⌄" : "›"}</button>` : esc(n)}</div><div class="sub">${ex ? `${esc(ex)} · ` : ""}${num(agg.get(k).n)} ${agg.get(k).n === 1 ? "entity" : "entities"} · ${size(agg.get(k).b * 365)} a year${real(k)}</div></div>${sel(this.tab, k, n)}</div>${this.tab === "kind" && this.opened === k ? this.inside(k) : ""}`).join("")}
    ${extra ? `<div class="sub" style="border-top:1px solid var(--divider-color);padding-top:12px">${num(extra)} more detailed ${extra === 1 ? "rule applies" : "rules apply"}. <button data-a="mode" data-v="advanced">See them in Advanced</button></div>` : this.tab === "kind" && other ? `<div class="sub" style="border-top:1px solid var(--divider-color);padding-top:12px">You also picked some integrations. The longer time counts.</div>` : ""}</div>`;
  }
  promise([days]) { return span(days); }  // the second number was the fewest days a cut for space could leave: there are no such cuts any more
  sharedPick() { const o = [...new Set([...DAYS, this.p.events_days, this.p.stats_days])].sort((a, b) => a - b), same = this.p.events_days === this.p.stats_days; return `<select data-a="shared" aria-label="Keep events and 5-minute averages for">${same ? "" : `<option selected disabled>${span(this.p.events_days)} and ${span(this.p.stats_days).toLowerCase()}</option>`}${o.map((d) => `<option value="${d}" ${same && d === this.p.events_days ? "selected" : ""}>${span(d)}</option>`).join("")}</select>`; }
  // Simple: the database and its disk at a glance. What takes the room, and the alerts, are in Advanced
  figures(five) {
    const s = this.d.space, z = s.size, fresh = z && z.measured !== false, seen = z && z.disk_total != null && z.disk_free != null;
    if (s.growth === null && !this.d.entities.some((e) => e.rows)) return `<div class="card easy"><h2>The forecast waits for the count</h2><div class="sub">The rows are being counted${fresh ? `; the database is ${size(z.file)} now` : ""}. Load the page again in a few minutes.</div></div>`;
    const told = this.level(), off = this.d.policy.enabled && !this.d.waits ? "" : " without trimming";
    const when = s.level !== "ok" || s.growth == null ? "" : this.dirty ? ", save to check the warning again" : s.days == null ? ", no warning expected" : `, warning in ${until(s.days)}${off}`;
    const fig = (big, text) => `<div><b>${big}</b><span class="sub">${text}</span></div>`;
    return `<div class="card easy"><h2>Database and disk</h2>
    <div class="figs">${fresh ? fig(size(z.file), "database now") : ""}${s.growth == null ? "" : fig(size(s.growth), "more every day right now")}${fig(size(five), "in five years, with your choices below")}${seen ? fig(`${Math.round((100 * (z.disk_total - z.disk_free)) / z.disk_total)}% full`, `disk${when}`) : ""}</div>
    ${told && (s.level !== "soon" || !this.dirty) ? `<div class="note ${s.level === "soon" ? "" : "bad"}" style="margin:12px 0" role="status">${told}</div>` : ""}${seen ? this.diskBar() : ""}
    <div class="sub" style="margin-top:10px">Nothing is deleted to save space: you get a warning, and decide what to keep shorter. <button class="link" data-a="mode" data-v="advanced">What takes the space, and alerts</button></div></div>`;
  }
  level() { const s = this.d.space; return { soon: `The warning is reached in ${until(s.days) || "a few days"}.`, full: "The warning you set is reached.", disk: "The disk is almost full.", unknown: "The database runs on another machine, so its disk can't be seen from here and the disk warning can't be checked." }[s.level]; }
  bar(items, all, line) { return `<div class="disk" role="img" aria-label="${esc(items.filter((x) => x[1] > 0).map((x) => `${x[0]} ${size(x[1])}`).join(", "))}">${items.filter((x) => x[1] > 0 && x[2]).map((x) => `<i style="width:${(100 * x[1]) / all}%;background:${x[2]}" title="${esc(x[0])}: ${size(x[1])}"></i>`).join("")}${line > 0 ? `<b style="left:min(${(100 * line) / all}%,calc(100% - 2px))" title="Warning"></b>` : ""}</div>`; }
  keys(items) { return items.filter((x) => x[1] > 0 && x[2]).map((x) => `<span class="key"><i style="background:${x[2]}"></i>${esc(x[0])} ${size(x[1])}</span>`).join(""); }
  // The whole disk: history, the rest, and where the warning is
  diskBar() {
    const z = this.d.space.size, fresh = z.measured !== false, db = fresh ? z.file : 0, percent = this.p.space.percent;
    const used = [["History database", db, "var(--primary-color)"], [fresh ? "Other files" : "Used", z.disk_total - z.disk_free - db, "#9e9e9e"]];
    return `${this.bar(used, z.disk_total, (z.disk_total * percent) / 100)}<div>${this.keys([...used, ["Free", z.disk_free, "var(--secondary-background-color)"]])}<span class="key"><i class="line"></i>Warning at ${percent}% full</span></div>`;
  }
  // Alerts only: this card says what history takes and when the chosen line is reached. Nothing is deleted for space.
  diskCard() {
    const s = this.d.space, sz = s.size, sp = this.p.space; if (!sz) return "";
    const fresh = sz.measured !== false, z = fresh ? sz : { ...sz, file: 0, reusable: 0, live: 0 };  // figures that couldn't be measured aren't shown as now
    const bytes = {}; for (const e of this.d.entities) { const g = this.r?.[e.id]?.[0] ?? ""; bytes[g] = (bytes[g] || 0) + e.bytes; }
    const parts = [...this.p.groups.map((g) => [g.id, g.name]), ["", "Everything else"]].map(([id, n], i) => [n, bytes[id] || 0, SHADES[i % SHADES.length]]);
    const known = parts.reduce((a, x) => a + x[1], 0); parts.push(["Statistics and events", Math.max(0, z.live - known), "#9e9e9e"]); if (z.reusable > z.file / 50) parts.push(["Reusable room in the database", z.reusable, "#cfd8dc"]);
    const db = z.file, seen = z.disk_total != null && z.disk_free != null;
    const draft = sp.percent !== this.d.policy.space?.percent;  // the level is about the saved warning
    const level = draft ? "Save to check this warning." : this.level();
    return `<div class="card"><h2>Disk space</h2><div class="sub">${fresh ? `History takes ${size(z.live)}${db - z.live > db / 10 ? ` (the database file is ${size(db)})` : ""}${s.growth == null ? `. ${s.counting ? "The rows are being counted, so the growth isn't known yet" : "The growth isn't known yet"}: the two-week warning waits for it.` : `, growing ${size(s.growth)} a day.`}${!draft && s.level === "ok" && s.growth != null ? (s.days == null ? " The warning isn't expected to be reached." : ` The warning is reached in ${until(s.days)}.`) : ""}` : "The history database can't be measured right now, so only the disk is shown."}</div>
    ${level ? `<div class="note ${s.level === "soon" || draft ? "" : "bad"}" style="margin-top:12px" role="status">${level}</div>` : ""}
    ${seen ? `${this.diskBar()}${fresh ? `<div class="sub" style="margin-top:12px">Inside the database</div>` : ""}` : s.level === "unknown" ? "" : `<div class="sub" style="margin:12px 0">The database is on another machine, so its disk can't be seen from here.</div>`}
    ${fresh ? `${this.bar(parts, Math.max(db, known))}<div>${this.keys(parts)}</div>` : ""}
    ${z.reusable > db / 10 ? `<div class="sub" style="margin-top:8px">Deleting makes room inside the database (${size(z.reusable)} now) that new history uses first; to give it back to the disk, a repack can be run by hand (Developer tools, action <code>recorder.purge</code> with keep days 36500 and repack on), which needs room for a second copy.</div>` : ""}
    <div class="sub" style="margin-top:8px">Nothing is deleted to save space: you get a warning, and decide what to keep shorter.</div>
    <div style="margin-top:16px"><label class="row">Warn me when the disk is <input type="number" min="10" max="99" step="any" style="width:76px" data-a="sp" data-k="percent" value="${sp.percent}" aria-label="Percent full"> % full</label>
      <div class="row" style="margin-top:8px"><label>Send alerts to <select data-a="sp" data-k="alert_to"><option value="">Repairs only</option>${[...new Set([...s.notify, ...(sp.alert_to ? [sp.alert_to] : [])])].map((n) => `<option ${n === sp.alert_to ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label><button data-a="testalert" ${!sp.alert_to ? "disabled" : ""}>Send a test</button>${this.tested ? `<span class="sub" role="status">${esc(this.tested)}</span>` : ""}</div>
      <div class="sub" style="margin-top:4px">One message per step up. "Almost full" is sent again every day while it lasts.</div></div></div>`;
  }
  groupSelect(type, value) {
    const cur = this.direct(type, value);
    return `<select data-a="assign" data-t="${type}" data-v="${esc(value)}" aria-label="Group"><option value="">${type === "entity" ? "Follow its device or room" : "No rule here"}</option>${this.p.groups.map((g) => `<option value="${esc(g.id)}" ${g.id === cur ? "selected" : ""}>${esc(g.name)}</option>`).join("")}</select>`;
  }
  kept(list) {
    if (!this.r) return "";
    list = list.filter((e) => e.id !== this.d.own); if (!list.length) return "always, History Tiers needs it";  // its own number is never trimmed, and says nothing about the rest
    const names = new Set(list.map((e) => this.r[e.id]?.[0] ?? null));
    if (names.size > 1) return `mixed: ${[...names].map((n) => esc(this.gname(n))).join(", ")}`;
    const r = this.r[list[0].id]; if (!r) return "";
    const held = [...new Set(list.map((e) => this.keptDays(e.id)))].filter((d) => d !== r[1]);  // promised longer before, so it stays longer
    const g = this.gname(r[0]), s = span(r[1]);
    return `${esc(g)}${g.toLowerCase() === s.toLowerCase() ? "" : `, ${s.toLowerCase()}`}${held.length ? ` (${list.length === 1 ? "" : "some "}still ${held.length === 1 ? span(held[0]).toLowerCase() : "longer"}, as promised before)` : ""}`;
  }
  keptDays(id) { const r = this.r?.[id]; return r?.length > 3 ? r[3] : r?.[1]; }  // how long it is really kept, promises included
  gname(id) { return id === null ? "Everything else" : this.p.groups.find((g) => g.id === id)?.name ?? "?"; }
  bucket(type, e) { return type === "area" ? e.area || "" : type === "device" ? e.device || "" : e.integration || ""; }

  browse() {
    const q = this.q.trim().toLowerCase(); let list = this.d.entities;
    for (const s of this.path) list = list.filter((e) => this.bucket(s.type, e) === s.value);
    if (q) list = list.filter((e) => [e.id, e.name, e.integration, this.d.devices[e.device]?.name, this.d.areas[e.area]].some((x) => x && x.toLowerCase().includes(q)));
    const last = this.path.at(-1)?.type; let level = q ? "entity" : !last ? this.by : last === "device" ? "entity" : "device";
    let rows;
    if (level === "entity") rows = list.map((e) => ({ type: "entity", value: e.id, name: e.name, sub: `${e.id}${e.gone ? " · no longer exists" : ""}`, list: [e] }));
    else {
      const m = new Map(); for (const e of list) { const k = this.bucket(level, e); (m.get(k) || m.set(k, []).get(k)).push(e); }
      rows = [];
      for (const [k, l] of m) {
        if (k === "" && level === "device" && last) { rows.push(...l.map((e) => ({ type: "entity", value: e.id, name: e.name, sub: e.id, list: [e] }))); continue; }
        const name = k === "" ? { area: "No room", device: "No device", integration: "No integration" }[level] : level === "area" ? this.d.areas[k] : level === "device" ? this.d.devices[k]?.name : k;
        rows.push({ type: level, value: k, name, sub: `${l.length} ${l.length === 1 ? "entity" : "entities"}`, list: l, open: true });
      }
    }
    rows.forEach((r) => (r.day = r.list.reduce((s, e) => s + e.day, 0))); rows.sort((a, b) => b.day - a.day);
    const top = Math.max(1, ...rows.map((r) => r.day));
    const crumb = this.path.length ? `<div class="crumbs"><button data-a="crumb" data-v="0">All</button>${this.path.map((s, i) => `› <button data-a="crumb" data-v="${i + 1}">${esc(s.value === "" ? "None" : this.label(s))}</button>`).join("")}</div>` : "";
    return `<div class="row tabs" role="group" aria-label="Browse by">${[["area", "Rooms"], ["device", "Devices"], ["integration", "Integrations"]].map(([k, n]) => `<button data-a="by" data-v="${k}" aria-pressed="${this.by === k && !q}">${n}</button>`).join("")}<input class="grow" type="search" data-a="q" data-live placeholder="Search" aria-label="Search" value="${esc(this.q)}"></div>${crumb}
    <div style="margin-top:8px">${rows.slice(0, this.limit).map((r) => `<div class="item"><div class="name">${r.open ? `<button class="open" data-a="open" data-t="${r.type}" data-v="${esc(r.value)}">${esc(r.name)} ›</button>` : `<div style="font-weight:500">${esc(r.name)}</div>`}<div class="sub">${esc(r.sub)}</div><div class="sub">Kept: ${this.kept(r.list)}</div></div><div><div class="bar"><i style="width:${(100 * r.day) / top}%"></i></div><div class="sub">${num(r.day)} rows a day</div></div>${r.value === "" ? "<div></div>" : this.groupSelect(r.type, r.value)}</div>`).join("") || `<p class="sub">Nothing matches.</p>`}</div>${rows.length > this.limit ? `<button data-a="more">Show more (${rows.length - this.limit})</button>` : ""}`;
  }
  askBox() {
    const a = this.ask, d = this.d, r = a.res, box = (body, ends) => `<div class="veil"><div class="ask" role="dialog" aria-modal="true" aria-labelledby="asktitle" tabindex="-1"><div>${body}</div><div class="ends">${ends}</div></div></div>`, no = `<button data-a="askno" ${a.saving ? "disabled" : ""}>Back</button>`;
    if (a.err) return box(`<h2 id="asktitle">${a.refused ? "Not saved" : "This couldn't be checked"}</h2><p role="alert">${esc(a.err)}</p><p class="sub">Nothing was changed.</p>`, `${no}<button class="main" data-a="save">Check again</button>`);
    if (!r) return box(`<h2 id="asktitle">Checking what this would do…</h2><p>Every row that would be deleted is counted, so this can take minutes on a large database. Nothing is changed or deleted meanwhile.</p><progress id="bar" max="100" value="${a.step?.percent || 0}" aria-label="How far the count is"></progress><p class="sub"><span id="step">${esc(a.step?.text || "Getting ready")}</span><br><span id="waited">${this.waited(a)}</span></p>`, no);
    const on = d.policy.enabled, short = d.recorder.keep_days < d.needed, all = r.total + r.events + r.stats, when = (iso) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    const day = (days) => new Date(new Date(r.at) - days * 864e5).toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });
    const label = (k) => ({ "!events": "Events", "!stats": "5-minute averages" })[k] || d.kinds.find((x) => x[0] === k)?.[1] || k;
    const order = (k) => (k[0] === "!" ? 99 : d.kinds.findIndex((x) => x[0] === k)), same = (c) => JSON.stringify(c.before) === JSON.stringify(c.after);
    const line = (c) => `<tr><td>${esc(label(c.kind))}${c.kind[0] === "!" ? "" : ` <span class="sub">· ${num(c.entities)} ${c.entities === 1 ? "entity" : "entities"}</span>`}<div class="sub">${same(c) ? `Kept ${this.promise(c.after).toLowerCase()}` : `${c.before ? this.promise(c.before) : "Unknown"} → <b style="color:var(--primary-text-color)">${this.promise(c.after).toLowerCase()}</b>`}${c.delete && typeof c.after[0] === "number" ? ` · everything before ${day(c.after[0])} goes` : ""}</div></td><td>${c.delete ? `<b class="no">−${num(c.delete)}</b>` : "0"}</td></tr>`;
    const list = [...r.changes].sort((x, y) => order(x.kind) - order(y.kind)), hot = list.filter((c) => c.delete || !same(c)), calm = list.filter((c) => !c.delete && same(c));
    const body = `<h2 id="asktitle">${on ? "Save this?" : "What should happen?"}</h2>
    <p>${on ? "" : "If you turn trimming on: "}${all ? `<b>${num(all)} rows ${on ? "will" : "would"} be deleted</b>, about ${size(r.bytes + r.shared_bytes)}: ${num(r.total)} of ${num(r.rows)} history rows, ${num(r.events)} events and ${num(r.stats)} 5-minute averages, counted as of now.` : `<b>Nothing is old enough to be deleted now.</b>`}</p>
    <p class="sub">${r.stops.length || d.clock_wait ? "Trimming waits for now, see below. After that it runs" : `First run: ${when(r.next)}, then`} every night, with what has become too old by then. Let your daily backup, database included, finish before that time. ${all ? "Deleted history can't be brought back, except from a backup. " : ""}Hourly averages are never deleted.</p>
    ${r.stops.map((x) => `<div class="note">${esc(x)}</div>`).join("")}${d.clock_wait ? `<div class="note">The computer's clock moved by days, so trimming waits until ${when(d.clock_wait)}.</div>` : ""}
    ${short ? `<div class="note bad">${on ? "Trimming can't stay on yet, but you can save your choices with it turned off." : "Trimming can't be turned on yet, but you can save your choices."} First put <code>purge_keep_days: ${d.needed}</code> under <code>recorder:</code> in configuration.yaml and restart.</div>` : ""}
    ${r.held ? `<div class="note">${num(r.held)} ${r.held === 1 ? "thing stays" : "things stay"} longer than these settings say, because that was promised before. The times below include that.</div>` : ""}
    ${this.p.time !== d.policy.time ? `<p>The nightly run moves from ${esc(d.policy.time)} to ${esc(this.p.time)}.</p>` : ""}
    <h3>${!hot.length ? "No keep time changes" : all ? "What changes or is deleted" : "What changes"}</h3>${hot.length ? `<table>${hot.map(line).join("")}</table>` : ""}
    ${calm.length ? `<details ${hot.length ? "" : "open"}><summary>Stays as it is (${num(calm.length)})</summary><table>${calm.map(line).join("")}</table></details>` : ""}
    ${r.each.length ? `<details><summary>Every entity that loses history (${num(r.each.length)})</summary><table>${r.each.map(([e, n, days]) => `<tr><td>${esc(this.ent.get(e)?.name || e)}<div class="sub">${esc(e)} · everything before ${day(days)}</div></td><td>−${num(n)}</td></tr>`).join("")}</table></details>` : ""}
    ${on ? "" : `<p class="sub">Save without trimming: your choices are kept and History tiers deletes nothing.${d.recorder.auto_purge && d.recorder.keep_days < 36500 ? ` The recorder goes on deleting everything older than ${span(d.recorder.keep_days).toLowerCase()}, as now.` : ""}</p>`}`;
    const off = a.saving ? "disabled" : "";
    return box(body, `${no}${on ? (short ? "" : `<button class="main" data-a="enable" ${off}>${all ? "Yes, save and delete this" : "Yes, save"}</button>`) + (short ? `<button class="main" data-a="keepoff" ${off}>Save and turn trimming off</button>` : "") : `<button ${short ? 'class="main"' : ""} data-a="keepoff" ${off}>Save without trimming</button>${short ? "" : `<button class="main" data-a="enable" ${off}>Save and trim every night</button>`}`}`);
  }
  daysPick(g) {
    const known = !g.custom && PRESETS.some((p) => p[0] === g.days);
    return `<select data-a="days" data-g="${esc(g.id)}" aria-label="Keep for">${PRESETS.map(([d, n]) => `<option value="${d ?? ""}" ${known && d === g.days ? "selected" : ""}>${n}</option>`).join("")}<option value="custom" ${known ? "" : "selected"}>Other…</option></select>${known ? "" : `<input type="number" min="1" max="36500" style="width:90px" data-a="daysn" data-g="${esc(g.id)}" value="${g.days ?? 365}" aria-label="Days"> days`}`;
  }
  render() {
    const easy = this.mode === "simple", root = this.shadowRoot, f = root.activeElement, keep = f?.dataset?.a && { a: f.dataset.a, g: f.dataset.g, v: f.dataset.v, k: f.dataset.k, s: f.selectionStart };
    if (!this.d) { root.innerHTML = `<style>${CSS}</style><header><ha-menu-button></ha-menu-button><h1>History tiers</h1></header><main><div class="card">${esc(this.msg || this.busy || "Loading…")}</div></main>`; return this.menu(); }
    const d = this.d, p = this.p, years = span(d.recorder.keep_days).toLowerCase(), todo = this.dirty || d.broken, shut = this.ask ? "inert" : "", locked = d.recorder.keep_days < d.needed; // settings that can't be trusted have to be saved, changed or not
    const per = {}, cnt = {}, grow = {}; for (const e of d.entities) { const g = this.r?.[e.id]?.[0] ?? ""; per[g] = (per[g] || 0) + e.day; grow[g] = (grow[g] || 0) + e.day_bytes; cnt[g] = (cnt[g] || 0) + 1; }
    root.innerHTML = `<style>${CSS}</style><header ${shut}><ha-menu-button></ha-menu-button><h1>History tiers</h1><div class="mode" role="group" aria-label="View"><button data-a="mode" data-v="simple" aria-pressed="${easy}">Simple</button><button data-a="mode" data-v="advanced" aria-pressed="${!easy}">Advanced</button></div></header>${d.started ? "" : `<div class="note" style="margin:16px auto 0;max-width:1168px">Home Assistant is still starting, so some entities are missing here. You can save once it's done. <button data-a="refresh">Check again</button></div>`}<main ${shut} ${easy ? 'style="max-width:892px"' : ""}>
    ${d.broken ? `<div class="note bad"><h2>Your saved settings can't be read</h2>${esc(d.broken)}. Nothing is trimmed. The choices below may not be yours. Check them and save. Before anything is saved you see what would happen.${d.guarding ? " The recorder's own cleanup is paused too, so don't disable or remove History tiers now." : ""}</div>` : ""}
    ${d.policy.trim_untested ? `<div class="note">Trimming also runs on Home Assistant versions the project hasn't checked yet. You can turn this off in Advanced.</div>` : ""}
    ${d.notes.map((n) => `<div class="note bad">${esc(n)}</div>`).join("")}
    ${locked && d.guarding && !d.broken ? `<div class="note bad"><h2>Set the recorder's limit back to 100 years</h2>It has to be 100 years, but it is ${years}. Trimming waits and the recorder's own cleanup is paused, so nothing is deleted. Put this in configuration.yaml and restart:<pre style="margin:8px 0;white-space:pre-wrap">recorder:\n  purge_keep_days: ${d.needed}</pre>${d.recorder.cleans ? `Don't remove or disable History tiers before that, or the recorder deletes everything older than ${years}.` : ""}${d.policy.enabled || d.broken ? "" : `<div style="margin-top:8px">Removing History tiers gives the recorder its own cleanup back.</div>`}</div>` : ""}
    ${d.held.length && d.started ? `<div class="note"><h2>${num(d.held.length)} ${d.held.length === 1 ? "thing" : "things"} would now be kept shorter than before</h2>Something was moved, renamed, removed or changed, is only offline for now, or was given a shorter time with trimming turned off. Nothing is lost: their history is kept as before until you decide. Accept the shorter time, or give them a time yourself.<details style="margin:8px 0" ${d.held.length <= 6 ? "open" : ""}><summary>Show ${d.held.length === 1 ? "it" : "all"}</summary><table>${d.held.map((h) => `<tr><td>${esc({ "!events": "Events", "!stats": "5-minute averages" }[h.id] || h.id)}<div class="sub">${this.promise(h.promised)}, would become ${this.promise(h.now).toLowerCase()}</div></td><td>${h.id[0] === "!" ? "" : `${num(h.rows)} rows`}</td></tr>`).join("")}</table></details>${this.cost && this.cost.key === JSON.stringify(d.held.map(({ id, promised, now }) => ({ id, promised, now }))) ? `<div style="margin:8px 0"><b style="font-weight:500">${num(this.cost.rows)} rows are past the shorter times now (more by then) and ${d.policy.enabled && !d.waits ? "will be deleted at the next nightly run" : "will be deleted once trimming runs"}. That can't be undone.</b></div><button data-a="held">Yes, use the shorter times</button> <button data-a="keepheld">Keep them as they are</button>` : `<button data-a="held">Use the shorter times for ${d.held.length === 1 ? "it" : `all ${num(d.held.length)}`}…</button>`}</div>` : ""}
    ${this.old ? `<div class="note" role="alert"><h2>History tiers was updated</h2>This page is still the old version. Reload it to get the new one.${this.dirty ? " Your unsaved changes are lost then." : ""}<div class="row" style="margin-top:8px"><button data-a="newpage">Reload the page</button></div></div>` : ""}
    ${d.clock_wait ? `<div class="note">The computer's clock moved by days, or Home Assistant was off that long. Trimming waits until ${new Date(d.clock_wait).toLocaleString()} to be safe${d.guarding ? ", and so does the recorder's own cleanup" : ""}.</div>` : ""}
    ${d.purgers.length ? `<div class="note bad">These automations or scripts tell the recorder to delete: <b style="font-weight:500">${d.purgers.map(esc).join(", ")}</b>. That goes past everything you choose here. Remove that action. Don't just leave out <code>keep_days</code>: for <code>recorder.purge_entities</code> that means everything is deleted.</div>` : ""}
    ${locked && !d.guarding && !d.broken ? `<div class="note"><h2>Next step: hand the deleting to History tiers</h2>History tiers is added. ${d.recorder.auto_purge ? "Home Assistant's recorder deletes by itself too, and it knows nothing of your choices here." : "Home Assistant's recorder has a limit of its own, and it knows nothing of your choices here."} Now set its limit to 100 years, so only History tiers trims: put this in configuration.yaml and restart Home Assistant:<pre style="margin:8px 0;white-space:pre-wrap">recorder:\n  purge_keep_days: ${d.needed}</pre>Trimming is locked until then. You can already choose how long to keep things and save that.${d.recorder.auto_purge ? ` Until the restart the recorder goes on deleting everything older than ${years}, as now.` : ""}</div>` : ""}
    ${!d.policy.enabled && !locked && !d.broken && !d.purgers.length ? `<div class="note">Nothing deletes history right now: the recorder keeps it 100 years and trimming is off.</div>` : ""}
    ${this.msg || this.rerr ? `<div class="note bad" role="alert">${esc([this.msg, this.rerr].filter(Boolean).join(" "))}${/Load them again/.test(this.msg) ? ` <button data-a="reload">Load the new settings and drop my changes</button>` : ""}</div>` : ""}
    <div class="card row"><div class="grow"><h2>${!d.policy.enabled ? "Nothing is being trimmed yet" : d.waits ? "Trimming is waiting" : "Trimming every night"}</h2><div class="sub">${num(d.entities.reduce((s, e) => s + e.rows, 0))} rows in ${d.recorder.engine === "mysql" ? "MariaDB or MySQL" : d.recorder.engine === "sqlite" ? "SQLite" : "PostgreSQL"}, ${num(d.entities.reduce((s, e) => s + e.day, 0))} more a day. Recorder limit: ${years}.${d.last_run ? ` Last run ${new Date(d.last_run.at).toLocaleString()}: about ${num(d.last_run.states)} history rows were due to go.` : ""}</div></div>${easy ? "" : `<label class="sub" title="Let your daily backup, database included, finish before this time">Time <input type="time" data-a="time" value="${esc(p.time)}"></label>`}${easy ? "" : `<button data-a="refresh">Count again</button>`}${d.policy.enabled ? `<button data-a="disable">Turn off</button>` : ""}</div>
    ${easy ? this.easy() : `${this.diskCard()}
    <div class="cols"><div class="card"><h2>Groups</h2><div class="sub">How long each group is kept. The most specific rule wins: an entity beats its device, a device beats its room.</div>
    ${p.groups.map((g) => `<div class="group"><div class="row"><input class="name grow" data-a="name" data-g="${esc(g.id)}" value="${esc(g.name)}" aria-label="Group name"><button class="icon" data-a="delg" data-g="${esc(g.id)}" aria-label="Delete ${esc(g.name)}">✕</button></div><div class="row">${this.daysPick(g)}</div><div class="sub" style="margin-top:6px">${num(cnt[g.id] || 0)} entities, ${num(per[g.id] || 0)} rows a day${g.days === null ? `, ${size(365 * (grow[g.id] || 0))} a year` : ""}</div><div class="chips">${g.members.map((m) => `<span class="chip"><span><span class="sub">${KINDS[m.type]}</span> ${esc(this.label(m))}</span><button data-a="chip" data-t="${m.type}" data-v="${esc(m.value)}" aria-label="Remove ${esc(this.label(m))}">✕</button></span>`).join("")}</div></div>`).join("")}
    <div class="group"><div style="font-weight:500">Everything else</div><div class="row" style="margin-top:6px"><input type="number" min="1" max="36500" style="width:90px" data-a="def" value="${p.default_days}" aria-label="Days for everything else"> days</div><div class="sub" style="margin-top:6px">${num(cnt[""] || 0)} entities, ${num(per[""] || 0)} rows a day</div></div><div class="group"><div style="font-weight:500">Events and 5-minute averages</div><div class="row" style="margin-top:6px"><label class="sub">Events <input type="number" min="1" max="36500" style="width:90px" data-a="evdays" value="${p.events_days}" aria-label="Days to keep events"> days</label><label class="sub">5-minute averages <input type="number" min="1" max="36500" style="width:90px" data-a="stdays" value="${p.stats_days}" aria-label="Days to keep 5-minute averages"> days</label></div><div class="sub" style="margin-top:6px">All recorded events, the logbook's included. One time for everything, also for groups you keep for years. Hourly averages are never deleted.</div></div>
    <div class="row"><button data-a="addg">Add group</button></div></div>
    <div class="card"><h2>Pick from your home</h2><div class="sub" style="margin-bottom:12px">Busiest first. Open a room or device to go deeper.</div>${this.browse()}</div></div>
    <div class="card"><label class="row"><input type="checkbox" role="switch" data-a="untested" ${p.trim_untested ? "checked" : ""}>Trim on Home Assistant versions the project hasn't checked yet</label><div class="sub" style="margin-top:4px">This risks your history: if Home Assistant changed how its recorder works, trimming could delete what it shouldn't. Off until the project has checked the version.</div><div class="sub" style="margin-top:4px">${this.versionLine()}</div></div>`}
    ${this.preview ? `<div class="card" id="preview"><h2>${this.preview.total + this.preview.events + this.preview.stats ? `${num(this.preview.total)} of ${num(this.preview.rows)} rows would be deleted (${size(this.preview.bytes + this.preview.shared_bytes)})` : "Nothing would be deleted"}</h2><div class="sub">Deleted history can't be brought back, except from a backup. Also ${num(this.preview.events)} events and ${num(this.preview.stats)} 5-minute averages, including those of things you keep for years. Hourly averages are never deleted.${this.preview.held ? ` ${num(this.preview.held)} ${this.preview.held === 1 ? "thing stays" : "things stay"} longer than these settings say, because that was promised before.` : ""}</div><div class="cols" style="margin-top:12px"><table>${Object.entries(this.preview.groups).map(([g, n]) => `<tr><td>${esc(this.gname(g || null))}</td><td>${num(n)}</td></tr>`).join("")}</table><table>${this.preview.top.map(([e, n]) => `<tr><td>${esc(e)}</td><td>${num(n)}</td></tr>`).join("")}</table></div></div>` : ""}</main>
    <div class="foot" ${shut}>${this.busy ? `<span class="grow"><span role="status">${esc(this.busy)}</span><span id="pct"></span></span>` : `<span class="grow sub">${this.dirty ? "You have unsaved changes." : ""}</span>`}${this.dirty ? `<button data-a="undo">Undo changes</button>` : ""}${d.policy.enabled && !todo ? `<button data-a="preview">Preview</button>` : `<button class="main" data-a="save" ${locked && !todo && !d.policy.enabled ? `disabled title="First set the recorder's limit to 100 years"` : ""}>${d.policy.enabled || todo ? "Save…" : "Turn on trimming…"}</button>`}${d.policy.enabled && !this.dirty && !d.waits ? `<button data-a="run">Trim now</button>` : ""}</div>${this.ask ? this.askBox() : ""}`;
    this.menu();
    if (keep && !this.ask) { const el = [...root.querySelectorAll(`[data-a="${keep.a}"]`)].find((x) => x.dataset.g === keep.g && x.dataset.v === keep.v && x.dataset.k === keep.k); if (el) { el.focus({ preventScroll: true }); try { el.setSelectionRange(keep.s, keep.s); } catch {} } }
  }
  versionLine() { const v = this.d.version, day = (x) => new Date(`${String(x).slice(0, 10)}T00:00`).toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" });
    return v.problem === "untested" ? `Home Assistant ${esc(v.ha)} isn't checked yet.` : v.problem === "expired" ? `The list of checked versions ran out on ${day(v.valid_until)}.` : `Home Assistant ${esc(v.ha)} is checked, until ${day(v.valid_until)}.`; }
  menu() { const m = this.shadowRoot.querySelector("ha-menu-button"); if (m) { m.hass = this._hass; m.narrow = this._narrow; } }
}
if (!customElements.get("history-tiers-panel")) customElements.define("history-tiers-panel", HistoryTiersPanel);  // after an update the old one stays until the page is reloaded
