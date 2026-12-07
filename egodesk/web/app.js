/* EgoDesk web page (v3.4). Runs in two places with the same code:
   - on the board (http://<board>:8080): requests go over HTTP;
   - in the PC's dashboard.html: window.EGO_T is set and every request goes over MQTT
     (ego-xz7/req -> ego-xz7/res/<me>), pictures and downloads too.
    No inline handlers: every click goes through the delegated
   listener at the bottom (data-go / data-act / data-sel / ...), so the page works under
   a strict Content-Security-Policy and data from the board can never become script. */
"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"'`=]/g, c => "&#" + c.charCodeAt(0) + ";");
const pct = p => p == null ? "－" : (p * 100).toFixed(1) + "%";
const SRC = {photo: "觸控", btnc: "BTNC", mqtt: "MQTT", web: "網頁", video: "影片"};
const STATE = {active: "使用中", disabled: "已停用", trash: "回收桶"};
const MSTATE = {active: "可用", disabled: "已停用", trash: "回收桶"};
const KIND = {photo: "訓練照片", result: "辨識結果", video: "影片", model: "模型"};
const VERSION = "3.7.30";
const T = () => window.EGO_T || null;          // MQTT transport (PC dashboard) or null (board web page)
const BLANK = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
const S = {colRun: 0, play: 0, seq: 0, rev: 0, srev: 0, counts: {}, active: null, classes: [], sel: {kind: null, keys: new Set()}, busy: false};

/* ---------------- tiny helpers */
/* Page reads (GET) belong to the render that started them. If the user has moved to another
   page meanwhile, the answer is thrown away (STALE), so an old page can never overwrite the new one. */
const STALE = {stale: true};
async function api(path, opt) {
  const seq = S.seq, guard = !(opt && (opt.method || opt.live));
  if (T()) {                                   // over MQTT: same paths, same answers as HTTP
    const r = await T().request((opt && opt.method) || "GET", path, opt && opt.body ? JSON.parse(opt.body) : undefined);
    if (guard && seq !== S.seq) throw STALE;
    const j = r.data;
    if (j === undefined || j === null) throw Object.assign(new Error((r.text || "回應格式不對").slice(0, 160)), {status: r.status});
    if (r.status >= 400 || j.error) throw Object.assign(new Error(j.error || "錯誤 " + r.status), {status: r.status});
    return j;
  }
  const r = await fetch(path, Object.assign({credentials: "same-origin"}, opt || {}));
  const t = await r.text();
  if (guard && seq !== S.seq) throw STALE;
  let j; try { j = JSON.parse(t); } catch (e) { throw Object.assign(new Error(t.slice(0, 160) || r.statusText), {status: r.status}); }
  if (!r.ok || j.error) throw Object.assign(new Error(j.error || r.statusText), {status: r.status});
  return j;
}
const post = (path, body) => api(path, {method: "POST", headers: {"Content-Type": "application/json", "X-Ego": "1"}, body: JSON.stringify(body)});
function toast(m, ms) { const t = $("toast"); t.textContent = m; t.style.display = "block"; clearTimeout(toast.h); toast.h = setTimeout(() => t.style.display = "none", ms || 2800); }
function confirmBox(msg) {
  return new Promise(res => {
    $("confirm-msg").textContent = msg; $("confirm").hidden = false;
    const done = v => { $("confirm").hidden = true; res(v); };
    $("confirm-yes").onclick = () => done(true); $("confirm-no").onclick = () => done(false);
  });
}
const file = (rel, size) => "/files/" + String(rel).split("/").map(encodeURIComponent).join("/") + (size ? "?thumb=" + size : "");
const enc = encodeURIComponent;
/* <img> source: over MQTT the picture is fetched by hydrate() and shown as a blob */
const isrc = url => T() ? `src="${BLANK}" data-mq="${esc(url)}"` : `src="${esc(url)}"`;
function bar(p, color) { return `<span class="bar"><i style="width:${Math.max(0, Math.min(100, (p || 0) * 100)).toFixed(1)}%${color ? ";background:" + color : ""}"></i></span>`; }
const confColor = c => c >= .7 ? "var(--good)" : c >= .4 ? "var(--warn)" : "var(--off)";
const st = (s, txt) => `<span class="st st-${esc(s)}">${esc(txt || STATE[s] || s)}</span>`;
const srcName = s => esc(SRC[s] || s || "－");
function crumbs(list) {
  $("crumbs").innerHTML = "位置：" + list.map(([t, h], i) => i === list.length - 1 || !h ? `<b>${esc(t)}</b>` : `<a href="${esc(h)}">${esc(t)}</a>`).join(`<span class="sep">›</span>`);
}
function gone(msg, back, backText) {
  $("main").innerHTML = `<div class="card gone"><div class="big">已經不存在</div><p>${esc(msg)}</p><a href="${esc(back)}">${esc(backText)}</a></div>`;
}

/* ---------------- selection (one kind at a time) */
function selKind(kind) { if (S.sel.kind !== kind) { S.sel.kind = kind; S.sel.keys.clear(); } }
function selSet(kind, key, on) { selKind(kind); on ? S.sel.keys.add(key) : S.sel.keys.delete(key); updSel(); }
function selClear() { S.sel.kind = null; S.sel.keys.clear(); updSel(); }
function updSel() {
  document.querySelectorAll("[data-selcount]").forEach(e => e.textContent = S.sel.keys.size);
  document.querySelectorAll("[data-needsel]").forEach(b => b.disabled = !S.sel.keys.size);
  document.querySelectorAll("[data-sel]").forEach(c => {
    const on = S.sel.kind === c.dataset.kind && S.sel.keys.has(c.dataset.sel);
    c.checked = on; const th = c.closest(".th"); if (th) th.classList.toggle("sel", on);
  });
}
const cb = (kind, key) => `<input type="checkbox" data-sel="${esc(key)}" data-kind="${esc(kind)}" aria-label="選取">`;

/* action bar: which buttons make sense depends on the kind and on the state shown */
function actionBar(kind, states, keep) {
  const has = s => states.includes(s);
  const b = (op, txt, cls) => `<button class="${cls || "ghost"}" data-act="${op}" data-kind="${kind}" data-needsel disabled>${txt}</button>`;
  let h = `<div class="row actbar">已選 <b data-selcount>0</b> ${kind === "photo" ? "張" : kind === "model" ? "個" : kind === "video" ? "部" : "筆"}　`;
  if (kind === "photo" && (has("active") || has("disabled")))
    h += `<select class="relabel" data-keep="relabel" aria-label="改標到"><option value="">改標到…</option>${S.classes.map(c => `<option>${esc(c)}</option>`).join("")}</select>` + b("relabel", "改標類別");
  if (keep) h += b("keep", "標對了，保留", "okbtn");      // v3.7.8: only in 問題資料
  if (has("active") && (kind === "photo" || kind === "model")) h += b("disable", "停用", "warn");
  if (has("disabled")) h += b("enable", "啟用");
  if (has("active") || has("disabled")) h += b("trash", "移到回收桶", "danger");
  if (has("trash")) h += b("restore", "還原") + b("purge", "永久刪除", "danger");
  h += `<button class="ghost" data-selall="${kind}">全選</button><button class="ghost" data-selnone>全不選</button></div>`;
  if (keep) h += `<div class="quiet">標對了，保留＝照片確實是這一類、只是長得比較特別（模型需要學這種樣子）：不再列為可疑，移到下面「已保留」。</div>`;
  if (kind === "photo" && !has("trash")) h += `<div class="quiet">停用＝照片移到「_disabled」資料夾，訓練時略過，可隨時啟用；移到回收桶後只會出現在「回收桶」頁。改完記得重新訓練。</div>`;
  return h;
}
async function doAct(kind, op, keys, extra) {
  const what = `${keys.length} ${kind === "photo" ? "張" : "個"}${KIND[kind]}`;
  if (op === "purge" && !await confirmBox(`永久刪除 ${what}？刪了就救不回來。`)) return;
  if (op === "trash" && !await confirmBox(`把 ${what}移到回收桶？（之後可以在回收桶還原）`)) return;
  try {
    const r = await post("/api/act", Object.assign({kind, op, keys}, extra || {}));
    toast(`完成：${r.changed} 項`); applyState(r); selClear(); await refresh(true);
  } catch (e) { toast("失敗：" + e.message); refresh(true); }
}

/* ---------------- photo with boxes (boxes are in 128x128 coordinates of the centre square) */
function photoBoxes(rel, r, hi, compact) {
  const objs = (r.objects && r.objects.length) ? r.objects.map(o => ({label: o.label, conf: o.conf, box: [o.x0, o.y0, o.x1, o.y1]}))
             : (r.bbox ? [{label: r.label, conf: r.conf, box: r.bbox}] : []);
  const id = "ph" + Math.random().toString(36).slice(2);
  setTimeout(() => {
    const el = $(id); if (!el) return;
    const im = el.querySelector("img");
    const draw = () => {
      // over MQTT the <img> first holds a 1x1 placeholder: wait for the real photo, then (re)draw
      if (im.naturalWidth <= 1 || im.dataset.mq !== undefined) return;
      const W = im.naturalWidth, H = im.naturalHeight, m = Math.min(W, H) * .85;
      let c = r.crop || [Math.round((W - m) / 2), Math.round((H - m) / 2), Math.round(m)];
      // the board recognizes a smaller copy (320x240) but saves the camera's photo (640x480):
      // crop is in the small copy's pixels (its width = 2*left + side) -> scale it to this photo
      if (r.crop) { const iw = (r.size && r.size[0]) || c[0] * 2 + c[2], k = iw > 0 ? W / iw : 1; if (Math.abs(k - 1) > 0.01) c = c.map(v => v * k); }
      const f = c[2] / 128;
      const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      objs.forEach((o, i) => {
        if (!o.box || o.box[0] == null) return;
        const x = c[0] + o.box[0] * f, y = c[1] + o.box[1] * f, w = (o.box[2] - o.box[0] + 1) * f, h = (o.box[3] - o.box[1] + 1) * f;
        const col = getComputedStyle(document.body).getPropertyValue(o.conf >= .7 ? "--good" : o.conf >= .4 ? "--warn" : "--off");
        const g = document.createElementNS(ns, "g"); g.setAttribute("opacity", hi == null || hi === i ? 1 : .3);
        const rect = (a) => { const e = document.createElementNS(ns, "rect"); for (const k in a) e.setAttribute(k, a[k]); g.appendChild(e); };
        const t = `${objs.length > 1 ? (i + 1) + ". " : ""}${o.label} ${Math.round(o.conf * 100)}%`;
        // compact (the small photo on the home page): a thicker box and only the number of the list beside it
        const tt = compact ? (objs.length > 1 ? String(i + 1) : "") : t, k = compact ? 2.6 : 1;
        rect({x, y, width: w, height: h, fill: "none", stroke: col, "stroke-width": W / 160 * (compact ? 2 : 1)});
        if (tt) {
          const ty = Math.max(0, y - W / 26 * k);
          rect({x, y: ty, width: tt.length * W / 60 * k + W / 50 * k, height: W / 26 * k, fill: col});
          const tx = document.createElementNS(ns, "text"); tx.setAttribute("x", x + W / 120 * k); tx.setAttribute("y", ty + W / 34 * k);
          tx.setAttribute("font-size", W / 38 * k); tx.setAttribute("fill", "#000"); tx.textContent = tt; g.appendChild(tx);
        }
        svg.appendChild(g);
      });
      el.querySelector("svg")?.remove(); el.appendChild(svg);
    };
    im.addEventListener("load", draw);              // every time the picture (re)loads
    if (im.complete) draw();
  });
  // no box because the herb was not found (not because drawing failed): say so on the photo
  const why = r.found === 0 || r.found === false ? `<div class="nobox">沒有找到藥材的位置，所以沒有框</div>` : "";
  return `<div class="photo" id="${id}"><img ${isrc(file(rel))} alt="辨識照片">${why}</div>`;
}

