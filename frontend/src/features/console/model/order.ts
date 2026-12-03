/**
 * The order of a ticket and the customer's other orders (console UI design, Order chip), mapped
 * from `ConsoleOrderView` and `ConsoleOtherOrderView` (TS-09), and the facts that the order
 * popover lists. Order data comes from the order records, not from the AI. All of it is
 * Confidential: shown, never logged.
 */
import type {
  Money,
  OrderStatusName,
  PaymentStatusName,
  RefundStatusName,
  ShipmentStatusName,
} from "@/design-system";
import {
  formatCount,
  formatDate,
  formatMoney,
  presentationByOrderStatus,
  presentationByPaymentStatus,
  presentationByRefundStatus,
  presentationByShipmentStatus,
} from "@/design-system";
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
  ConsoleOrderContract,
  ConsoleOtherOrderContract,
  OrderLineContract,
} from "@/features/console/api/contract-types";

/** One line of an order. */
export type OrderLine = {
  readonly productName: string;
  readonly quantity: number;
};

/** An order: the ticket's own order, or another order of the same customer. */
export type Order = {
  readonly orderId: string;
  readonly status: OrderStatusName;
  readonly placedAt: string;
  readonly total: Money;
  readonly lines: readonly OrderLine[];
  /** Absent when the order has no shipment. */
  readonly shipmentStatus?: ShipmentStatusName;
  /** Absent when no refund was requested. */
  readonly refundStatus?: Exclude<RefundStatusName, "none">;
  /** When the carrier expects to deliver; only the ticket's order carries it. */
  readonly estimatedDeliveryAt?: string;
  /** When the carrier delivered; only the ticket's order carries it. */
  readonly deliveredAt?: string;
  /** When the refund was requested; only the ticket's order carries it. */
  readonly refundRequestedAt?: string;
};

/** The order of the ticket, with the details that only this order shows (SEC-17). */
export type TicketOrder = Order & {
  readonly shippingCost: Money;
  readonly shippingAddress: string;
  readonly carrier?: string;
  readonly trackingCode?: string;
  readonly estimatedDeliveryNote?: string;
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
  readonly refundDestination?: string;
  readonly expectedRefundTimeNote?: string;
};

/** One fact of the order popover, such as "Order: Delivered · Placed 2 Oct 2026". */
type OrderFact = {
  readonly term: string;
  readonly value: string;
  readonly detail?: string;
};

/**
 * Map the order of a ticket.
 *
 * @param order - A `ConsoleOrderView`.
 * @returns The view model.
 */
