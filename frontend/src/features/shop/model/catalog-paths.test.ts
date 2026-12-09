import { describe, expect, it } from "vitest";

import { buildProductPath, isCatalogPath } from "@/features/shop/model/catalog-paths";
import { buildShopTitle } from "@/features/shop/model/shop-title";

describe("catalog paths", () => {
  it("encodes an opaque product ID (CON-15)", () => {
    expect(buildProductPath("PRD 1/2")).toBe("/shop/products/PRD%201%2F2");
  });

  it.each([
    ["/shop", true],
    ["/shop/products/PRD-1001", true],
    ["/shop/orders", false],
    ["/shop/orders/ORD-20990", false],
    ["/shop/support", false],
  ])("tells whether %s belongs to the catalog", (pathname, isCatalog) => {
    expect(isCatalogPath(pathname)).toBe(isCatalog);
  });
});

describe("buildShopTitle", () => {
  it("names the page and the shop", () => {
    expect(buildShopTitle("My orders")).toBe("My orders · Demo Shop");
  });
});
