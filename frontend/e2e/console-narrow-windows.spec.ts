/**
 * The console and the admin area in windows narrower than 1280 px (UI-33; console UI design,
 * Narrow windows) against the Prism mock. When the columns do not fit at their lower limits, the
 * inbox shows its rail first and the AI sidebar next, nothing runs past the window or its column,
 * the preference of the account stays as staff chose it, and the console never gets narrower than
 * 680 px. Reports and Accounts keep wide tables inside their own box.
 */
import { expect, type Page, test } from "@playwright/test";

import { DRAFT_READY_PATH, openTicket } from "./support/console-flows.ts";
import { preferOutcome } from "./support/mock-outcomes.ts";
import {
  expectNoAccessibilityViolations,
  expectNoContentPastItsBox,
} from "./support/page-checks.ts";
import { createSessionCookie } from "./support/sign-in.ts";

/** The height of every window here, as in the desktop project. */
const WINDOW_HEIGHT = 900;
/** The widths checked: the least supported one, and narrower ones as with browser zoom. */
const checkedWidths = [1280, 1064, 1024, 900, 768] as const;
/** The least width of the console: both rails and the middle column at its lower limit. */
const NARROWEST_CONSOLE_WIDTH = 680;
/** A width below which the open inbox and AI sidebar do not fit, but the AI sidebar alone does. */
const INBOX_RAIL_WIDTH = 1000;
/** The width of the console with AI details open at its lower limit and the inbox as a rail. */
const CONSOLE_WIDTH_WITH_AI_DETAILS = 912;
/** The width of the console with the inbox open at its lower limit and AI details as a rail. */
const CONSOLE_WIDTH_WITH_INBOX = 832;
/** A width at which only the two rails fit. */
const BOTH_RAILS_WIDTH = 800;

/**
 * Set the width of the window.
 *
 * @param page - The page.
 * @param width - The width in px.
 */
async function setWindowWidth(page: Page, width: number): Promise<void> {
  await page.setViewportSize({ width, height: WINDOW_HEIGHT });
}

/**
 * Open the ticket whose draft is ready, in a window of the given width.
 *
 * @param page - The page.
 * @param width - The width of the window in px.
 */
async function openDraftReadyTicket(page: Page, width: number): Promise<void> {
  await setWindowWidth(page, width);
  await openTicket(page, DRAFT_READY_PATH, { ticket: "example=draft-ready" });
  await expect(page.getByRole("heading", { level: 1, name: /^Ticket/ })).toBeVisible();
}

for (const width of checkedWidths) {
  test(`the ticket fits a ${String(width)} px window`, async ({ page }) => {
    await openDraftReadyTicket(page, width);

    await expectNoContentPastItsBox(page);
  });
}

test("the inbox gives way first, then the AI sidebar, and both come back", async ({ page }) => {
  await openDraftReadyTicket(page, 1280);
  const main = page.getByRole("main");
  await expect(main.getByRole("button", { name: "Collapse inbox" })).toBeVisible();
  await expect(main.getByRole("button", { name: "Collapse AI details" })).toBeVisible();

  await setWindowWidth(page, INBOX_RAIL_WIDTH);
  await expect(main.getByRole("button", { name: "Open inbox" })).toBeVisible();
  await expect(main.getByRole("region", { name: "AI recommendation" })).toBeVisible();

  await setWindowWidth(page, BOTH_RAILS_WIDTH);
  await expect(main.getByRole("button", { name: "Open AI details" })).toBeVisible();
  await expect(main.getByRole("region", { name: "AI draft" })).toBeVisible();
  await expectNoContentPastItsBox(page);
  await expectNoAccessibilityViolations(page);

  // The preference never changed, so a wide window shows both columns again, also after a reload.
  await setWindowWidth(page, 1280);
  await expect(main.getByRole("button", { name: "Collapse inbox" })).toBeVisible();
  await expect(main.getByRole("button", { name: "Collapse AI details" })).toBeVisible();
  await page.reload();
  await expect(main.getByRole("button", { name: "Collapse inbox" })).toBeVisible();
});