function lineChart(points, opt) {
  const W = 640, H = opt.h || 150, P = 34;
  const ys = points.map(p => p[1]).filter(v => v != null);
  if (!ys.length) return `<div class="quiet">還沒有資料</div>`;
  const xs = points.map(p => p[0]), x0 = Math.min(...xs), x1 = Math.max(...xs);
  const y0 = opt.min ?? Math.min(...ys), y1 = opt.max ?? Math.max(...ys);
  const X = x => P + (x - x0) / ((x1 - x0) || 1) * (W - P - 8), Y = y => H - 18 - (y - y0) / ((y1 - y0) || 1) * (H - 30);
  const path = pts => pts.filter(p => p[1] != null).map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join("");
  const d = path(points);
  const more = (opt.more || []).map(m => `<path d="${path(m.points)}" fill="none" stroke="${m.color}" stroke-width="2"${m.dash ? ' stroke-dasharray="5 4"' : ""}/>`).join("");
  const lab = v => opt.fmt ? opt.fmt(v) : (+v).toFixed(0);
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%"><g font-size="11" fill="var(--quiet)">
    <text x="2" y="${Y(y1) + 4}">${esc(lab(y1))}</text><text x="2" y="${Y(y0) + 4}">${esc(lab(y0))}</text>
    <text x="${P}" y="${H - 2}">${esc(opt.l || "")}</text><text x="${W - 8}" y="${H - 2}" text-anchor="end">${esc(opt.r || "")}</text></g>
    <line x1="${P}" x2="${W - 8}" y1="${Y(y0)}" y2="${Y(y0)}" stroke="var(--line)"/>
    ${more}<path d="${d}" fill="none" stroke="${opt.color || "var(--accent)"}" stroke-width="2"/></svg>`;
}
function hb(n) { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; n = +n || 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return (i ? n.toFixed(1) : n) + " " + u[i]; }

/* ---------------- shared state (header) */
function applyState(s) {
  if (!s) return;
  if (s.counts) S.counts = s.counts;
  if ("active_model" in s) S.active = s.active_model;
  if ("model_problem" in s) checkModel(s.model_problem);
  if (s.recog_area) S.recog = s.recog_area;
  $("trashn").textContent = S.counts.trash || "";
}
/* v3.6.2: the recognizer only looks at the centre square (side = S.recog x the short side, model.CENTER).
   A herb outside it is "找不到藥材" -> draw that square on the live camera and on camera photos. */
function placeArea(el, w, h) {
  if (!el || !w || !h) return;
  const f = S.recog || 0.85, sd = Math.min(w, h) * f;
  Object.assign(el.style, {left: (w - sd) / 2 / w * 100 + "%", top: (h - sd) / 2 / h * 100 + "%",
                           width: sd / w * 100 + "%", height: sd / h * 100 + "%"});
  el.hidden = false;
}
const AREA = `<div class="recogarea" hidden><span>辨識範圍</span></div>`;
/* v3.7.21: 影片辨識 - the herbs of the latest video result (ego-xz7/result, mode "video") are boxed on the
   live camera picture, like on the board's own screen. Boxes are in the 128x128 view of the centre
   square (the red 辨識範圍). They go away 2 s after the last video result (video stopped) or at once
   when a photo result comes. */
function camBoxes(m) {
  clearTimeout(S.camBoxT);
  const im = $("camimg"), ph = im && im.parentElement;
  if (!ph) return;
  ph.querySelector("svg.camboxes")?.remove();
  const objs = !m ? [] : (m.objects && m.objects.length) ? m.objects
             : (m.bbox && m.top3 && m.top3[0]) ? [{label: m.top3[0][0], conf: m.top3[0][1], box: m.bbox}] : [];
  if (!objs.length) return;
  const W = im.naturalWidth > 1 ? im.naturalWidth : 320, H = im.naturalHeight > 1 ? im.naturalHeight : 240;
  const sd = Math.min(W, H) * (S.recog || 0.85), l = (W - sd) / 2, t = (H - sd) / 2, f = sd / 128;
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "camboxes"); svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid slice");       // the picture is object-fit: cover
  const css = getComputedStyle(document.body);
  objs.forEach((o, i) => {
    const b = o.box;
    if (!b || b.length < 4 || b.some(v => typeof v !== "number")) return;
    const x = l + b[0] * f, y = t + b[1] * f, w = (b[2] - b[0] + 1) * f, h = (b[3] - b[1] + 1) * f;
    const col = css.getPropertyValue(o.conf >= .7 ? "--good" : o.conf >= .4 ? "--warn" : "--off").trim() || "#2f9e44";
    const el = (tag, a) => { const e = document.createElementNS(ns, tag); for (const k in a) e.setAttribute(k, a[k]); svg.appendChild(e); return e; };
    el("rect", {x, y, width: w, height: h, fill: "none", stroke: col, "stroke-width": W / 110});
    const txt = `${objs.length > 1 ? (i + 1) + ". " : ""}${o.label} ${Math.round(o.conf * 100)}%`, fs = W / 26;
    const ty = y - fs * 1.3 >= 0 ? y - fs * 1.3 : y + h;
    el("rect", {x, y: ty, width: txt.length * fs * .95 + fs * .6, height: fs * 1.3, fill: col});
    el("text", {x: x + fs * .3, y: ty + fs * 1.02, "font-size": fs, fill: "#000"}).textContent = txt;
  });
  ph.appendChild(svg);
  S.camBoxT = setTimeout(() => camBoxes(null), 2000);
}
const isCamPhoto = href => /^\/files\/(training\/dataset|results)\/[^?]*\.jpe?g$/i.test(href || "");
/* v3.6: the chosen model was trained with an older feature version -> recognition fell back to the
   demo rules. Say it on every page until it is retrained (it used to happen without a word). */
function checkModel(problem) {
  let w = $("modelwarn");
  if (!problem) { if (w) w.remove(); return; }
  if (!w) { w = document.createElement("div"); w.id = "modelwarn"; w.className = "clockwarn"; $("crumbs").before(w); }
  w.innerHTML = `⚠ ${esc(problem)}。 <a class="btn small" href="#/models">去「模型」重新訓練</a>`;
}

/* v3.5.4: the board has no battery clock and no internet, so after a power cut its time is wrong
   (photo names, 今天, the logs). If it is more than 5 minutes off this computer, say so and offer the fix. */
function checkClock(boardNow) {
  let w = $("clockwarn");
  const off = typeof boardNow === "number" ? boardNow - Date.now() / 1000 : 0;
  if (Math.abs(off) < 300) { if (w) w.remove(); return; }
  if (!w) { w = document.createElement("div"); w.id = "clockwarn"; w.className = "clockwarn"; $("crumbs").before(w); }
  const d = new Date(boardNow * 1000), a = Math.abs(off), days = Math.floor(a / 86400), hrs = Math.floor(a % 86400 / 3600), min = Math.round(a % 3600 / 60);
  const pad = n => String(n).padStart(2, "0");
  w.innerHTML = `⚠ 板子的時間是 <b>${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}</b>，` +
    `比這台電腦${off < 0 ? "慢" : "快"}了 ${days ? days + " 天 " : ""}${hrs ? hrs + " 小時 " : ""}${!days ? min + " 分" : ""}（新照片的檔名、「今天」都會用錯的時間）。` +
    ` <button class="small" data-fixclock>用這台電腦的時間校正</button>`;
}
async function fixClock() {
  const now = new Date();
  if (!await confirmBox(`把板子的時間改成這台電腦的時間（${now.toLocaleString("zh-TW", {hour12: false})}）？`)) return;
  try {
    const r = await post("/api/time", {epoch: Date.now() / 1000, confirm: "set"});
    toast(r.message, 4000);
    checkClock((await api("/api/state", {live: true})).now);
  } catch (e) { toast("失敗：" + e.message); }
}

/* ---------------- router */
const R = {};
function parse() {
  const h = location.hash.slice(1) || "/";
  const [path, qs] = h.split("?");
  return {parts: path.split("/").filter(Boolean).map(decodeURIComponent), q: Object.fromEntries(new URLSearchParams(qs || ""))};
}
const SEC = {"": "home", history: "history", result: "history", data: "data", folders: "folders", collect: "folders", models: "models",
             videos: "videos", video: "videos", trash: "trash", system: "system", storage: "system"};
async function render(keepScroll) {
  const {parts, q} = parse();
  const sec = SEC[parts[0] || ""] || "home";
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.dataset.sec === sec));
  const y = window.scrollY, my = ++S.seq;
  if (parts[0]) $("main").classList.remove("fit");
  // background redraw: keep half-filled choices. v3.5.3: S.keep follows every change made WHILE the
  // new page is loading (over MQTT that takes a moment) - a snapshot from the start alone would put
  // back the old choice over the one just made
  S.keep = keepScroll ? snapKeep() : null;
  window.EGO_RENDERING = (window.EGO_RENDERING || 0) + 1;      // tests wait for 0 (the page is drawn)
  try {
    try { await (R[parts[0] || ""] || R[""])(parts.slice(1), q); }
    catch (e) {
      if (e === STALE || my !== S.seq) return;       // a newer render owns the page
      if (e.status === 404) gone(e.message, "#/", "回首頁");
      else $("main").innerHTML = `<div class="card err">讀取失敗：${esc(e.message)}</div>`;
    }
    if (my !== S.seq) return;
    if (S.keep) restoreKeep(S.keep);
    S.keep = null;
    // keep only selections that still exist on the page
    const shown = new Set([...document.querySelectorAll("[data-sel]")].filter(c => c.dataset.kind === S.sel.kind).map(c => c.dataset.sel));
    [...S.sel.keys].forEach(k => shown.has(k) || S.sel.keys.delete(k));
    updSel();
    if (keepScroll) window.scrollTo(0, y);
  } finally { window.EGO_RENDERING--; }
}
["input", "change"].forEach(ev => document.addEventListener(ev, e => {
  if (S.keep && e.target.closest && e.target.closest("[data-keep]")) S.keep = snapKeep();
}, true));
/* choices the person is making (改標到…, the training form): a redraw caused by the board
   (another photo, an MQTT event, ...) must not throw them away before they press the button */
function snapKeep() {
  const m = {};
  document.querySelectorAll("[data-keep]").forEach(e => (m[e.dataset.keep] = m[e.dataset.keep] || []).push(e.type === "checkbox" ? e.checked : e.value));
  return m;
}
function restoreKeep(m) {
  const seen = {};
  document.querySelectorAll("[data-keep]").forEach(e => {
    const k = e.dataset.keep, i = seen[k] = (seen[k] || 0) + 1, v = (m[k] || [])[i - 1];
    if (v === undefined || e.disabled) return;
    if (e.type === "checkbox") e.checked = v;
    else if (e.tagName !== "SELECT" || [...e.options].some(o => o.value === v)) e.value = v;
  });
}
async function refresh(keepScroll) {
  const a = document.activeElement;
  if (a && ["TEXTAREA", "INPUT", "SELECT"].includes(a.tagName) && a.type !== "checkbox") return;
  await render(keepScroll !== false);
}
window.addEventListener("hashchange", () => { selClear(); render(false).then(() => window.scrollTo(0, 0)); });

/* ================= pages ================= */
R[""] = async () => {
  crumbs([["首頁"]]);
  const o = await api("/api/overview"); applyState(o);
  const last = o.last, s = o.status, c = o.counts;
  const today = (o.today || []).map(t => `<a href="#/history?label=${enc(t.label)}&from=${o.last?.day || ""}">${esc(t.label)} ${t.n}</a>`).join("　") || "今天還沒有結果";
  // v3.5.4: the camera itself instead of 最新照片 (the photo is already in 最近 20 筆): see where the herb lies
  $("main").innerHTML = `<div id="home" class="home"><div class="homegrid">
    <section class="card camcard"><h2>攝影機<span class="more quiet" id="camfps"></span></h2>
      <div class="photo cam"><img id="camimg" alt="攝影機畫面" src="${BLANK}">${AREA.replace('class=', 'id="camarea" class=')}<div id="campred" class="campred"></div></div>
      <div class="row"><button data-cmd="capture">遠端拍照</button><button class="ghost" data-cmd="video_start">開始影片辨識</button>
        <button class="ghost" data-cmd="video_stop">停止影片辨識</button><button class="ghost" data-cmd="record_start">開始錄影</button>
        <button class="ghost" data-cmd="record_stop">停止錄影</button></div><div id="livevideo" class="quiet"></div></section>
    <section class="card" ${last ? `data-go="#/result/${last.id}"` : ""}><h2>辨識結果<span class="more quiet">${last ? "點一下看詳細 ›" : ""}</span></h2>${last ? resultSummary(last) + homePhoto(last) : `<div class="quiet">等待結果…</div>`}</section>
    <section class="card" data-go="#/system"><h2>系統狀態<span class="more quiet">歷史曲線、驅動 ›</span></h2>
      ${s ? `<div class="kv"><b>記錄時間</b><span>${esc(s.time)}</span><b>CPU 溫度</b><span>${s.cpu_temp ?? "－"} °C</span>
        <b>記憶體</b><span>${s.mem_pct ?? "－"}%</span><b>RISC-V 心跳</b><span>${s.riscv_hb ?? "－"}</span>
        <b>USB／SD</b><span>${s.usb_pct ?? "－"}%／${s.sd_pct ?? "－"}%</span></div>` : `<div class="quiet">等待狀態（每 30 秒記錄一次）…</div>`}</section>
    <section class="card" data-go="#/storage"><h2>資料總覽<span class="more quiet">各資料夾明細 ›</span></h2>
      <div class="kv"><b>辨識結果</b><span><a href="#/history">${c.results} 筆</a></span>
      <b>訓練照片</b><span><a href="#/folders">${c.photos} 張使用中</a>${c.disabled ? `，${st("disabled", c.disabled + " 張停用")}` : ""}</span>
      <b>模型</b><span><a href="#/models">${c.models} 代</a>　使用中：${S.active ? esc(S.active) : "示範（顏色規則）"}</span>
      <b>錄影</b><span><a href="#/videos">${c.videos} 部</a></span><b>回收桶</b><span><a href="#/trash">${c.trash} 項</a></span>
      <b>今天</b><span>${today}</span></div></section>
    </div><section class="card recentcard"><h2>最近 20 筆<span class="more"><a href="#/history">全部紀錄 ›</a></span></h2>${resultTable(o.recent, false)}</section></div>`;
  $("main").classList.add("fit");
  fitHome();
  camLoop(/^(#\/?)?$/, homeCam);
};
/* v3.7.7: the photo of the latest result with its herb boxes, right in the 辨識結果 card (before, only
   on the result page: 最近 20 筆 -> click). Small, so the home page still fits the window. */
function homePhoto(r) {
  return r.jpg ? `<div class="homephoto" id="homephoto">${photoBoxes(r.jpg, r, null, true)}</div>` : "";
}
/* v3.5.4: the home page fills the window exactly (no page scrolling); 最近 20 筆 scrolls in its own box.
   Phones (narrow) keep the normal long page. */
function fitHome() {
  const h = $("home");
  if (!h) return;
  const ph = h.querySelector(".camcard .photo.cam");
  if (ph) ph.style.maxWidth = "";
  if (innerWidth <= 900) { h.style.height = ""; return; }
  h.style.height = Math.max(420, Math.floor(innerHeight - h.getBoundingClientRect().top - window.scrollY - 12)) + "px";
  // v3.7.7: a low window (1366x768): the camera gets a little smaller so 最近 20 筆 keeps room for its rows
  const rc = h.querySelector(".recentcard"), need = rc ? 200 - rc.getBoundingClientRect().height : 0;
  if (ph && need > 0) ph.style.maxWidth = Math.max(380, Math.floor((ph.getBoundingClientRect().height - need) * 4 / 3)) + "px";
}
window.addEventListener("resize", fitHome);
/* v3.6.3: a card that fills the rest of the window (回收桶); its list scrolls inside. Phones: normal long page. */
function fitCard(id) {
  const c = $(id);
  if (!c) return;
  if (innerWidth <= 900) { c.style.height = ""; return; }
  c.style.height = Math.max(420, Math.floor(innerHeight - c.getBoundingClientRect().top - window.scrollY - 12)) + "px";
}
window.addEventListener("resize", () => fitCard("trashcard"));
function homeCam(t) {
  if (!$("campred") || !t) return;
  const p = t.pred;
  $("campred").textContent = !t.camera ? "板子上沒有攝影機" : p ? (p.found ? `目前模型：${p.label} ${pct(p.conf)}` : "目前模型：沒找到藥材") : "";
}
/* v3.7.12: which model made this result (slot + training time); nothing for results before v3.7.12 */
function modelTag(r) {
  if (!r.model_slot) return "";
  if (r.model_slot === "demo") return "示範規則";
  return `${esc(r.model_slot)}${r.model_slot === "model_live" ? "（即時學習）" : ""}${r.model_time ? `，${esc(r.model_time)} 訓練` : ""}`;
}
function resultSummary(r) {
  const objs = r.objects || [];
  if (!r.found) return `<div class="big">未偵測到藥材</div><div class="quiet">${esc(r.time)}・${srcName(r.source)}</div>`;
  const multi = objs.length > 1, cnt = {};
  objs.forEach(o => cnt[o.label] = (cnt[o.label] || 0) + 1);
  const head = multi ? `共 ${objs.length} 個：` + Object.entries(cnt).map(([n, c]) => `${esc(n)} ×${c}`).join("、")
                     : `${esc(r.label)}${r.pieces > 1 ? " ×" + r.pieces : ""}　${pct(r.conf)}`;
  const rows = multi ? objs.map((o, i) => `<span>${i + 1}. ${esc(o.label)}</span>${bar(o.conf, confColor(o.conf))}<span>${pct(o.conf)}</span>`)
                     : (r.top || []).map(([n, p]) => `<span>${esc(n)}</span>${bar(p)}<span>${pct(p)}</span>`);
  return `<div class="big">${head}</div><div class="quiet">${esc(r.time)}・${srcName(r.source)}・特徵 ${r.feat_ms ?? "－"} ms・${r.fpga ? "FPGA" : "ARM"}・${esc(r.model || "")}${modelTag(r) ? `<br><span class="modeltag">${modelTag(r)}</span>` : ""}</div>
    <div class="top" style="margin-top:10px">${rows.join("")}</div>`;
}
function resultTable(rows, selectable) {
  if (!rows.length) return `<div class="quiet">沒有資料</div>`;
  return `<div class="scroll"><table><tr>${selectable ? "<th></th>" : ""}<th></th><th>時間</th><th>來源</th><th>結果</th><th class="num">信心</th><th class="num">數量</th><th class="num">特徵 ms</th></tr>` +
    rows.map(r => `<tr data-go="#/result/${r.id}">${selectable ? `<td>${cb("result", String(r.id))}</td>` : ""}
      <td><img ${isrc(file(r.jpg, 96))} style="width:64px;height:48px;object-fit:cover;border-radius:4px" loading="lazy" alt=""></td>
      <td class="nowrap">${esc(r.time)}</td><td>${srcName(r.source)}</td>
      <td>${!r.found ? `<span class="quiet">未偵測到</span>` : r.objects.length > 1 ? esc(r.objects.map(o => o.label).join("、")) : esc(r.label)}</td>
      <td class="num">${r.found ? pct(r.conf) : ""}</td><td class="num">${r.pieces ?? ""}</td><td class="num">${r.feat_ms ?? ""}</td></tr>`).join("") + `</table></div>`;
}

R.result = async ([id]) => {
  let r;
  try { r = await api("/api/result/" + enc(id)); }
  catch (e) { crumbs([["首頁", "#/"], ["辨識紀錄", "#/history"], ["#" + id]]); if (e.status === 404) return gone(e.message, "#/history", "回辨識紀錄"); throw e; }
  const trash = r.state === "trash";
  crumbs(trash ? [["首頁", "#/"], ["回收桶", "#/trash?kind=result"], ["辨識結果 #" + r.id]] : [["首頁", "#/"], ["辨識紀錄", "#/history"], [`#${r.id}（${r.time}）`]]);
  const objs = r.objects || [];
  $("main").innerHTML = `${trash ? `<div class="card" style="border-color:var(--trash)">${st("trash")} 這筆在回收桶裡，不會出現在辨識紀錄。
      <button data-act1="restore" data-kind="result" data-key="${r.id}">還原</button> <button class="danger" data-act1="purge" data-kind="result" data-key="${r.id}">永久刪除</button></div>` : ""}
    <div class="row">${trash ? "" : `<button class="ghost" ${r.prev ? `data-go="#/result/${r.prev}"` : "disabled"}>‹ 上一筆</button>
      <button class="ghost" ${r.next ? `data-go="#/result/${r.next}"` : "disabled"}>下一筆 ›</button><span class="spacer"></span>
      <button class="danger" data-act1="trash" data-kind="result" data-key="${r.id}">移到回收桶</button>`}</div>
    <div class="two"><section class="card"><h2>照片 #${r.id} ${st(r.state)}</h2><div id="bigphoto">${photoBoxes(r.jpg, r)}</div>
      <div class="row"><a href="${file(r.jpg)}?dl=1">下載照片</a><a href="${file(r.json)}?dl=1">下載 JSON</a></div>${trash ? "" : toTraining(r)}</section>
    <section class="card"><h2>辨識結果</h2>${resultSummary(r)}
      ${objs.length ? `<h3>每個物件（點一下高亮）</h3><table><tr><th>#</th><th>藥材</th><th class="num">信心</th><th>框（128×128）</th></tr>` +
        objs.map((o, i) => `<tr data-hi="${i}" style="cursor:pointer"><td>${i + 1}</td><td>${esc(o.label)}</td><td class="num">${pct(o.conf)}</td><td class="quiet">${[o.x0, o.y0, o.x1, o.y1].join(", ")}</td></tr>`).join("") + `</table>` : ""}
      <h3>資料</h3><div class="kv"><b>時間</b><span>${esc(r.time)}</span><b>來源</b><span>${srcName(r.source)}</span>
        <b>模型</b><span>${esc(r.model || "")}${modelTag(r) ? `<br><span class="quiet" id="modelid">${modelTag(r)}</span>` : ""}</span><b>特徵</b><span>${r.feat_ms ?? "－"} ms（${r.fpga ? "FPGA" : "ARM"}）</span>
        <b>整體框</b><span>${esc((r.bbox || []).join(", ") || "無")}</span><b>檔案</b><span class="quiet">${esc(r.jpg)}</span></div>
      <details style="margin-top:12px"><summary>原始 JSON</summary><pre>${esc(JSON.stringify(r.raw, null, 1))}</pre></details></section></div>`;
  S.cur = r;
};

/* v3.7.11: 辨識紀錄 →「加入訓練照片」: copy the whole photo into one class's training photos */
function toTraining(r) {
  const objs = r.objects || [], score = {};
  objs.forEach(o => { score[o.label] = (score[o.label] || 0) + (o.conf || 0); });
  const best = Object.keys(score).sort((a, b) => score[b] - score[a])[0] || r.label;
  const def = S.classes.includes(best) ? best : S.classes[0];
  const kinds = [...new Set(objs.map(o => o.label))];
  const added = r.added || [];
  return `<div id="totrainbox"><h3>加入訓練照片</h3>
    ${added.length ? `<div class="ok">已加入：${added.map(a => `<a href="#/folders/${enc(a.label)}/${a.state === "disabled" ? "disabled" : "active"}">${esc(a.label)}</a>`).join("、")}</div>` : ""}
    <div class="row"><select id="totrain" aria-label="加入哪一類的訓練照片">${S.classes.map(c => `<option${c === def ? " selected" : ""}>${esc(c)}</option>`).join("")}</select>
      <button data-totrain="${r.id}">加入訓練照片</button></div>
    ${kinds.length > 1 ? `<div class="err">這張的結果有${kinds.map(esc).join("、")}：確認照片裡真的都是同一種藥材，再選那一類加入。</div>` : ""}
    <div class="quiet">把整張照片複製一份到所選類別的訓練照片：照片裡每一塊藥材都會被當成這一類，所以照片裡只能有同一種藥材。辨識紀錄不變；加錯了到「訓練照片」停用或移到回收桶。即時學習開著時會馬上學。</div></div>`;
}
async function toTrainingGo(id) {
  const label = $("totrain").value;
  try { const res = await post("/api/result_to_training", {id, label}); toast(res.message, 4000); refresh(true); }
  catch (er) { toast("失敗：" + er.message, 4000); }
}

R.history = async (p, q) => {
  const qs = new URLSearchParams(q), off = +(q.offset || 0);
  const [r, labels] = await Promise.all([api("/api/results?" + qs), api("/api/labels")]);
  const filt = Object.keys(q).filter(k => k !== "offset").length;
  crumbs([["首頁", "#/"], ["辨識紀錄", filt ? "#/history" : ""], ...(filt ? [["篩選結果"]] : [])]);
  const f = k => esc(q[k] ?? "");
  const keep = $("histcard") && S.histQ === location.hash ? boxAnchor() : null;   // v3.7.2: a redraw keeps the place
  S.histQ = location.hash;
  $("main").innerHTML = `<section class="card fillcard" id="histcard"><h2>辨識紀錄（不含回收桶裡的）</h2>
    <form id="hf" class="row">
      <label>從 <input type="date" name="from" value="${f("from")}"></label><label>到 <input type="date" name="to" value="${f("to")}"></label>
      <select name="label" aria-label="藥材"><option value="">全部藥材</option>${labels.map(l => `<option ${q.label === l ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
      <select name="source" aria-label="來源"><option value="">全部來源</option>${Object.entries(SRC).map(([k, v]) => `<option value="${k}" ${q.source === k ? "selected" : ""}>${v}</option>`).join("")}</select>
      <label>信心 ≥ <input name="min_conf" type="number" min="0" max="100" style="width:64px" value="${f("min_conf")}">%</label>
      <label>≤ <input name="max_conf" type="number" min="0" max="100" style="width:64px" value="${f("max_conf")}">%</label>
      <select name="found" aria-label="偵測"><option value="">全部</option><option value="1" ${q.found === "1" ? "selected" : ""}>有偵測到</option><option value="0" ${q.found === "0" ? "selected" : ""}>未偵測到</option></select>
      <label><input type="checkbox" name="multi" value="1" ${q.multi ? "checked" : ""}> 只看多物件</label>
      <button>查詢</button><a href="#/history">清除</a><span class="spacer"></span><a href="/api/results.csv?${esc(qs.toString())}">匯出 CSV</a></form>
    <div class="quiet">共 ${r.total} 筆${r.total ? `，第 ${off + 1}–${Math.min(off + r.limit, r.total)} 筆` : ""}</div>
    ${scrollBox(resultTable(r.rows, true), "辨識紀錄（可捲動）")}
    <div class="row"><button class="ghost" ${off ? `data-go="#/history?${esc(new URLSearchParams({...q, offset: Math.max(0, off - r.limit)}).toString())}"` : "disabled"}>‹ 上一頁</button>
      <button class="ghost" ${off + r.limit < r.total ? `data-go="#/history?${esc(new URLSearchParams({...q, offset: off + r.limit}).toString())}"` : "disabled"}>下一頁 ›</button></div>
    ${actionBar("result", ["active"])}</section>`;
  $("main").classList.add("fit");
  fitCard("histcard");
  if ($("rscroll")) { boxRestore(keep); railInit(); }
};
/* v3.7.2: a list that scrolls in its own box, with the page's own bar on the right (回收桶, 資料管理, 辨識紀錄, 訓練照片) */
function scrollBox(inner, label) {
  return `<div class="rwrap tfill"><div id="rscroll" class="rscroll" tabindex="0" aria-label="${esc(label)}">${inner}</div>` +
         `<div id="rrail" class="rail" title="拖拉或點這條捲動"><div id="rthumb" class="rthumb"></div></div></div>`;
}
window.addEventListener("resize", () => { fitCard("histcard"); fitCard("folderpage"); });

/* ---------------- 資料管理・SQL */
/* v3.7.1: 資料管理 fills the window (no page scroll bar); the five parts are tabs and the open one
   scrolls in its own box with the page's own bar (like 回收桶). 擬合度 is new. */
const DATA_TABS = [["fit", "擬合度"], ["timeline", "時間軸"], ["suspects", "問題資料"], ["sql", "SQL 查詢"], ["acts", "操作紀錄"]];
R.data = async (p, q) => {
  const tab = DATA_TABS.some(([k]) => k === q.tab) ? q.tab : q.q ? "sql" : "fit";
  crumbs([["首頁", "#/"], ["資料管理・SQL", "#/data"], [DATA_TABS.find(([k]) => k === tab)[1]]]);
  if (!$("datacard")) {
    $("main").innerHTML = `<section class="card fillcard" id="datacard"><h2>資料管理<span class="more quiet" id="datahint"></span></h2>
      <div class="tabs" id="datatabs">${DATA_TABS.map(([k, t]) => `<a href="#/data?tab=${k}" data-tab="${k}">${t}</a>`).join("")}</div>
      <div class="rwrap tfill"><div id="rscroll" class="rscroll" tabindex="0" aria-label="資料管理（可捲動）">
      <div class="pane" data-pane="fit"><div id="fit"></div><h3>模型世代<span class="more quiet">每一代比上一代多了哪些批次；點一列看那一代的詳細</span></h3><div id="gens"></div></div>
      <div class="pane" data-pane="timeline" hidden><div class="legend" style="margin-bottom:6px">
        <span><i style="background:var(--good)"></i>正常</span><span><i style="background:var(--warn)"></i>少數可疑</span>
        <span><i style="background:var(--bad)"></i>多數可疑</span><span><i style="background:var(--accent)"></i>未診斷</span>
        <span><i class="dis"></i>已停用</span><span><i style="background:var(--accent);border-radius:50%"></i>模型（數字＝第幾代）</span></div>
        <div class="scroll tlwrap"><div id="tl" class="tl"></div></div><div class="quiet">回收桶裡的照片和模型不畫在時間軸上（到「回收桶」頁看）。點色塊＝打開那一批；點圓點＝那一代模型；點灰條＝那小時的辨識紀錄。</div></div>
      <div class="pane" data-pane="suspects" hidden><div class="row"><button id="diagbtn" data-diag>重新診斷</button><span id="job" class="quiet"></span></div>
        <div class="quiet">交叉驗證：每張「使用中」的照片交給「沒看過它」的模型判斷；判成別類、或自己類別機率低於 50% 就列為可疑。</div><div id="sus"></div><div id="kept"></div></div>
      <div class="pane" data-pane="sql" hidden><div class="quiet" style="margin-bottom:6px">唯讀。查到照片、辨識結果、影片或模型後勾選，用下方按鈕處理</div>
        <div class="side"><div><div class="quiet">範例</div><div id="ex" class="tree"></div><div class="quiet" style="margin-top:10px">資料表／檢視（點一下插入）</div><div id="schema" class="tree"></div></div>
        <div><textarea id="sqlbox" spellcheck="false" aria-label="SQL"></textarea>
          <div class="row"><button data-runsql>執行（Ctrl+Enter）</button><a id="sqlcsv" href="#">匯出 CSV</a><span id="sqlinfo" class="quiet"></span></div>
          <div id="sqlout"></div></div></div></div>
      <div class="pane" data-pane="acts" hidden><div class="quiet" style="margin-bottom:6px">誰在什麼時候改了什麼</div><div id="acts"></div></div>
      </div><div id="rrail" class="rail" title="拖拉或點這條捲動"><div id="rthumb" class="rthumb"></div></div></div></section>`;
    $("sqlbox").value = q.q || sessionStorage.getItem("sql") || "SELECT * FROM batches ORDER BY start DESC";
    const s = await api("/api/schema");
    S.examples = s.examples;
    $("ex").innerHTML = s.examples.map(([t], i) => `<a href="#" data-ex="${i}">${esc(t)}</a>`).join("");
    $("schema").innerHTML = s.tables.map(t => `<a href="#" data-ins="${esc(t.table)}" title="${esc(t.columns.join("\n"))}"><span>${esc(t.table)}${t.kind === "view" ? "（檢視）" : ""}</span><span class="quiet">${t.rows}</span></a>`).join("");
    railInit();
    S.dataTab = null;
  } else if (q.q && $("sqlbox").value !== q.q) $("sqlbox").value = q.q;
  $("main").classList.add("fit");
  fitCard("datacard");
  if (S.dataTab !== tab) {                       // another tab: show it from the top
    S.dataTab = tab;
    document.querySelectorAll("#datacard [data-pane]").forEach(e => { e.hidden = e.dataset.pane !== tab; });
    document.querySelectorAll("#datatabs a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
    $("rscroll").scrollTop = 0;
  }
  const keep = boxAnchor();
  const [tl, g, sus, acts, job] = await Promise.all([api("/api/timeline"), api("/api/generations"),
    api("/api/sql?q=" + enc("SELECT name, path, label, pred_label, own_conf, batch, gen, time FROM suspects ORDER BY own_conf LIMIT 60")),
    api("/api/actions"), api("/api/rev")]);
  // v3.7.8: photos kept as 標對了, and how many of each. A board still on an older EgoDesk has no `kept`
  // view: the rest of the page still works (the banner above says to update the board)
  const none = {columns: [], rows: []}, old = v => e => { if (e === STALE) throw e; return v; };
  const [kp, cnt] = await Promise.all([
    api("/api/sql?q=" + enc("SELECT name, path, label, pred_label, own_conf, kept_time FROM kept ORDER BY kept_time DESC LIMIT 200")).catch(old(none)),
    api("/api/sql?q=" + enc("SELECT (SELECT COUNT(*) FROM suspects) AS s, (SELECT COUNT(*) FROM kept) AS k")).catch(old(null))]);
  const oldBoard = !cnt;
  S.susN = cnt ? {s: cnt.rows[0][0], k: cnt.rows[0][1]} : null;
  const live = g.generations.find(m => m.in_use) || g.generations[g.generations.length - 1];
  const m = live ? await api("/api/model/" + enc(live.slot)).catch(() => null) : null;
  await dragDone();
  $("fit").innerHTML = fitPanel(m, tl);
  $("tl").innerHTML = timeline(tl);
  $("gens").innerHTML = genTable(g);
  const rows = sus.rows.map(r => Object.fromEntries(sus.columns.map((c, i) => [c, r[i]])));
  const checked = tl.batches.some(b => b.checked);
  $("sus").innerHTML = rows.length ? photoGrid(rows.map(r => ({...r, state: "active"}))) + actionBar("photo", ["active"], !oldBoard)
                                  : `<div class="quiet" style="margin-top:8px">${checked ? "目前沒有可疑照片。" : "還沒有診斷過，按「重新診斷」。"}</div>`;
  const krows = kp.rows.map(r => Object.fromEntries(kp.columns.map((c, i) => [c, r[i]])));
  $("kept").innerHTML = oldBoard ? `<div class="quiet" style="margin-top:8px">板子上的 EgoDesk 比較舊，還沒有「標對了，保留」：更新板子（deploy_to_board.bat）後就有。</div>`
    : krows.length ? `<h3>已保留（${S.susN.k} 張）<span class="more quiet">確認過標對了，不再列為可疑；改標類別後會重新判斷</span></h3>` +
    photoGrid(krows.map(r => ({...r, state: "active", kept: 1}))) +
    `<div class="row actbar">已選 <b data-selcount>0</b> 張　<button class="ghost" data-act="unkeep" data-kind="photo" data-needsel disabled>取消保留（再列為可疑）</button>` +
    `<button class="ghost" data-selall="photo">全選</button><button class="ghost" data-selnone>全不選</button></div>` : "";
  $("acts").innerHTML = acts.length ? `<table><tr><th>時間</th><th>誰</th><th>操作</th><th>對象</th><th class="num">數量</th><th>說明</th></tr>` +
    acts.map(a => `<tr><td class="nowrap">${esc(a.time)}</td><td class="nowrap">${esc(a.who)}</td><td class="nowrap">${esc(a.op)}</td><td>${esc(a.target)}</td><td class="num">${a.n}</td><td>${esc(a.detail)}</td></tr>`).join("") + `</table>` : `<div class="quiet">還沒有操作</div>`;
  showJob(job.job);
  await runSQL(true);
  boxRestore(keep);
  railSync();
};
window.addEventListener("resize", () => fitCard("datacard"));
/* 擬合度: how well the model in use fits the photos.
   訓練 = photos it learnt, 驗證 = every 5th photo kept out of training, 交叉驗證 = 「重新診斷」
   (every photo judged by a model that never saw it). */
function fitVerdict(tr, va, cv) {
  if (tr == null || va == null) return null;
  if (tr < 0.9) return ["欠擬合", "var(--warn)", "訓練照片自己都還認不好：照片太少、類別太像，或迭代次數不夠。"];
  if (tr - va > 0.05) return ["可能過擬合", "var(--bad)", "訓練照片認得很好、沒看過的照片認不好（只是記住了訓練照片）：多拍不同擺法、不同光線的照片。"];
  if (cv != null && cv < va - 0.05) return ["驗證偏樂觀", "var(--warn)", "交叉驗證比驗證低：驗證照片和訓練照片太像（同一批連拍），實際使用會比驗證低。"];
  return ["良好", "var(--good)", cv == null ? "訓練和驗證差不多高（還沒做交叉驗證，到「問題資料」按「重新診斷」更準）。" : "訓練、驗證、交叉驗證都差不多高。"];
}
function fitPanel(m, tl) {
  if (!m) return `<div class="quiet">還沒有訓練過模型（到「模型」訓練）</div>`;
  // v3.7.8: miss = every photo the model judged wrong, also the ones kept as 標對了 (wrong = still 可疑)
  const ck = tl.batches.reduce((a, b) => a + (b.checked || 0), 0), wr = tl.batches.reduce((a, b) => a + (b.miss ?? b.wrong ?? 0), 0);
  const cv = ck ? 1 - wr / ck : null, v = fitVerdict(m.train_acc, m.val_acc, cv), h = m.history || [];
  const per = Object.entries(m.per_class || {});
  return `<div class="fitgrid"><div>
      <div class="big">第 ${m.gen} 代 ${m.in_use ? st("inuse", "辨識使用中") : ""}　${v ? `<span class="fitbadge" style="background:${v[1]}">${v[0]}</span>` : ""}</div>
      <div class="kv"><b>訓練準確率</b><span>${pct(m.train_acc)}</span><b>驗證準確率</b><span>${pct(m.val_acc)}</span>
        <b>差距</b><span>${m.train_acc != null && m.val_acc != null ? ((m.train_acc - m.val_acc) * 100).toFixed(1) + " 個百分點" : "－"}</span>
        <b>交叉驗證</b><span>${cv == null ? "還沒診斷（到「問題資料」按「重新診斷」）" : `${pct(cv)}（${ck} 張中 ${wr} 張可疑）`}</span>
        <b>損失（loss）</b><span>${h.length ? (+h[h.length - 1][1]).toFixed(4) : "－"}</span></div>
      ${v ? `<div class="quiet" style="margin-top:6px">${v[2]}</div>` : ""}
      <div class="quiet" style="margin-top:6px">判斷方式：訓練 < 90%＝欠擬合；訓練比驗證高 5 個百分點以上＝可能過擬合；交叉驗證比驗證低 5 個百分點以上＝驗證偏樂觀。</div>
      <h3>每類驗證準確率<a class="more" href="#/models/${enc(m.slot)}">混淆矩陣、詳細 ›</a></h3>
      <div class="top">${per.map(([k, x]) => `<span>${esc(k)}</span>${bar(x, x != null && x < .8 ? "var(--bad)" : null)}<span>${pct(x)}</span>`).join("")}</div></div>
    <div><h3>學習曲線<span class="more quiet"><span style="color:var(--accent)">━ 訓練</span>　<span style="color:var(--good)">━ 驗證</span></span></h3>
      ${lineChart(h.map(x => [x[0], x[2]]), {min: 0, max: 1, color: "var(--accent)", fmt: x => Math.round(x * 100) + "%", l: "迭代 0", r: "迭代 " + (h.length ? h[h.length - 1][0] : ""),
                  more: [{points: h.map(x => [x[0], x[3]]), color: "var(--good)", dash: true}]})}
      <div class="quiet">兩條線一起升到接近 100% 而且靠在一起＝擬合良好；訓練線很高、驗證線低很多＝過擬合。</div>
      <h3>損失（loss）</h3>${lineChart(h.map(x => [x[0], x[1]]), {min: 0, h: 110, color: "var(--warn)", fmt: x => (+x).toFixed(2)})}</div></div>`;
}
async function runSQL(quiet) {
  const box = $("sqlbox"); if (!box) return;
  sessionStorage.setItem("sql", box.value);
  $("sqlcsv").href = "/api/sql.csv?q=" + enc(box.value);
  try {
    const r = await api("/api/sql?q=" + enc(box.value));
    $("sqlinfo").textContent = `${r.rows.length} 列${r.truncated ? "（只顯示前 2000 列）" : ""}・${r.ms} ms`;
    $("sqlout").innerHTML = sqlTable(r);
  } catch (e) { if (e === STALE) throw e; $("sqlinfo").textContent = ""; $("sqlout").innerHTML = `<div class="err">${esc(e.message)}</div>`; }
}
/* SQL result: if it identifies photos / results / videos / models, rows can be selected and changed */
function sqlTable(r) {
  if (!r.columns.length || !r.rows.length) return `<div class="quiet">沒有結果</div>`;
  const ci = c => r.columns.indexOf(c);
  let kind = null, kcol = -1;
  if (ci("name") >= 0 && (ci("batch") >= 0 || ci("pred_label") >= 0 || String(r.rows[0][ci("path")] || "").includes("dataset"))) { kind = "photo"; kcol = ci("name"); }
  else if (ci("slot") >= 0) { kind = "model"; kcol = ci("slot"); }
  else if (ci("id") >= 0 && ci("jpg") >= 0) { kind = "result"; kcol = ci("id"); }
  else if (ci("kind") >= 0 && ci("key") >= 0) { kind = "bin"; }
  else if (ci("name") >= 0 && ci("frames") >= 0) { kind = "video"; kcol = ci("name"); }
  const sc = ci("state");
  let h = `<div class="scroll"><table><tr>${kind && kind !== "bin" ? "<th></th>" : ""}${r.columns.map(c => `<th>${esc(c)}</th>`).join("")}</tr>`;
  const states = new Set();
  for (const row of r.rows) {
    const s = sc >= 0 ? row[sc] : (kind === "photo" || kind === "result" || kind === "video" ? "active" : null);
    if (s) states.add(s);
    h += `<tr class="${s === "disabled" ? "row-disabled" : s === "trash" ? "row-trash" : ""}">${kind && kind !== "bin" ? `<td>${cb(kind, String(row[kcol]))}</td>` : ""}` + row.map((v, j) => {
      const c = r.columns[j];
      if (v == null) return `<td class="quiet">NULL</td>`;
      if ((c === "path" || c === "jpg") && /^(training|results|_trash)\//.test(v) && /\.(jpe?g|png)$/i.test(v))
        return `<td><a href="${file(v)}" target="_blank" rel="noopener"><img ${isrc(file(v, 96))} style="width:56px;height:42px;object-fit:cover;border-radius:4px" loading="lazy" alt=""></a></td>`;
      if (c === "id" && kind === "result") return `<td><a href="#/result/${enc(v)}">${esc(v)}</a></td>`;
      if (c === "batch") return `<td><a href="${batchHref(v)}">${esc(v)}</a></td>`;
      if (c === "slot") return `<td><a href="#/models/${enc(v)}">${esc(v)}</a></td>`;
      if (c === "state") return `<td>${st(v, kind === "model" ? MSTATE[v] : STATE[v])}</td>`;
      return `<td class="${typeof v === "number" ? "num" : ""}">${esc(v)}</td>`;
    }).join("") + `</tr>`;
  }
  h += `</table></div>`;
  if (kind === "bin") h += `<div class="quiet">回收桶的項目請到 <a href="#/trash">回收桶</a> 頁還原或永久刪除。</div>`;
  else if (kind) h += actionBar(kind, [...states].length ? [...states] : ["active"]);
  return h;
}
function batchHref(b) { const [folder] = String(b).split("@"); const lab = S.classes.find(c => S.folderOf?.[c] === folder) || ""; return `#/folders/${enc(lab)}/active/${enc(b)}`; }
function showJob(j) {
  if (!$("job")) return;
  $("job").innerHTML = !j ? "" : j.running ? `診斷中：${j.i} / ${j.n}…` : j.error ? `<span class="err">診斷失敗：${esc(j.error)}</span>`
    : j.done ? `上次診斷 ${esc(j.time)}：${j.photos} 張` + (S.susN ? `，現在可疑 ${S.susN.s} 張${S.susN.k ? `、已保留 ${S.susN.k} 張` : ""}` : `，可疑 ${j.suspects} 張`) : "";
  if ($("diagbtn")) $("diagbtn").disabled = !!(j && j.running);
}
function genTable(g) {
  if (!g.generations.length) return `<div class="quiet">還沒有訓練過模型</div>`;
  const pend = g.pending.batches ? `<tr><td>未訓練</td><td colspan="5" class="quiet">最新一代之後拍的</td><td class="num">${g.pending.batches}</td><td class="num">${g.pending.checked ? g.pending.wrong : "－"}</td><td></td></tr>` : "";
  return `<div class="scroll"><table><tr><th>代</th><th>時間</th><th class="num">訓練</th><th class="num">驗證</th><th>擬合</th><th class="num">比上一代</th><th class="num">新增批次</th><th class="num">新增可疑</th><th>狀態</th></tr>${pend}` +
    [...g.generations].reverse().map(m => `<tr data-go="#/models/${enc(m.slot)}" class="${m.state === "disabled" ? "row-disabled" : ""}">
      <td class="nowrap"><b>第 ${m.gen} 代</b></td><td class="nowrap">${esc(m.time)}</td><td class="num">${pct(m.train_acc)}</td><td class="num">${pct(m.val_acc)}</td>
      <td class="nowrap">${(v => v ? `<span style="color:${v[1]}">${v[0]}</span>` : "－")(fitVerdict(m.train_acc, m.val_acc, null))}</td>
      <td class="num" style="color:${m.delta == null ? "" : m.delta < -0.001 ? "var(--bad)" : "var(--good)"}">${m.delta == null ? "－" : (m.delta >= 0 ? "+" : "") + (m.delta * 100).toFixed(1)}</td>
      <td class="num">${m.new.batches ?? 0}</td><td class="num" style="color:${m.new.wrong ? "var(--bad)" : ""}">${m.new.checked ? m.new.wrong : "－"}</td>
      <td>${m.in_use ? st("inuse", "辨識使用中") : st(m.state, MSTATE[m.state])}</td></tr>`).join("") + `</table></div>`;
}
function timeline(t) {
  const evts = [...t.batches.map(b => b.start), ...t.models.map(m => m.time), ...t.results.map(r => r.hour + ":00:00")].filter(Boolean).sort();
  if (!evts.length) return `<div class="quiet">還沒有資料</div>`;
  const ms = s => new Date(String(s).replace(" ", "T")).getTime();
  const t0 = ms(evts[0]) - 120e3, t1 = Math.max(ms(t.now), ms(evts[evts.length - 1])) + 120e3;
  /* idle gaps longer than 20 min are squeezed to a short break (drawn as ≈), otherwise one old
     photo would push everything else into a few pixels */
  const GAP = 20 * 60e3, BRK = 6 * 60e3;
  const pts = [...new Set([t0, ...evts.map(ms), ...t.batches.map(b => ms(b.stop)), t1])].filter(v => !isNaN(v)).sort((a, b) => a - b), cuts = [];
  for (let i = 1; i < pts.length; i++) if (pts[i] - pts[i - 1] > GAP) cuts.push([pts[i - 1] + 60e3, pts[i] - 60e3]);
  const comp = v => cuts.reduce((c, [a, b]) => v <= a ? c : c - (Math.min(v, b) - a) * (1 - BRK / (b - a)), v);
  const classes = t.classes.filter(c => t.batches.some(b => b.label === c));
  const W = 1000, L = 70, Rm = 12, laneH = 26, top = 36, H = top + (classes.length + 1) * laneH + 22;
  const c0 = comp(t0), c1 = comp(t1);
  const Xm = v => L + (comp(v) - c0) / ((c1 - c0) || 1) * (W - L - Rm), X = s => Xm(ms(s));
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="時間軸"><defs><pattern id="stripe" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="6" fill="var(--off)"/></pattern></defs>`;
  const fmt = v => { const d = new Date(v); return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
  // ticks: start of every stretch without a break, then evenly inside long stretches; never overlapping
  const starts = [t0, ...cuts.map(c => c[1])], ends = [...cuts.map(c => c[0]), t1];
  let lastX = -1e9;
  starts.forEach((a, i) => {
    const b = ends[i], n = Math.max(1, Math.floor((Xm(b) - Xm(a)) / 160));
    for (let k = 0; k < n; k++) {
      const v = a + (b - a) * k / n, x = Xm(v);
      if (x - lastX < 95) continue; lastX = x;
      s += `<line x1="${x}" x2="${x}" y1="${top - 6}" y2="${H - 18}" stroke="var(--line)"/><text x="${x}" y="${H - 4}" text-anchor="${x < L + 30 ? "start" : "middle"}">${fmt(v)}</text>`;
    }
  });
  cuts.forEach(([a, b]) => { const x = (Xm(a) + Xm(b)) / 2;
    s += `<g><title>${fmt(a)} ～ ${fmt(b)} 沒有資料（已縮短）</title><rect x="${x - 5}" y="${top - 6}" width="10" height="${H - top - 12}" fill="var(--card)"/>
      <text x="${x}" y="${H - 22}" text-anchor="middle" style="font-size:16px">≈</text></g>`; });
  s += `<text x="4" y="${top - 12}">模型</text>`;
  t.models.forEach(m => {
    const x = X(m.time), c = m.state === "active" ? "var(--accent)" : "var(--off)";
    s += `<g data-go="#/models/${enc(m.slot)}"><title>第 ${m.gen} 代 ${esc(m.time)} 驗證 ${pct(m.val_acc)}${m.state === "disabled" ? "（已停用）" : ""}</title>
      <line x1="${x}" x2="${x}" y1="${top - 8}" y2="${H - 18}" stroke="${c}" stroke-dasharray="3 3"/><circle cx="${x}" cy="${top - 18}" r="10" fill="${c}"/>
      <text x="${x}" y="${top - 14}" text-anchor="middle" style="fill:#fff">${m.gen}</text></g>`;
  });
  classes.forEach((c, i) => {
    const y = top + i * laneH;
    s += `<text x="4" y="${y + 17}">${esc(c)}</text><line x1="${L}" x2="${W - Rm}" y1="${y + laneH}" y2="${y + laneH}" stroke="var(--line)"/>`;
    t.batches.filter(b => b.label === c).forEach(b => {
      const x = X(b.start), w = Math.max(8, X(b.stop) - x), tot = b.active + b.disabled;
      const wa = tot ? w * b.active / tot : 0, wr = b.checked ? b.wrong / b.checked : 0;
      const col = !b.checked ? "var(--accent)" : wr > .3 ? "var(--bad)" : wr > 0 ? "var(--warn)" : "var(--good)";
      s += `<g data-go="#/folders/${enc(c)}/${b.active ? "active" : "disabled"}/${enc(b.batch)}"><title>${esc(b.batch)}：${b.active} 張使用中、${b.disabled} 張停用${b.checked ? "，可疑 " + b.wrong : ""}，${b.gen ? "第 " + b.gen + " 代開始使用" : "尚未訓練"}</title>
        ${wa ? `<rect x="${x}" y="${y + 5}" width="${wa}" height="${laneH - 10}" rx="2" fill="${col}"/>` : ""}
        ${b.disabled ? `<rect x="${x + wa}" y="${y + 5}" width="${w - wa}" height="${laneH - 10}" rx="2" fill="url(#stripe)" stroke="var(--off)"/>` : ""}</g>`;
    });
  });
  const y = top + classes.length * laneH, mx = Math.max(1, ...t.results.map(r => r.n));
  s += `<text x="4" y="${y + 17}">辨識</text>`;
  t.results.forEach(r => {
    const x = X(r.hour + ":00:00"), h = Math.max(2, (laneH - 6) * r.n / mx), xe = Xm(ms(r.hour + ":00:00") + 3600e3);
    s += `<rect data-go="#/history?from=${r.hour.slice(0, 10)}&to=${r.hour.slice(0, 10)}" x="${x}" y="${y + laneH - 2 - h}" width="${Math.max(4, xe - x - 1)}" height="${h}" fill="var(--quiet)" opacity=".5"><title>${esc(r.hour)} 時：${r.n} 筆</title></rect>`;
  });
  return s + `</svg>`;
}
function photoGrid(rows) {
  return `<div class="thumbs">` + rows.map(r => {
    const s = r.state || "active", wrong = r.pred_label && r.pred_label !== r.label && !r.kept;
    return `<div class="th s-${esc(s)}">${cb("photo", r.name)}
      <a href="${file(r.path)}" target="_blank" rel="noopener"><img ${isrc(file(r.path, 160))} loading="lazy" alt="${esc(r.label)}"></a>
      ${s !== "active" ? `<span class="tag">${st(s)}</span>` : ""}${wrong ? `<span class="wrongtag st st-wrong">像 ${esc(r.pred_label)}</span>` : ""}${r.kept ? `<span class="wrongtag st st-kept" title="在「問題資料」確認過：標對了，保留">已保留</span>` : ""}
      <div class="cap"><span>${esc(r.label)}</span><span class="quiet">${r.own_conf != null ? "自身 " + Math.round(r.own_conf * 100) + "%" : esc(String(r.time || "").slice(11, 19))}</span></div></div>`;
  }).join("") + `</div>`;
}

/* ---------------- 訓練照片：資料夾樹 + 麵包屑 */
R.folders = async ([label, state, batch]) => {
  const f = await api("/api/folders");
  S.folderOf = Object.fromEntries(f.map(x => [x.label, x.folder]));
  label = label || (f.find(x => x.active) || f[0]).label;
  state = state === "disabled" ? "disabled" : "active";
  const fo = f.find(x => x.label === label);
  if (!fo) return gone("沒有這個類別", "#/folders", "回訓練照片");
  let d, b = null;
  if (batch) {
    try { b = await api("/api/batch/" + enc(batch)); }
    catch (e) { if (e.status === 404) { crumbs([["首頁", "#/"], ["訓練照片", "#/folders"], [label, `#/folders/${enc(label)}`], [STATE[state], `#/folders/${enc(label)}/${state}`], ["批次"]]); return gone(e.message, `#/folders/${enc(label)}/${state}`, "回 " + label + "／" + STATE[state]); } throw e; }
  } else d = await api(`/api/dataset/${enc(label)}?state=${state}`);
  const bt = b ? b.batch : null;
  crumbs([["首頁", "#/"], ["訓練照片", "#/folders"], [label, `#/folders/${enc(label)}`], [STATE[state], batch ? `#/folders/${enc(label)}/${state}` : ""],
          ...(batch ? [["批次 " + String(bt.start).slice(5, 16)]] : [])]);
  const tree = f.map(x => {
    const open = x.label === label;
    const node = (s) => {
      const bs = x.batches.filter(y => s === "active" ? y.active : y.disabled);
      return `<a class="l1 ${open && state === s && !batch ? "on" : ""}" href="#/folders/${enc(x.label)}/${s}"><span>${s === "active" ? "📂 使用中" : "🚫 已停用"}</span><span class="quiet">${x[s]}</span></a>` +
        (open && state === s ? bs.map(y => `<a class="l2 ${batch === y.batch ? "on" : ""}" href="#/folders/${enc(x.label)}/${s}/${enc(y.batch)}"><span>${esc(String(y.start).slice(5, 16))}${y.wrong ? ` <span class="st st-wrong">${y.wrong}</span>` : ""}</span><span class="quiet">${s === "active" ? y.active : y.disabled}</span></a>`).join("") : "");
    };
    return `<div class="${open ? "open" : ""}"><a href="#/folders/${enc(x.label)}"><span>${open ? "▾" : "▸"} 📁 ${esc(x.label)}</span><span class="quiet">${x.active}${x.disabled ? "＋" + x.disabled : ""}</span></a>${open ? node("active") + node("disabled") : ""}</div>`;
  }).join("");
  const where = `~/herb/training/dataset/${fo.folder}/${state === "disabled" ? "_disabled/" : ""}${batch ? "（批次 " + esc(bt.start) + " 起的 " + (state === "active" ? bt.active : bt.disabled) + " 張）" : ""}`;
  const rows = b ? b.photos.filter(x => x.state === state) : d.rows;
  const keep = $("folderpage") && S.folderHash === location.hash ? boxAnchor() : null;   // v3.7.2
  S.folderHash = location.hash;
  const head = b ? `<div class="kv"><b>批次</b><span>${esc(bt.batch)}</span><b>時間</b><span>${esc(bt.start)} ～ ${esc(String(bt.stop).slice(11))}</span>
      <b>世代</b><span>${bt.gen ? `第 ${bt.gen} 代開始使用` : "尚未訓練"}</span>
      <b>這批共</b><span>${st("active", bt.active + " 張使用中")} ${bt.disabled ? st("disabled", bt.disabled + " 張停用") : ""}</span>
      <b>診斷</b><span>${bt.checked ? `${bt.wrong} / ${bt.checked} 張可疑（平均自身機率 ${pct(bt.avg_own_conf)}）` : "尚未診斷"}</span></div>
      ${bt.disabled && state === "active" ? `<div class="row"><a href="#/folders/${enc(label)}/disabled/${enc(bt.batch)}">看這批停用的 ${bt.disabled} 張 ›</a></div>` : ""}
      ${bt.active && state === "disabled" ? `<div class="row"><a href="#/folders/${enc(label)}/active/${enc(bt.batch)}">看這批使用中的 ${bt.active} 張 ›</a></div>` : ""}`
    : `<div class="quiet">${d.batches.length} 批（點左邊的日期打開一批）</div>`;
  $("main").innerHTML = `<div class="side fillside" id="folderpage"><section class="card treecard"><h2>資料夾</h2><div class="tree">${tree}</div>
      <div class="quiet" style="margin-top:12px">回收桶裡的照片不在這裡，請到 <a href="#/trash?kind=photo">回收桶</a>。</div></section>
    <div class="col fillcol" id="foldermain"><section class="card"><h2>增加訓練照片</h2><div class="stack">
      <a class="btn" href="#/collect">📷 遠端拍訓練照片</a>
      <button class="ghost" data-upload="${esc(label)}">⬆ 上傳筆電的照片到「${esc(label)}」</button>
      <button class="ghost" data-importsd>從 SD 卡匯入</button></div>
      <div class="quiet" style="margin-top:8px">上傳的照片會先檢查，再重新壓縮成 640 像素的 JPEG。</div></section>
    <section class="card fillcard" id="photocard"><h2>${esc(label)} ／ ${st(state)}${batch ? " ／ 批次" : ""}<span class="more quiet">${rows.length} 張
      ${rows.length ? `<button class="ghost small" data-zip="${esc(batch ? "batch=" + enc(batch) : "label=" + enc(label) + "&state=" + state)}">⬇ 下載這些照片（zip）</button>` : ""}</span></h2>
      <div class="where">${esc(where)}</div>${head}
      ${b && b.photos.some(x => x.pred_label && x.pred_label !== x.label && !x.kept && x.state === state) ? `<div class="row"><button class="ghost" data-selwrong>只選可疑的</button></div>` : ""}
      ${rows.length ? scrollBox(photoGrid(rows), "訓練照片（可捲動）") : `<div class="quiet" style="margin-top:10px">這裡沒有照片</div>`}
      ${rows.length ? actionBar("photo", [state]) : ""}</section></div></div>`;   /* v3.5.3: both cards in the wide right column */
  S.wrong = rows.filter(x => x.pred_label && x.pred_label !== x.label && !x.kept).map(x => x.name);
  $("main").classList.add("fit");
  fitCard("folderpage");
  if ($("rscroll")) { boxRestore(keep); railInit(); }
};

/* ---------------- 遠端拍訓練照片（和觸控螢幕的「訓練資料」一樣） */
R.collect = async () => {
  crumbs([["首頁", "#/"], ["訓練照片", "#/folders"], ["遠端拍訓練照片"]]);
  const st0 = await api("/api/collect");
  if (!$("colpage")) {                          // build once; later redraws only update the numbers
    S.colLabel = S.colLabel || st0.label;
    $("main").innerHTML = `<div class="two colfit" id="colpage"><section class="card" id="colcam"><h2>攝影機<span class="more quiet" id="camfps"></span></h2>
        <div class="photo cam"><img id="camimg" alt="攝影機畫面" src="${BLANK}">${AREA.replace('class=', 'id="camarea" class=')}<div id="campred" class="campred"></div></div>
        <div id="camhealth" class="quiet camhealth"></div>
        <div id="colbusy" class="colbusy"></div></section>
      <section class="card fillcard" id="colside"><h2>拍到哪一類</h2><div class="clsbtns" id="clsbtns"></div>
        <div class="row"><button data-col="shot">拍 1 張</button><button class="ghost" data-col="burst">連拍 ${st0.burst_n} 張</button>
          <button class="ghost" data-col="video" id="vidbtn">錄影 ${st0.video_secs} 秒</button></div>
        <div class="row"><label class="ck"><input type="checkbox" id="livechk" data-live> 即時學習（每拍完一批就重新訓練並改用）</label></div>
        <div class="row"><button class="danger" data-col="undo" id="undobtn">復原上一批</button><span class="quiet" id="lastbatch"></span></div>
        <div id="colmsg" class="quiet"></div>
        <div id="recent" class="recent"></div></section></div>`;
    collectLoop();
  }
  $("main").classList.add("fit");               // v3.7.3: the page does not scroll; 最近拍的 scrolls in its box
  fitCollect();
  updateCollect(st0);
};
/* v3.7.3: 遠端拍訓練照片 fills the window: the right card's 最近拍的 takes the rest of its height, the camera
   picture shrinks (keeping 4:3) when needed. Phones (<= 900 px wide) and windows lower than 760 px: normal long page. */
function fitCollect() {
  const pg = $("colpage"), cam = $("colcam");
  if (!pg || !cam) return;
  const ph = cam.querySelector(".photo.cam");
  const fit = innerWidth > 900 && innerHeight >= 760;     // too low a window: 最近拍的 would be one row -> normal page
  pg.classList.toggle("colfit", fit);
  if (!fit) { pg.style.height = ""; ph.style.maxWidth = ""; railSync(); return; }
  fitCard("colpage");
  ph.style.maxWidth = "";
  const others = [...cam.children].filter(e => e !== ph).reduce((a, e) => a + e.getBoundingClientRect().height, 0);
  const cs = getComputedStyle(cam), pad = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + 24;
  const avail = cam.clientHeight - others - pad;
  if (avail > 120 && ph.getBoundingClientRect().height > avail) ph.style.maxWidth = Math.floor(avail * 4 / 3) + "px";
  railSync();
}
window.addEventListener("resize", fitCollect);
function updateCollect(t) {
  if (!$("colpage") || !t) return;
  S.colLabel = S.colLabel || t.label;
  const busy = !!t.busy;
  $("clsbtns").innerHTML = t.labels.map(l => `<button class="${l === S.colLabel ? "" : "ghost"}" data-cl="${esc(l)}" ${busy ? "disabled" : ""}>${esc(l)} <span class="pill">${t.counts[l] || 0}</span></button>`).join("");
  document.querySelectorAll("[data-col=shot], [data-col=burst]").forEach(b => (b.disabled = busy || !t.camera));
  const vb = $("vidbtn");
  vb.disabled = !t.camera || t.busy === "burst";
  vb.dataset.col = t.busy === "video" ? "stop" : "video";
  vb.textContent = t.busy === "video" ? `停止（剩 ${Math.ceil(t.seconds_left)} 秒）` : `錄影 ${t.video_secs} 秒`;
  vb.className = t.busy === "video" ? "danger" : "ghost";
  if (document.activeElement !== $("livechk")) $("livechk").checked = t.live;
  $("undobtn").disabled = busy || !t.last_batch;
  $("lastbatch").textContent = t.last_batch ? `上一批：${t.last_label} ${t.last_what}` : "";
  $("colbusy").innerHTML = !t.camera ? `<div class="err">板子上沒有攝影機</div>` : t.busy === "burst" ? `<div class="st st-wrong">連拍中，剩 ${t.left} 張</div>`
    : t.busy === "video" ? `<div class="st st-wrong">錄影擷取中，剩 ${Math.ceil(t.seconds_left)} 秒</div>` : "";
  $("colmsg").textContent = t.msg || (t.train_busy ? "訓練器忙碌中…" : "");
  const p = t.pred;
  $("campred").textContent = p ? (p.found ? `目前模型：${p.label} ${pct(p.conf)}` : "目前模型：沒找到藥材") : "";
  camHealth(t);
  updateRecent(false, t.counts);
}
/* v3.5.3: broken frames from the camera are skipped (never shown, never saved) - say how many, and
   whether the 60 Hz anti-flicker setting took */
function camHealth(t) {
  const f = t.frames || {}, r = t.camera_controls || {}, v = t.camera_settings || {}, bits = [];
  if (f.bad) bits.push(`<span class="st st-wrong">壞畫面 ${f.bad} 張已自動跳過</span>（好畫面 ${f.good}，最近一次 ${esc(f.last_bad || "")}）` +
    (f.bad * 20 > (f.good + f.bad) ? "：壞得很多，請檢查 USB 線、插頭或攝影機供電" : ""));
  const said = k => r[k] === undefined ? "" : r[k] === "ok" ? "（已設定）" : `（攝影機不接受：${esc(r[k])}）`;
  if (Object.keys(r).length) {
    bits.push(`防閃爍：${{0: "關閉", 1: "50 Hz", 2: "60 Hz"}[v.power_line_frequency] || "?"}${said("power_line_frequency")}`);
    const ex = v.exposure_time_absolute, real = (t.camera_actual || {}).exposure_time_absolute;
    const off = x => Math.abs(x / 83.333 - Math.round(x / 83.333)) > 0.03;    // not a whole number of lamp flickers
    bits.push(v.auto_exposure === 1 && ex ? `曝光：手動 ${(ex / 10).toFixed(1)} ms${said("exposure_time_absolute")}` +
      (real != null && r.exposure_time_absolute === "ok" ? `，攝影機實際 ${(real / 10).toFixed(1)} ms` : "") +
      (off(real != null ? real : ex) ? "<span class=\"st st-wrong\">不是 1/120 秒的倍數，可能有橫紋</span>" : "")
      : `曝光：自動${said("auto_exposure")}（光線一閃一閃時可能出現橫紋）`);
  }
  $("camhealth").innerHTML = bits.join("<br>");
}
/* the newest photos of the chosen class right under the buttons: a bad shot is deleted at once */
/* v3.7.13: every photo of the class (was: the newest 60), newest first, in a box of its own that scrolls.
   The folder API gives 200 per page, so the pages are fetched one after another. */
async function allPhotos(lab) {
  let d = await api(`/api/dataset/${enc(lab)}?state=active`, {live: true}), rows = d.rows.slice();
  while (rows.length < d.total && d.rows.length) {
    d = await api(`/api/dataset/${enc(lab)}?state=active&offset=${rows.length}`, {live: true});
    rows = rows.concat(d.rows);
  }
  return {total: d.total, rows};
}
async function updateRecent(force, counts) {
  if (!$("recent") || !S.colLabel) return;
  const key = S.colLabel + ":" + (counts ? counts[S.colLabel] : "") + ":" + S.rev;
  if (!force && key === S.recentKey) return;
  if (S.recentBusy) { S.recentAgain = true; return; }
  S.recentBusy = true; S.recentKey = key;
  try {
    const lab = S.colLabel, d = await allPhotos(lab);
    const rows = d.rows.slice().sort((a, b) => String(b.time).localeCompare(String(a.time)) || b.name.localeCompare(a.name));
    if (!$("recent") || lab !== S.colLabel) return;
    await dragDone();                                       // v3.6.3: never pull the bar away under the mouse
    if (!$("recent") || lab !== S.colLabel) return;
    const box = $("rscroll"), top = box && S.recentLab === lab ? box.scrollTop : 0;   // a redraw keeps where you scrolled to
    S.recentLab = lab;
    $("recent").innerHTML = `<h3>「${esc(lab)}」全部 ${rows.length} 張<span class="more quiet">最新的在最前面・共 ${d.total} 張・${rows.length > 12 ? "往下捲看更早的・" : ""}點照片放大檢查・
        <a href="#/folders/${enc(lab)}/active">全部 ›</a></span></h3>` +
      (rows.length ? `<div class="rwrap"><div id="rscroll" class="rscroll" tabindex="0" aria-label="最近拍的照片（可捲動）">${photoGrid(rows)}</div>` +
                     `<div id="rrail" class="rail" title="拖拉或點這條捲動"><div id="rthumb" class="rthumb"></div></div></div>` + actionBar("photo", ["active"])
                   : `<div class="quiet">這一類還沒有照片</div>`);
    if ($("rscroll")) { $("rscroll").scrollTop = top; railInit(); }
    const shown = new Set([...document.querySelectorAll("[data-sel]")].filter(c => c.dataset.kind === S.sel.kind).map(c => c.dataset.sel));
    [...S.sel.keys].forEach(k => shown.has(k) || S.sel.keys.delete(k));
    updSel();
  } catch (e) { S.recentKey = ""; }
  finally { S.recentBusy = false; if (S.recentAgain) { S.recentAgain = false; updateRecent(true); } }
}
/* the scroll bar beside 最近拍的: drawn by the page itself, so it shows on every PC and phone
   (Windows, Mac and phones draw – or hide – their own bars differently). Drag it, or click above/below it. */
/* v3.6.3: a background redraw waits while the bar is being dragged (it used to replace the bar mid-drag) */
async function dragDone() {
  for (let i = 0; i < 600 && document.querySelector(".rail.drag"); i++) await new Promise(ok => setTimeout(ok, 100));
}
function railSync() {
  const b = $("rscroll"), r = $("rrail"), t = $("rthumb");
  if (!b || !r || !t) return;
  const ch = b.clientHeight, sh = b.scrollHeight, rh = r.clientHeight;
  r.classList.toggle("off", sh <= ch + 1);
  const th = Math.max(28, Math.round(rh * ch / Math.max(sh, 1)));
  t.style.height = th + "px";
  t.style.top = Math.round((rh - th) * b.scrollTop / Math.max(1, sh - ch)) + "px";
}
function railInit() {
  const b = $("rscroll"), r = $("rrail"), t = $("rthumb");
  b.addEventListener("scroll", railSync, {passive: true});
  b.querySelectorAll("img").forEach(im => im.addEventListener("load", railSync));
  if (window.ResizeObserver) new ResizeObserver(railSync).observe(b);
  r.addEventListener("pointerdown", e => {
    if (e.button) return;
    e.preventDefault();
    railSync();                                              // where the handle really is now (scroll events come a frame later)
    const tr = t.getBoundingClientRect();
    if (e.clientY < tr.top || e.clientY > tr.bottom) {      // click above / below the handle: one box up / down
      b.scrollTop += (e.clientY < tr.top ? -1 : 1) * b.clientHeight * 0.9;
      railSync();
      return;
    }
    const y0 = e.clientY, s0 = b.scrollTop, per = (b.scrollHeight - b.clientHeight) / Math.max(1, r.clientHeight - t.offsetHeight);
    r.classList.add("drag");
    r.setPointerCapture(e.pointerId);
    const mv = ev => { b.scrollTop = s0 + (ev.clientY - y0) * per; railSync(); };
    const up = () => { r.classList.remove("drag"); r.removeEventListener("pointermove", mv); r.removeEventListener("pointerup", up); r.removeEventListener("pointercancel", up); };
    r.addEventListener("pointermove", mv); r.addEventListener("pointerup", up); r.addEventListener("pointercancel", up);
  });
  railSync();
}
async function getBlob(url) {                    // a picture over HTTP or MQTT
  if (T()) return (await mqFetch(url)).blob;
  const r = await fetch(url, {credentials: "same-origin", cache: "no-store"});
  if (!r.ok) {                                 // say what the board said (e.g. the camera sends broken frames)
    let m = "";
    try { m = (await r.json()).error || ""; } catch (e) {}
    throw new Error(m || "讀不到畫面（" + r.status + "）");
  }
  return r.blob();
}
async function camLoop(hashRe, onStatus) {
  const my = ++S.colRun;
  let next = 0, n = 0, t0 = Date.now();
  while (S.colRun === my && $("camimg") && hashRe.test(location.hash)) {
    const t = Date.now();
    try {
      const u = URL.createObjectURL(await getBlob("/api/camera/frame")), im = $("camimg");
      if (!im || S.colRun !== my) { URL.revokeObjectURL(u); break; }
      const old = im.src; im.src = u; if (old.startsWith("blob:")) setTimeout(() => URL.revokeObjectURL(old), 500);
      im.onload = () => placeArea($("camarea"), im.naturalWidth, im.naturalHeight);
      n++; if (Date.now() - t0 > 2000) { $("camfps").textContent = `${(n * 1000 / (Date.now() - t0)).toFixed(1)} 張／秒`; n = 0; t0 = Date.now(); }
    } catch (e) { if ($("camfps")) $("camfps").textContent = e.message; await new Promise(ok => setTimeout(ok, 1500)); }
    if (Date.now() >= next) { next = Date.now() + 1000; api("/api/collect", {live: true}).then(onStatus, () => {}); }
    await new Promise(ok => setTimeout(ok, Math.max(0, (T() ? 400 : 250) - (Date.now() - t))));
  }
}
const collectLoop = () => camLoop(/^#\/collect/, updateCollect);
async function collectAct(action) {
  try {
    const r = await post("/api/collect", {action, label: S.colLabel});
    toast(r.message); updateCollect(r.status);
  } catch (er) { toast("失敗：" + er.message); }
}

/* ---------------- 上傳筆電的照片、打包下載、SD 匯入 */
function pickFiles(label) {
  let inp = $("upfile");
  if (!inp) { inp = document.createElement("input"); inp.type = "file"; inp.id = "upfile"; inp.accept = "image/*"; inp.multiple = true; inp.hidden = true; document.body.appendChild(inp); }
  inp.value = ""; inp.dataset.label = label; inp.click();
}
async function shrink(file) {                    // at most 1280 px JPEG, so one picture fits one request
  let bmp;
  try { bmp = await createImageBitmap(file); } catch (e) { throw new Error("看不懂這個檔案，不是照片"); }
  const k = Math.min(1, 1280 / Math.max(bmp.width, bmp.height)), c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  const blob = await new Promise(ok => c.toBlob(ok, "image/jpeg", 0.9));
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let bin = ""; for (let i = 0; i < bytes.length; i += 32768) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 32768));
  return btoa(bin);
}
async function uploadFiles(label, files) {
  let ok = 0; const bad = [];
  for (let i = 0; i < files.length; i++) {
    toast(`上傳到「${label}」${i + 1} / ${files.length}…`, 60000);
    try { await post("/api/upload", {label, b64: await shrink(files[i])}); ok++; }
    catch (e) { bad.push(`${files[i].name}：${e.message}`); }
  }
  toast(`上傳完成：${ok} 張到「${label}」${bad.length ? `；${bad.length} 張沒有上傳（${bad[0]}${bad.length > 1 ? "…" : ""}）` : ""}`, bad.length ? 8000 : 3000);
  S.uploaded = {ok, bad};
  refresh(true);
}
async function dlZip(q) {
  try {
    const info = await api("/api/zipinfo?" + q, {live: true});   // v3.7.29: a background redraw must not throw it away
    for (let i = 0; i < info.parts; i++) {
      const url = `/api/zip?${q}&part=${i}`;
      if (T()) await mqOpen(url + "&dl=1");
      else { const a = document.createElement("a"); a.href = url; a.download = ""; document.body.appendChild(a); a.click(); a.remove(); await new Promise(ok => setTimeout(ok, 800)); }
    }
    toast(`下載 ${info.files} 張照片${info.parts > 1 ? `（分成 ${info.parts} 個 zip）` : ""}`);
  } catch (er) { toast("失敗：" + (er.message || "請再按一次")); }
}
async function importSD() {
  if (!(await confirmBox("從 SD 卡的 herb_images 資料夾匯入照片？已經匯入過、或後來被停用／刪除的照片不會重複匯入。"))) return;
  try { const r = await post("/api/train", {action: "import_sd"}); showTrain(r.train); toast("開始從 SD 卡匯入"); }
  catch (er) { toast("失敗：" + er.message); }
}

/* ---------------- 模型 */
R.models = async ([slot]) => {
  if (!slot) {
    crumbs([["首頁", "#/"], ["模型"]]);
    const [{models: ms, active_model}, tr] = await Promise.all([api("/api/models"), api("/api/train")]);
    $("main").innerHTML = trainCard(tr) + `<section class="card"><h2>模型（每次訓練＝一代）<span class="more quiet">辨識目前使用：${active_model ? esc(active_model) : "示範（顏色規則）"}</span></h2>${ms.length ? `<div class="scroll"><table><tr><th></th><th>代</th><th>時間</th><th>類別</th><th class="num">訓練</th><th class="num">驗證</th><th class="num">照片</th><th>狀態</th></tr>` +
      ms.map(m => `<tr data-go="#/models/${enc(m.slot)}" class="${m.state === "disabled" ? "row-disabled" : ""}"><td>${cb("model", m.slot)}</td><td class="nowrap"><b>第 ${m.gen} 代</b></td><td class="nowrap">${esc(m.time)}</td><td>${esc(m.classes)}</td>
        <td class="num">${pct(m.train_acc)}</td><td class="num">${pct(m.val_acc)}</td><td class="num">${m.photos ?? ""}</td><td>${m.in_use ? st("inuse", "辨識使用中") : st(m.state, MSTATE[m.state])}</td></tr>`).join("") + `</table></div>` + actionBar("model", ["active", "disabled"]) : `<div class="quiet">還沒有模型（用上面的「訓練」）</div>`}
      <div class="row"><button class="ghost" data-use="">辨識改用示範（顏色規則）</button></div></section>`;
    showTrain(tr);                               // header badge = what the page shows, at the same moment
    return;
  }
  let m;
  try { m = await api("/api/model/" + enc(slot)); }
  catch (e) { crumbs([["首頁", "#/"], ["模型", "#/models"], [slot]]); if (e.status === 404) return gone(e.message, "#/models", "回模型"); throw e; }
  crumbs(m.state === "trash" ? [["首頁", "#/"], ["回收桶", "#/trash?kind=model"], [`第 ${m.gen} 代`]] : [["首頁", "#/"], ["模型", "#/models"], [`第 ${m.gen} 代（${m.slot}）`]]);
  const h = m.history || [], per = Object.entries(m.per_class || {});
  const k1 = s => `data-act1="${s}" data-kind="model" data-key="${esc(m.slot)}"`;
  $("main").innerHTML = `<div class="two"><section class="card"><h2>第 ${m.gen} 代・${esc(m.slot)} ${m.in_use ? st("inuse", "辨識使用中") : st(m.state, MSTATE[m.state])}</h2>
      <div class="kv"><b>時間</b><span>${esc(m.time)}</span><b>類別</b><span>${esc((m.classes || []).join("、"))}</span>
        <b>訓練／驗證</b><span>${pct(m.train_acc)}／${pct(m.val_acc)}</span><b>迭代</b><span>${m.epochs}（${m.seconds} 秒）</span>
        <b>特徵</b><span>${m.features} 個（第 ${m.feat_ver} 版）・${m.fpga ? "FPGA" : "ARM"}</span>
        <b>照片</b><span>${esc(Object.entries(m.counts || {}).map(([k, v]) => k + " " + v).join("、"))}</span>
        ${m.no_herb != null ? `<b>找不到藥材</b><span>${m.no_herb} 張（沒拿來訓練；「重新診斷」會列出來，靠近一點重拍）</span>
        <b>亮度擴增</b><span>${m.aug_rows} 筆（每張也學暗 20%、亮 30%）</span>` : ""}</div>
      <div class="row">${m.state === "active" && !m.in_use ? `<button data-use="${esc(m.slot)}">辨識改用這一代</button>` : ""}
        ${m.state === "active" ? `<button class="warn" ${k1("disable")}>停用</button>` : ""}${m.state === "disabled" ? `<button class="ghost" ${k1("enable")}>啟用</button>` : ""}
        ${m.state !== "trash" ? `<button class="danger" ${k1("trash")}>移到回收桶</button>` : `<button ${k1("restore")}>還原</button><button class="danger" ${k1("purge")}>永久刪除</button>`}</div>
      <h3>準確率曲線（綠＝驗證、藍＝訓練）</h3>
      ${lineChart(h.map(x => [x[0], x[3]]), {min: 0, max: 1, color: "var(--good)", fmt: v => Math.round(v * 100) + "%", l: "迭代 0", r: "迭代 " + (h.length ? h[h.length - 1][0] : "")})}
      ${lineChart(h.map(x => [x[0], x[2]]), {min: 0, max: 1, h: 110, fmt: v => Math.round(v * 100) + "%"})}</section>
    <section class="card"><h2>每類驗證準確率</h2><div class="top">${per.map(([k, v]) => `<span>${esc(k)}</span>${bar(v, v != null && v < .8 ? "var(--bad)" : null)}<span>${pct(v)}</span>`).join("")}</div>
      ${m.confusion ? `<h3>混淆矩陣（列＝真實、欄＝預測）</h3><table><tr><th></th>${m.classes.map(c => `<th>${esc(c)}</th>`).join("")}</tr>` +
        m.confusion.map((r, i) => `<tr><th>${esc(m.classes[i])}</th>${r.map((v, j) => `<td class="num" style="${i !== j && v ? "color:var(--bad);font-weight:700" : ""}">${v}</td>`).join("")}</tr>`).join("") + `</table>` : ""}
      <h3>這一代新增的照片批次（${m.new_batches.length}）</h3>
      ${m.new_batches.length ? `<table><tr><th>批次</th><th class="num">使用中</th><th class="num">停用</th><th class="num">可疑</th></tr>` + m.new_batches.map(b => `<tr data-go="#/folders/${enc(b.label)}/${b.active ? "active" : "disabled"}/${enc(b.batch)}"><td>${esc(b.label)} ${esc(String(b.start).slice(5, 16))}</td><td class="num">${b.active}</td><td class="num">${b.disabled}</td><td class="num" style="color:${b.wrong ? "var(--bad)" : ""}">${b.checked ? b.wrong : "－"}</td></tr>`).join("") + `</table>` : `<div class="quiet">沒有新照片（只是重新訓練）</div>`}</section></div>`;
};

/* ---------------- 訓練（和觸控螢幕的「模型訓練」同一個訓練器） */
function trainCard(tr) {
  const cnt = (lab, srcs) => srcs.reduce((a, s) => a + ((tr.counts[lab] || {})[s] || 0), 0);
  const srcN = s => tr.all_classes.reduce((a, l) => a + ((tr.counts[l] || {})[s] || 0), 0);
  const ck = (name, v, on, label, dis) => `<label class="ck"><input type="checkbox" name="${name}" value="${esc(v)}" data-keep="${name}:${esc(v)}" ${on ? "checked" : ""} ${dis ? "disabled" : ""}> ${label}</label>`;
  const busy = !!tr.busy;
  return `<section class="card" id="traincard"><h2>訓練<span class="more quiet">照片來自「訓練照片」裡使用中的照片（停用的不算）</span></h2>
    <form id="trainf" class="trainf">
      <div><b>照片來源</b>${Object.entries(tr.source_names).map(([k, n]) => ck("src", k, tr.sources.includes(k), `${esc(n)} <span class="quiet">${srcN(k)}</span>`, busy)).join("")}</div>
      <div><b>類別</b>${tr.all_classes.map(l => ck("cls", l, tr.classes.includes(l), `${esc(l)} <span class="quiet">${cnt(l, tr.sources)}</span>`, busy)).join("")}</div>
      <div><b>迭代次數</b><select name="epochs" data-keep="epochs" ${busy ? "disabled" : ""}>${tr.epoch_choices.map(e => `<option ${e === tr.epochs ? "selected" : ""}>${e}</option>`).join("")}</select></div>
    </form>
    <div class="row"><button data-train="new" ${busy ? "disabled" : ""}>訓練新模型</button>
      <button class="ghost" data-train="resume" ${busy || !tr.active_model ? "disabled" : ""} title="${tr.active_model ? "接著訓練 " + esc(tr.active_model) : "目前用示範規則，沒有模型可以接著訓練"}">接著訓練目前的模型</button>
      <button class="danger" data-train="stop" ${busy ? "" : "disabled"}>停止</button></div>
    <div id="trainprog">${trainLine(tr)}</div></section>`;
}
function trainLine(t) {
  if (!t) return "";
  if (t.busy) { const p = t.n ? t.i / t.n : 0; return `<div>${esc(t.busy === "train" ? "訓練中" : "匯入中")}：${esc(t.stage || "")} ${t.i} / ${t.n}</div>${bar(p)}`; }
  return t.msg ? `<div class="quiet">${esc(t.msg)}</div>` : `<div class="quiet">沒有在訓練</div>`;
}
function showTrain(t) {
  const b = $("trainbadge");
  if (b) { b.hidden = !(t && t.busy); if (t && t.busy) b.textContent = `${t.busy === "import" ? "匯入中" : "訓練中"} ${t.n ? Math.round(t.i / t.n * 100) : 0}%`; }
  if ($("trainprog")) $("trainprog").innerHTML = trainLine(t);
  const was = S.trainBusy; S.trainBusy = !!(t && t.busy);
  return was !== undefined && was !== S.trainBusy;          // started or finished -> redraw the page
}
async function startTrain(action) {
  const f = $("trainf"), body = {action};
  if (f && action !== "stop") {
    body.sources = [...f.querySelectorAll("input[name=src]:checked")].map(x => x.value);
    body.classes = [...f.querySelectorAll("input[name=cls]:checked")].map(x => x.value);
    body.epochs = +f.querySelector("select[name=epochs]").value;
    if (!body.sources.length) return toast("至少選一種照片來源");
    if (body.classes.length < 2) return toast("至少選兩類");
  }
  if (action === "stop" && !(await confirmBox("停止訓練？已經訓練的部分會存成一代模型。"))) return;
  try { const r = await post("/api/train", body); showTrain(r.train); toast({new: "開始訓練新模型", resume: "接著訓練", stop: "已要求停止"}[action]); refresh(true); }
  catch (er) { toast("失敗：" + er.message); }
}
async function power(action) {
  const name = {restart: "重新啟動 EgoDesk", reboot: "重新開機", poweroff: "關機"}[action];
  if (!(await confirmBox(`確定要${name}？${action === "poweroff" ? "關機後要到板子上按電源才會再開。" : "板子大約 1 分鐘後回來。"}`))) return;
  try { const r = await post("/api/power", {action, confirm: action}); toast(r.message || name); }
  catch (er) { toast("失敗：" + er.message); }
}

/* ---------------- over MQTT: pictures, downloads, video frames */
const MQ = {cache: new Map(), waiting: [], active: 0};
async function mqFetch(url) {
  const r = await T().request("GET", url);
  if (r.status >= 400) throw Object.assign(new Error((r.data && r.data.error) || "讀不到"), {status: r.status});
  const bytes = r.b64 != null ? Uint8Array.from(atob(r.b64), c => c.charCodeAt(0))
    : new TextEncoder().encode(r.text != null ? r.text : JSON.stringify(r.data, null, 2));
  return {blob: new Blob([bytes], {type: r.type || "application/octet-stream"}), name: r.name};
}
function mqLimit(fn) {                 // at most 6 pictures in flight
  return new Promise((ok, no) => {
    const run = () => { MQ.active++; fn().then(ok, no).finally(() => { MQ.active--; const n = MQ.waiting.shift(); if (n) n(); }); };
    MQ.active < 6 ? run() : MQ.waiting.push(run);
  });
}
function mqImage(url) {
  if (MQ.cache.has(url)) return MQ.cache.get(url);
  const p = mqLimit(() => mqFetch(url)).then(r => URL.createObjectURL(r.blob));
  MQ.cache.set(url, p); p.catch(() => MQ.cache.delete(url));
  if (MQ.cache.size > 500) { const [k, v] = MQ.cache.entries().next().value; MQ.cache.delete(k); v.then(u => setTimeout(() => URL.revokeObjectURL(u), 60000), () => {}); }
  return p;
}
function hydrate() {
  if (!T()) return;
  document.querySelectorAll("img[data-mq]").forEach(im => {
    const u = im.dataset.mq; im.removeAttribute("data-mq");
    mqImage(u).then(b => { im.src = b; }, () => { im.alt = "（讀不到）"; im.classList.add("broken"); });
  });
}
async function mqOpen(href) {                // a /files/… or /api/… link on the PC dashboard
  const dl = /[?&]dl=1/.test(href) || /\.csv$/.test(href.split("?")[0]);
  try {
    const r = await mqFetch(href);
    const u = URL.createObjectURL(r.blob);
    if (dl) { const a = document.createElement("a"); a.href = u; a.download = r.name || href.split("?")[0].split("/").pop(); document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 60000); toast("已下載 " + a.download); return; }
    viewer(u, r.blob.type, href.split("?")[0]);
  } catch (er) { toast("失敗：" + er.message); }
}
function viewer(u, type, href) {             // pictures / text in a box on the page (no pop-up windows)
  let v = $("viewer");
  if (!v) { v = document.createElement("div"); v.id = "viewer"; v.className = "modal"; document.body.appendChild(v); }
  const cam = type.startsWith("image/") && isCamPhoto(href);      // v3.6.2: show where the recognizer looks
  v.innerHTML = `<div class="box wide">${type.startsWith("image/") ? `<div class="areawrap"><img alt="原圖">${cam ? AREA : ""}</div>` : `<pre class="viewtext"></pre>`}<div class="row"><a class="dl" download>下載</a>${cam ? `<label class="ck"><input type="checkbox" id="areachk" checked> 顯示辨識範圍（紅框）與找到的藥材（綠框）</label><span id="herbinfo" class="quiet">找藥材中…</span>` : ""}<span class="spacer"></span><button class="ghost" data-closeview>關閉</button></div></div>`;
  const my = v.dataset.seq = String((+v.dataset.seq || 0) + 1);
  if (type.startsWith("image/")) {
    const im = v.querySelector("img");
    if (cam) im.onload = () => { const a = v.querySelector(".recogarea"); placeArea(a, im.naturalWidth, im.naturalHeight); a.hidden = !$("areachk").checked; };
    im.src = u;
    if (cam) herbBoxes(v, my, href);
  } else fetch(u).then(r => r.text()).then(t => { v.querySelector("pre").textContent = t; });
  v.querySelector("a.dl").href = u; v.hidden = false;
}
/* v3.7.2: the green boxes = where the recognizer finds herbs in this photo (same steps as recognition) */
async function herbBoxes(v, my, href) {
  const rel = href.slice("/files/".length).split("/").map(decodeURIComponent).join("/");
  let b;
  // v3.7.28: {live: true} - this answer belongs to the photo (checked with v.dataset.seq below), not to the
  // page: a background redraw of the page while the board was busy (training) threw it away as STALE and
  // the viewer said "讀不到藥材框：undefined" with no boxes
  try { b = await api("/api/photobox?path=" + enc(rel), {live: true}); }
  catch (e) { if (v.dataset.seq === my && $("herbinfo")) $("herbinfo").textContent = "（讀不到藥材框：" + (e.message || "請再開一次") + "）"; return; }
  if (v.dataset.seq !== my || v.hidden) return;              // another photo was opened meanwhile
  const wrap = v.querySelector(".areawrap"), on = $("areachk") ? $("areachk").checked : true;
  b.boxes.forEach((x, i) => {
    const d = document.createElement("div");
    d.className = "herbbox"; d.hidden = !on;
    Object.assign(d.style, {left: x[0] / b.w * 100 + "%", top: x[1] / b.h * 100 + "%", width: (x[2] - x[0]) / b.w * 100 + "%", height: (x[3] - x[1]) / b.h * 100 + "%"});
    d.innerHTML = `<span>${b.boxes.length > 1 ? "藥材 " + (i + 1) : "藥材"}</span>`;
    wrap.appendChild(d);
  });
  $("herbinfo").textContent = b.found ? `找到 ${b.boxes.length} 塊藥材` : "找不到藥材：紅框裡沒有夠明顯的東西（藥材在框外、太小或太淡）";
  $("herbinfo").className = b.found ? "quiet" : "err";
}
async function playFrames(v) {               // MQTT cannot stream: show the frames one by one
  const my = ++S.play, n = v.frames_in_file || v.frames || (v.frames_list || []).length;
  const fps = Math.min(Math.max(v.seconds ? n / v.seconds : 5, 1), 8);
  for (let i = 0; i < n; i++) {
    const t0 = Date.now();
    if (S.play !== my || !$("vplay")) return;
    try {
      const r = await mqFetch(`/api/video/${enc(v.name)}/frame/${i}`), u = URL.createObjectURL(r.blob), im = $("vplay");
      if (!im || S.play !== my) { URL.revokeObjectURL(u); return; }
      const old = im.src; im.src = u; if (old.startsWith("blob:")) setTimeout(() => URL.revokeObjectURL(old), 1000);
    } catch (er) { return; }
    await new Promise(ok => setTimeout(ok, Math.max(0, 1000 / fps - (Date.now() - t0))));
  }
}

