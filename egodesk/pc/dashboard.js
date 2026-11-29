/* dashboard.js - the PC side of "everything over MQTT" (EgoDesk v3.4)

   Logs in to the broker, then gives app.js (the board's own web page code) a transport:
   window.EGO_T.request(method, path, body) -> publish ego-xz7/req, wait for ego-xz7/res/<me>.
   So this page shows and does exactly what the board's web page does, without port 8080. */
"use strict";
window.EGO_WAIT = true;                        // app.js waits until we are connected
(() => {
  const $ = id => document.getElementById(id);
  const BASE = "ego-xz7";
  const me = "pc-" + Array.from(crypto.getRandomValues(new Uint8Array(5)), b => b.toString(16).padStart(2, "0")).join("");
  const waiting = new Map();
  let client = null, n = 0, started = false, live = false;
  /* live topics only after app.js has its message handler, so the retained "online" is not missed */
  function subscribeLive() { live = true; client.subscribe([BASE + "/online", BASE + "/result", BASE + "/image", BASE + "/event"], {qos: 1}); }

  /* the board says 429 (too fast) or 503 (busy) when many pictures load at once: wait and retry */
  async function request(method, path, body, timeout) {
    for (let i = 0; ; i++) {
      const r = await send(method, path, body, timeout);
      if ((r.status !== 429 && r.status !== 503) || i >= 6) return r;
      await new Promise(ok => setTimeout(ok, 250 * (i + 1) + Math.random() * 200));
    }
  }
  function send(method, path, body, timeout) {
    timeout = timeout || 15000;
    return new Promise((ok, no) => {
      if (!client || !client.connected) return no(Object.assign(new Error("MQTT 沒有連線"), {status: 0}));
      const id = String(++n);
      const t = setTimeout(() => { waiting.delete(id); no(Object.assign(new Error(`板子沒有回應（${timeout / 1000} 秒）`), {status: 0})); }, timeout);
      waiting.set(id, r => { clearTimeout(t); ok(r); });
      const msg = {id, reply: me, method, path};
      if (body !== undefined) msg.body = body;
      client.publish(BASE + "/req", JSON.stringify(msg), {qos: 1});
    });
  }

  function badge(id, text, cls) { const b = $(id); b.textContent = text; b.className = "badge " + (cls || ""); }

  function connect(url, user, pw) {
    if (client) client.end(true);
    $("lg-msg").textContent = "連線中…"; $("lg-msg").className = "quiet";
    client = mqtt.connect(url, {username: user || undefined, password: pw || undefined, reconnectPeriod: 3000,
                                clientId: me, clean: true});
    client.on("connect", () => {
      badge("conn", "MQTT：已連線", "on");
      client.subscribe(BASE + "/res/" + me, {qos: 1});
      if (live) subscribeLive();                  // reconnect
      $("login").hidden = true;
      try { sessionStorage.setItem("ego-pw", pw); localStorage.setItem("ego-mqtt", JSON.stringify({url, user})); } catch (e) {}
      if (!started) {
        started = true;
        window.EGO_T = {request, client, subscribeLive};
        window.EgoApp.start();
        request("GET", "/api/config").then(r => {
          const v = r.data && r.data.version;
          if (v && v !== window.EgoApp.version) {
            $("vwarn").textContent = `板子是 v${v}、這個網頁是 v${window.EgoApp.version}：請把同一版的 egodesk 資料夾放到筆電和板子上。`;
            $("vwarn").hidden = false;
          }
        }, () => {});
      }
    });
    client.on("message", (topic, payload) => {
      if (topic !== BASE + "/res/" + me) return;
      let r; try { r = JSON.parse(new TextDecoder().decode(payload)); } catch (e) { return; }
      const f = waiting.get(String(r.id));
      if (f) { waiting.delete(String(r.id)); f(r); }
    });
    client.on("close", () => badge("conn", "MQTT：中斷，重連中…", "off"));
    client.on("error", er => {
      if (/auth|Not authorized|Bad user/i.test(er.message)) {
        client.end(true);
        try { sessionStorage.removeItem("ego-pw"); } catch (e) {}
        badge("conn", "MQTT：帳號或密碼錯誤", "off");
        $("login").hidden = false; $("lg-msg").textContent = "帳號或密碼錯誤"; $("lg-msg").className = "err";
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem("ego-mqtt") || "{}"); } catch (e) {}
    if (saved.url) $("lg-url").value = saved.url;
    if (saved.user) $("lg-user").value = saved.user;
    $("loginf").addEventListener("submit", e => {
      e.preventDefault();
      connect($("lg-url").value.trim(), $("lg-user").value.trim(), $("lg-pw").value);
    });
    let pw = null;
    try { pw = sessionStorage.getItem("ego-pw"); } catch (e) {}
    if (pw) connect($("lg-url").value.trim(), $("lg-user").value.trim(), pw);     // same tab, page reloaded
    else $("lg-pw").focus();
  });
})();
