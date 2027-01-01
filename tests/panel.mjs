// The page without a browser: renders panel.js for a given overview and looks at what people would read and could press.
// Run: node tests/panel.mjs [path to panel.js]
import { readFileSync } from "node:fs";
let html = ""; const bad = [];
globalThis.HTMLElement = class { attachShadow() { const el = { addEventListener() {}, querySelector: () => null, querySelectorAll: () => [], activeElement: null }; Object.defineProperty(el, "innerHTML", { set: (v) => { html = v; }, get: () => html }); this.shadowRoot = el; return el; } };
globalThis.localStorage = { getItem: () => null, setItem() {} };
let Panel; globalThis.customElements = { get: () => Panel, define: (_n, c) => { Panel = c; } };
new Function(readFileSync(process.argv[2] || new URL("../custom_components/history_tiers/frontend/panel.js", import.meta.url), "utf8"))();

const policy = (enabled) => ({ enabled, time: "03:30", default_days: 90, events_days: 90, stats_days: 90, groups: [], moved: {}, space: { percent: 80, alert_to: "" }, trim_untested: false });
const overview = (more = {}, on = true) => ({ kinds: [["noise", "Noise", ""]], integrations: {}, policy: policy(on), usage_at: null, version: { ha: "2026.12.1", problem: null, valid_until: "2027-03-01" }, last_run: null, recorder: { keep_days: 36500, auto_purge: true, engine: "sqlite" }, held: [], started: true, blocked: false, armed: on,
  guarding: false, needed: 36500, rev: 1, broken: null, clock_wait: null, purgers: [], waits: false, notes: [], entities: [], devices: {}, areas: {},
  space: { level: "ok", days: null, notify: [], growth: 0, size: { file: 1, reusable: 0, live: 1, disk_total: null, disk_free: null } }, ...more });
const PREVIEW = { groups: {}, total: 0, rows: 0, bytes: 0, shared_bytes: 0, events: 0, stats: 0, held: 0, top: [], each: [], changes: [], stops: [], at: "2026-12-19T12:00:00-06:00", next: "2026-12-20T03:30:00-06:00" };
function page(d, { preview = null, mode = "simple" } = {}) { const p = new Panel(); p.mode = mode; p.take(d); p.r = {}; p.preview = preview; p.render(); return { has: (x) => html.includes(x), button: (a) => new RegExp(`<button[^>]*data-a="${a}"`).test(html) }; }
const ck = (ok, what) => { if (!ok) { bad.push(what); console.log(`BROKEN panel: ${what}`); } };

for (const mode of ["simple", "advanced"]) {
  let x = page(overview(), { mode });
  ck(x.has("Trimming every night") && x.button("run") && !x.button("enable"), `${mode}: all is well`);
  x = page(overview({ broken: "The settings are older", waits: true, guarding: true, needed: 36500, recorder: { keep_days: 60, auto_purge: false, engine: "sqlite" } }), { mode });
  ck(!x.has("Trimming every night") && x.has("Trimming is waiting"), `${mode}: broken settings, but the page says it trims every night`);
  ck(!x.button("run"), `${mode}: broken settings, but Trim now is offered`); ck(!x.has("Set the recorder's limit back"), `${mode}: broken settings ask for a longer recorder limit`);
  ck(x.has("don't disable or remove"), `${mode}: broken and paused, without the warning not to remove it`); ck(x.button("save"), `${mode}: broken settings can't be saved without changing something`);
  x = page(overview({ clock_wait: "2026-12-20T00:00:00+00:00", waits: true, guarding: true }), { mode });
  ck(!x.has("Set the recorder's limit back"), `${mode}: a clock jump asks for a longer recorder limit`); ck(x.has("recorder's own cleanup"), `${mode}: a clock jump doesn't say the recorder waits too`);
  ck(page(overview({ guarding: true, recorder: { keep_days: 60, auto_purge: false, engine: "sqlite" } }), { mode }).has("Set the recorder's limit back"), `${mode}: a limit that is too short isn't mentioned`);
  x = page(overview({ notes: ["It couldn't be <b>written</b>"], waits: true }), { mode }); ck(x.has("It couldn't be &lt;b&gt;written") || x.has("It couldn&#39;t be &lt;b&gt;written"), `${mode}: a note isn't shown, or not escaped`);
  x = page(overview({ purgers: ["Clean up"] }), { mode }); ck(x.has("everything is deleted"), `${mode}: the advice to leave out keep_days would delete everything`);
  x = page(overview({ recorder: { keep_days: 180, auto_purge: true, engine: "sqlite" } }, false), { mode });
  ck(x.has("Next step") && x.has("History tiers is added.") && x.has("Now set its limit to 100 years") && x.has("purge_keep_days: 36500") && x.has("Trimming is locked") && x.has("older than 6 months"), `${mode}: a new install doesn't say what to do first`);
  ck(/<button[^>]*data-a="save"[^>]*disabled/.test(html), `${mode}: trimming can be turned on before the recorder keeps 100 years`);
  x = page(overview({ recorder: { keep_days: 180, auto_purge: false, engine: "sqlite" } }, false), { mode }); ck(x.has("Next step") && !x.has("goes on deleting"), `${mode}: says the recorder deletes, but its cleanup is off`);
  x = page(overview({}, false), { mode }); ck(!x.has("Next step") && !/<button[^>]*data-a="save"[^>]*disabled/.test(html), `${mode}: still locked at 100 years`); ck(x.has("Nothing is being trimmed yet") && x.button("save") && !x.button("run"), `${mode}: turned off`);
}

