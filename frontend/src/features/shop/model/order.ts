/**
 * The view models of the customer's orders and their mappings from the contract (TS-09). The
 * statuses are mapped by the shared mappings of backend-requests, so a value that this version does
 * not know becomes `unknown`, which has a neutral presentation (CON-22, TS-15).
 */
import type {
  Money,
  OrderStatusName,
  PaymentStatusName,
  RefundStatusName,
  ShipmentStatusName,
} from "@/design-system";
import { formatCount } from "@/design-system";
import {
  optionalField,
  requireMembers,
  toMoney,
  toOrderStatus,
  toPaymentStatus,
  toRefundStatus,
  toShipmentStatus,
} from "@/features/backend-requests";
import type {
  ShipmentTimelineEventContract,
  ShopOrderContract,
  ShopOrderPageContract,
} from "@/features/shop/api/contract-types";

/** One line of an order. */
export type OrderLine = {
  readonly productId: string;
  readonly productName: string;
  readonly quantity: number;
  readonly imagePath?: string;
  readonly unitPrice?: Money;
};

/** One historical carrier tracking step of a shipment. */
export type ShipmentTimelineStep = {
  readonly occurredAt: string;
  readonly statusText: string;
};

/** The shipment of an order. */
export type Shipment = {
  readonly status: ShipmentStatusName;
  /** When the carrier expects to deliver; absent when there is no estimate. */
  readonly estimatedDeliveryAt?: string;
  /** When the carrier delivered; present when the parcel was delivered. */
  readonly deliveredAt?: string;
  readonly carrier?: string;
  readonly trackingCode?: string;
  readonly estimatedDeliveryNote?: string;
  readonly timelineEvents?: readonly ShipmentTimelineStep[];
};

/** The refund of an order. */
export type Refund = {
  readonly status: Exclude<RefundStatusName, "none">;
  readonly requestedAt: string;
  readonly destination?: string;
  readonly expectedRefundTimeNote?: string;
};

/** One of the customer's orders. All of it is Confidential and is never logged. */
export type Order = {
  readonly orderId: string;
  readonly status: OrderStatusName;
  readonly placedAt: string;
  readonly total: Money;
  readonly lines: readonly OrderLine[];
  readonly shipment: Shipment;
  /** Absent when no refund was requested for the order. */
  readonly refund?: Refund;
  readonly paymentMethod?: string;
  readonly paymentStatus?: PaymentStatusName;
  readonly paymentTransactionId?: string;
  readonly paymentReconciliationNote?: string;
  readonly canCancel?: boolean;
  readonly cancelNote?: string;
  readonly isEligibleForReturn?: boolean;
  readonly returnDeadlineNote?: string;
  readonly isWarrantyActive?: boolean;
  readonly warrantyExpiryDate?: string;
};

/** One page of the customer's orders (CON-14). */
export type OrderPage = {
  readonly orders: readonly Order[];
  readonly nextCursor?: string;
};

/**
 * Map a contract order.
 *
 * @param order - A `ShopOrderView`.
 * @returns The view model.
 */
export function toOrder(order: ShopOrderContract): Order {
  requireMembers(order, [
    "order_id",
    "order_status",
    "placed_at",
    "order_total",
    "lines",
    "shipment",
  ]);
  return {
    orderId: order.order_id,
    status: toOrderStatus(order.order_status),
    placedAt: order.placed_at,
    total: toMoney(order.order_total),
    lines: order.lines.map(toOrderLine),
    shipment: toShipment(order.shipment),
    ...toOptionalRefund(order.refund),
    ...toOrderPaymentAndPolicy(order),
  };
}

/**
 * Map a page of `listShopOrders`.
 *
 * @param page - A `ShopOrderPage`.
 * @returns The orders and the cursor of the next page.
 */
export function toOrderPage(page: ShopOrderPageContract): OrderPage {
  const orders = page.items.map(toOrder);
  return page.next_cursor === undefined ? { orders } : { orders, nextCursor: page.next_cursor };
}

