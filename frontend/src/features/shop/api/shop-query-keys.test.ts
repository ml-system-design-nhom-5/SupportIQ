import { describe, expect, it } from "vitest";

import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";

describe("shopQueryKeys", () => {
  it("builds every key of the catalog under the feature's root key (TS-19)", () => {
    expect(shopQueryKeys.products()).toEqual(["shop", "products"]);
    expect(shopQueryKeys.product("PRD-1002")).toEqual(["shop", "product", "PRD-1002"]);
  });

  it("builds every key of the orders under the feature's root key (TS-19)", () => {
    expect(shopQueryKeys.orders()).toEqual(["shop", "orders"]);
    expect(shopQueryKeys.order("ORD-1")).toEqual(["shop", "order", "ORD-1"]);
  });

  it("puts both ticket lists under one prefix, so one invalidation reloads both (TS-19)", () => {
    expect(shopQueryKeys.allTickets()).toEqual(["shop", "tickets", { orderId: null }]);
    expect(shopQueryKeys.ticketsOfOrder("ORD-1")).toEqual([
      "shop",
      "tickets",
      { orderId: "ORD-1" },
    ]);
    expect(shopQueryKeys.ticketLists()).toEqual(["shop", "tickets"]);
  });
});
