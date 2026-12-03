import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  getCurrentSessionRoute,
  getShopCartRoute,
  getShopProductRoute,
  upsertShopCartItemRoute,
} from "@/test/backend-routes";
import { createFakeBackend, exampleAnswer, type FakeAnswer } from "@/test/fake-backend";
import { renderApp } from "@/test/render-app";

/**
 * Open a product page as a customer.
 *
 * @param answer - What `getShopProduct` answers.
 * @returns The rendered app.
 */
function openProduct(answer: FakeAnswer) {
  const backend = createFakeBackend();
  backend.answer(getCurrentSessionRoute, exampleAnswer(200, "getCurrentSession", "customer"));
  backend.answer(getShopCartRoute, exampleAnswer(200, "getShopCart", "empty"));
  backend.answer(getShopProductRoute, answer);
  return renderApp({ path: "/shop/products/PRD-1002", backend });
}

describe("ProductPage", () => {
  it("shows the product's image and details under the path back to Products", async () => {
    const { backend } = openProduct(exampleAnswer(200, "getShopProduct", "found"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Wireless headphones" }),
    ).toBeVisible();
    expect(screen.getByRole("img", { name: "Wireless headphones" })).toHaveAttribute(
      "src",
      "/images/products/sony-earbuds.svg",
    );
    expect(screen.getByText("Audio")).toBeVisible();
    expect(screen.getByText("$89.00")).toBeVisible();
    const breadcrumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(breadcrumb).getByRole("link", { name: "Products" })).toHaveAttribute(
      "href",
      "/shop",
    );
    expect(backend.requestsTo(getShopProductRoute)[0]?.path).toBe("/v1/shop/products/PRD-1002");
  });

  it("lets the customer choose a quantity and add the product to the cart", async () => {
    const { backend, user } = openProduct(exampleAnswer(200, "getShopProduct", "found"));
    backend.answer(
      upsertShopCartItemRoute,
      exampleAnswer(200, "upsertShopCartItem", "updated"),
    );
    await screen.findByRole("heading", { level: 1, name: "Wireless headphones" });

    await user.click(
      screen.getByRole("button", { name: "Increase quantity of Wireless headphones" }),
    );
    await user.click(screen.getByRole("button", { name: "Add to cart" }));

    expect(await screen.findByRole("link", { name: "Cart (2)" })).toBeVisible();
    const [request] = backend.requestsTo(upsertShopCartItemRoute);
    expect(request?.path).toBe("/v1/shop/cart/items/PRD-1002");
    expect(request?.body).toEqual({ quantity: 2 });
  });

  it("shows skeletons while the product loads", async () => {
    openProduct({ kind: "no_answer" });

    expect(await screen.findByText("Loading the product…")).toBeInTheDocument();
  });

  it("shows the not-found state with Back to Products (404)", async () => {
    openProduct(exampleAnswer(404, "problems", "not-found"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "This product was not found" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Back to Products" })).toHaveAttribute("href", "/shop");
  });

  it("shows the permission-denied state for another role (403)", async () => {
    openProduct(exampleAnswer(403, "problems", "forbidden-role"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "The shop is for customer accounts" }),
    ).toBeVisible();
  });

  it("shows the error state for an ingress failure", async () => {
    openProduct({ kind: "ingress", status: 502 });

    expect(
      await screen.findByRole("heading", { level: 1, name: "This product could not be loaded" }),
    ).toBeVisible();
    expect(
      screen.getByText("The service is not available right now. Try again in a moment."),
    ).toBeVisible();
  });
});