/* ---------------- 影片 */
R.videos = async () => {
  crumbs([["首頁", "#/"], ["影片"]]);
  const v = await api("/api/videos");
  $("main").innerHTML = `<section class="card"><h2>錄影（影片辨識 App 的「錄影」；回收桶裡的不列在這裡）</h2>${v.length ? `<div class="scroll"><table><tr><th></th><th>名稱</th><th>時間</th><th class="num">格數</th><th class="num">秒</th><th>主要結果</th><th class="num">大小</th></tr>` +
    v.map(x => `<tr data-go="#/video/${enc(x.name)}"><td>${cb("video", x.name)}</td><td><a href="#/video/${enc(x.name)}">${esc(x.name)}</a></td><td class="nowrap">${esc(x.time)}</td><td class="num">${x.frames}</td><td class="num">${(x.seconds || 0).toFixed(1)}</td><td>${esc(x.top_label || "")}</td><td class="num">${hb(x.bytes)}</td></tr>`).join("") + `</table></div>` + actionBar("video", ["active"]) : `<div class="quiet">還沒有錄影</div>`}</section>`;
};
R.video = async ([name]) => {
  let v;
  try { v = await api("/api/video/" + enc(name)); }
  catch (e) { crumbs([["首頁", "#/"], ["影片", "#/videos"], [name]]); if (e.status === 404) return gone(e.message, "#/videos", "回影片"); throw e; }
  const trash = v.state === "trash"; S.video = v;
  crumbs(trash ? [["首頁", "#/"], ["回收桶", "#/trash?kind=video"], [v.name]] : [["首頁", "#/"], ["影片", "#/videos"], [v.name]]);
  const fr = v.frames_list || [], cols = {}, pal = ["#2e9e55", "#2f6fd1", "#d9a21b", "#d4483b", "#8a5cc7", "#1aa3a3", "#9a988f"];
  let ci = 0; fr.forEach(f => { const k = f.stable || f.label; if (!(k in cols)) cols[k] = pal[ci++ % pal.length]; });
  const strip = `<svg viewBox="0 0 ${Math.max(1, fr.length)} 10" preserveAspectRatio="none" style="width:100%;height:22px">${fr.map((f, i) => `<rect x="${i}" y="0" width="1.05" height="10" fill="${cols[f.stable || f.label]}"><title>第 ${f.frame} 格 ${f.t}s ${esc(f.stable || f.label)}</title></rect>`).join("")}</svg>`;
  const k1 = s => `data-act1="${s}" data-kind="video" data-key="${esc(v.name)}"`;
  $("main").innerHTML = `<div class="two"><section class="card"><h2>${esc(v.name)} ${st(v.state)}</h2><div class="photo"><img id="vplay" ${T() ? `src="${BLANK}"` : `src="/api/video/${enc(v.name)}/stream?t=${Date.now()}"`} alt="影片"></div>
      <div class="row"><button data-replay="${esc(v.name)}">重播</button><a href="${file(v.file)}?dl=1">下載 .mjpeg</a>${v.csv ? `<a href="${file(v.csv)}?dl=1">下載 .csv</a>` : ""}<span class="spacer"></span>
      ${trash ? `<button ${k1("restore")}>還原</button><button class="danger" ${k1("purge")}>永久刪除</button>` : `<button class="danger" ${k1("trash")}>移到回收桶</button>`}</div>
      <h3>結果時間軸（投票後）</h3>${strip}<div class="legend">${Object.entries(cols).map(([k, c]) => `<span><i style="background:${c}"></i>${esc(k)}</span>`).join("")}</div></section>
    <section class="card"><h2>每一格（${fr.length}）</h2><div class="scroll"><table><tr><th class="num">格</th><th class="num">秒</th><th>單格</th><th class="num">信心</th><th>投票</th><th></th></tr>` +
      fr.map(f => `<tr><td class="num">${f.frame}</td><td class="num">${f.t}</td><td>${esc(f.label)}</td><td class="num">${pct(f.conf)}</td><td>${esc(f.stable || "")}</td><td><a href="/api/video/${enc(v.name)}/frame/${f.frame}" target="_blank" rel="noopener">看這格</a></td></tr>`).join("") + `</table></div></section></div>`;
  if (T()) playFrames(v);
};