test("an inbox opened from its rail while narrow stays open, and the AI sidebar gives way", async ({
  page,
}) => {
  await openDraftReadyTicket(page, INBOX_RAIL_WIDTH);
  const main = page.getByRole("main");

  await main.getByRole("button", { name: "Open inbox" }).click();

  await expect(main.getByRole("navigation", { name: "Inbox" }).getByRole("link")).not.toHaveCount(
    0,
  );
  await expect(main.getByRole("button", { name: "Open AI details" })).toBeVisible();
  await expectNoContentPastItsBox(page);
});

test("AI details opened from its rail at 800 px stays open, and the page scrolls sideways", async ({
  page,
}) => {
  await openDraftReadyTicket(page, BOTH_RAILS_WIDTH);
  const main = page.getByRole("main");

  await main.getByRole("button", { name: "Open AI details" }).click();

  await expect(main.getByRole("region", { name: "Sources" })).toBeVisible();
  await expect(main.getByRole("button", { name: "Collapse AI details" })).toBeVisible();
  await expect(main.getByRole("button", { name: "Open inbox" })).toBeVisible();
  const consoleWidth = await main.evaluate((element) => element.getBoundingClientRect().width);
  expect(Math.round(consoleWidth)).toBe(CONSOLE_WIDTH_WITH_AI_DETAILS);
});

test("the inbox opened from its rail at 760 px stays open, and the page scrolls sideways", async ({
  page,
}) => {
  await openDraftReadyTicket(page, 760);
  const main = page.getByRole("main");

  await main.getByRole("button", { name: "Open inbox" }).click();

  await expect(main.getByRole("navigation", { name: "Inbox" }).getByRole("link")).not.toHaveCount(
    0,
  );
  const consoleWidth = await main.evaluate((element) => element.getBoundingClientRect().width);
  expect(Math.round(consoleWidth)).toBe(CONSOLE_WIDTH_WITH_INBOX);
});

test("the focus moves to the rail when the window collapses the column that held it", async ({
  page,
}) => {
  await openDraftReadyTicket(page, 1280);
  const main = page.getByRole("main");
  await main.getByRole("button", { name: "Collapse AI details" }).focus();

  await setWindowWidth(page, BOTH_RAILS_WIDTH);

  await expect(main.getByRole("button", { name: "Open AI details" })).toBeFocused();
});

test("the focus stays where it is when the column that collapses did not hold it", async ({
  page,
}) => {
  await openDraftReadyTicket(page, 1280);
  const editDraft = page.getByRole("main").getByRole("button", { name: "Edit draft" });
  await editDraft.focus();

  await setWindowWidth(page, BOTH_RAILS_WIDTH);

  await expect(page.getByRole("main").getByRole("button", { name: "Open inbox" })).toBeVisible();
  await expect(editDraft).toBeFocused();
});

test("the console keeps 680 px and the page scrolls sideways below it", async ({ page }) => {
  await openDraftReadyTicket(page, NARROWEST_CONSOLE_WIDTH - 100);

  const consoleWidth = await page
    .getByRole("main")
    .evaluate((element) => element.getBoundingClientRect().width);
  expect(Math.round(consoleWidth)).toBe(NARROWEST_CONSOLE_WIDTH);
});

for (const [name, session, path] of [
  ["Reports", "example=manager", "/console/reports"],
  ["Accounts", "example=admin", "/admin/accounts"],
] as const) {
  test(`${name} keeps its tables in their own box at 768 px`, async ({ page }) => {
    await setWindowWidth(page, 768);
    await preferOutcome(page, { method: "GET", path: "/v1/sessions/current" }, session);
    await createSessionCookie(page);
    await page.goto(path);
    await expect(page.getByRole("table").first()).toBeVisible();

    await expectNoContentPastItsBox(page);
    await expectNoAccessibilityViolations(page);
  });
}
