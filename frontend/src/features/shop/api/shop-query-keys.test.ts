import { describe, expect, it } from "vitest";

import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";

describe("shopQueryKeys", () => {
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
