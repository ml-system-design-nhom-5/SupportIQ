/**
 * The customer general-question flow on Support against the Prism mock (ADR-0041): open Support,
 * ask a question without attaching an order, view the question at `/shop/support/{ticket_id}`,
 * recover safely from a lost connection with `Idempotency-Key`, and verify 360 px mobile layout.
 */
import { expect, type Request, test } from "@playwright/test";

import { loseConnection, preferOutcome } from "./support/mock-outcomes.ts";
import {
  expectNoAccessibilityViolations,
  expectNoSidewaysScrolling,
} from "./support/page-checks.ts";
import { createSessionCookie } from "./support/sign-in.ts";

const listTicketsRequest = { method: "GET", path: "/v1/shop/tickets" } as const;
const createTicketRequest = { method: "POST", path: "/v1/shop/tickets" } as const;
const getTicketRequest = { method: "GET", path: "/v1/shop/tickets/*" } as const;
const QUESTION = "What is your return window for unopened electronics?";

test("customer asks a general question on Support and opens it without an order", async ({
  page,
}) => {
  await preferOutcome(page, listTicketsRequest, "example=mixed-page");
  await preferOutcome(page, createTicketRequest, "example=general-created");
  await preferOutcome(page, getTicketRequest, "example=general-received");
  await createSessionCookie(page);

  await page.goto("/shop/support");
  await expect(page.getByRole("heading", { level: 1, name: "Support" })).toBeVisible();
  await expect(page.getByRole("link", { name: /TCK-1045 · General question/ })).toBeVisible();
  await expectNoAccessibilityViolations(page);
  await expectNoSidewaysScrolling(page);

  await page.getByRole("button", { name: "Ask a question" }).click();
  const dialog = page.getByRole("dialog", { name: "Ask a question" });
  await expect(dialog).toBeVisible();
  await expectNoAccessibilityViolations(page);
  await dialog.getByRole("textbox", { name: "Your question" }).fill(QUESTION);

  const [request] = await Promise.all([
    page.waitForRequest((sent) => sent.method() === "POST"),
    dialog.getByRole("button", { name: "Send question" }).click(),
  ]);

  expect(request.postDataJSON()).toEqual({ message: QUESTION });
  expect(request.headers()["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);
  await expect(page.getByRole("status")).toContainText("Message sent.");
  await expectNoAccessibilityViolations(page);

  await page.getByRole("link", { name: "View question" }).click();
  await expect(page).toHaveURL(/\/shop\/support\/TCK-1045$/);
  await expect(page.getByRole("heading", { level: 1, name: "General question" })).toBeVisible();
  await expect(page.getByText(QUESTION)).toBeVisible();
  await expectNoAccessibilityViolations(page);
});

test("Ask a question keeps text and reuses Idempotency-Key after a lost connection at 360 px", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await preferOutcome(page, listTicketsRequest, "example=empty");
  await preferOutcome(page, createTicketRequest, "example=general-created");
  await createSessionCookie(page);

  await page.goto("/shop/support");
  await expect(page.getByRole("button", { name: "Ask a question" })).toBeVisible();
  await expectNoSidewaysScrolling(page);
  await page.getByRole("button", { name: "Ask a question" }).click();
  const dialog = page.getByRole("dialog", { name: "Ask a question" });
  const textbox = dialog.getByRole("textbox", { name: "Your question" });
  await textbox.fill(QUESTION);
  const restoreConnection = await loseConnection(page, createTicketRequest);
  const sendQuestion = dialog.getByRole("button", { name: "Send question" });
  const isSend = (request: Request) => request.method() === "POST";

  const [lostRequest] = await Promise.all([page.waitForRequest(isSend), sendQuestion.click()]);

  await expect(dialog.getByRole("alert")).toContainText("Your message may have arrived.");
  await expect(textbox).toHaveValue(QUESTION);
  await expectNoSidewaysScrolling(page);

  await restoreConnection();
  const [retriedRequest] = await Promise.all([page.waitForRequest(isSend), sendQuestion.click()]);

  expect(retriedRequest.headers()["idempotency-key"]).toBe(
    lostRequest.headers()["idempotency-key"],
  );
  await expect(dialog).toBeHidden();
});
