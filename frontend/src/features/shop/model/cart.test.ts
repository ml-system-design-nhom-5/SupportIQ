import { describe, expect, it } from "vitest";

import { toCart } from "@/features/shop/model/cart";
import { readOperationExample } from "@/test/contract-examples";

describe("toCart", () => {
  it("maps an empty cart with VND zero subtotal", () => {
    const cart = toCart(readOperationExample("getShopCart", 200, "empty"));

    expect(cart).toEqual({
      items: [],
      itemCount: 0,
      subtotal: { amountMinor: 0, currency: "VND" },
    });
  });

  it("maps persistent cart items, unit prices, and line totals", () => {
    const cart = toCart(readOperationExample("getShopCart", 200, "with-items"));

    expect(cart.itemCount).toBe(3);
    expect(cart.subtotal).toEqual({ amountMinor: 1700000, currency: "VND" });
    expect(cart.items).toHaveLength(2);
    expect(cart.items[0]).toEqual({
      productId: "prod-silk-bed-sheet",
      name: "Premium Silk Cotton Bed Sheet Set",
      imagePath: "/images/products/silk-bed-sheet.svg",
      unitPrice: { amountMinor: 690000, currency: "VND" },
      quantity: 2,
      lineTotal: { amountMinor: 1380000, currency: "VND" },
    });
  });
});
