// Captures each screen of the visual refresh design twice: as the frontend draws it today
// ("before") and with the prototype styles and scripts of both rounds injected ("after").
// Review material, not frontend code. Run it through render.sh, which starts the servers it needs.
const fs = require("node:fs");
const path = require("node:path");

const DIR = __dirname;
const ROOT = path.resolve(DIR, "../../../..");
const { chromium } = require(path.join(ROOT, "frontend/node_modules/@playwright/test"));
const BASE = process.env.BASE_URL || "http://localhost:5199";
const TICKET = "/console/tickets/TCK-1042";
const read = (name) => fs.readFileSync(path.join(DIR, name), "utf8");
const CSS = `${read("prototype.css")}\n${read("prototype-2.css")}`;
const JS = `${read("prototype.js")}\n${read("prototype-2.js")}`;

// `flags` switch on a prototype-only state. `afterOnly` screens show a state that today's
// frontend has no screen for, so they have no "before" image.
const SCREENS = [
  { id: "sign-in", role: null, path: "/sign-in" },
  { id: "sign-in-expired", role: null, path: "/sign-in", flags: { __PROTO_EXPIRED__: true }, afterOnly: true },
  { id: "shop-products", role: "customer", path: "/shop" },
  { id: "shop-products-mobile", role: "customer", path: "/shop", mobile: true },
  { id: "shop-order", role: "customer", path: "/shop/orders/ORD-20990", full: true },
  { id: "console-empty", role: "staff", path: "/console" },
  { id: "console-draft", role: "staff", path: TICKET, ticket: "draft-ready" },
  {
    id: "console-edit",
    role: "staff",
    path: TICKET,
    ticket: "draft-ready",
    act: (p) => p.getByRole("button", { name: "Edit draft" }).click(),
  },
  { id: "console-abstained", role: "staff", path: TICKET, ticket: "abstained-low-confidence" },
  { id: "console-escalated", role: "manager", path: TICKET, ticket: "escalated" },
  { id: "console-reports", role: "manager", path: "/console/reports", full: true },
  { id: "admin-accounts", role: "admin", path: "/admin/accounts" },
  { id: "admin-menu", role: "admin", path: "/admin/accounts", flags: { __PROTO_MENU__: true }, afterOnly: true },
];

async function capture(browser, screen, variant) {
  const ctx = await browser.newContext({
    viewport: screen.mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    deviceScaleFactor: screen.mobile ? 2 : 1.5,
    // The page's Content Security Policy would block the injected style tag.
    bypassCSP: true,
  });
  if (screen.role) {
    await ctx.addCookies([{ name: "supportiq_session", value: "mock", domain: "localhost", path: "/" }]);
  }
  if (variant === "after") {
    const flags = { __PROTO_VARIANT__: "B", __PROTO2__: true, ...(screen.flags || {}) };
    const set = Object.entries(flags)
      .map(([k, v]) => `window.${k} = ${JSON.stringify(v)};`)
      .join("\n");
    await ctx.addInitScript({ content: `${set}\n${JS}` });
  }
  const page = await ctx.newPage();
  // The Prism mock picks a named example from the Prefer header.
  await page.route("**/v1/**", (route) => {
    const headers = { ...route.request().headers() };
    const url = route.request().url();
    if (screen.role && /\/v1\/sessions\/current/.test(url)) headers.prefer = `example=${screen.role}`;
    if (screen.ticket && /\/v1\/console\/tickets\/[^/?]+(\?|$)/.test(url)) headers.prefer = `example=${screen.ticket}`;
    route.continue({ headers });
  });
  await page.goto(BASE + screen.path, { waitUntil: "networkidle", timeout: 20000 });
  if (variant === "after") await page.addStyleTag({ content: CSS });
  await page.waitForTimeout(600);
  if (screen.act) {
    await screen.act(page);
    await page.waitForTimeout(600);
  }
  await page.screenshot({ path: path.join(DIR, `${screen.id}-${variant}.png`), fullPage: !!screen.full, timeout: 15000 });
  await ctx.close();
}

(async () => {
  const browser = await chromium.launch();
  let failed = 0;
  for (const screen of SCREENS) {
    for (const variant of screen.afterOnly ? ["after"] : ["before", "after"]) {
      try {
        await capture(browser, screen, variant);
        console.log("ok", screen.id, variant);
      } catch (error) {
        failed += 1;
        console.error("failed", screen.id, variant, String(error).split("\n")[0]);
      }
    }
  }
  await browser.close();
  process.exitCode = failed ? 1 : 0;
})();