/* ---------------- 回收桶 */
R.trash = async (p, q) => {
  const kind = ["photo", "result", "video", "model"].includes(q.kind) ? q.kind : "photo";
  crumbs([["首頁", "#/"], ["回收桶", "#/trash"], [KIND[kind]]]);
  // v3.6.3: a background redraw keeps the same item at the same place in the box (same tab only)
  const all = await api("/api/trash");
  await dragDone();
  const keep = $("trashcard") && S.trashKind === kind ? boxAnchor() : null;
  S.trashKind = kind;
  const n = k => all.filter(x => x.kind === k).length;
  const items = all.filter(x => x.kind === kind);
  let body;
  if (!items.length) body = `<div class="quiet">回收桶裡沒有${KIND[kind]}</div>`;
  else if (kind === "photo" || kind === "result") body = `<div class="thumbs">` + items.map(x => `<div class="th s-trash">${cb(kind, x.key)}
      <a href="${kind === "result" ? "#/result/" + enc(x.key) : file(x.path)}" ${kind === "result" ? "" : `target="_blank" rel="noopener"`}><img ${isrc(file(x.path, 160))} loading="lazy" alt=""></a>
      <div class="cap"><span>${esc(x.what || "")}</span><span class="quiet">${esc(String(x.time || "").slice(5, 16))}</span></div></div>`).join("") + `</div>`;
  else body = `<table><tr><th></th><th>${kind === "model" ? "模型" : "影片"}</th><th>內容</th><th>時間</th></tr>` +
      items.map(x => `<tr class="row-trash"><td>${cb(kind, x.key)}</td><td>${esc(x.key)}</td><td>${esc(x.what || "")}</td><td class="nowrap">${esc(x.time || "")}</td></tr>`).join("") + `</table>`;
  // v3.6.3: the page itself does not scroll; the list scrolls in its own box with the page's own bar on the right
  if (items.length) body = `<div class="rwrap tfill"><div id="rscroll" class="rscroll" tabindex="0" aria-label="回收桶（可捲動）">${body}</div>` +
                           `<div id="rrail" class="rail" title="拖拉或點這條捲動"><div id="rthumb" class="rthumb"></div></div></div>`;
  $("main").innerHTML = `<section class="card fillcard" id="trashcard"><h2>回收桶 ${st("trash", all.length + " 項")}<span class="more quiet">還原＝放回原本的位置；永久刪除＝從板子上刪掉</span></h2>
    <div class="tabs">${["photo", "result", "video", "model"].map(k => `<a href="#/trash?kind=${k}" class="${k === kind ? "on" : ""}">${KIND[k]}（${n(k)}）</a>`).join("")}</div>
    <div class="where">~/herb/_trash/（板子上的位置，裡面的資料夾結構和原本一樣）</div>${body}${items.length ? actionBar(kind, ["trash"]) : ""}</section>`;
  $("main").classList.add("fit");
  fitCard("trashcard");
  if ($("rscroll")) { boxRestore(keep); railInit(); }
};
/* the first item showing at the top of the scroll box and how far down it is; after a redraw put that
   item back at the same place (items added / removed above it do not make the view jump) */
