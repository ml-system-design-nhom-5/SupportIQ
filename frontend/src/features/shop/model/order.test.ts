import { describe, expect, it } from "vitest";

import { summarizeOrderLines, toOrder, toOrderPage } from "@/features/shop/model/order";
import { readOperationExample } from "@/test/contract-examples";

describe("toOrder", () => {
  it("maps an order with a refund, keeping money in minor units", () => {
    const order = toOrder(readOperationExample("getShopOrder", 200, "refund-under-review"));

    expect(order).toEqual({
      orderId: "ORD-20931",
      status: "delivered",
      placedAt: "2026-10-02T19:30:00Z",
      total: { amountMinor: 8900, currency: "USD" },
      lines: [{ productId: "PRD-1002", productName: "Wireless headphones", quantity: 1 }],
      shipment: { status: "delivered", deliveredAt: "2026-10-06T12:05:00Z" },
      refund: {
        status: "under_review",
        requestedAt: "2026-10-14T09:20:00Z",
      },
    });
  });

  it("maps an order without a refund and with a delivery estimate", () => {
    const order = toOrder(readOperationExample("getShopOrder", 200, "in-transit"));

    expect(order).not.toHaveProperty("refund");
    expect(order.shipment).toEqual({
      status: "in_transit",
      estimatedDeliveryAt: "2026-11-07T17:00:00Z",
    });
    expect(order.lines).toHaveLength(2);
  });

  it("maps a shipment without any date", () => {
    const page = toOrderPage(readOperationExample("listShopOrders", 200, "last-page"));

    expect(page.orders[1]?.shipment).toEqual({ status: "not_shipped" });
  });

  it("maps enriched simulated payment, carrier, and cancellation fields", () => {
    const created = toOrder(readOperationExample("createShopOrder", 201, "created"));
    expect(created).toMatchObject({
      orderId: "ORD-1101",
      status: "processing",
      paymentMethod: "COD (Cash on Delivery)",
      paymentStatus: "pending_cod",
      canCancel: true,
      cancelNote: "Can cancel directly on the Demo Shop",
      shipment: {
        status: "not_shipped",
        carrier: "GHN Express",
        estimatedDeliveryNote: "Estimated dispatch within 1-2 business days",
      },
    });
    expect(created.lines[0]).toEqual({
      productId: "prod-silk-bed-sheet",
      productName: "Premium Silk Cotton Bed Sheet Set",
      quantity: 2,
      imagePath: "/images/products/silk-bed-sheet.svg",
      unitPrice: { amountMinor: 690000, currency: "VND" },
    });

    const cancelled = toOrder(readOperationExample("cancelShopOrder", 201, "cancelled"));
    expect(cancelled.status).toBe("cancelled");
    expect(cancelled.canCancel).toBe(false);
  });

  it("maps timeline events, refund payout details, and omits empty timelines", () => {
    const base = readOperationExample("createShopOrder", 201, "created");
    const withTimeline = toOrder({
      ...base,
      shipment: {
        ...base.shipment,
        tracking_code: "GHN-7788",
        timeline_events: [
          { occurred_at: "2026-12-02T14:35:00Z", status_text: "Order picked up" },
        ],
      },
      refund: {
        refund_status: "processing",
        refund_amount: { amount_minor: 690000, currency: "VND" },
        refund_requested_at: "2026-12-02T15:00:00Z",
        destination: "MoMo E-Wallet",
        expected_refund_time_note: "1-2 business days",
      },
    });
    expect(withTimeline.shipment.timelineEvents).toEqual([
      { occurredAt: "2026-12-02T14:35:00Z", statusText: "Order picked up" },
    ]);
    expect(withTimeline.refund).toEqual({
      status: "processing",
      requestedAt: "2026-12-02T15:00:00Z",
      destination: "MoMo E-Wallet",
      expectedRefundTimeNote: "1-2 business days",
    });

    const emptyTimeline = toOrder({
      ...base,
      shipment: { ...base.shipment, timeline_events: [] },
    });
    expect(emptyTimeline.shipment.timelineEvents).toBeUndefined();
  });
});

describe("toOrderPage", () => {
  it("keeps the cursor of the next page", () => {
    const page = toOrderPage(readOperationExample("listShopOrders", 200, "first-page"));

    expect(page.orders.map((order) => order.orderId)).toEqual(["ORD-20990", "ORD-20955"]);
    expect(page.nextCursor).toBe("eyJvIjoyfQ");
  });

  it("has no cursor on the last page and maps an empty list", () => {
    expect(
      toOrderPage(readOperationExample("listShopOrders", 200, "last-page")),
    ).not.toHaveProperty("nextCursor");
    expect(toOrderPage(readOperationExample("listShopOrders", 200, "empty"))).toEqual({
      orders: [],
    });
  });
});

describe("summarizeOrderLines", () => {
  it("names one product without its quantity", () => {
    expect(
      summarizeOrderLines([{ productId: "PRD-1", productName: "Desk lamp", quantity: 1 }]),
    ).toBe("Desk lamp");
  });

  it("adds the quantity of a line with more than one unit, like the mockup", () => {
    expect(
      summarizeOrderLines([
        { productId: "PRD-1", productName: "Desk lamp", quantity: 1 },
        { productId: "PRD-3", productName: "Notebook set", quantity: 2 },
      ]),
    ).toBe("Desk lamp, Notebook set × 2");
  });

  it("formats a large quantity with the shared formatter", () => {
    expect(summarizeOrderLines([{ productId: "PRD-1", productName: "Bolt", quantity: 1200 }])).toBe(
      "Bolt × 1,200",
    );
  });
});