/**
 * Name the products of an order in one line, as My orders shows them.
 *
 * @param lines - The lines of the order.
 * @returns For example "Desk lamp, Notebook set × 2".
 */
export function summarizeOrderLines(lines: readonly OrderLine[]): string {
  return lines
    .map((line) =>
      line.quantity > 1 ? `${line.productName} × ${formatCount(line.quantity)}` : line.productName,
    )
    .join(", ");
}

/**
 * Map the shipment of an order.
 *
 * @param shipment - The `shipment` of a `ShopOrderView`.
 * @returns The view model, with only the dates that `backend` sent.
 */
function toShipment(shipment: ShopOrderContract["shipment"]): Shipment {
  requireMembers(shipment, ["shipment_status"]);
  const events = toOptionalTimelineEvents(shipment.timeline_events);
  return {
    status: toShipmentStatus(shipment.shipment_status),
    ...optionalField("estimatedDeliveryAt", shipment.estimated_delivery_at),
    ...optionalField("deliveredAt", shipment.delivered_at),
    ...optionalField("carrier", shipment.carrier),
    ...optionalField("trackingCode", shipment.tracking_code),
    ...optionalField("estimatedDeliveryNote", shipment.estimated_delivery_note),
    ...(events === undefined ? {} : { timelineEvents: events }),
  };
}

/**
 * Map a line of a contract order.
 *
 * @param line - An item of `lines` of a `ShopOrderView`.
 * @returns The view model.
 */
function toOrderLine(line: ShopOrderContract["lines"][number]): OrderLine {
  requireMembers(line, ["product_id", "product_name", "quantity"]);
  return {
    productId: line.product_id,
    productName: line.product_name,
    quantity: line.quantity,
    ...optionalField("imagePath", line.image_path),
    ...(line.unit_price === undefined ? {} : { unitPrice: toMoney(line.unit_price) }),
  };
}

function toOptionalRefund(refund: ShopOrderContract["refund"]): { readonly refund?: Refund } {
  if (refund === undefined) {
    return {};
  }
  requireMembers(refund, ["refund_status", "refund_requested_at"]);
  return {
    refund: {
      status: toRefundStatus(refund.refund_status),
      requestedAt: refund.refund_requested_at,
      ...optionalField("destination", refund.destination),
      ...optionalField("expectedRefundTimeNote", refund.expected_refund_time_note),
    },
  };
}

function toOptionalTimelineEvents(
  events: readonly ShipmentTimelineEventContract[] | undefined,
): readonly ShipmentTimelineStep[] | undefined {
  if (events === undefined || events.length === 0) {
    return undefined;
  }
  return events.map((event) => {
    requireMembers(event, ["occurred_at", "status_text"]);
    return { occurredAt: event.occurred_at, statusText: event.status_text };
  });
}

function toOrderPaymentAndPolicy(
  order: ShopOrderContract,
): Pick<
  Order,
  | "paymentMethod"
  | "paymentStatus"
  | "paymentTransactionId"
  | "paymentReconciliationNote"
  | "canCancel"
  | "cancelNote"
  | "isEligibleForReturn"
  | "returnDeadlineNote"
  | "isWarrantyActive"
  | "warrantyExpiryDate"
> {
  return {
    ...optionalField("paymentMethod", order.payment_method),
    ...(order.payment_status === undefined
      ? {}
      : { paymentStatus: toPaymentStatus(order.payment_status) }),
    ...optionalField("paymentTransactionId", order.payment_transaction_id),
    ...optionalField("paymentReconciliationNote", order.payment_reconciliation_note),
    ...optionalField("canCancel", order.can_cancel),
    ...optionalField("cancelNote", order.cancel_note),
    ...optionalField("isEligibleForReturn", order.is_eligible_for_return),
    ...optionalField("returnDeadlineNote", order.return_deadline_note),
    ...optionalField("isWarrantyActive", order.is_warranty_active),
    ...optionalField("warrantyExpiryDate", order.warranty_expiry_date),
  };
}
