/*
 * Lot 174 — « Bob sur votre site » : la fenêtre de discussion de l'agence (AgenC'AI).
 * Installation : <script src="https://agenc-ai.com/bob/api/v1/site/bob.js" data-agence="CLÉ" defer></script>
 * Aucun cookie : un identifiant tiré au hasard reste dans l'onglet (sessionStorage). Rien d'autre n'est chargé.
 * La fenêtre ne s'ouvre jamais toute seule. Tout texte reçu est affiché comme texte (jamais du HTML).
 */
(function () {
  var script = document.currentScript;
  if (!script || window.__bobSite) return;
  window.__bobSite = true;
  var key = script.getAttribute("data-agence") || "";
  // Lot 175 : mode « bouton » (fiche Immo100) : pas de bulle, la fenêtre s'ouvre par les boutons [data-bob-open].
  var buttonMode = script.getAttribute("data-mode") === "bouton";
  var source = script.getAttribute("data-source") === "immo100" ? "immo100" : null;
  var opener = null;
  var api = (script.src || "").replace(/\/bob\.js(\?.*)?$/, "") + "/" + encodeURIComponent(key);
  var store = { get: function (k) { try { return sessionStorage.getItem("bob-site-" + k); } catch (e) { return null; } },
                set: function (k, v) { try { sessionStorage.setItem("bob-site-" + k, v); } catch (e) { /* onglet privé */ } } };

  function visitorId() {
    var v = store.get("v");
    if (v && /^[A-Za-z0-9_-]{16,32}$/.test(v)) return v;
    var bytes = new Uint8Array(16), out = "", abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    (window.crypto || window.msCrypto).getRandomValues(bytes);
    for (var i = 0; i < bytes.length; i++) out += abc[bytes[i] % 64];
    store.set("v", out);
    return out;
  }
  var visitor = visitorId(), cfg = null, open = false, busy = false, last = store.get("last") || null, poller = null;

  function req(method, path, body) {
    return fetch(api + path, { method: method, headers: body ? { "Content-Type": "application/json" } : {},
                               body: body ? JSON.stringify(body) : undefined, credentials: "omit", mode: "cors" })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.detail || "Erreur"); return d; }); });
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  req("GET", "/config").then(function (c) { cfg = c; build(); })
    .catch(function (e) {
      Array.prototype.forEach.call(document.querySelectorAll("[data-bob-open]"), function (b) {  // jamais de bouton mort
        var box = b.closest(".bobbox"); (box || b).hidden = true;
        if (box && box.nextElementSibling && box.nextElementSibling.classList.contains("or")) box.nextElementSibling.hidden = true;
      });
      window.__bobSite = false; if (window.console) console.warn("Bob : fenêtre non affichée (" + e.message + ")"); });

  var root, shadow, box, list, input, sendBtn, bubble;
  function build() {
    root = document.createElement("div");
    root.style.cssText = "position:fixed;z-index:2147483000;bottom:0;" + (cfg.position === "LEFT" ? "left:0" : "right:0");
    document.body.appendChild(root);
    shadow = root.attachShadow ? root.attachShadow({ mode: "open" }) : root;
    var c = /^#[0-9A-Fa-f]{6}$/.test(cfg.color) ? cfg.color : "#0A4F45", side = cfg.position === "LEFT" ? "left" : "right";
    var style = el("style", null, ":host{all:initial}*{box-sizing:border-box;font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}"
      + ".bub{position:fixed;bottom:22px;" + side + ":22px;width:60px;height:60px;border-radius:50%;border:0;background:" + c + ";cursor:pointer;box-shadow:0 4px 16px rgba(0,0,0,.25);display:flex;align-items:center;justify-content:center}"
      + ".bub:focus-visible,.btn:focus-visible,.chip:focus-visible,.x:focus-visible{outline:3px solid #2FD16B;outline-offset:2px}"
      + ".box{position:fixed;bottom:" + (buttonMode ? 22 : 94) + "px;" + side + ":22px;width:380px;height:min(640px,calc(100vh - 120px));background:#fff;border-radius:18px;box-shadow:0 10px 40px rgba(0,0,0,.22);display:flex;flex-direction:column;overflow:hidden;color:#10221D}"
      + ".box[hidden]{display:none}.hd{background:" + c + ";color:#fff;padding:14px 16px;display:flex;gap:10px;align-items:center}"
      + ".av{width:36px;height:36px;border-radius:50%;background:rgba(255,255,255,.16);display:flex;align-items:center;justify-content:center;font-weight:800;flex:none}"
      + ".tt{flex:1;min-width:0}.tt b{display:block;font-size:14.5px}.tt span{font-size:12px;opacity:.85}.x{background:none;border:0;color:#fff;font-size:20px;cursor:pointer;padding:4px 6px}"
      + ".ms{flex:1;overflow-y:auto;background:#F6F8F7;padding:14px;display:flex;flex-direction:column;gap:9px}"
      + ".m,.card,.chips,.form{flex:none}.m{max-width:86%;padding:10px 13px;border-radius:15px;font-size:14px;line-height:1.5;white-space:pre-wrap;word-wrap:break-word}"
      + ".bob,.agent{align-self:flex-start;background:#fff;border:1px solid #E7ECE9;border-bottom-left-radius:4px}.agent{border-color:#CFE3D8}"
      + ".who{display:block;font-size:11.5px;color:#586A64;margin-bottom:2px}.me{align-self:flex-end;background:" + c + ";color:#fff;border-bottom-right-radius:4px}"
      + ".note{align-self:stretch;background:#E6F4EC;color:#0A4F45;border-radius:12px;font-size:13.5px}"
      + ".card{align-self:flex-start;width:86%;background:#fff;border:1px solid #E7ECE9;border-radius:14px;overflow:hidden;font-size:13.5px}"
      + ".card img{display:block;width:100%;height:140px;object-fit:cover;background:#E9EFEC}.card div{padding:9px 12px;white-space:pre-wrap}"
      + ".chips{display:flex;flex-wrap:wrap;gap:6px}.chip{border:1px solid " + c + ";color:" + c + ";background:#fff;border-radius:999px;padding:6px 11px;font-size:13px;font-weight:700;cursor:pointer;text-decoration:none}"
      + ".form{align-self:stretch;background:#fff;border:1px solid #CFE3D8;border-radius:14px;padding:12px;font-size:13.5px;display:flex;flex-direction:column;gap:7px}"
      + ".form input[type=text]{border:1px solid #D5E0DA;border-radius:10px;padding:9px 11px;font-size:14px;width:100%}.form label{display:flex;gap:8px;align-items:flex-start;font-size:12.5px;line-height:1.4}"
      + ".err{color:#B42318;font-size:12.5px;min-height:1em}.btn{background:" + c + ";color:#fff;border:0;border-radius:10px;padding:10px;font-weight:700;font-size:14px;cursor:pointer}"
      + ".in{display:flex;gap:8px;padding:12px;border-top:1px solid #EEF2F0}.in input{flex:1;border:1px solid #D5E0DA;border-radius:22px;padding:9px 14px;font-size:14px;outline-color:" + c + "}"
      + ".snd{width:40px;height:40px;border-radius:50%;border:0;background:" + c + ";cursor:pointer;flex:none}.snd:disabled{opacity:.45}"
      + ".lg{font-size:11px;color:#586A64;text-align:center;padding:0 12px 10px}.lg a{color:#586A64}"
      + ".dots{display:flex;gap:4px}.dots i{width:6px;height:6px;border-radius:50%;background:#9AAEA2;animation:b 1.2s infinite}.dots i:nth-child(2){animation-delay:.15s}.dots i:nth-child(3){animation-delay:.3s}"
      + "@keyframes b{0%,60%,100%{transform:none}30%{transform:translateY(-4px)}}@media(prefers-reduced-motion:reduce){.dots i{animation:none}}"
      + "@media(max-width:480px){.box{" + side + ":0;bottom:0;width:100vw;height:100%;border-radius:0}.bub{bottom:16px;" + side + ":16px}.bub.open{display:none}}");
    shadow.appendChild(style);
    bubble = el("button", "bub"); bubble.setAttribute("aria-label", "Discuter avec Bob, l'assistant IA de " + cfg.name);
    bubble.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg>';
    box = el("div", "box"); box.hidden = true; box.setAttribute("role", "dialog"); box.setAttribute("aria-label", cfg.title + " " + cfg.subtitle);
    var hd = el("div", "hd"), tt = el("div", "tt"), x = el("button", "x", "✕");
    hd.appendChild(el("div", "av", "B")); tt.appendChild(el("b", null, cfg.title)); tt.appendChild(el("span", null, cfg.subtitle));
    hd.appendChild(tt); x.setAttribute("aria-label", "Fermer"); hd.appendChild(x);
    list = el("div", "ms"); list.setAttribute("aria-live", "polite");
    var form = el("form", "in"); input = el("input"); input.type = "text"; input.maxLength = 1000; input.placeholder = "Écrivez votre message…";
    input.setAttribute("aria-label", "Votre message"); sendBtn = el("button", "snd"); sendBtn.type = "submit"; sendBtn.setAttribute("aria-label", "Envoyer");
    sendBtn.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4 20-7z"/></svg>';
    form.appendChild(input); form.appendChild(sendBtn);
    var lg = el("div", "lg"); lg.appendChild(document.createTextNode("Bob est une intelligence artificielle. "));
    var pv = el("a", null, "Vos données"); pv.href = cfg.privacy; pv.target = "_blank"; pv.rel = "noopener"; lg.appendChild(pv);
    lg.appendChild(document.createTextNode(" · " + (cfg.powered || "Assistant propulsé par Bob")));  // lot 178
    box.appendChild(hd); box.appendChild(list); box.appendChild(form); box.appendChild(lg);
    shadow.appendChild(box); shadow.appendChild(bubble);
    if (buttonMode) bubble.style.display = "none";
    bubble.addEventListener("click", function () { toggle(!open); });
    Array.prototype.forEach.call(document.querySelectorAll("[data-bob-open]"), function (b) {
      b.addEventListener("click", function () { opener = b; toggle(true); });
    });
    window.BobSite = { open: function () { toggle(true); } };
    x.addEventListener("click", function () { toggle(false); });
    form.addEventListener("submit", function (e) { e.preventDefault(); send(input.value); });
    box.addEventListener("keydown", function (e) { if (e.key === "Escape") toggle(false); });
  }

  var started = false;
  function toggle(v) {
    open = v; box.hidden = !v; bubble.setAttribute("aria-expanded", v ? "true" : "false"); bubble.classList.toggle("open", v);
    if (v && !started) {
      started = true;
      add("bob", cfg.greeting);
      if (store.get("started")) fetchNew(true);
    }
    if (v) { setTimeout(function () { input.focus(); }, 50); poll(); }
    else { stopPoll(); (buttonMode && opener ? opener : bubble).focus(); }
  }
  function scroll() { list.scrollTop = list.scrollHeight; }
  function add(kind, text) {
    var m = el("div", "m " + kind);
    if (kind === "agent") m.appendChild(el("span", "who", "Conseiller de l'agence"));
    m.appendChild(document.createTextNode(text)); list.appendChild(m); scroll(); return m;
  }
  function addCards(items) {
    items.forEach(function (it) {
      var c = el("div", "card");
      if (it.image && /^https:\/\//.test(it.image)) { var img = el("img"); img.src = it.image; img.alt = it.name || ""; img.loading = "lazy"; c.appendChild(img); }
      c.appendChild(el("div", null, (it.name ? it.name + "\n" : "") + (it.text || ""))); list.appendChild(c);
    });
    chips(["Visiter ce bien", "Voir d'autres biens"]);
  }
  function chips(labels) {
    var row = el("div", "chips");
    labels.forEach(function (l) { var b = el("button", "chip", l); b.type = "button"; b.addEventListener("click", function () { row.remove(); send(l); }); row.appendChild(b); });
    if (cfg.whatsapp) { var a = el("a", "chip", "Continuer sur WhatsApp"); a.href = cfg.whatsapp; a.target = "_blank"; a.rel = "noopener"; row.appendChild(a); }
    list.appendChild(row); scroll();
  }
  function contactForm() {
    var f = el("form", "form"), fn = el("input"), ct = el("input"), lab = el("label"), ck = el("input"), err = el("div", "err"), ok = el("button", "btn", "Confirmer");
    fn.type = "text"; fn.placeholder = "Prénom"; fn.maxLength = 60; fn.setAttribute("aria-label", "Prénom"); fn.autocomplete = "given-name";
    ct.type = "text"; ct.placeholder = "Téléphone ou e-mail"; ct.maxLength = 120; ct.setAttribute("aria-label", "Téléphone ou e-mail");
    ck.type = "checkbox"; lab.appendChild(ck); lab.appendChild(document.createTextNode("J'accepte que " + cfg.name + " me contacte au sujet de ce projet."));
    err.setAttribute("aria-live", "polite"); ok.type = "submit";
    f.appendChild(el("b", null, "Pour confirmer, vos coordonnées")); f.appendChild(fn); f.appendChild(ct); f.appendChild(lab); f.appendChild(err); f.appendChild(ok);
    f.addEventListener("submit", function (e) {
      e.preventDefault(); err.textContent = "";
      if (!fn.value.trim() || !ct.value.trim()) { err.textContent = "Indiquez votre prénom et un téléphone ou un e-mail."; return; }
      if (!ck.checked) { err.textContent = "Cochez la case pour que l'agence puisse vous contacter."; return; }
      ok.disabled = true;
      req("POST", "/contact", { visitor: visitor, first_name: fn.value.trim(), contact: ct.value.trim(), consent: true })
        .then(function () { f.remove(); send("C'est fait, j'ai laissé mes coordonnées."); })
        .catch(function (x) { ok.disabled = false; err.textContent = x.message; });
    });
    list.appendChild(f); scroll(); fn.focus();
  }
  function typing() { var t = el("div", "m bob"), d = el("div", "dots"); d.innerHTML = "<i></i><i></i><i></i>"; t.appendChild(d); t.setAttribute("aria-label", "Bob écrit"); list.appendChild(t); scroll(); return t; }
  function show(replies) {
    (replies || []).forEach(function (r) {
      if (r.type === "text") add("bob", r.text);
      else if (r.type === "cards") addCards(r.items || []);
      else if (r.type === "note") add("note", r.text);
    });
  }
  function send(text) {
    text = (text || "").trim();
    if (!text || busy) return;
    busy = true; sendBtn.disabled = true; input.value = ""; add("me", text); store.set("started", "1");
    var t = typing();
    req("POST", "/messages", source ? { visitor: visitor, text: text, source: source } : { visitor: visitor, text: text }).then(function (d) {
      t.remove(); show(d.replies); if (d.form === "contact") contactForm();
      last = d.last_id || last; if (last) store.set("last", last); waiting = !!d.waiting_human; poll();
    }).catch(function (x) { t.remove(); add("bob", "Je n'arrive pas à répondre pour le moment. Réessayez dans un instant."); })
      .then(function () { busy = false; sendBtn.disabled = false; input.focus(); });
  }
  var waiting = false;
  function fetchNew(all) {
    var q = "?visitor=" + encodeURIComponent(visitor) + (!all && last ? "&after=" + encodeURIComponent(last) : "");
    return req("GET", "/messages" + q).then(function (d) {
      waiting = !!d.waiting_human;
      (d.messages || []).forEach(function (m) {
        if (!all && m.from !== "agent") return;
        if (m.from === "me") add("me", m.text); else if (m.from === "agent") add("agent", m.text);
        else if (m.cards) addCards(m.cards); else if (m.from === "note") add("note", m.text); else if (m.text && m.text !== cfg.greeting) add("bob", m.text);
        last = m.id; store.set("last", last);
      });
      if (d.last_id) { last = d.last_id; store.set("last", last); }
    }).catch(function () { /* hors ligne */ });
  }
  function poll() { stopPoll(); if (open && waiting) poller = setInterval(function () { if (!busy) fetchNew(false); }, 5000); }
  function stopPoll() { if (poller) { clearInterval(poller); poller = null; } }
})();
