import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  createShopOrderRoute,
  deleteShopCartItemRoute,
  getCurrentSessionRoute,
  getShopCartRoute,
  getShopOrderRoute,
  listShopTicketsRoute,
  upsertShopCartItemRoute,
} from "@/test/backend-routes";
import { createFakeBackend, exampleAnswer, type FakeAnswer } from "@/test/fake-backend";
import { renderApp } from "@/test/render-app";

/**
 * Open `/shop/cart` as a signed-in customer with the given cart query answers.
 *
 * @param cartAnswers - Answers returned by `getShopCart`.
 * @returns Rendered test helpers.
 */
function openCart(...cartAnswers: FakeAnswer[]) {
  const backend = createFakeBackend();
  backend.answer(getCurrentSessionRoute, exampleAnswer(200, "getCurrentSession", "customer"));
  backend.answer(getShopCartRoute, ...cartAnswers);
  return renderApp({ path: "/shop/cart", backend });
}

describe("CartPage", () => {
  it("shows a loading indicator until the cart arrives (UI-24)", async () => {
    openCart({ kind: "no_answer" });

    expect(await screen.findByText("Loading your cart…")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Shopping cart" })).toBeVisible();
  });

  it("shows the empty cart call-to-action back to Products", async () => {
    openCart(exampleAnswer(200, "getShopCart", "empty"));

    expect(
      await screen.findByRole("heading", { level: 2, name: "Your cart is empty." }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Browse products" })).toHaveAttribute("href", "/shop");
  });

  it("shows persistent items, updates item quantity via PUT, and removes items via DELETE", async () => {
    const { backend, user } = openCart(exampleAnswer(200, "getShopCart", "with-items"));
    backend.answer(upsertShopCartItemRoute, exampleAnswer(200, "upsertShopCartItem", "updated"));
    backend.answer(deleteShopCartItemRoute, exampleAnswer(200, "deleteShopCartItem", "updated"));

    const list = await screen.findByRole("list", { name: "Cart items" });
    expect(within(list).getByRole("link", { name: "Premium Silk Cotton Bed Sheet Set" })).toHaveAttribute(
      "href",
      "/shop/products/prod-silk-bed-sheet",
    );
    expect(screen.getByText("₫1,700,000")).toBeVisible();

    await user.click(
      screen.getByRole("button", { name: "Decrease quantity of Premium Silk Cotton Bed Sheet Set" }),
    );
    expect(backend.requestsTo(upsertShopCartItemRoute)[0]).toMatchObject({
      path: "/v1/shop/cart/items/prod-silk-bed-sheet",
      body: { quantity: 1 },
    });

    await user.click(
      screen.getByRole("button", { name: "Remove Premium Silk Cotton Bed Sheet Set" }),
    );
    expect(
      await screen.findByRole("heading", { level: 2, name: "Your cart is empty." }),
    ).toBeVisible();
    expect(backend.requestsTo(deleteShopCartItemRoute)[0]?.path).toBe(
      "/v1/shop/cart/items/prod-silk-bed-sheet",
    );
  });

  it("places a simulated demo order with selected payment method and navigates to the new order", async () => {
    const { backend, router, user } = openCart(
      exampleAnswer(200, "getShopCart", "with-items"),
      exampleAnswer(200, "getShopCart", "empty"),
    );
    backend.answer(createShopOrderRoute, exampleAnswer(201, "createShopOrder", "created"));
    backend.answer(getShopOrderRoute, exampleAnswer(201, "createShopOrder", "created"));
    backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "empty"));

    await screen.findByRole("list", { name: "Cart items" });
    expect(
      screen.getByText("Simulated demo order — no real payment or delivery occurs."),
    ).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Payment method: COD (Cash on Delivery)" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "MoMo E-Wallet" }));
    await user.click(screen.getByRole("button", { name: "Place demo order" }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/shop/orders/ORD-1101");
    });
    const [orderRequest] = backend.requestsTo(createShopOrderRoute);
    expect(orderRequest?.body).toEqual({ payment_method: "MoMo E-Wallet" });
    expect(orderRequest?.headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("reuses the same Idempotency-Key across a failed order retry, and resets when payment method changes", async () => {
    const { backend, router, user } = openCart(
      exampleAnswer(200, "getShopCart", "with-items"),
      exampleAnswer(200, "getShopCart", "empty"),
    );
    backend.answer(
      createShopOrderRoute,
      exampleAnswer(503, "problems", "not-ready"),
      exampleAnswer(503, "problems", "not-ready"),
      exampleAnswer(201, "createShopOrder", "created"),
    );
    backend.answer(getShopOrderRoute, exampleAnswer(201, "createShopOrder", "created"));
    backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "empty"));
    await screen.findByRole("list", { name: "Cart items" });

    await user.click(screen.getByRole("button", { name: "Place demo order" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your demo order could not be placed.",
    );

    await user.click(screen.getByRole("button", { name: "Place demo order" }));
    await waitFor(() => {
      expect(backend.requestsTo(createShopOrderRoute)).toHaveLength(2);
    });

    await user.click(screen.getByRole("button", { name: "Payment method: COD (Cash on Delivery)" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "MoMo E-Wallet" }));
    await user.click(screen.getByRole("button", { name: "Place demo order" }));

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/shop/orders/ORD-1101");
    });
    const [firstTry, secondTry, thirdTry] = backend.requestsTo(createShopOrderRoute);
    expect(firstTry?.headers.get("Idempotency-Key")).toBe(
      secondTry?.headers.get("Idempotency-Key"),
    );
    expect(thirdTry?.headers.get("Idempotency-Key")).not.toBe(
      secondTry?.headers.get("Idempotency-Key"),
    );
    expect(thirdTry?.body).toEqual({ payment_method: "MoMo E-Wallet" });
  });

  it("shows permission-denied and load-error states with Try again", async () => {
    const { user } = openCart(
      exampleAnswer(503, "problems", "not-ready"),
      exampleAnswer(200, "getShopCart", "empty"),
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "Your cart could not be loaded" }),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("heading", { level: 2, name: "Your cart is empty." }),
    ).toBeVisible();
  });

  it("shows the shop permission state for non-customer roles (403)", async () => {
    openCart(exampleAnswer(403, "problems", "forbidden-role"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "The shop is for customer accounts" }),
    ).toBeVisible();
  });
});