function boxAnchor() {
  const b = $("rscroll");
  if (!b) return null;
  const bt = b.getBoundingClientRect().top;
  const el = [...b.querySelectorAll("[data-sel]")].map(x => x.closest(".th, tr")).find(e => e && e.getBoundingClientRect().bottom > bt + 1);
  return {top: b.scrollTop, key: el ? el.querySelector("[data-sel]").dataset.sel : null, off: el ? el.getBoundingClientRect().top - bt : 0};
}
function boxRestore(a) {
  const b = $("rscroll");
  if (!b || !a) return;
  const cb = a.key && [...b.querySelectorAll("[data-sel]")].find(x => x.dataset.sel === a.key);
  const el = cb && cb.closest(".th, tr");
  if (el) b.scrollTop += el.getBoundingClientRect().top - b.getBoundingClientRect().top - a.off;
  else b.scrollTop = a.top;
}

/* ---------------- 系統、儲存空間 */
R.system = async (p, q) => {
  const hours = [1, 6, 24, 168].includes(+q.hours) ? +q.hours : 24;
  crumbs([["首頁", "#/"], ["系統"]]);
  const [s, h, sto] = await Promise.all([api("/api/system"), api("/api/status/history?hours=" + hours), api("/api/storage")]);
  const up = s.uptime_s, upt = `${Math.floor(up / 86400)} 天 ${Math.floor(up % 86400 / 3600)} 時 ${Math.floor(up % 3600 / 60)} 分`;
  const pts = k => h.map(r => [r.ts, r[k]]);
  $("main").innerHTML = `<div class="row">${[1, 6, 24, 168].map(x => `<button class="${x === hours ? "" : "ghost"}" data-go="#/system?hours=${x}">${x < 168 ? x + " 小時" : "7 天"}</button>`).join("")}
      <span class="quiet">${h.length ? esc(h[0].time.slice(5, 16)) + " ～ " + esc(h[h.length - 1].time.slice(5, 16)) : ""}</span></div>
    <div class="grid"><section class="card"><h2>CPU 溫度（°C）</h2>${lineChart(pts("cpu_temp"), {fmt: v => (+v).toFixed(0), color: "var(--bad)"})}</section>
      <section class="card"><h2>記憶體使用（%）</h2>${lineChart(pts("mem_pct"), {min: 0, max: 100})}</section>
      <section class="card"><h2>RISC-V 心跳（每 0.5 秒 +1；變平＝RISC-V 停了）</h2>${lineChart(pts("riscv_hb"), {color: "var(--good)"})}</section>
      <section class="card"><h2>板子</h2><div class="kv"><b>版本</b><span id="verline">${verLine(s.version || S.boardVersion)}</span><b>開機時間</b><span>${upt}</span><b>kernel</b><span>${esc(s.kernel)}（${esc(s.machine)}）</span>
        <b>負載</b><span>${esc((s.loadavg || []).join("　"))}</span><b>辨識模型</b><span>${esc(s.model || "－")}</span>
        <b>MQTT</b><span>${s.mqtt_connected ? "已連線 " : "未連線 "}${esc(s.mqtt_host || "")}</span><b>RISC-V 心跳</b><span>${s.riscv_heartbeat ?? "－"}</span></div></section>
      <section class="card"><h2>驅動（lsmod）與裝置</h2><table><tr><th>模組</th><th class="num">大小</th><th>使用數</th><th>/dev</th></tr>
        ${["flower_feat", "egombox", "ledirq"].map(n => { const m = (s.drivers || []).find(d => d.name === n); return `<tr><td>${n}</td><td class="num">${m ? m.size : "未載入"}</td><td>${m ? esc(m.used_by) : ""}</td><td>${s.devices[n] ? "✓ /dev/" + n : "－"}</td></tr>`; }).join("")}</table>
        ${s.flower_feat.stats ? `<h3>flower_feat 統計（sysfs）</h3><pre>${esc(s.flower_feat.stats)}</pre>` : ""}</section>
      <section class="card" data-go="#/storage"><h2>儲存空間<span class="more quiet">各資料夾 ›</span></h2>${storBars(sto.disks)}</section>
      <section class="card"><h2>電源（和觸控螢幕的「電源」一樣）</h2><div class="row"><button class="ghost" data-power="restart">重新啟動 EgoDesk</button>
        <button class="warn" data-power="reboot">重新開機</button><button class="danger" data-power="poweroff">關機</button></div>
        <div class="quiet">每一項都會再問一次。關機後要到板子上按電源才會再開。</div></section></div>`;
};
/* v3.7.6: the web page's own version and the board's EgoDesk version; different = old page in the
   browser cache (Ctrl+F5) or the board was not updated (deploy_to_board.bat) */
