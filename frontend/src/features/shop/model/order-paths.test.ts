import { describe, expect, it } from "vitest";

import { buildOrderPath } from "@/features/shop/model/order-paths";

describe("order paths", () => {
  it("encodes an opaque order ID and the fragment of a ticket (CON-15)", () => {
    expect(buildOrderPath("ORD 1")).toBe("/shop/orders/ORD%201");
    expect(buildOrderPath("ORD-20931", "ticket-TCK-1042")).toBe(
      "/shop/orders/ORD-20931#ticket-TCK-1042",
    );
  });
});
