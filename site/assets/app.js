/* Quantum-Safe List by Cyber Kendra: live search and filters. No dependencies. The list works without this file. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var root = document.documentElement;

  /* Theme */
  var tbtn = $("#theme");
  if (tbtn) tbtn.addEventListener("click", function () {
    var cur = root.getAttribute("data-theme") ||
      (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = cur === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("qsl-theme", next); } catch (e) {}
  });

  /* Copy buttons */
  function copyText(t, btn) {
    var done = function () {
      var old = btn.textContent; btn.textContent = "Copied"; btn.classList.add("done");
      setTimeout(function () { btn.textContent = old; btn.classList.remove("done"); }, 1400);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(t).then(done, function () {});
    else {
      var ta = document.createElement("textarea"); ta.value = t; document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); done(); } catch (e) {} document.body.removeChild(ta);
    }
  }
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest(".copy");
    if (!b) return;
    var t = b.getAttribute("data-copy");
    if (!t && b.getAttribute("data-copy-from")) { var el = document.getElementById(b.getAttribute("data-copy-from")); t = el ? el.textContent : ""; }
    if (t) copyText(t, b);
  });

  /* Finder */
  var q = $("#q");
  if (!q) return;
  var entries = $$(".entry");
  var letters = $$(".letter");
  var searchBox = q.closest(".search");
  var qx = $("#qx"), act = $("#act"), plan = $("#plan"), reset = $("#reset");
  var count = $("#count"), empty = $("#empty"), topStrip = $(".ck");
  var total = entries.length;
  var state = { g: "", c: "" };

  var norm = function (s) {
    return (s || "").toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9.+#]+/g, " ").trim();
  };
  var idx = entries.map(function (el) {
    return { el: el, hay: " " + norm(el.getAttribute("data-search")) + " " };
  });

  function setPill(group, attr, val) {
    $$(".pill[" + attr + "]").forEach(function (p) {
      var on = p.getAttribute(attr) === val;
      p.classList.toggle("on", on);
      p.setAttribute("aria-pressed", on ? "true" : "false");
    });
    state[group] = val;
  }

  function apply(fromUser) {
    var terms = norm(q.value).split(" ").filter(Boolean);
    var shown = 0, first = null;
    idx.forEach(function (it) {
      var el = it.el, ok = true;
      for (var i = 0; i < terms.length && ok; i++) ok = it.hay.indexOf(terms[i]) !== -1;
      if (ok && state.g) ok = el.getAttribute("data-group") === state.g;
      if (ok && state.c) ok = el.getAttribute("data-cat") === state.c;
      if (ok && act && act.checked) ok = el.getAttribute("data-action") === "1";
      if (ok && plan && plan.checked) ok = el.getAttribute("data-planned") === "1";
      el.hidden = !ok;
      if (ok) { shown++; if (!first) first = el; }
    });
    letters.forEach(function (sec) {
      var any = $$(".entry", sec).some(function (e) { return !e.hidden; });
      sec.hidden = !any;
      var link = $('.letters a[data-l="' + sec.getAttribute("data-l") + '"]');
      if (link) link.classList.toggle("dim", !any);
    });
    var filtered = !!(terms.length || state.g || state.c || (act && act.checked) || (plan && plan.checked));
    count.innerHTML = filtered ? "<b>" + shown + "</b> of " + total + " shown" : "<b>" + total + "</b> apps and companies";
    empty.hidden = shown !== 0;
    if (reset) reset.hidden = !filtered;
    if (qx) qx.hidden = !q.value;
    if (searchBox) searchBox.classList.toggle("has", !!q.value);
    // While filtering, put the results right under the search box. The Cyber Kendra strip comes back when filters clear.
    if (topStrip) topStrip.hidden = filtered;
    // One match from typing: open it so the answer is right there.
    if (fromUser === true && terms.length && shown === 1 && first) { var d = $("details", first); if (d) d.open = true; }
    sync();
  }

  function sync() {
    try {
      var p = new URLSearchParams();
      if (q.value.trim()) p.set("q", q.value.trim());
      if (state.g) p.set("status", state.g);
      if (state.c) p.set("type", state.c);
      if (act && act.checked) p.set("act", "1");
      if (plan && plan.checked) p.set("plan", "1");
      var s = p.toString();
      history.replaceState(null, "", location.pathname + (s ? "?" + s : "") + location.hash);
    } catch (e) {}
  }

  var raf = 0;
  q.addEventListener("input", function () {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(function () { apply(true); });
  });
  q.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") { q.value = ""; apply(); }
    if (ev.key === "Enter") {
      var f = entries.filter(function (e) { return !e.hidden; })[0];
      if (f) { var d = $("details", f); if (d) d.open = true; f.scrollIntoView({ block: "start" }); }
    }
  });
  if (qx) qx.addEventListener("click", function () { q.value = ""; apply(); q.focus(); });

  $$(".pill[data-g]").forEach(function (p) {
    p.addEventListener("click", function () {
      var v = p.getAttribute("data-g");
      setPill("g", "data-g", state.g === v && v ? "" : v); apply();
    });
  });
  $$(".pill[data-c]").forEach(function (p) {
    p.addEventListener("click", function () {
      var v = p.getAttribute("data-c");
      setPill("c", "data-c", state.c === v && v ? "" : v); apply();
    });
  });
  [act, plan].forEach(function (x) { if (x) x.addEventListener("change", function () { apply(); }); });

  function resetAll() {
    q.value = ""; if (act) act.checked = false; if (plan) plan.checked = false;
    setPill("g", "data-g", ""); setPill("c", "data-c", ""); apply();
  }
  if (reset) reset.addEventListener("click", resetAll);
  $$("[data-reset]").forEach(function (b) { b.addEventListener("click", function () { resetAll(); q.focus(); }); });

  document.addEventListener("keydown", function (ev) {
    var tag = ((document.activeElement || {}).tagName || "").toLowerCase();
    if (ev.key === "/" && document.activeElement !== q && tag !== "input" && tag !== "textarea" && tag !== "select") {
      ev.preventDefault(); q.focus(); q.select();
    }
  });

  /* Restore filters from the address, e.g. ?q=vpn&status=safe */
  setPill("g", "data-g", ""); setPill("c", "data-c", "");
  try {
    var p = new URLSearchParams(location.search);
    if (p.get("q")) q.value = p.get("q");
    var g = p.get("status") || "", c = p.get("type") || "";
    $$(".pill[data-g]").forEach(function (b) { if (g && b.getAttribute("data-g") === g) setPill("g", "data-g", g); });
    $$(".pill[data-c]").forEach(function (b) { if (c && b.getAttribute("data-c") === c) setPill("c", "data-c", c); });
    if (act && p.get("act") === "1") act.checked = true;
    if (plan && p.get("plan") === "1") plan.checked = true;
  } catch (e) {}
  apply();

  /* Open the entry named in the address, e.g. #signal */
  function openHash() {
    var id = "";
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { return; }
    if (!id) return;
    var el = document.getElementById(id);
    if (el && el.classList.contains("entry")) {
      if (el.hidden) resetAll();
      var d = $("details", el); if (d) d.open = true;
      el.scrollIntoView({ block: "start" });
    }
  }
  window.addEventListener("hashchange", openHash);
  openHash();
})();
