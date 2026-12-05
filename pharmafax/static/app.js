// healthOS front-end behaviour. Progressive enhancement only: every action
// still works as a plain form post, and the server enforces all rules.
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const typing = (e) => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;

  // ---- Toasts: success fades on its own, errors stay until closed ----
  $$(".toast").forEach((t) => {
    const close = () => { t.classList.add("hide"); setTimeout(() => t.remove(), 260); };
    $(".x", t)?.addEventListener("click", close);
    if (t.classList.contains("ok")) setTimeout(close, 4500);
  });
  if (location.search.includes("msg=") || location.search.includes("err=")) {
    history.replaceState(null, "", location.pathname); // don't re-show on refresh
  }

  // ---- Inbox: tabs, search, clickable rows ----
  const table = $("#doc-table");
  if (table) {
    const rows = $$("tbody tr", table);
    const search = $("#doc-search");
    let filter = new URLSearchParams(location.hash.slice(1)).get("status") || "action";
    const apply = () => {
      const q = (search?.value || "").trim().toLowerCase();
      let shown = 0;
      rows.forEach((r) => {
        const okStatus = filter === "all" || r.dataset.status === filter || (filter === "to_enter" && r.dataset.stage === "to_enter") ||
          (filter === "action" && (r.dataset.stage === "to_enter" || r.dataset.status === "new" || r.dataset.status === "needs_review")) ||
          (filter === "closed" && (r.dataset.status === "rejected" || r.dataset.status === "blocked"));
        const okText = !q || r.dataset.search.includes(q);
        r.hidden = !(okStatus && okText);
        if (!r.hidden) shown++;
      });
      $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.filter === filter));
      const none = $("#no-match");
      if (none) none.hidden = shown !== 0;
    };
    $$(".tab").forEach((t) => t.addEventListener("click", () => {
      filter = t.dataset.filter; history.replaceState(null, "", "#status=" + filter); apply();
    }));
    search?.addEventListener("input", apply);
    rows.forEach((r) => r.addEventListener("click", (e) => {
      if (e.target.closest("a, button, form")) return;
      location.href = r.dataset.href;
    }));
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !typing(e)) { e.preventDefault(); search?.focus(); }
    });
    apply();
  }

  // ---- Document viewer: zoom, fit, rotate ----
  const img = $("#doc-image");
  if (img) {
    const stage = $("#viewer-stage");
    let zoom = 1, rot = 0, natural = 0;
    const label = $("#zoom-val");
    const render = () => {
      img.style.width = Math.round(natural * zoom) + "px";
      img.style.transform = rot ? `rotate(${rot}deg)` : "";
      if (label) label.textContent = Math.round(zoom * 100) + "%";
    };
    const fit = () => {
      natural = img.naturalWidth || 1275;
      zoom = Math.max(0.2, (stage.clientWidth - 40) / natural);
      render();
    };
    img.complete ? fit() : img.addEventListener("load", fit);
    window.addEventListener("resize", fit);
    const step = (d) => { zoom = Math.min(3, Math.max(0.2, zoom + d)); render(); };
    $("#zoom-in")?.addEventListener("click", () => step(0.15));
    $("#zoom-out")?.addEventListener("click", () => step(-0.15));
    $("#zoom-fit")?.addEventListener("click", fit);
    $("#rotate")?.addEventListener("click", () => { rot = (rot + 90) % 360; render(); });
    document.addEventListener("keydown", (e) => {
      if (typing(e)) return;
      if (e.key === "+" || e.key === "=") step(0.15);
      if (e.key === "-") step(-0.15);
      if (e.key === "0") fit();
    });
  }

  // ---- Review form: progress, edited markers, approve gating ----
  const form = $("#review-form");
  if (form) {
    const fields = $$(".field", form);
    const checks = $$(".verify input", form);
    const reviewer = $("#reviewer", form);
    const approve = $("#approve-btn", form);
    const bar = $("#progress-bar"), count = $("#progress-count"), card = $("#progress-card");
    const hint = $("#approve-hint");

    const update = () => {
      const done = checks.filter((c) => c.checked).length;
      checks.forEach((c) => c.closest(".field").classList.toggle("checked", c.checked));
      if (count) count.textContent = `${done} of ${checks.length}`;
      if (bar) bar.style.width = (checks.length ? (done / checks.length) * 100 : 100) + "%";
      card?.classList.toggle("done", done === checks.length);
      const named = !reviewer || reviewer.value.trim().length > 0; // signed-in accounts need no name box
      const ready = done === checks.length && named;
      approve.setAttribute("aria-disabled", String(!ready));
      if (hint) {
        hint.textContent = !named ? "Enter your name to approve"
          : done < checks.length ? `${checks.length - done} flagged field${checks.length - done > 1 ? "s" : ""} left to check`
          : "Ready to approve";
      }
    };
    fields.forEach((f) => {
      const input = $(".input", f);
      if (!input) return;
      const original = input.dataset.original ?? "";
      input.addEventListener("input", () => {
        const edited = input.value.trim() !== original;
        f.classList.toggle("is-edited", edited);
        input.classList.toggle("edited", edited);
      });
      input.addEventListener("change", () => input.dispatchEvent(new Event("input")));
    });
    checks.forEach((c) => c.addEventListener("change", update));
    reviewer?.addEventListener("input", update);
    form.addEventListener("submit", (e) => {
      if (approve.getAttribute("aria-disabled") === "true") {
        e.preventDefault();
        const first = checks.find((c) => !c.checked);
        if (reviewer && !reviewer.value.trim()) reviewer.focus();
        else if (first) { first.closest(".field").scrollIntoView({ behavior: "smooth", block: "center" }); first.focus(); }
      }

    });
    // Jump between flagged fields with Tab-like keys
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); form.requestSubmit(); }
      if (typing(e)) return;
      if (e.key === "f") {
        const next = checks.find((c) => !c.checked);
        if (next) { next.closest(".field").scrollIntoView({ behavior: "smooth", block: "center" }); $(".input", next.closest(".field"))?.focus(); }
      }
    });
    update();
  }

  // ---- Reject dialog ----
  const dlg = $("#reject-dialog");
  if (dlg) {
    $$("[data-open-reject]").forEach((b) => b.addEventListener("click", () => {
      dlg.showModal(); $("#reject-reason").focus();
    }));
    $$("[data-close]", dlg).forEach((b) => b.addEventListener("click", () => dlg.close()));
    $$(".chip", dlg).forEach((c) => c.addEventListener("click", () => { $("#reject-reason").value = c.textContent; }));
  }

  // ---- Copy draft text ----
  $$("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    const text = $(b.dataset.copy)?.textContent || "";
    try { await navigator.clipboard.writeText(text); b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy text"), 1500); } catch (_) {}
  }));

  // ---- Kroll entry panel: copy a value with its button or number key ----
  const copyButtons = $$("[data-copy-value]");
  let lastCopied = -1;
  const copyRow = async (btn) => {
    lastCopied = copyButtons.indexOf(btn);
    const text = ($(btn.dataset.copyValue)?.textContent || "").trim();
    try { await navigator.clipboard.writeText(text); } catch (_) { return; }
    const row = btn.closest(".kroll-row");
    $$(".kroll-row.copied").forEach((r) => r.classList.remove("copied"));
    row?.classList.add("copied");
  };
  copyButtons.forEach((b) => b.addEventListener("click", () => copyRow(b)));
  if ($("#kroll-panel")) {
    document.addEventListener("keydown", (e) => {
      if (typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === " " && copyButtons.length) {
        e.preventDefault();
        copyRow(copyButtons[(lastCopied + 1) % copyButtons.length]);
        return;
      }
      const btn = $(`[data-key="${e.key}"]`);
      if (btn) { e.preventDefault(); copyRow(btn); }
    });
  }

  // ---- Copy a typed value (hold form) ----
  $$("[data-copy-input]").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($(b.dataset.copyInput)?.value || ""); } catch (_) {}
  }));

  // ---- Demo tour: remember if it was hidden ----
  const tour = $("#tour");
  if (tour) {
    if (localStorage.getItem("tourHidden") === "1") tour.open = false;
    tour.addEventListener("toggle", () => localStorage.setItem("tourHidden", tour.open ? "0" : "1"));
  }

  // ---- Queue navigation: J / K ----
  document.addEventListener("keydown", (e) => {
    if (typing(e) || e.ctrlKey || e.metaKey) return;
    const next = $("[data-nav-next]"), prev = $("[data-nav-prev]");
    if (e.key === "j" && next) location.href = next.href;
    if (e.key === "k" && prev) location.href = prev.href;
  });
})();
