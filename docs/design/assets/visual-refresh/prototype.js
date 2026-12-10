/* Visual refresh prototype, round 1: DOM tweaks for copy and a few semantic styles. Not frontend code. */
(() => {
  const variant = window.__PROTO_VARIANT__ ? "B" : "";
  if (!variant) return;
  let html;

  // Helper sentences that explain the UI instead of doing work. Hidden, never removed (React owns the nodes).
  const HIDE = new Set([
    "A read-only catalog for the demo",
    "Open a source to read the full version",
    "Tickets wait in the inbox, oldest first.",
    "Internal accounts only. Customer accounts are never listed.",
    "Read-only. Versions change only through the release process.",
    "Your messages to support, newest first. Each one opens on the page of its order.",
    "The demo shop has no cart. Questions about an order go through My orders.",
  ]);
  // Facts, not alerts: plain text instead of a tag.
  const PLAIN = new Set(["Assisted", "Predicted", "In effect", "Not requested"]);
  const RENAME = new Map();
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  function apply() {
    html.dataset.page = location.pathname.endsWith("/reports") ? "reports" : "";

    for (const el of document.querySelectorAll("p, span, div")) {
      const t = norm(el.textContent);
      if (!HIDE.has(t)) continue;
      let target = el;
      while (target.parentElement && norm(target.parentElement.textContent) === t) target = target.parentElement;
      target.style.display = "none";
    }

    for (const el of document.querySelectorAll(".rounded-full.border.font-medium")) {
      const t = norm(el.textContent);
      if (PLAIN.has(t)) el.classList.add("proto-plain");
      if (el.querySelector(":scope > svg.lucide-sparkles") && !el.classList.contains("pi-ico")) {
        el.classList.add("pi-ico", t === "Assisted" ? "pi-ico-cpu" : t === "Draft ready" || t === "Started from AI draft" ? "pi-ico-file" : "pi-ico-bulb");
      }
    }

    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const t = norm(n.nodeValue);
      if (RENAME.has(t)) n.nodeValue = RENAME.get(t);
      if (t === "No target" && n.parentElement && !n.parentElement.classList.contains("proto-dash")) {
        n.nodeValue = "—";
        n.parentElement.classList.add("proto-dash");
      }
    }

    // Inline styles: React rewrites className but leaves style alone.
    for (const b of document.querySelectorAll("button")) {
      if (norm(b.textContent).startsWith("Deactivate")) {
        b.style.color = "var(--color-danger)";
        b.style.borderColor = "color-mix(in srgb, var(--color-danger) 45%, white)";
      }
    }

    let i = 0;
    for (const img of document.querySelectorAll('div[aria-hidden="true"].bg-background.items-center.justify-center')) {
      img.classList.add("proto-img");
      const k = i++ % 3;
      if (k) img.classList.add(`alt${k}`);
      const card = img.closest("li, article");
      if (card && card.querySelector("a")) card.classList.add("proto-card");
    }
  }

  let queued = false;
  const schedule = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; apply(); });
  };
  const start = () => {
    html = document.documentElement;
    html.dataset.proto = variant;
    apply();
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true, characterData: true });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
