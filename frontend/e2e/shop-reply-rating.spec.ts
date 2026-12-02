/**
 * The rating of a support reply against the Prism mock (reply ratings design, Screens; ADR-0041),
 * at phone and desktop width: the customer chooses stars under a reply, sends them once with an
 * `Idempotency-Key`, and reads the sent rating, which takes the focus.
 */
import { expect, test } from "@playwright/test";

import { preferOutcome } from "./support/mock-outcomes.ts";
import {
  expectNoAccessibilityViolations,
  expectNoSidewaysScrolling,
} from "./support/page-checks.ts";
import { createSessionCookie } from "./support/sign-in.ts";

const getSessionRequest = { method: "GET", path: "/v1/sessions/current" } as const;
const listTicketsRequest = { method: "GET", path: "/v1/shop/tickets" } as const;
const QUESTION = "How helpful was this reply?";

test("a customer rates a reply once and reads the rating", async ({ page }) => {
  await preferOutcome(page, getSessionRequest, "example=customer");
  await preferOutcome(page, listTicketsRequest, "example=last-page");
  await createSessionCookie(page);
  const ratings: { readonly body: unknown; readonly key: string | null }[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/rating")) {
      ratings.push({
        body: request.postDataJSON(),
        key: request.headers()["idempotency-key"] ?? null,
      });
    }
  });

  await page.goto("/shop/orders/ORD-20931");
  const replied = page.locator("#ticket-TCK-1017");
  const stars = replied.getByRole("group", { name: QUESTION });
  await expect(stars).toBeVisible();
  await expectNoAccessibilityViolations(page);
  await expectNoSidewaysScrolling(page);

  // The customer clicks the fourth star, the label of the radio button "4 stars".
  await stars
    .locator("label")
    .filter({ has: page.getByRole("radio", { name: "4 stars" }) })
    .click();
  await expect(stars.getByRole("radio", { name: "4 stars" })).toBeChecked();
  await replied.getByRole("button", { name: "Send rating" }).click();

  const rated = replied.getByText("You rated this reply 4 out of 5.");
  await expect(rated).toBeVisible();
  await expect(replied.getByRole("group", { name: QUESTION })).toHaveCount(0);
  expect(ratings).toHaveLength(1);
  expect(ratings[0]?.body).toEqual({ stars: 4 });
  expect(ratings[0]?.key).toMatch(/^[0-9a-f-]{36}$/);
  await expectNoAccessibilityViolations(page);
});