export function toTicketOrder(order: ConsoleOrderContract): TicketOrder {
  requireMembers(order, ["shipping_cost", "shipping_address"]);
  const shipment = order.shipment;
  const refund = order.refund;
  return {
    ...toOrder({
      ...order,
      ...(shipment === undefined ? {} : { shipment_status: shipment.shipment_status }),
      ...(refund === undefined ? {} : { refund_status: refund.refund_status }),
    }),
    shippingCost: toMoney(order.shipping_cost),
    shippingAddress: order.shipping_address,
    ...mapShipmentDetails(shipment),
    ...mapRefundDetails(refund),
    ...optionalField("paymentMethod", order.payment_method),
    ...mapOptionalPaymentStatus(order.payment_status),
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

function mapShipmentDetails(
  shipment: ConsoleOrderContract["shipment"],
): Pick<
  TicketOrder,
  "estimatedDeliveryAt" | "deliveredAt" | "carrier" | "trackingCode" | "estimatedDeliveryNote"
> {
  if (shipment === undefined) {
    return {};
  }
  return {
    ...optionalField("estimatedDeliveryAt", shipment.estimated_delivery_at),
    ...optionalField("deliveredAt", shipment.delivered_at),
    ...optionalField("carrier", shipment.carrier),
    ...optionalField("trackingCode", shipment.tracking_code),
    ...optionalField("estimatedDeliveryNote", shipment.estimated_delivery_note),
  };
}

function mapRefundDetails(
  refund: ConsoleOrderContract["refund"],
): Pick<TicketOrder, "refundRequestedAt" | "refundDestination" | "expectedRefundTimeNote"> {
  if (refund === undefined) {
    return {};
  }
  return {
    refundRequestedAt: refund.refund_requested_at,
    ...optionalField("refundDestination", refund.destination),
    ...optionalField("expectedRefundTimeNote", refund.expected_refund_time_note),
  };
}

/**
 * Map another order of the customer. It has no shipping address (SEC-17).
 *
 * @param order - A `ConsoleOtherOrderView`.
 * @returns The view model.
 */
export function toOrder(order: ConsoleOtherOrderContract): Order {
  requireMembers(order, ["order_id", "order_status", "placed_at", "order_total", "lines"]);
  return {
    orderId: order.order_id,
    status: toOrderStatus(order.order_status),
    placedAt: order.placed_at,
    total: toMoney(order.order_total),
    lines: order.lines.map(toOrderLine),
    ...(order.shipment_status === undefined
      ? {}
      : { shipmentStatus: toShipmentStatus(order.shipment_status) }),
    ...(order.refund_status === undefined
      ? {}
      : { refundStatus: toRefundStatus(order.refund_status) }),
  };
}

/**
 * Summarize an order on the chip and in the order list, so its statuses stay visible without a
 * click (console UI design, Order chip and placement rule 8). The summary is short enough for the
 * one-line ticket header at 1280 px: the order status, then the shipment status only when its label
 * differs from the order status, then the refund status only when a refund was requested
 * (order-multiple.png, state-ai-unavailable.png).
 *
 * @param order - An order.
 * @returns For example "Delivered · Refund under review", "Shipped · Delayed", or "Placed".
 */
export function summarizeOrder(order: Order): string {
  const orderLabel = presentationByOrderStatus[order.status].label;
  const shipmentLabel =
    order.shipmentStatus === undefined
      ? orderLabel
      : presentationByShipmentStatus[order.shipmentStatus].label;
  return [
    orderLabel,
    ...(shipmentLabel === orderLabel ? [] : [shipmentLabel]),
    ...(order.refundStatus === undefined
      ? []
      : [presentationByRefundStatus[order.refundStatus].label]),
  ].join(" · ");
}

/**
 * List the facts of an order for the preview of another order of the customer.
 *
 * @param order - An order.
 * @returns The status, the shipment, the refund, the total, and the items.
 */
export function buildOrderFacts(order: Order): readonly OrderFact[] {
  return [
    {
      term: "Order",
      value: presentationByOrderStatus[order.status].label,
      detail: `Placed ${formatDate(order.placedAt)}`,
    },
    buildShipmentFact(order),
    buildRefundFact(order),
    { term: "Total", value: formatMoney(order.total), detail: describeItemCount(order.lines) },
    { term: "Items", value: describeLines(order.lines) },
  ];
}

/**
 * List the facts of the ticket's order for its popover.
 *
 * @param order - The ticket's order.
 * @returns The facts of {@link buildOrderFacts}, the shipping cost, and the shipping address.
 */
export function buildTicketOrderFacts(order: TicketOrder): readonly OrderFact[] {
  return [
    ...buildOrderFacts(order),
    { term: "Shipping", value: formatMoney(order.shippingCost) },
    { term: "Ship to", value: order.shippingAddress },
    ...buildLogisticsFacts(order),
    ...buildPaymentFacts(order),
    ...buildPolicyFacts(order),
  ];
}

function mapOptionalPaymentStatus(
  status: string | undefined,
): { readonly paymentStatus?: PaymentStatusName } {
  return status === undefined ? {} : { paymentStatus: toPaymentStatus(status) };
}

function buildLogisticsFacts(order: TicketOrder): readonly OrderFact[] {
  const facts: OrderFact[] = [];
  if (order.carrier !== undefined || order.trackingCode !== undefined) {
    facts.push({
      term: "Carrier",
      value: order.carrier ?? "Carrier assigned",
      ...optionalField("detail", order.trackingCode),
    });
  }
  if (order.estimatedDeliveryNote !== undefined) {
    facts.push({ term: "Delivery estimate", value: order.estimatedDeliveryNote });
  }
  if (order.refundDestination !== undefined || order.expectedRefundTimeNote !== undefined) {
    facts.push({
      term: "Refund payout",
      value: order.refundDestination ?? "Original payment source",
      ...optionalField("detail", order.expectedRefundTimeNote),
    });
  }
  return facts;
}

function buildPaymentFacts(order: TicketOrder): readonly OrderFact[] {
  const facts: OrderFact[] = [];
  if (order.paymentMethod !== undefined || order.paymentStatus !== undefined) {
    facts.push(formatPaymentMethodFact(order.paymentMethod, order.paymentStatus));
  }
  if (order.paymentTransactionId !== undefined || order.paymentReconciliationNote !== undefined) {
    facts.push({
      term: "Reconciliation",
      value: order.paymentTransactionId ?? "Payment reconciling",
      ...optionalField("detail", order.paymentReconciliationNote),
    });
  }
  return facts;
}

function formatPaymentMethodFact(
  paymentMethod: string | undefined,
  paymentStatus: PaymentStatusName | undefined,
): OrderFact {
  const statusLabel =
    paymentStatus === undefined ? undefined : presentationByPaymentStatus[paymentStatus].label;
  return {
    term: "Payment",
    value: paymentMethod ?? statusLabel ?? "Simulated payment",
    ...optionalField("detail", paymentMethod === undefined ? undefined : statusLabel),
  };
}

function buildPolicyFacts(order: TicketOrder): readonly OrderFact[] {
  const facts: OrderFact[] = [];
  if (order.canCancel !== undefined || order.cancelNote !== undefined) {
    facts.push({
      term: "Cancellation",
      value: order.canCancel === true ? "Eligible" : "Not eligible",
      ...optionalField("detail", order.cancelNote),
    });
  }
  if (order.isEligibleForReturn !== undefined) {
    facts.push({
      term: "Returns",
      value: order.isEligibleForReturn ? "Eligible" : "Not eligible",
      ...optionalField("detail", order.returnDeadlineNote),
    });
  }
  if (order.isWarrantyActive !== undefined) {
    const expiry =
      order.warrantyExpiryDate === undefined ? undefined : `Until ${order.warrantyExpiryDate}`;
    facts.push({
      term: "Warranty",
      value: order.isWarrantyActive ? "Active" : "Inactive",
      ...optionalField("detail", expiry),
    });
  }
  return facts;
}

/**
 * Map a line of an order.
 *
 * @param line - A `ShopOrderLine`.
 * @returns The product name and the quantity.
 */
function toOrderLine(line: OrderLineContract): OrderLine {
  requireMembers(line, ["product_name", "quantity"]);
  return { productName: line.product_name, quantity: line.quantity };
}

/**
 * Name the refund of an order.
 *
 * @param order - An order.
 * @returns The label of its refund status, or "No refund".
 */
function getRefundLabel(order: Order): string {
  return presentationByRefundStatus[order.refundStatus ?? "none"].label;
}

/**
 * Build the shipment fact, with the delivery date or the expected date when the order has one.
 *
 * @param order - An order.
 * @returns The fact.
 */
function buildShipmentFact(order: Order): OrderFact {
  if (order.shipmentStatus === undefined) {
    return { term: "Shipment", value: "No shipment" };
  }
  const value = presentationByShipmentStatus[order.shipmentStatus].label;
  if (order.deliveredAt !== undefined) {
    return { term: "Shipment", value, detail: `Delivered ${formatDate(order.deliveredAt)}` };
  }
  if (order.estimatedDeliveryAt !== undefined) {
    return { term: "Shipment", value, detail: `Due ${formatDate(order.estimatedDeliveryAt)}` };
  }
  return { term: "Shipment", value };
}

/**
 * Build the refund fact, with the date of the request when the order has one.
 *
 * @param order - An order.
 * @returns The fact.
 */
function buildRefundFact(order: Order): OrderFact {
  const value = getRefundLabel(order);
  if (order.refundRequestedAt !== undefined) {
    return { term: "Refund", value, detail: `Requested ${formatDate(order.refundRequestedAt)}` };
  }
  return { term: "Refund", value };
}

/**
 * Count the items of an order.
 *
 * @param lines - The lines of the order.
 * @returns For example "1 item" or "3 items".
 */
function describeItemCount(lines: readonly OrderLine[]): string {
  const itemCount = lines.reduce((count, line) => count + line.quantity, 0);
  return `${formatCount(itemCount)} ${itemCount === 1 ? "item" : "items"}`;
}

/**
 * Name the lines of an order.
 *
 * @param lines - The lines of the order.
 * @returns For example "Wireless headphones × 1, Desk lamp × 2".
 */
function describeLines(lines: readonly OrderLine[]): string {
  return lines.map((line) => `${line.productName} × ${formatCount(line.quantity)}`).join(", ");
}