function verCmp(a, b) {
  const x = String(a).split(".").map(Number), y = String(b).split(".").map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) { const d = (x[i] || 0) - (y[i] || 0); if (d) return d; }
  return 0;
}
function verLine(board) {
  const d = board ? verCmp(board, VERSION) : 0;
  return `網頁 ${esc(VERSION)}・板子 ${esc(board || "－")}` + (d === 0 ? "" : `<br><span class="err">不一樣：${d > 0
    ? "網頁是舊的，按 Ctrl+F5 重新整理（用 MQTT 遠端操作時，筆電上的 egodesk 資料夾也要是新版）"
    : "板子是舊的，重新執行 deploy_to_board.bat"}</span>`);
}
function storBars(ds) {
  return ds.map(d => !d.ok ? `<div class="stor">${esc(d.name)}：未掛載</div>` : d.kind === "disk"
    ? `<div class="stor ${d.warn ? "warn" : ""}"><div class="row" style="margin:0;justify-content:space-between"><span>${esc(d.name)}</span><span class="quiet">${hb(d.used)} / ${hb(d.total)}　${d.pct}%</span></div>${bar(d.pct / 100)}</div>`
    : `<div class="quiet">${esc(d.name)}　${hb(d.used)}</div>`).join("");
}
R.storage = async () => {
  crumbs([["首頁", "#/"], ["系統", "#/system"], ["儲存空間"]]);
  const s = await api("/api/storage");
  $("main").innerHTML = `<div class="two"><section class="card"><h2>磁碟</h2>${storBars(s.disks)}</section>
    <section class="card"><h2>各資料夾（點一下打開）</h2><table><tr><th>資料夾</th><th class="num">檔案</th><th class="num">大小</th></tr>` +
    s.folders.map(f => `<tr ${f.link ? `data-go="#/${esc(f.link)}"` : ""}><td>${esc(f.name)}</td><td class="num">${f.files ?? ""}</td><td class="num">${hb(f.used)}</td></tr>`).join("") + `</table></section></div>`;
};

