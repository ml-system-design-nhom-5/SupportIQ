/* Visual refresh prototype, round 2: DOM changes for layout. Runs after prototype.js. Not frontend code. */
(() => {
  if (!window.__PROTO2__) return;
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();

  function inbox() {
    for (const a of document.querySelectorAll('li > a[href*="/console/tickets/"]')) {
      if (a.classList.contains("pi-item")) continue;
      const kids = [...a.children];
      if (kids.length < 4) continue;
      a.classList.add("pi-item");
      const [idrow, name, ex, an, tags, op] = kids;
      idrow.classList.add("pi-idrow");
      idrow.children[0]?.classList.add("pi-id");
      idrow.children[1]?.classList.add("pi-time");
      name.classList.add("pi-name");
      ex.classList.add("pi-ex");
      an.classList.add("pi-an");
      if (norm(an.textContent) === "No analysis") a.classList.add("pi-no-an");
      tags?.classList.add("pi-tags");
      op?.classList.add("pi-op");
    }
  }

  function recommendation() {
    const rec = document.querySelector('section[aria-label="AI recommendation"]');
    const panel = document.querySelector("section.min-h-reply-panel");
    if (!rec || !panel) return;
    const existing = panel.querySelector(":scope > .pi-recstrip");
    if (existing) {
      const hdr = panel.querySelector(":scope > [data-panel-header]");
      if (hdr && existing.previousElementSibling !== hdr) hdr.after(existing);
      return;
    }
    const body = rec.querySelector("[data-panel-header] + div > div") || rec.querySelector("[data-panel-header] + div");
    if (!body) return;
    const strip = document.createElement("div");
    strip.className = "pi-recstrip";
    const label = document.createElement("span");
    label.className = "pi-reclabel";
    label.textContent = "AI SUGGESTS";
    strip.append(label, ...[...body.children].map((c) => c.cloneNode(true)));
    const header = panel.querySelector(":scope > [data-panel-header]");
    if (header) header.after(strip); else panel.prepend(strip);
  }

  function reports() {
    if (!location.pathname.endsWith("/reports")) return;
    const grid = document.querySelector(".grid.items-start");
    if (!grid) return;
    const rows = [...document.querySelectorAll("tbody tr")];
    const find = (label) => rows.find((r) => norm(r.querySelector("th")?.textContent).startsWith(label));
    // Targets move under their figure. Only the text that backend and the design already show.
    for (const r of rows) {
      const th = r.querySelector("th");
      const target = norm(r.querySelector("td:nth-child(3)")?.textContent);
      if (!th || !target || target === "—" || target === "No target" || th.querySelector(".pi-target")) continue;
      const t = document.createElement("span");
      t.className = "pi-target";
      t.textContent = `Target: ${target.charAt(0).toLowerCase()}${target.slice(1)}`;
      th.append(t);
    }
    if (document.querySelector(".pi-kpis")) return;
    const value = (label) => norm(find(label)?.querySelector("td:nth-child(2)")?.textContent);
    const targetOf = (label) => norm(find(label)?.querySelector("td:nth-child(3)")?.textContent);
    const approved = value("Approved").split(" · ");
    const errorRate = value("AI error rate").split(" · ");
    const tiles = [
      { label: "Drafts approved as is", value: approved[1] || approved[0], sub: approved[1] ? approved[0] : "" },
      { label: "End-to-end latency p95", value: value("End-to-end latency p95"), sub: `Target: ${targetOf("End-to-end latency p95").toLowerCase()}` },
      { label: "Average rating", value: value("Average"), sub: value("Ratings") },
      { label: "AI error rate", value: errorRate[0], sub: errorRate[1] || "" },
    ];
    const row = document.createElement("div");
    row.className = "pi-kpis";
    for (const t of tiles) {
      const tile = document.createElement("div");
      tile.className = "pi-kpi";
      tile.innerHTML = '<div class="pi-kpi-label"></div><div class="pi-kpi-value"></div><div class="pi-kpi-sub"></div>';
      tile.children[0].textContent = t.label;
      tile.children[1].textContent = t.value;
      tile.children[2].textContent = t.sub;
      row.append(tile);
    }
    grid.before(row);
  }

  function signIn() {
    if (location.pathname !== "/sign-in") return;
    const h1 = document.querySelector("main h1");
    if (!h1) return;
    h1.querySelector("span")?.classList.add("pi-area");
    document.querySelector("#sign-in-login-name")?.removeAttribute("placeholder");
    if (!h1.nextElementSibling?.classList.contains("pi-signin-sub")) {
      const sub = document.createElement("p");
      sub.className = "pi-signin-sub";
      sub.textContent = "Sign in with the account you were given.";
      h1.after(sub);
    }
    if (window.__PROTO_EXPIRED__ && !document.querySelector(".pi-expired")) {
      const note = document.createElement("div");
      note.className = "pi-expired";
      note.setAttribute("role", "status");
      note.textContent = "Your session ended. Sign in again to continue.";
      document.querySelector(".pi-signin-sub").after(note);
    }
  }

  function admin() {
    let first = true;
    for (const cell of document.querySelectorAll("tbody td:last-child > div")) {
      const buttons = [...cell.querySelectorAll(":scope > button")];
      const reset = buttons.find((b) => norm(b.textContent).startsWith("Reset password"));
      if (!reset || cell.querySelector(".pi-more")) { first = false; continue; }
      const hidden = buttons.filter((b) => b !== reset);
      for (const b of hidden) b.classList.add("pi-hidden-action");
      const more = document.createElement("button");
      more.type = "button";
      more.className = `${reset.className} pi-more`;
      more.setAttribute("aria-label", "More actions");
      more.textContent = "⋯";
      cell.append(more);
      if (first && window.__PROTO_MENU__) {
        const menu = document.createElement("div");
        menu.className = "pi-menu";
        menu.setAttribute("role", "menu");
        hidden.forEach((b, i) => {
          const label = norm(b.firstChild?.textContent || b.textContent);
          if (/^(Deactivate|Reactivate)/.test(label) && i > 0) menu.append(document.createElement("hr"));
          const item = document.createElement("div");
          item.setAttribute("role", "menuitem");
          item.textContent = label;
          if (label.startsWith("Deactivate")) item.className = "pi-danger";
          menu.append(item);
        });
        document.body.append(menu);
        const r = more.getBoundingClientRect();
        menu.style.top = `${r.bottom + window.scrollY + 4}px`;
        menu.style.left = `${r.right + window.scrollX - 240}px`;
      }
      first = false;
    }
  }

  function apply() {
    document.documentElement.dataset.proto2 = "1";
    inbox();
    recommendation();
    reports();
    signIn();
    admin();
  }

  let queued = false;
  const schedule = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; apply(); });
  };
  const start = () => {
    apply();
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
  };
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
