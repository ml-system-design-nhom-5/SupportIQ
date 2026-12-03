/**
 * The persistent shopping cart, simulated checkout, and eligible processing order cancellation
 * flow against the Prism mock, verifying accessibility and responsive layout from 360 px.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { expect, test } from "@playwright/test";

import { preferOutcome } from "./support/mock-outcomes.ts";
import {
  expectNoAccessibilityViolations,
  expectNoSidewaysScrolling,
} from "./support/page-checks.ts";
import { createSessionCookie } from "./support/sign-in.ts";

const createdOrderFixture: unknown = JSON.parse(
  readFileSync(resolve("../contracts/examples/createShopOrder/created.json"), "utf8"),
);

test("customer adds a product, adjusts cart quantity, places a demo order, and cancels it", async ({
  page,
}) => {
  await preferOutcome(page, { method: "GET", path: "/v1/shop/products" }, "example=first-page");
  const chooseCart = await preferOutcome(
    page,
    { method: "GET", path: "/v1/shop/cart" },
    "example=empty",
  );
  await createSessionCookie(page);

  await page.goto("/shop");
  await expect(page.getByRole("img", { name: "Desk lamp" })).toBeVisible();

  const [addRequest] = await Promise.all([
    page.waitForRequest(
      (req) => req.method() === "PUT" && req.url().includes("/v1/shop/cart/items/PRD-1001"),
    ),
    page.getByRole("button", { name: "Add to cart: Desk lamp" }).click(),
  ]);
  expect(addRequest.postDataJSON()).toEqual({ quantity: 1 });

  chooseCart("example=with-items");
  await page.getByRole("link", { name: /^Cart/ }).click();
  await expect(page).toHaveURL(/\/shop\/cart$/);
  await expect(
    page.getByRole("link", { name: "Premium Silk Cotton Bed Sheet Set" }),
  ).toBeVisible();
  await expect(page.getByText("₫1,700,000")).toBeVisible();
  await expect(
    page.getByText("Simulated demo order — no real payment or delivery occurs."),
  ).toBeVisible();
  await expectNoAccessibilityViolations(page);
  await expectNoSidewaysScrolling(page);

  const [incrementRequest] = await Promise.all([
    page.waitForRequest(
      (req) =>
        req.method() === "PUT" && req.url().includes("/v1/shop/cart/items/prod-silk-bed-sheet"),
    ),
    page.getByRole("button", { name: "Increase quantity of Premium Silk Cotton Bed Sheet Set" }).click(),
  ]);
  expect(incrementRequest.postDataJSON()).toEqual({ quantity: 3 });

  const orderValue =
    typeof createdOrderFixture === "object" &&
    createdOrderFixture !== null &&
    "value" in createdOrderFixture
      ? createdOrderFixture.value
      : {};
  await page.route("**/v1/shop/orders/ORD-1101", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(orderValue),
      });
      return;
    }
    await route.fallback();
  });

  chooseCart("example=empty");
  const [placeOrderRequest] = await Promise.all([
    page.waitForRequest((req) => req.method() === "POST" && req.url().endsWith("/v1/shop/orders")),
    page.getByRole("button", { name: "Place demo order" }).click(),
  ]);
  expect(placeOrderRequest.postDataJSON()).toEqual({ payment_method: "COD (Cash on Delivery)" });
  expect(placeOrderRequest.headers()["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);

  await expect(page).toHaveURL(/\/shop\/orders\/ORD-1101$/);
  await expect(page.getByRole("button", { name: "Cancel demo order" })).toBeVisible();
  await expectNoAccessibilityViolations(page);
  await expectNoSidewaysScrolling(page);

  await page.getByRole("button", { name: "Cancel demo order" }).click();
  const dialog = page.getByRole("alertdialog", { name: /Cancel order ORD-1101\?/ });
  const [cancelRequest] = await Promise.all([
    page.waitForRequest(
      (req) =>
        req.method() === "POST" && req.url().endsWith("/v1/shop/orders/ORD-1101/cancellations"),
    ),
    dialog.getByRole("button", { name: "Cancel order" }).click(),
  ]);
  expect(cancelRequest.headers()["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);
  await expect(page.getByRole("region", { name: "Order details" })).toContainText("Cancelled");
  await expect(page.getByRole("button", { name: "Cancel demo order" })).toBeHidden();
  await expectNoAccessibilityViolations(page);
});