/* ================= events (one delegated listener) ================= */
document.addEventListener("click", async e => {
  const t = e.target;
  const sel = t.closest("[data-sel]");
  if (sel) { e.stopPropagation(); selSet(sel.dataset.kind, sel.dataset.sel, sel.checked); return; }
  if (t.closest("[data-mqttlogin]")) { e.preventDefault(); return mqttLogin(); }
  if (t.closest("[data-closeview]") || t.id === "viewer") { $("viewer").hidden = true; return; }
  if (t.id === "areachk") { $("viewer")?.querySelectorAll(".recogarea, .herbbox").forEach(a => { a.hidden = !t.checked; }); return; }
  if (T()) { const a = t.closest("a[href^='/files/'], a[href^='/api/']"); if (a && !a.classList.contains("dl")) { e.preventDefault(); return mqOpen(a.getAttribute("href")); } }
  else { const a = t.closest("a[href^='/files/']"); const h = a && a.getAttribute("href");
         if (h && !a.classList.contains("dl") && !/[?&]dl=1/.test(h) && isCamPhoto(h.split("?")[0])) { e.preventDefault(); return viewer(h, "image/jpeg", h.split("?")[0]); } }
  const btn = t.closest("button, a[data-ex], a[data-ins]");
  if (btn) {
    const d = btn.dataset;
    if (d.act) { const extra = {}; if (d.act === "relabel") { extra.to = btn.closest(".actbar")?.querySelector(".relabel")?.value; if (!extra.to) return toast("請先選要改到哪一類"); }
      return doAct(d.kind, d.act, [...S.sel.keys], extra); }
    if (d.act1) return doAct(d.kind, d.act1, [d.key]);
    if (d.totrain) return toTrainingGo(+d.totrain);
    if (d.selall !== undefined) {   // 全選 = everything in this box only (the SQL result, not the suspects above it)
      selKind(d.selall); S.sel.keys.clear();
      const box = btn.closest("#sqlout, #sus, #kept, section") || document;
      box.querySelectorAll(`[data-sel][data-kind="${d.selall}"]`).forEach(c => S.sel.keys.add(c.dataset.sel)); return updSel(); }
    if (d.selnone !== undefined) return selClear();
    if (d.selwrong !== undefined) { selKind("photo"); S.sel.keys.clear(); (S.wrong || []).forEach(k => S.sel.keys.add(k)); return updSel(); }
    if (d.use !== undefined) { try { const r = await post("/api/act", {kind: "model", op: "use", keys: [d.use]}); applyState(r); toast("辨識已改用 " + (d.use || "示範")); refresh(true); } catch (er) { toast("失敗：" + er.message); } return; }
    if (d.cmd) { try { await post("/api/cmd", {cmd: d.cmd}); toast({capture: "已送出拍照", video_start: "開始影片辨識", video_stop: "停止影片辨識", record_start: "開始錄影（同時影片辨識）", record_stop: "停止錄影，影片已存檔"}[d.cmd]); } catch (er) { toast("失敗：" + er.message); } return; }
    if (d.train) return startTrain(d.train);
    if (d.col) return collectAct(d.col);
    if (d.cl) { S.colLabel = d.cl; document.querySelectorAll("[data-cl]").forEach(b => (b.className = b.dataset.cl === d.cl ? "" : "ghost")); selClear(); return updateRecent(true); }
    if (d.upload !== undefined) return pickFiles(d.upload);
    if (d.zip !== undefined) return dlZip(d.zip);
    if (d.importsd !== undefined) return importSD();
    if (d.power) return power(d.power);
    if (d.fixclock !== undefined) return fixClock();
    if (d.diag !== undefined) { try { await post("/api/diagnose", {}); toast("開始診斷…"); } catch (er) { toast(er.message); } return; }
    if (d.runsql !== undefined) return runSQL().catch(() => {});
    if (d.ex !== undefined) { e.preventDefault(); $("sqlbox").value = S.examples[+d.ex][1]; return runSQL().catch(() => {}); }
    if (d.ins !== undefined) { e.preventDefault(); const b = $("sqlbox"); b.setRangeText(d.ins, b.selectionStart, b.selectionEnd, "end"); return b.focus(); }
    if (d.replay) { if (T()) playFrames(S.video); else $("vplay").src = `/api/video/${enc(d.replay)}/stream?t=${Date.now()}`; return; }
    if (d.go && !btn.disabled) { location.hash = d.go; return; }
    return;
  }
  const hi = t.closest("[data-hi]");
  if (hi && S.cur) { $("bigphoto").innerHTML = photoBoxes(S.cur.jpg, S.cur, +hi.dataset.hi); return; }
  if (t.closest("a, input, select, textarea, label")) return;
  const go = t.closest("[data-go]");
  if (go) location.hash = go.dataset.go;
});
document.addEventListener("change", e => {
  if (e.target.id === "upfile" && e.target.files.length) return uploadFiles(e.target.dataset.label, [...e.target.files]);
  if (e.target.id === "livechk") post("/api/collect", {action: "live", on: e.target.checked}).then(r => { toast(r.message); updateCollect(r.status); }, er => toast("失敗：" + er.message));
});
document.addEventListener("submit", e => {
  if (e.target.id === "mqttf") {
    e.preventDefault(); const pw = $("mqttpw").value; if (!pw) return;
    sessionStorage.setItem("mqttpw", pw); $("conn").textContent = "MQTT：連線中…"; return connectMqtt(S.mqttCfg, pw);
  }
  if (e.target.id !== "hf") return;
  e.preventDefault();
  const d = new URLSearchParams(new FormData(e.target));
  [...d.keys()].forEach(k => !d.get(k) && d.delete(k));
  location.hash = "#/history?" + d;
});
document.addEventListener("keydown", e => { if (e.target.id === "sqlbox" && e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); runSQL().catch(() => {}); } });

