/*
  Shared card previews and card images for MTG pages. How to use it: README.md in this folder.

  Published at mtg/card-ui/cards-v1.js and LINKED by every page that uses it, so a change here
  changes all of them at once. Only safe fixes go in v1. Anything that changes how existing pages
  look or behave goes in a new cards-v2.js, and pages move over one at a time.
  Run "python mtg/card-ui/check_card_ui.py" before every publish.

  Markup:
    <a href="https://scryfall.com/..." data-card="Lightning Bolt">Lightning Bolt</a>
        Preview on hover, keyboard focus, or first tap on a phone.
    <img data-card-img="Lightning Bolt" alt="">            (add data-size="normal" for a big one)
        Filled in when it is about to scroll into view.
    <script type="application/json" id="card-images">{"ids":"...","names":["Lightning Bolt"]}</script>
        Written by card_images.py: Scryfall ids without dashes, end to end, in the order of names.
        Cards missing from it are looked up on Scryfall.
  Elements added or changed later are picked up by themselves.

  Changelog
  1.0.0 (2026-12-24) First version.
*/
(function () {
  "use strict";
  if (window.MTGCards) return;

  var VERSION = "1.0.0";

  /* Scryfall's rules, https://scryfall.com/docs/api/rate-limits (checked 2026-12-24): card lookups
     2 per second, and a 30 second lockout after a 429. If they change, change them here. */
  var LOOKUP_GAP_MS = 600;
  var LOCKOUT_MS = 31000;
  var BATCH = 75;            // most cards one /cards/collection request may ask for
  var MAX_LOOKUP_TRIES = 3;

  var HOVER_DELAY_MS = 150;
  var IMG_RETRY_MS = [1000, 4000];
  var ID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  var STORE_KEY = "mtg-card-ids-v1";

  /* Deck sites often drop accents ("Lorien Revealed") and write split cards with one slash. */
  function key(name) { return String(name).normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().toLowerCase(); }
  function front(name) { return String(name).split(/ \/\/? /)[0]; }

  /* ---------- name -> Scryfall id ---------- */
  var ids = Object.create(null);      // key -> id
  var missing = Object.create(null);  // key -> true: Scryfall has no card of that name

  function learn(name, id) {
    if (!ID_RE.test(id)) return;
    ids[key(name)] = id;
    if (!(key(front(name)) in ids)) ids[key(front(name))] = id;
  }
  function addImages(map) {
    Object.keys(map || {}).forEach(function (n) { learn(n, map[n]); });
  }
  function idFor(name) { return ids[key(name)] || ids[key(front(name))] || null; }
  function urlFor(id, size) {
    return "https://cards.scryfall.io/" + (size === "normal" ? "normal" : "small") +
      "/front/" + id.charAt(0) + "/" + id.charAt(1) + "/" + id + ".jpg";
  }

  function readEmbedded() {
    var el = document.getElementById("card-images");
    if (!el) return;
    try {
      var d = JSON.parse(el.textContent);
      (d.names || []).forEach(function (n, i) {
        learn(n, d.ids.substr(i * 32, 32).replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5"));
      });
    }
    catch (e) { console.warn("cards-v1: could not read #card-images", e); }
  }
  /* Looked-up ids are kept for the visit, so moving between pages does not ask again. */
  function readStored() {
    try { addImages(JSON.parse(sessionStorage.getItem(STORE_KEY) || "{}")); } catch (e) { /* private window */ }
  }
  function store(found) {
    try {
      var all = JSON.parse(sessionStorage.getItem(STORE_KEY) || "{}");
      Object.keys(found).forEach(function (n) { all[n] = found[n]; });
      sessionStorage.setItem(STORE_KEY, JSON.stringify(all));
    } catch (e) { /* private window or full */ }
  }

  /* ---------- the one Scryfall queue ---------- */
  var waiting = Object.create(null);  // key -> {name, tries, callbacks}
  var busy = false, notBefore = 0, timer = 0;

  /* cb(id) or cb(null) */
  function lookup(name, cb) {
    var id = idFor(name), k = key(name);
    if (id) { cb(id); return; }
    if (missing[k]) { cb(null); return; }
    if (!waiting[k]) waiting[k] = { name: front(name), tries: 0, callbacks: [] };
    waiting[k].callbacks.push(cb);
    schedule();
  }
  function schedule() {
    if (busy || timer) return;
    // the small minimum lets a whole screenful of cards join one request
    timer = setTimeout(function () { timer = 0; send(); }, Math.max(60, notBefore - Date.now()));
  }
  function settle(k, id) {
    var w = waiting[k];
    if (!w) return;
    delete waiting[k];
    if (!id) missing[k] = true;
    w.callbacks.forEach(function (cb) { cb(id); });
  }
  function send() {
    var keys = Object.keys(waiting).slice(0, BATCH);
    if (!keys.length || busy) return;
    busy = true;
    fetch("https://api.scryfall.com/cards/collection", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify({ identifiers: keys.map(function (k) { return { name: waiting[k].name }; }) })
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      var found = {};
      (d.data || []).forEach(function (c) { learn(c.name, c.id); found[c.name] = c.id; });
      store(found);
      notBefore = Date.now() + LOOKUP_GAP_MS;
      keys.forEach(function (k) { settle(k, idFor(waiting[k].name)); });
    }).catch(function () {
      // A 429 reaches a page as a plain network error, so treat every failure as a lockout.
      notBefore = Date.now() + LOCKOUT_MS;
      keys.forEach(function (k) { if (waiting[k] && ++waiting[k].tries >= MAX_LOOKUP_TRIES) giveUp(k); });
    }).then(function () {
      busy = false;
      if (Object.keys(waiting).length) schedule();
    });
  }
  /* Scryfall could not be reached: report failure but do not remember the card as missing. */
  function giveUp(k) { settle(k, null); delete missing[k]; }

  /* ---------- loading one image, with retries ---------- */
  /* done(true|false). A newer load on the same <img> cancels this one. */
  function loadInto(img, name, size, done) {
    var token = {};
    img._mtgLoad = token;
    function current() { return img._mtgLoad === token; }
    function attempt(id, n, fresh) {
      img.onload = function () { if (current()) done(true); };
      img.onerror = function () {
        if (!current()) return;
        if (n < IMG_RETRY_MS.length) {
          setTimeout(function () {
            if (!current()) return;
            img.removeAttribute("src");
            attempt(id, n + 1, fresh);
          }, IMG_RETRY_MS[n]);
        } else if (!fresh) {           // the stored id may be out of date: ask Scryfall once
          delete ids[key(name)];
          delete ids[key(front(name))];
          start(true);
        } else { done(false); }
      };
      img.src = urlFor(id, size);
    }
    function start(fresh) {
      lookup(name, function (id) {
        if (!current()) return;
        if (id) attempt(id, 0, fresh); else done(false);
      });
    }
    start(false);
  }
  function cancelLoad(img) { img._mtgLoad = null; }

  /* ---------- <img data-card-img> ---------- */
  function fill(img) {
    var name = img.getAttribute("data-card-img");
    if (!name || img._mtgName === name) return;
    img._mtgName = name;
    img.classList.remove("mtg-img-failed");
    loadInto(img, name, img.getAttribute("data-size"), function (ok) {
      img.classList.toggle("mtg-img-failed", !ok);
    });
  }
  var seen = "IntersectionObserver" in window ? new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      seen.unobserve(e.target);
      fill(e.target);
    });
  }, { rootMargin: "300px" }) : null;
  function watch(img) { if (seen) seen.observe(img); else fill(img); }
  function scan(root) {
    if (root.nodeType !== 1) return;
    if (root.matches("img[data-card-img]")) watch(root);
    root.querySelectorAll("img[data-card-img]").forEach(watch);
  }

  /* ---------- the preview ---------- */
  var box, boxImg, boxNote, boxLink;
  var owner = null, pending = null, dismissed = null, byTouch = false, hoverTimer = 0, lastPointer = "mouse", mx = 0, my = 0;

  function make(tag, cls, parent) {
    var e = document.createElement(tag);
    e.className = cls;
    parent.appendChild(e);
    return e;
  }
  function buildBox() {
    box = make("div", "mtg-card-preview", document.body);
    box.hidden = true;
    boxImg = make("img", "mtg-card-preview-img", box);
    boxImg.alt = "";
    boxNote = make("div", "mtg-card-preview-note", box);
    boxLink = make("a", "mtg-card-preview-link", box);
    boxLink.target = "_blank";
    boxLink.rel = "noopener noreferrer";
    boxLink.textContent = "Open card page";
  }
  function cardOf(t) { return t && t.closest ? t.closest("[data-card]") : null; }
  function linkOf(el) { return el.matches("a[href]") ? el : el.querySelector("a[href]"); }

  function place(x, y) {
    var w = box.offsetWidth, h = box.offsetHeight, vw = document.documentElement.clientWidth, vh = window.innerHeight;
    var left = x + 20, top = y - 40;
    if (byTouch) { left = (vw - w) / 2; top = (vh - h) / 2; }
    else if (left + w > vw - 8) left = x - 20 - w;
    box.style.left = Math.max(8, Math.min(left, vw - w - 8)) + "px";
    box.style.top = Math.max(8, Math.min(top, vh - h - 8)) + "px";
  }
  function show(el, touch, x, y) {
    var name = el.getAttribute("data-card");
    if (!name) return;
    if (!box) buildBox();
    owner = el;
    byTouch = touch;
    var a = linkOf(el);
    boxLink.hidden = !(touch && a);
    if (a) boxLink.href = a.href;
    box.classList.toggle("mtg-touch", touch);
    boxImg.removeAttribute("src");
    boxImg.style.visibility = "hidden";
    boxNote.textContent = name;
    box.hidden = false;
    place(x, y);
    loadInto(boxImg, name, "normal", function (ok) {
      if (ok) { boxImg.style.visibility = ""; boxNote.textContent = ""; }
      else boxNote.textContent = name + " (image not available)";
    });
  }
  function hide() {
    clearTimeout(hoverTimer);
    owner = pending = null;
    if (!box || box.hidden) return;
    box.hidden = true;
    cancelLoad(boxImg);
  }

  function listen() {
    document.addEventListener("pointerdown", function (e) { lastPointer = e.pointerType || "mouse"; }, true);

    // Both events: after a scroll hides the preview, moving within the same card brings it back.
    function hover(e) {
      if (e.pointerType === "touch") return;
      var el = cardOf(e.target);
      mx = e.clientX; my = e.clientY;
      if (el && el === owner) { place(mx, my); return; }
      if (el !== dismissed) dismissed = null;
      if (!el || el === pending || el === dismissed) return;
      hide();
      pending = el;
      hoverTimer = setTimeout(function () {
        pending = null;
        if (el.isConnected) show(el, false, mx, my);
      }, HOVER_DELAY_MS);
    }
    document.addEventListener("pointerover", hover);
    document.addEventListener("pointermove", hover, { passive: true });
    document.addEventListener("pointerout", function (e) {
      if (e.pointerType === "touch") return;
      var el = cardOf(e.target);
      if (el && !el.contains(e.relatedTarget)) hide();
    });

    // Keyboard only: a mouse click or a tap also focuses links, and those are handled elsewhere.
    document.addEventListener("focusin", function (e) {
      var el = cardOf(e.target), r;
      if (!el || !e.target.matches(":focus-visible")) return;
      hide();
      r = e.target.getBoundingClientRect();
      show(el, false, r.right, r.top);
    });
    document.addEventListener("focusout", function (e) { if (cardOf(e.target) && !byTouch) hide(); });

    // Touch: the first tap shows the card instead of leaving the page; its link is in the preview.
    document.addEventListener("click", function (e) {
      if (lastPointer !== "touch") return;
      if (box && box.contains(e.target)) { if (e.target !== boxLink) hide(); return; }
      var el = cardOf(e.target), control = e.target.closest && e.target.closest("button,input,select,label,textarea");
      if (!el || (control && el.contains(control)) || el === owner) { hide(); return; }
      e.preventDefault();
      show(el, true, 0, 0);
    }, true);

    document.addEventListener("keydown", function (e) { if (e.key === "Escape") { dismissed = owner; hide(); } });
    window.addEventListener("scroll", hide, { passive: true, capture: true });
    window.addEventListener("blur", function () { if (!byTouch) hide(); });
  }

  function start() {
    var css = document.createElement("style");
    css.textContent =
      ".mtg-card-preview{position:fixed;z-index:2147483000;pointer-events:none;width:min(250px,70vw)}" +
      ".mtg-card-preview[hidden],.mtg-card-preview [hidden]{display:none!important}" +
      ".mtg-card-preview-img{display:block;width:100%;aspect-ratio:488/680;border-radius:4.75%/3.5%;box-shadow:0 4px 24px rgba(0,0,0,.7)}" +
      ".mtg-card-preview-note{position:absolute;inset:0 0 auto;aspect-ratio:488/680;display:flex;align-items:center;justify-content:center;" +
        "padding:12px;box-sizing:border-box;text-align:center;border-radius:12px;background:#23262f;color:#e8e8e8;font:600 14px/1.4 system-ui,sans-serif}" +
      ".mtg-card-preview-note:empty{display:none}" +
      ".mtg-card-preview.mtg-touch{pointer-events:auto;width:min(300px,76vw)}" +
      ".mtg-card-preview-link{display:block;margin-top:8px;padding:12px;border-radius:8px;text-align:center;" +
        "background:#23262f;color:#8cc4ff;font:600 15px/1.2 system-ui,sans-serif}" +
      "img[data-card-img]{background:rgba(128,128,128,.18)}" +
      "img[data-card-img].mtg-img-failed{opacity:.35}";
    // first in the head, so a page's own rules win
    document.head.insertBefore(css, document.head.firstChild);

    readStored();
    readEmbedded();
    listen();
    scan(document.body);
    new MutationObserver(function (list) {
      list.forEach(function (m) {
        if (m.type === "attributes") { if (m.target.matches("img[data-card-img]")) watch(m.target); }
        else m.addedNodes.forEach(scan);
      });
      if (owner && !owner.isConnected) hide();
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["data-card-img"] });
  }

  window.MTGCards = { version: VERSION, addImages: addImages, hide: hide };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