// Save: nothing is sent before a person has seen what would happen and said yes
const row = (kind, before, after, del, n = 1) => ({ kind, before: before && [before, before], after: [after, after], delete: del, entities: n });
const BIG = { ...PREVIEW, digest: "d-big", total: 1200, rows: 5000, bytes: 5e6, events: 30, stats: 4, each: [["sensor.<b>x", 1200, 30]], changes: [row("noise", 90, 30, 1200, 3), row("!events", 90, 90, 30), row("!stats", 90, 90, 0)] };
async function press(d, { answer = BIG, save = null, edit = true } = {}) {
  const p = new Panel(), sent = [], later = {}; p.mode = "simple"; p.r = {}; p.take(d); p._hass = { connection: { sendMessagePromise: (m) => { sent.push(m); if (m.type.endsWith("preview")) return new Promise((yes, no) => { later.yes = () => yes(answer); later.no = no; }); if (m.type.endsWith("save")) return save ? Promise.reject(save) : Promise.resolve(d); return Promise.resolve({}); } } };
  if (edit) p.p.default_days = 30; p.render();
  const click = (a) => p.act({ target: { closest: () => ({ dataset: { a }, matches: () => false, value: "" }) } }, "click"), settle = () => new Promise((r) => setTimeout(r, 0)), saves = () => sent.filter((m) => m.type.endsWith("save"));
  return { p, sent, later, click, settle, saves, has: (x) => html.includes(x), button: (a) => new RegExp(`<button[^>]*data-a="${a}"`).test(html) };
}
let t = await press(overview()); t.click("save"); await t.settle();
ck(t.has('role="dialog"') && t.has("Checking what this would do") && !t.button("enable") && !t.button("keepoff"), "Save doesn't check first, or offers yes before the answer");
ck(t.has("<main inert"), "the page can be changed behind the question"); t.click("enable"); await t.settle(); ck(!t.saves().length, "a yes before the answer was sent");
t.later.yes(); await t.settle(); ck(t.button("enable") && !t.button("keepoff"), "trimming is on: no yes after the answer, or an off button");
ck(t.has("1,234 rows will be deleted") && t.has("90 days → ") && t.has("−1,200") && t.has("Nov 19, 2026") && t.has("sensor.&lt;b&gt;x"), "the question doesn't say how many, from what to what, or before which day, or isn't escaped");
ck(t.has("Stays as it is (1)") && !t.saves().length, "unchanged things aren't apart, or it saved by itself");
t.click("enable"); t.click("enable"); await t.settle(); ck(t.saves().length === 1 && t.saves()[0].policy.enabled && t.saves()[0].policy.default_days === 30 && !t.p.ask, "yes didn't save once, what was shown");
ck(t.saves()[0].preview === "d-big", "the yes doesn't say which question it answers");
t = await press(overview()); t.click("save"); await t.settle(); t.click("askno"); t.later.yes(); await t.settle(); ck(!t.has('role="dialog"') && !t.saves().length && t.p.p.default_days === 30, "Back doesn't leave, or drops the changes");
t = await press(overview()); t.click("save"); await t.settle(); t.click("askno"); t.click("save"); await t.settle(); ck(t.sent.filter((m) => m.type.endsWith("preview")).length === 1, "pressing Save again counts everything twice");
t.later.yes(); await t.settle(); ck(t.button("enable"), "the second press never gets its answer");
{ // an update while the page is open: the old script stays until a reload, so it has to say so
  const at = (v) => ({ config: { _panel_custom: { module_url: `/history_tiers/panel.js?v=${v}` } } }), open = (v, d = overview()) => { const p = new Panel(); p.r = {}; p.panel = at(v); p.take(d); p.render(); return p; }; let reloads = 0; globalThis.location = { reload: () => { reloads++; } };
  const p = open("1"); ck(!/was updated/.test(html), "a page that is up to date asks for a reload"); p.panel = at("1"); p.panel = {}; ck(!/was updated/.test(html), "the same version again asks for a reload");
  p.panel = at("2"); ck(/History tiers was updated/.test(html) && /data-a="newpage"/.test(html) && !/unsaved changes are lost/.test(html), "an update isn't said on an open page, or it warns for nothing");
  p.p.default_days = 30; p.render(); ck(/unsaved changes are lost/.test(html), "a reload doesn't warn about unsaved changes"); const b = { dataset: { a: "newpage" }, matches: () => false }; b.closest = () => b; await p.act({ target: b }, "click"); ck(reloads === 1, "Reload the page doesn't reload");
  open("2"); ck(/was updated/.test(html), "opened again in the same tab, the old script doesn't say it is old"); open("1"); ck(!/was updated/.test(html), "back on its own version it still asks");
  const had = Panel; new Function(readFileSync(process.argv[2] || new URL("../custom_components/history_tiers/frontend/panel.js", import.meta.url), "utf8"))(); ck(Panel === had, "the new script in an old tab registers a second time"); }
{ // how far it is, and a sign of life
  const els = {}, q = await press(overview()); let answer = { progress: { percent: 62, text: "Counting <b> what would go" } }; const real = q.p._hass.connection.sendMessagePromise, find = q.p.shadowRoot.querySelector;
  q.p._hass.connection.sendMessagePromise = (m) => m.type.endsWith("progress") ? (answer ? Promise.resolve(answer) : Promise.reject(1)) : real(m);
  q.p.shadowRoot.querySelector = (s) => ["#bar", "#step", "#waited"].includes(s) ? (els[s] ??= {}) : find?.call(q.p.shadowRoot, s);
  q.click("save"); await q.settle(); await q.settle(); ck(els["#bar"]?.value === 62 && /what would go/.test(els["#step"]?.textContent) && /Still working/.test(els["#waited"]?.textContent), `no progress shown: ${JSON.stringify(els)}`);
  q.p.render(); ck(/<progress[^>]*value="62"/.test(html) && q.has("Counting &lt;b&gt; what"), "drawn again, the progress is gone or isn't escaped");
  q.p.ask.heard = Date.now() - 40000; q.p.told(q.p.ask); ck(/hasn't answered for 40 seconds/.test(els["#waited"].textContent), "a silent Home Assistant looks like it is working");
  q.later.yes(); await q.settle(); ck(q.button("enable"), "no question after the progress"); }
t = await press(overview()); t.click("save"); await t.settle(); t.later.no(3); await t.settle(); ck(t.has("connection to Home Assistant was lost") && !t.button("enable"), "a lost connection while counting isn't said");
t = await press(overview(), { save: { message: "Something changed since the preview." } }); t.click("save"); await t.settle(); t.later.yes(); await t.settle(); t.click("enable"); await t.settle();
ck(t.has("Not saved") && t.has("Something changed since") && !t.button("enable") && t.button("save"), "a refused save isn't said, or can be repeated without a new check");
t = await press(overview({}, false)); t.click("save"); await t.settle(); t.later.yes(); await t.settle(); ck(t.button("enable") && t.button("keepoff") && t.has("would be deleted"), "trimming is off: both choices should be there");
t.click("keepoff"); await t.settle(); ck(t.saves().length === 1 && t.saves()[0].policy.enabled === false, "Save without trimming turned it on");
t = await press(overview({ recorder: { keep_days: 10, auto_purge: true, engine: "sqlite" } }, false)); t.click("save"); await t.settle(); t.later.yes(); await t.settle();
ck(!t.button("enable") && t.button("keepoff") && t.has("purge_keep_days: 36500"), "a limit that is too short: trimming can be turned on, or it doesn't say what to set");
t = await press(overview({ recorder: { keep_days: 10, auto_purge: true, engine: "sqlite" } }), { answer: { ...BIG, stops: ["Not <i>checked</i>"] } }); t.click("save"); await t.settle(); t.later.yes(); await t.settle();
ck(!t.button("enable") && t.has("can't stay on yet") && t.has("Not &lt;i&gt;checked") && t.has("Trimming waits"), "trimming on with a short limit, or a reason to wait, isn't said");
ck(t.button("keepoff") && t.has("Save and turn trimming off"), "on but locked: the choices can't be saved with trimming off");
t.click("keepoff"); await t.settle(); ck(t.saves().length === 1 && t.saves()[0].policy.enabled === false && !("preview" in t.saves()[0]), "Save and turn trimming off didn't save it off");
t = await press(overview()); t.click("disable"); await t.settle(); ck(t.saves().length === 1 && t.saves()[0].policy.enabled === false, "Turn off has to work at once");
// the starting point: everything 100 years, and every length up to that can be picked for the rest, events and averages
{ let d = overview({}, false); Object.assign(d.policy, { default_days: 36500, events_days: 36500, stats_days: 36500, groups: [] }); let x = page(d);
  ck(x.has("Everything is kept for 100 years until you choose otherwise"), "the first screen doesn't say everything is kept");
  for (const a of ["def", "shared"]) { const el = html.slice(html.indexOf(`<select data-a="${a}"`)).split("</select>")[0]; ck(/value="36500" selected/.test(el) && [30, 365, 1095, 3650].every((n) => el.includes(`value="${n}"`)), `${a}: 100 years isn't chosen, or a length is missing: ${el}`); }
  ck(!page(overview({}, false)).has("kept for 100 years until"), "a shorter time is picked, but it says everything is kept"); }
// the size next to the rows has the logbook and averages in it, and nothing says the recorder deletes when its own cleanup is off
{ const x = page(overview(), { mode: "advanced", preview: { ...PREVIEW, total: 10, rows: 20, bytes: 1e9, shared_bytes: 1e9 } }); ck(/rows would be deleted \(2(\.0)? GB\)/.test(html) && !/cut|for space/i.test(html.slice(html.indexOf('id="preview"'))), `the preview's size leaves something out, or talks of cuts: ${html.match(/rows would be deleted[^<]*/)}`);
  const short = (cleans) => page(overview({ guarding: true, recorder: { keep_days: 60, auto_purge: false, cleans, engine: "sqlite" } }, false), { mode: "advanced" });
  ck(short(true).has("Don't remove or disable"), "paused: no warning not to remove it"); ck(!short(false).has("the recorder deletes everything"), "says the recorder would delete, but its own cleanup is off");
  ck(!page(overview({ recorder: { keep_days: 180, auto_purge: false, cleans: false, engine: "sqlite" } }, false)).has("recorder deletes by itself"), "first step: says the recorder deletes by itself, but its cleanup is off"); }
// alerts only: what is saved has exactly the keys the server takes, and nothing about cuts for space
{ const d = overview(), p = new Panel(); p.r = {}; p.take(d); p.p.groups.push({ id: "a", name: "A", days: 365, members: [], custom: true }, { id: "b", name: "B", days: null, members: [] }); const c = p.clean();
  ck(JSON.stringify(Object.keys(c).sort()) === JSON.stringify(["default_days", "enabled", "events_days", "groups", "moved", "space", "stats_days", "time", "trim_untested"]), `saved settings have other keys: ${Object.keys(c)}`);
  ck(c.groups.every((g) => JSON.stringify(Object.keys(g).sort()) === '["days","id","members","name"]'), `a group carries more than its days: ${JSON.stringify(c.groups)}`);
  ck(JSON.stringify(Object.keys(c.space).sort()) === '["alert_to","percent"]', `space has other keys: ${Object.keys(c.space)}`); }
// round O2: ordinary use
{ const ws = []; const go = (d, mode = "advanced") => { const p = new Panel(); p.mode = mode; p.r = {}; p._hass = { connection: { sendMessagePromise: (m) => { ws.push(m); return Promise.resolve(m.type.endsWith("resolve") ? {} : d); } } }; p.take(d); p.render(); return p; };
  const group = (more = {}) => ({ id: "g", name: "G", days: 365, members: [], ...more }), withG = (...gs) => overview({ policy: { ...policy(true), groups: gs } });
  const set = async (p, a, v, ev = "change") => { const t = { dataset: { a, g: "g" }, value: v, type: "text", matches: (q) => ev === "change" && !q.includes("live") }; t.closest = () => t; await p.act({ target: t }, ev); await new Promise((r) => setTimeout(r, 0)); };
  let p = go(withG(group())); await set(p, "days", "custom"); await set(p, "daysn", "45"); const sent = ws.filter((m) => m.type.endsWith("resolve")).at(-1);
  ck(sent && sent.policy.groups[0].days === 45 && !("custom" in sent.policy.groups[0]), `Other… with 45 days: sends ${JSON.stringify(sent?.policy.groups)}`);
  p = go(withG(group())); ck(/data-a="evdays"/.test(p.shadowRoot.innerHTML) && /data-a="stdays"/.test(p.shadowRoot.innerHTML), "Advanced can't set logbook events and 5-minute averages apart");
  await set(p, "evdays", "30"); await set(p, "stdays", "400"); ck(p.p.events_days === 30 && p.p.stats_days === 400 && JSON.stringify(p.clean()).includes('"events_days":30') && JSON.stringify(p.clean()).includes('"stats_days":400'), `events and averages apart: ${p.p.events_days} / ${p.p.stats_days}`);
  p = go(withG(group({ days: null }))); await set(p, "days", "custom"); ck(p.p.groups[0].days === 365, `Other… on forever shows 365, but has ${p.p.groups[0].days}`);
  const ent = (more) => ({ id: "sensor.a", name: "A", integration: null, kind: "other", device: null, area: null, gone: false, rows: 1, day: 1, bytes: 0, day_bytes: 0, oldest: Date.now() / 1000 - 3650 * 86400, ...more });
  const five = (e, days, live) => { const q = new Panel(); q.mode = "simple"; q.take(overview({ entities: [e], space: { ...overview().space, size: { file: live, reusable: 0, live, disk_total: null, disk_free: null } } })); q.r = { "sensor.a": [null, days, null] }; q.render(); return html.match(/<b>([^<]*)<\/b><span class="sub">in five years/)?.[1]; };
  ck(/^38(\.\d)? GB/.test(five(ent({ bytes: 20e9, day_bytes: 10e6 }), null, 20e9) || ""), `20 GB now, 10 MB a day, for ever: says ${five(ent({ bytes: 20e9, day_bytes: 10e6 }), null, 20e9)}`);
  ck(/^9(\.\d)? GB/.test(five(ent({ bytes: 1e9, day_bytes: 10e6 }), 90, 9.1e9) || ""), `8.1 GB of averages and 90 days of 10 MB: says ${five(ent({ bytes: 1e9, day_bytes: 10e6 }), 90, 9.1e9)}`);
  const kinds = [["noise", "Technical noise", ""], ["other", "Other", ""]]; p = new Panel(); p.mode = "simple"; p.tab = "integration"; p.r = {}; p.take(overview({ kinds })); p.render(); ck(!/stays short either way|keeps its own time/.test(html) && html.includes("until you pick a time for it"), "noise has no time of its own, but the page says it stays short");
  p = go(withG(group())); p.p.default_days = 30; p.take({ ...p.d, rev: 9 }, true); ck(p.base === 9 && p.p.default_days === 30, "held history was accepted, the settings are the same: the next save is refused as outdated"); p.take({ ...p.d, rev: 12, policy: policy(false) }, true); ck(p.base === 9, "settings changed elsewhere: an outdated page could save over them");
  p = go(withG(group({ name: "30 days" }), group({ id: "h", name: "30 days" })));
  p.bucketSet("kind", "other", "30"); ck(new Set(p.p.groups.slice(1).map((g) => g.name)).size === p.p.groups.length - 1, `a second group with the same name: ${p.p.groups.map((g) => g.name)}`);
  // round C5
  p = go(withG(group())); p.p.default_days = 30; const other = { ...p.d, rev: 20, policy: policy(false) }; p.take(other, true); p.take(other, true); ck(p.base !== 20, "two refreshes: an outdated draft can save over what another tab saved");
  ck(/^38(\.\d)? GB/.test((() => { const q = new Panel(); q.mode = "simple"; q.take(overview({ entities: [ent({ bytes: 20e9, day_bytes: 10e6 })], space: { ...overview().space, size: { file: 20e9, reusable: 0, live: 20e9, disk_total: null, disk_free: null } } })); q.r = { "sensor.a": [null, 30, null, null] }; q.render(); return html.match(/<b>([^<]*)<\/b><span class="sub">in five years/)?.[1]; })() || ""), "held for ever, but the forecast counts 30 days");
  p = new Panel(); p.mode = "simple"; p.r = {}; p.take(overview({ kinds, devices: { d: { name: "Dev", area: null } }, entities: ["hall", "hall2", "attic"].map((n) => ent({ id: `sensor.${n}`, name: n, device: "d" })) })); p._hass = { connection: { sendMessagePromise: () => Promise.resolve({}) } }; p.opened = "other"; p.iq = "hall"; p.render();
  { const t = { dataset: { a: "move", t: "device", v: "d" }, value: "noise", matches: (q) => !q.includes("live") }; t.closest = () => t; await p.act({ target: t }, "change"); } ck(JSON.stringify(Object.keys(p.p.moved)) === '["sensor.hall","sensor.hall2"]', `Move all 2 moved ${Object.keys(p.p.moved)}`);
  // round O14
  { const q = new Panel(); q.r = {}; q.take(overview({ policy: { ...policy(true), groups: [{ id: "cam", name: "Cameras", days: 30, members: [{ type: "area", value: "outside" }] }] } })); q.bucketSet("kind", "doors", "365");
    const g = q.p.groups.find((x) => x.members.some((m) => m.value === "doors")); ck(g && g.id !== "cam" && g.days === 365 && !("floor" in g), `"1 year" for doors went into a group with another time: ${JSON.stringify(g)}`);
    q.take(overview({ space: { ...overview().space, size: { file: 30e9, reusable: 6e9, live: 24e9, disk_total: 1e11, disk_free: 1e9 } } })); q.mode = "advanced"; q.render(); ck(!/takes 30(\.0)? GB/.test(html) && /History takes 24(\.0)? GB \(the database file is 30(\.0)? GB\)/.test(html), "what history takes is the file instead of the history"); }
  // round C8
  { let end; const said = [], q = new Panel(); q.r = {}; q._hass = { connection: { sendMessagePromise: (m) => { said.push(m); return /preview|run|held_cost/.test(m.type) ? new Promise((y) => { end = y; }) : Promise.resolve(m.type.endsWith("resolve") ? {} : withG(group())); } } }; q.take(withG(group())); q.render();
    const press = (a) => { const t = { dataset: { a }, matches: () => false }; t.closest = () => t; return q.act({ target: t }, "click"); }, count = (n) => said.filter((m) => m.type.endsWith(n)).length, tick = () => new Promise((r) => setTimeout(r, 0));
    press("preview"); press("preview"); await tick(); ck(count("preview") === 1, "Preview twice counts everything twice"); end(PREVIEW); await tick(); press("preview"); await tick(); ck(count("preview") === 2, "Preview works only once"); end(PREVIEW); await tick();
    const running = press("run"); q.p.default_days = 33; q.changed(); await tick(); ck(/Handing the work/.test(html), "a change hides that the server is still at work"); end({}); await running; await tick(); ck(q.p.default_days === 33, "a change made during Trim now is lost"); }
  { const q = new Panel(); q.r = {}; q._hass = { connection: { sendMessagePromise: (m) => Promise.resolve(m.type.endsWith("resolve") ? {} : overview({ rev: 9, policy: { ...policy(false), groups: [group({ members: [{ type: "entity", value: "sensor.new" }] })], order: ["", "g"] } })) } }; q.take(withG(group({ members: [{ type: "entity", value: "sensor.old" }] }))); const base = q.base; q.p.default_days = 31;
    const t = { dataset: { a: "disable" }, matches: () => false }; t.closest = () => t; await q.act({ target: t }, "click"); await new Promise((r) => setTimeout(r, 0)); ck(q.base === base, "a rename that came in with Turn off: the old draft could undo it"); }
  { const q = new Panel(); q.mode = "simple"; q.take(overview({ shared: { stats: { bytes: 1e9, day_bytes: 1e7, oldest: Date.now() / 1000 - 100 * 86400 } }, policy: { ...policy(true), stats_days: 3650 }, space: { ...overview().space, size: { file: 1e9, reusable: 0, live: 1e9, disk_total: null, disk_free: null } } })); q.r = {}; q.render(); ck(/^19(\.\d)? GB/.test(html.match(/<b>([^<]*)<\/b><span class="sub">in five years/)?.[1] || ""), `1 GB of averages and 10 MB a day for ten years: ${html.match(/<b>([^<]*)<\/b><span class="sub">in five years/)?.[1]}`); }
  // round C7
  { const said = []; const q = new Panel(); q.r = {}; let rev = 30; q._hass = { connection: { sendMessagePromise: (m) => { said.push(m); return Promise.resolve(m.type.endsWith("resolve") ? {} : overview({ rev: ++rev, policy: m.policy ?? policy(false) })); } } }; q.take(withG(group())); q.p.default_days = 31; const base = q.base; q.take({ ...q.d, rev: 30, policy: policy(true) }, true); q.render();
    const press = async (a, on) => { const t = { dataset: { a }, matches: () => false }; t.closest = () => t; await on.act({ target: t }, "click"); await new Promise((r) => setTimeout(r, 0)); };
    await press("disable", q); ck(q.base === base && q.p.default_days === 31, `Turn off makes a draft from before another tab's save current: ${base} -> ${q.base}`);
    const z = new Panel(); z.r = {}; z._hass = q._hass; z.take(withG(group())); z.p.default_days = 31; await press("disable", z); ck(z.base === rev, "Turn off with a draft that is current: its save would be refused"); }
  { const q = new Panel(); q.mode = "simple"; q.r = {}; q.take(overview({ entities: [ent({ bytes: 1e9, day_bytes: 1e6 })], space: { ...overview().space, size: { file: 1e9, reusable: 0, live: 1e9, disk_total: 1e11, disk_free: 5e10 } } })); q.r = { "sensor.a": [null, null, null] }; q.render();
    ck(html.match(/<b>([^<]*)<\/b><span class="sub">in five years/) && !/This fits|won't fit/.test(html), "the five-year estimate is judged against a size (there is only the disk warning)");
    ck(!/stranded|repack gives back|trimmed for space|may get shorter/.test(html), "the estimate still talks of cuts or stranded room"); }
  // round O4: something that takes minutes says so, and a second press doesn't start it again
  { const asked = []; let answer; const q = new Panel(); q.r = {}; q._hass = { connection: { sendMessagePromise: (m) => { asked.push(m); return m.type.endsWith("held_cost") ? new Promise((y) => { answer = y; }) : Promise.resolve(m.type.endsWith("resolve") ? {} : overview()); } } };
    q.take(overview({ held: [{ id: "sensor.a", promised: [null], now: [30], rows: 5 }] })); q.render(); const press = () => { const t = { dataset: { a: "held" }, matches: () => false }; t.closest = () => t; return q.act({ target: t }, "click"); };
    const one = press(), two = press(); ck(/Counting what would go/.test(html), "the count behind 'Use the shorter times' isn't shown"); answer({ rows: 5, answer: "q" }); await one; await two;
    ck(asked.filter((m) => m.type.endsWith("held_cost")).length === 1, "a second press counts everything again"); ck(!q.busy && /5 rows/.test(html), "the page stays busy after the count"); }
  // round C6 and O3
  { const label = (mode, r) => { const q = new Panel(); q.mode = mode; q.take(overview({ kinds, entities: [ent({ day_bytes: 5 })] })); q.r = r; q.path = [{ type: "integration", value: "" }]; q.render(); return q; };
    const held = { "sensor.a": [null, 30, null, null] }; label("simple", held); ck(/kept forever/i.test(html), "Simple: held for ever, but the list doesn't say so"); const q = label("advanced", held); ck(/still forever/.test(q.kept(q.d.entities)), `Advanced: held for ever, but it says ${q.kept(q.d.entities)}`); }
  { const said = []; const q = new Panel(); q.r = {}; q._hass = { connection: { sendMessagePromise: (m) => { said.push(m); return Promise.resolve(m.type.endsWith("resolve") ? {} : overview()); } } }; q.take(withG(group())); q.p.default_days = 30; q.take({ ...q.d, rev: 20, policy: policy(true) }, true); q.render();
    const press = async (a) => { const t = { dataset: { a }, matches: () => false }; t.closest = () => t; await q.act({ target: t }, "click"); await new Promise((r) => setTimeout(r, 0)); };
    await press("undo"); ck(q.base === 20 && !q.dirty, `after Undo the page is current, but the next save is for revision ${q.base}`); q.base = 1; q.p.default_days = 31; await press("disable"); ck(said.find((m) => m.type.endsWith("save"))?.rev === 20, "Turn off sends the revision of an old draft"); }
  { const text = (d, promised = [null]) => { const q = new Panel(); q.r = {}; q.take(overview({ held: [{ id: "sensor.a", promised, now: [30], rows: 5 }], ...d })); q.cost = { key: JSON.stringify(q.d.held.map(({ id, promised, now }) => ({ id, promised, now }))), rows: 7, answer: "q" }; q.render(); return html; };
    ck(/7 rows are past the shorter times now \(more by then\) and will be deleted at the next nightly run/.test(text({})) && !/space|more when/.test(text({}).match(/7 rows[^<]*/)[0]), "accepting held history: not said what goes as of now, or still talks of cuts for space"); ck(/once trimming runs/.test(text({ policy: policy(false) })), "trimming is off, but it says rows go at the next nightly run");
    ck(!/disk space allows|at least|older setting/i.test(text({}, [null])), "words from before alerts-only are still there"); }
}
{ const sent = [], p = new Panel(); p.r = {}; p._hass = { connection: { sendMessagePromise: (m) => { sent.push(m); return Promise.resolve(m.type.endsWith("held_cost") ? { rows: 5, answer: "q7" } : overview()); } } }; p.take(overview({ held: [{ id: "sensor.a", promised: [null], now: [30], rows: 5 }] })); p.render();
  const press = async () => { const t = { dataset: { a: "held" }, matches: () => false }; t.closest = () => t; await p.act({ target: t }, "click"); }; await press(); ck(p.cost?.rows === 5, "the price of accepting isn't shown"); await press();
  ck(sent.find((m) => m.type.endsWith("accept_held"))?.answer === "q7", "accepting held history doesn't say which question it answers"); }
// alerts only (a-e): nothing on the page offers or speaks of cutting history for space
{ const gs = [{ id: "g", name: "G", days: 365, members: [{ type: "kind", value: "noise" }] }, { id: "h", name: "H", days: 45, members: [] }, { id: "f", name: "F", days: null, members: [] }];
  const d = overview({ policy: { ...policy(true), groups: gs }, space: { ...overview().space, size: { file: 30e9, reusable: 6e9, live: 24e9, disk_total: 1e11, disk_free: 4e10 } } });
  for (const mode of ["simple", "advanced"]) { for (const tab of ["kind", "integration"]) { const q = new Panel(); q.mode = mode; q.tab = tab; q.r = {}; q.take(d); q.opened = "noise"; q.render();
    ck(!/disk space allows|value="space"/i.test(html), `${mode}/${tab}: "as disk space allows" is still offered`);
    ck(!/at least|data-a="floor"|data-a="up"|data-a="down"|trim in this order|If space runs out|cut for space|trimmed for space/i.test(html), `${mode}/${tab}: an "at least" input, the trim order or cut-for-space text is still there`); } }
  // (c) one warning, the disk this full, and what changing it sends
  const sent = [], q = new Panel(); q.mode = "advanced"; q.r = {}; q._hass = { connection: { sendMessagePromise: (m) => { sent.push(m); return Promise.resolve({}); } } }; q.take(d); q.render();
  ck(/Warn me when the disk is <input[^>]*data-k="percent"[^>]*value="80"[^>]*> % full/.test(html) && (html.match(/data-a="sp"/g) || []).length === 2, "not just one warning input (and Send alerts to)");
  ck(!/type="radio"|data-k="(mode|gb|free|disk)"|Database disk|History takes <input|Less than <input/.test(html), "the size or free-space warnings, or the database disk choice, are still there");
  const change = async (k, v, type) => { const t = { dataset: { a: "sp", k }, value: v, type, matches: (x) => !x.includes("live") }; t.closest = () => t; await q.act({ target: t }, "change"); await new Promise((r) => setTimeout(r, 0)); return sent.filter((m) => m.type.endsWith("resolve")).at(-1)?.policy.space; };
  let sp = await change("percent", "70", "number"); ck(JSON.stringify(sp) === '{"percent":70,"alert_to":""}', `70 % full sends ${JSON.stringify(sp)}`);
  sp = await change("alert_to", "notify.phone", "select-one"); ck(JSON.stringify(sp) === '{"percent":70,"alert_to":"notify.phone"}', `Send alerts to sends ${JSON.stringify(sp)}`);
  // (d) what the disk card says at each level
  const card = (level, days = null) => { const x = new Panel(); x.mode = "advanced"; x.r = {}; x.take(overview({ space: { ...d.space, level, days } })); x.render(); return html; };
  ck(/The warning is reached in about 9 days/.test(card("soon", 9)), "soon: not said when the warning is reached");
  ck(card("full").includes("The warning you set is reached"), "full: not said"); ck(card("disk").includes("The disk is almost full"), "disk: not said");
  ck(card("unknown").includes("The database runs on another machine, so its disk can't be seen from here and the disk warning can't be checked.") && !/size of history/.test(html), "unknown: not said that the database is on another machine, or still advises a size warning");
  { // a warning changed but not saved isn't judged by the saved one's level
    const x = new Panel(); x.mode = "advanced"; x.r = {}; x.take(overview({ ...d, space: { ...d.space, level: "full" } })); x.p.space = { ...x.p.space, percent: 90 }; x.render();
    ck(html.includes("Save to check this warning.") && !html.includes("The warning you set is reached"), "a changed warning still shows the level of the saved one"); }
  { const x = new Panel(); x.mode = "simple"; x.r = {}; x.take(overview({ ...d, space: { ...d.space, level: "disk", size: { ...d.space.size, file: 0, live: 0, measured: false } } })); x.render();
    ck(!/database now|The database is [^<]* now|History database/.test(html) && html.includes("The disk is almost full"), "a size that couldn't be measured is shown as now, or the full disk isn't said"); }
  { // Simple: the figures, the disk and its warning at a glance
    const see = (space, edit, more = {}) => { const x = new Panel(); x.mode = "simple"; x.r = {}; x.take(overview({ ...d, ...more, space: { ...d.space, growth: 57e6, ...space } })); if (edit) x.p.default_days = 30; x.render(); return html.replace(/<style>.*?<\/style>/s, "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " "); };
    let y = see({ days: 300 }); ck(y.includes("30 GB database now") && y.includes("57 MB more every day right now") && /in five years, with your choices below/.test(y) && y.includes("60% full disk, warning in about 10 months"), `Simple doesn't show the figures: ${y.slice(0, 700)}`);
    ck(y.includes("History database 30 GB") && y.includes("Other files 30 GB") && y.includes("Free 40 GB") && y.includes("Warning at 80% full") && /data-a="mode" data-v="advanced">What takes the space/.test(html), "Simple doesn't show the disk, or the way to the details");
    ck(see({ days: null }).includes("disk, no warning expected"), "never reached: not said"); ck(!/no warning expected|more every day/.test(see({ days: null, growth: null, counting: true }, false, { entities: [{ id: "sensor.a", name: "A", integration: null, kind: "noise", rows: 1, day: 1, bytes: 1, day_bytes: 1, oldest: 1 }] })), "the growth isn't known yet, but the page says no warning is expected");
    ck(see({ days: 300 }, true).includes("save to check the warning again") && !/warning in about/.test(see({ days: 300 }, true)), "the saved warning is shown next to choices that aren't saved");
    ck(see({ days: 300 }, false, { policy: { ...d.policy, enabled: false } }).includes("warning in about 10 months without trimming"), "trimming is off: not said that the warning counts on that");
    for (const edit of [false, true]) ck(see({ level: "full" }, edit).includes("The warning you set is reached.") && !/warning in about|no warning expected/.test(see({ level: "full" }, edit)), "Simple doesn't say that the warning is reached");
    y = see({ level: "unknown", size: { ...d.space.size, disk_total: null, disk_free: null } }); ck(y.includes("30 GB database now") && y.includes("on another machine") && !/% full/.test(y), "a disk that can't be seen: figures gone, or a disk is shown"); }
  { // a test message to the chosen service, none without one
    const sent2 = [], x = new Panel(); x.mode = "advanced"; x.r = {}; x._hass = { connection: { sendMessagePromise: (m) => { sent2.push(m); return Promise.resolve({ sent: true }); } } };
    x.take(overview({ ...d, policy: { ...d.policy, space: { ...d.policy.space, alert_to: "notify.phone" } } })); x.render();
    ck(/data-a="testalert"(?![^>]*disabled)/.test(html), "no Send a test button for a chosen service");
    const t = { dataset: { a: "testalert" }, matches: () => false }; t.closest = () => t; await x.act({ target: t }, "click"); await new Promise((r) => setTimeout(r, 0));
    ck(sent2.some((m) => m.type === "history_tiers/test_alert" && m.to === "notify.phone") && html.includes("Sent."), `the test isn't sent, or not said: ${JSON.stringify(sent2.at(-1))}`);
    x.take(overview({ ...d, policy: { ...d.policy, space: { ...d.policy.space, alert_to: "" } } })); x.render(); ck(/data-a="testalert"[^>]*disabled/.test(html), "a test with no service chosen can be pressed"); }
  { const x = new Panel(); x.mode = "advanced"; x.r = {}; x.take(overview({ ...d, space: { ...d.space, level: "disk", size: { ...d.space.size, measured: false } } })); x.render();
    ck(html.includes("can't be measured right now, so only the disk is shown") && !/History takes 24/.test(html) && !/data-a="repack"/.test(html), "Advanced shows database figures that couldn't be measured as now"); }
  { // Simple says it too
    const x = new Panel(); x.mode = "simple"; x.r = {}; x.take(overview({ ...d, space: { ...d.space, level: "unknown" } })); x.render();
    ck(html.includes("The database runs on another machine") && html.includes("the disk warning can't be checked") && !/size of history|Advanced\./.test(html), "simple, unknown: a warning is promised that can't be checked, or a size warning is advised"); }
  ck(card("ok").includes("Nothing is deleted to save space: you get a warning, and decide what to keep shorter.") && /History takes 24(\.0)? GB/.test(html), "the card doesn't say that nothing is deleted for space, or what history takes");
  ck(!/data-a="repack"|Repack now|Repacking|Last repack/.test(html) && html.includes("that new history uses first; to give it back to the disk, a repack can be run by hand (Developer tools, action <code>recorder.purge</code> with keep days 36500 and repack on), which needs room for a second copy."), "6 GB of reusable room in 30 GB: a Repack now button, or no sentence on repacking by hand");
  ck(!/stranded|only a repack gives back|Last cut|repack is paused|may grow to/i.test(html), "the disk card still has cut or stranded-room bits");
  // (e) the question before a save: no cut text
  const t = await press(overview(), { answer: { ...BIG, changes: [...BIG.changes, row("other", 365, 30, 0)] } }); t.click("save"); await t.settle(); t.later.yes(); await t.settle();
  const ask = html.slice(html.indexOf('role="dialog"')); ck(t.button("enable") && /1,234 rows will be deleted/.test(ask) && !/cut|for space|space limit|isn't enough for your limit/i.test(ask), `the save question talks of cuts for space: ${ask.match(/[^>]*(cut|for space|space limit)[^<]*/i)?.[0]}`); }
{ // counts are as of now, and no first run is promised to delete nothing
  const t = await press(overview(), { answer: { ...BIG, total: 0, events: 0, stats: 0 } }); t.click("save"); await t.settle(); t.later.yes(); await t.settle();
  const ask = html.slice(html.indexOf('role="dialog"')); ck(ask.includes("Nothing is old enough to be deleted now") && !/at the first run/.test(ask), "nothing to delete now is said as nothing at the first run");
  const u = await press(overview(), { answer: BIG }); u.click("save"); await u.settle(); u.later.yes(); await u.settle(); ck(html.includes("counted as of now"), "the count doesn't say it is as of now"); }
{ const x = new Panel(); x.r = {}; x.take(overview({ last_run: { at: "2026-12-20T09:30:00Z", states: 1234, events: 0, stats: 0 } })); x.render();
  ck(/about 1,234 history rows were due to go/.test(html), "the last run's count reads as rows deleted"); }
{ const x = new Panel(); x.mode = "advanced"; x.r = {}; const o = overview(); x.take({ ...o, space: { ...o.space, growth: null, counting: true, size: o.space.size || { file: 1e9, reusable: 0, live: 1e9, disk_total: 1e11, disk_free: 5e10 } } }); x.render();
  ck(html.includes("The rows are being counted, so the growth isn't known yet"), "growth unknown while counting isn't said"); }
{ const x = new Panel(); x.mode = "simple"; x.r = {}; const o = overview(); x.take({ ...o, entities: o.entities.map((e) => ({ ...e, rows: 0, bytes: 0, day_bytes: 0 })), space: { ...o.space, growth: null, counting: true } }); x.render();
  ck(html.includes("The forecast waits for the count") && !/in five years/.test(html), "Simple shows today's size as the size in five years while counting"); }
// no YAML, five rule types, no hand-back, the version check
{ const states = [overview(), overview({ broken: "Old", waits: true, guarding: true }), overview({ guarding: true, recorder: { keep_days: 60, auto_purge: true, cleans: true, engine: "sqlite" } }, false), overview({ recorder: { keep_days: 180, auto_purge: true, engine: "mysql" } }, false)];
  for (const mode of ["simple", "advanced"]) for (const d of states) { page(d, { mode });
    ck(!/YAML|data-a="(yaml|confirm|standdown)"|come from configuration\.yaml|match nothing|configuration\.yaml is ready|Correct configuration\.yaml|Give the recorder its cleanup back/.test(html), `${mode}: YAML or the hand-back is still on the page`);
    ck(!/<(input|select|textarea)[^>]*\sdisabled/.test(html.replace(/<option[^>]*disabled[^>]*>/g, "")), `${mode}: an input is disabled`); }
  ck(!("yaml" in Panel.prototype) && !("copy" in Panel.prototype), "the YAML copy is still in the page");
  ck(page(overview({ broken: "Old" }), { mode: "advanced" }).has("The choices below may not be yours. Check them and save."), "broken settings don't ask to check and save");
  let x = page(overview({ guarding: true, recorder: { keep_days: 60, auto_purge: true, cleans: true, engine: "sqlite" } }, false), { mode: "advanced" });
  ck(x.has("Removing History tiers gives the recorder its own cleanup back.") && !x.button("standdown"), "paused and off: not said that removing it gives the recorder its cleanup back");
  ck(!page(overview({ guarding: true, recorder: { keep_days: 60, auto_purge: true, cleans: true, engine: "sqlite" } })).has("Removing History tiers"), "trimming on: the removal sentence is shown");
  // five rule types: entity, device, room, integration, category
  const gs = [{ id: "g", name: "G", days: 365, members: [{ type: "entity", value: "sensor.a" }, { type: "device", value: "d" }, { type: "area", value: "k" }, { type: "integration", value: "hue" }, { type: "kind", value: "noise" }] }];
  const ent = { id: "sensor.a", name: "A", integration: "hue", kind: "noise", device: "d", area: "k", gone: false, rows: 1, day: 1, bytes: 0, day_bytes: 0, oldest: null };
  x = page(overview({ policy: { ...policy(true), groups: gs }, entities: [ent], devices: { d: { name: "Dev", area: "k" } }, areas: { k: "Kitchen" } }), { mode: "advanced" });
  ck(["Entity", "Device", "Room", "Integration", "Category"].every((k) => html.includes(`<span class="sub">${k}</span>`)), "a rule type isn't labelled entity, device, room, integration or category");
  ck(!/Pattern|>Types<|data-v="domain"|sensor\.\*|glob/.test(html), "pattern or domain rules are still offered");
  ck(!/Or type it|<textarea|data-a="(typed|fix|addtyped)"|<code>area:<\/code>/.test(html) && html.includes("Pick from your home") && !("check" in Panel.prototype), "rules can still be typed as text, or Pick from your home is gone");
  // trim on untested versions: Advanced only, off, sends it, a standing note while on
  const sent = [], q = new Panel(); q.mode = "advanced"; q.r = {}; q._hass = { connection: { sendMessagePromise: (m) => { sent.push(m); return Promise.resolve({}); } } }; q.take(overview()); q.render();
  ck(/<input type="checkbox" role="switch" data-a="untested" >Trim on Home Assistant versions the project hasn't checked yet/.test(html) && html.includes("This risks your history"), "Advanced has no switch for untested versions, it is on, or it has no warning");
  ck(!html.includes("versions the project hasn't checked yet. You can turn"), "the standing note is shown while the switch is off");
  ck(!page(overview()).has('data-a="untested"'), "the untested switch is in Simple");
  const t = { dataset: { a: "untested" }, checked: true, type: "checkbox", matches: (s) => !s.includes("live") }; t.closest = () => t; await q.act({ target: t }, "change"); await new Promise((r) => setTimeout(r, 0));
  ck(sent.filter((m) => m.type.endsWith("resolve")).at(-1)?.policy.trim_untested === true && q.clean().trim_untested === true, "turning the switch on doesn't send trim_untested");
  for (const mode of ["simple", "advanced"]) { x = page(overview({ policy: { ...policy(true), trim_untested: true } }), { mode });
    ck(x.has("Trimming also runs on Home Assistant versions the project hasn't checked yet."), `${mode}: trim_untested on, but no standing note`); }
  ck(/data-a="untested" checked/.test(html), "a saved trim_untested shows the switch off"); }
{ const t = await press(overview(), { answer: BIG }); t.click("save"); await t.settle(); t.later.yes(); await t.settle();
  ck(html.includes("Let your daily backup, database included, finish before that time."), "the save question doesn't say to back up before the nightly run"); }
// no typed rules, no Repack now; a note when nothing deletes; the version line
{ const nothing = "Nothing deletes history right now";
  for (const mode of ["simple", "advanced"]) {
    ck(page(overview({}, false), { mode }).has(nothing), `${mode}: off at 100 years, but no note that nothing deletes`);
    for (const [d, why] of [[overview(), "trimming on"], [overview({ recorder: { keep_days: 180, auto_purge: true, engine: "sqlite" } }, false), "locked"], [overview({ broken: "Old", waits: true }, false), "broken"], [overview({ purgers: ["Clean up"] }, false), "an automation purges"]])
      ck(!page(d, { mode }).has(nothing), `${mode}: ${why}, but it says nothing deletes history`); }
  const line = (version) => { page(overview({ version }), { mode: "advanced" }); const m = html.match(/Off until the project has checked the version\.<\/div><div class="sub"[^>]*>([^<]*)<\/div>/); return m ? m[1] : ""; };
  let v = line({ ha: "2026.12.1", problem: null, valid_until: "2027-03-01" }); ck(/^Home Assistant 2026\.12\.1 is checked, until .*2027\.$/.test(v) && v.includes("Mar"), `checked: ${v}`);
  v = line({ ha: "2027.1.0", problem: "untested", valid_until: "2027-03-01" }); ck(v === "Home Assistant 2027.1.0 isn't checked yet." || v === "Home Assistant 2027.1.0 isn&#39;t checked yet.", `untested: ${v}`);
  v = line({ ha: "2026.12.1", problem: "expired", valid_until: "2026-12-01" }); ck(/^The list of checked versions ran out on .*2026\.$/.test(v) && v.includes("Dec"), `expired: ${v}`);
  ck(!page(overview()).has("is checked, until"), "the version line is in Simple"); }
// its own revision sensor is kept for ever: that isn't a promise about the rest of the list
{ const p = new Panel(); p.mode = "advanced"; p.take(overview({ own: "sensor.own" })); p.r = { "sensor.a": [null, 90], "sensor.own": [null, 90, null, null] };
  const keptDays = p.keptDays; p.keptDays = (id) => (id === "sensor.own" ? null : 90);
  ck(!p.kept([{ id: "sensor.a" }, { id: "sensor.own" }]).includes("as promised"), "its own sensor makes a list look promised for longer"); ck(p.kept([{ id: "sensor.own" }]).startsWith("always"), "its own sensor alone");
  p.keptDays = keptDays;
  const e = (id) => ({ id, name: id, kind: "noise", rows: 1, bytes: 1, per_day: 1, day_bytes: 1, oldest: 1 }), x = new Panel(); x.mode = "simple"; x.take(overview({ own: "sensor.own", entities: [e("sensor.a"), e("sensor.own")] })); x.r = { "sensor.a": [null, 90], "sensor.own": [null, 90, null, null] }; x.render();
  ck(html.includes("2 entities") && !html.includes("to forever") && !html.includes("kept forever"), "Simple says a category is kept forever for its own sensor"); }
console.log(bad.length ? `${bad.length} broken` : "panel ok"); process.exit(bad.length ? 1 : 0);