/* ================= live: files / database change -> current page redraws ================= */
async function poll() {
  if (S.polling) { S.pollAgain = true; return; }
  S.polling = true; clearTimeout(S.pollT);
  try {
    const r = await api("/api/rev", {live: true});
    $("live").className = "badge on"; $("live").textContent = "同步中";
    showJob(r.job);
    const trainFlip = showTrain(r.train);
    const back = S.down; S.down = false;             // board / broker came back -> redraw what failed
    const changed = back || (S.rev && r.rev !== S.rev) || (S.active !== undefined && r.active_model !== S.active && S.rev) || trainFlip;
    S.active = r.active_model;
    checkModel(r.model_problem);
    const sysPage = /^#\/(system)?$|^$|^#\/$/.test(location.hash);
    if (changed || (sysPage && S.srev && r.status_rev !== S.srev)) await refresh(true);
    S.rev = r.rev; S.srev = r.status_rev;
  } catch (e) { S.down = true; $("live").className = "badge off"; $("live").textContent = "連不到板子"; }
  S.polling = false;
  if (S.pollAgain) { S.pollAgain = false; return poll(); }
  S.pollT = setTimeout(poll, 2000);
}
async function startMqtt() {
  if (T()) { liveFrom(T().client); return T().subscribeLive(); }   // the dashboard is already connected
  let cfg; try { cfg = await api("/api/config", {live: true}); } catch (e) { return; }
  if (!cfg.mqtt_ws || !window.mqtt) { $("conn").textContent = "MQTT：未設定"; return; }
  S.mqttCfg = cfg;
  const pw = sessionStorage.getItem("mqttpw");
  if (!pw) { $("conn").innerHTML = `<a href="#" data-mqttlogin>MQTT：輸入密碼看即時影像</a>`; return; }
  connectMqtt(cfg, pw);
}
/* password box in the header (no browser prompt: it would block the page) */
function mqttLogin() {
  $("conn").innerHTML = `<form id="mqttf" class="inline"><input type="password" id="mqttpw" placeholder="MQTT 密碼" aria-label="MQTT 密碼" autocomplete="current-password"><button>連線</button></form>`;
  $("mqttpw").focus();
}
function connectMqtt(cfg, pw) {
  const c = mqtt.connect(cfg.mqtt_ws, {username: cfg.mqtt_user || undefined, password: pw, reconnectPeriod: 3000});
  c.on("connect", () => { $("conn").className = "badge on"; $("conn").textContent = "MQTT：已連線"; c.subscribe(["ego-xz7/online", "ego-xz7/result", "ego-xz7/image"]); });
  c.on("close", () => { $("conn").className = "badge off"; $("conn").textContent = "MQTT：中斷"; });
  c.on("error", er => { if (/auth|Not authorized/i.test(er.message)) { sessionStorage.removeItem("mqttpw"); c.end(true); $("conn").className = "badge off"; $("conn").innerHTML = `<a href="#" data-mqttlogin>MQTT：密碼錯誤，重新輸入</a>`; } });
  liveFrom(c);
}
/* live picture / result / online from the board (same handler for the web page and the dashboard) */
function liveFrom(c) {
  c.on("message", (topic, payload) => {
    const name = topic.split("/").pop();
    if (name === "online") { const on = payload.toString() === "online"; $("board").className = "badge " + (on ? "on" : "off"); $("board").textContent = "板子：" + (on ? "線上" : "離線"); }
    if (name === "event") poll();                 // something changed on the board -> redraw now
    if (name === "result") { try { const m = JSON.parse(payload); S.liveMode = m.mode; if ($("livevideo")) $("livevideo").textContent = m.mode === "video" ? `影片辨識：${(m.top3[0] || ["未偵測到"])[0]} ${m.top3[0] ? pct(m.top3[0][1]) : ""}` : ""; camBoxes(m.mode === "video" ? m : null); } catch (er) {} }
    if (name === "image" && S.liveMode === "video" && $("livephoto")) {
      const u = URL.createObjectURL(new Blob([payload], {type: "image/jpeg"}));
      const im = new Image(); im.alt = "即時影像"; im.src = u; im.onload = () => URL.revokeObjectURL(u);
      const box = document.createElement("div"); box.className = "photo"; box.appendChild(im);
      $("livephoto").replaceChildren(box);
    }
  });
}
async function start() {
  try { const L = {live: true}; const c = await api("/api/config", L); S.classes = c.classes || []; S.boardVersion = c.version; const f = await api("/api/folders", L); S.folderOf = Object.fromEntries(f.map(x => [x.label, x.folder])); const st = await api("/api/state", L); applyState(st); checkClock(st.now); } catch (e) {}
  if (T()) { new MutationObserver(hydrate).observe(document.body, {childList: true, subtree: true}); hydrate(); }
  await render(false); poll(); startMqtt();
}
window.EgoApp = {start, version: VERSION, state: S};
if (!window.EGO_WAIT) start();                 // the PC dashboard starts it after logging in to the broker
