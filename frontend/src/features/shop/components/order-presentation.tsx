/**
 * Turn an order into the props of the design-system order blocks: which status presentation each
 * status has (UI-12), and which date goes under it (shop UI design, Order).
 */
import {
  DateText,
  type OrderFactItem,
  type OrderRowStatus,
  type OrderSummaryStatus,
  type OrderTimelineEvent,
  presentationByOrderStatus,
  presentationByPaymentStatus,
  presentationByRefundStatus,
  presentationByShipmentStatus,
} from "@/design-system";
import { optionalField } from "@/features/backend-requests";
import type { Order, Shipment } from "@/features/shop/model/order";

/**
 * Build the statuses of an order row in My orders: order, shipment, and the refund if there is one.
 *
 * @param order - The order.
 * @returns The statuses with their labels.
 */
export function buildOrderRowStatuses(order: Order): readonly OrderRowStatus[] {
  const statuses: OrderRowStatus[] = [
    { label: "Order", presentation: presentationByOrderStatus[order.status] },
    { label: "Shipment", presentation: presentationByShipmentStatus[order.shipment.status] },
  ];
  if (order.refund !== undefined) {
    statuses.push({ presentation: presentationByRefundStatus[order.refund.status] });
  }
  return statuses;
}

/**
 * Build the status cells of the order card: order, shipment, and refund with their dates. An
 * order without a refund shows "No refund" and "Not requested".
 *
 * @param order - The order.
 * @returns The three status cells.
 */
export function buildOrderSummaryStatuses(order: Order): readonly OrderSummaryStatus[] {
  const shipmentDate = describeShipmentDate(order.shipment);
  return [
    {
      label: "Order",
      presentation: presentationByOrderStatus[order.status],
      detail: (
        <>
          Placed <DateText timestamp={order.placedAt} />
        </>
      ),
    },
    {
      label: "Shipment",
      presentation: presentationByShipmentStatus[order.shipment.status],
      ...optionalField("detail", shipmentDate),
    },
    order.refund === undefined
      ? { label: "Refund", presentation: presentationByRefundStatus.none, detail: "Not requested" }
      : {
          label: "Refund",
          presentation: presentationByRefundStatus[order.refund.status],
          detail: (
            <>
              Requested <DateText timestamp={order.refund.requestedAt} />
            </>
          ),
        },
  ];
}

/**
 * Build additional customer-visible facts (payment, carrier/tracking, return/warranty) when present.
 *
 * @param order - The order.
 * @returns Facts for the order details card, empty for legacy minimal fixtures.
 */
export function buildOrderSummaryDetails(order: Order): readonly OrderFactItem[] {
  return [
    ...buildOrderPaymentFacts(order),
    ...buildOrderLogisticsFacts(order),
    ...buildOrderPolicyFacts(order),
  ];
}

/**
 * Convert carrier timeline steps into `OrderSummary` timeline events.
 *
 * @param shipment - The shipment.
 * @returns Timeline events in order, or empty array when none are recorded.
 */
export function buildOrderTimelineEvents(shipment: Shipment): readonly OrderTimelineEvent[] {
  if (shipment.timelineEvents === undefined) {
    return [];
  }
  return shipment.timelineEvents.map((event, index) => ({
    key: `${event.occurredAt}-${String(index)}`,
    occurredAt: event.occurredAt,
    statusText: event.statusText,
  }));
}

function buildOrderPaymentFacts(order: Order): readonly OrderFactItem[] {
  const facts: OrderFactItem[] = [];
  if (order.paymentMethod !== undefined || order.paymentStatus !== undefined) {
    const statusLabel =
      order.paymentStatus === undefined
        ? undefined
        : presentationByPaymentStatus[order.paymentStatus].label;
    facts.push({
      term: "Payment",
      value: order.paymentMethod ?? statusLabel ?? "Simulated payment",
      ...optionalField("detail", order.paymentMethod === undefined ? undefined : statusLabel),
    });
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

function buildOrderLogisticsFacts(order: Order): readonly OrderFactItem[] {
  const facts: OrderFactItem[] = [];
  if (order.shipment.carrier !== undefined || order.shipment.trackingCode !== undefined) {
    facts.push({
      term: "Carrier",
      value: order.shipment.carrier ?? "Carrier assigned",
      ...optionalField("detail", order.shipment.trackingCode),
    });
  }
  if (order.shipment.estimatedDeliveryNote !== undefined) {
    facts.push({ term: "Delivery estimate", value: order.shipment.estimatedDeliveryNote });
  }
  if (order.refund?.destination !== undefined || order.refund?.expectedRefundTimeNote !== undefined) {
    facts.push({
      term: "Refund payout",
      value: order.refund.destination ?? "Original payment source",
      ...optionalField("detail", order.refund.expectedRefundTimeNote),
    });
  }
  return facts;
}

function buildOrderPolicyFacts(order: Order): readonly OrderFactItem[] {
  const facts: OrderFactItem[] = [];
  if (order.cancelNote !== undefined) {
    facts.push({ term: "Cancellation", value: order.cancelNote });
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
 * Choose the date under the shipment status: the delivery date, otherwise the estimate.
 *
 * @param shipment - The shipment.
 * @returns The date line, or undefined when `backend` sent no date.
 */
function describeShipmentDate(shipment: Shipment) {
  if (shipment.deliveredAt !== undefined) {
    return <DateText timestamp={shipment.deliveredAt} />;
  }
  if (shipment.estimatedDeliveryAt !== undefined) {
    return (
      <>
        Expected <DateText timestamp={shipment.estimatedDeliveryAt} />
      </>
    );
  }
  return undefined;
}
