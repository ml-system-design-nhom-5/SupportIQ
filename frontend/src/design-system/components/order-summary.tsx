/**
 * The order card of the Order screen (shop UI design, Order): the order, shipment, and refund
 * statuses with their dates, the lines with product thumbnails and unit prices, optional order
 * facts and shipment timeline, optional footer action (e.g. demo cancellation), and the total.
 */
import type { ReactNode } from "react";

import { DateText } from "@/design-system/components/date-text";
import { MoneyText } from "@/design-system/components/money-text";
import { type OrderFactItem, OrderFacts } from "@/design-system/components/order-facts";
import { ProductImage } from "@/design-system/components/product-image";
import { StatusBadge } from "@/design-system/components/status-badge";
import type { StatusPresentation } from "@/design-system/components/status-presentations";
import type { Money } from "@/design-system/format/money";
import { formatCount } from "@/design-system/format/number";
import { TextLink } from "@/design-system/primitives/text-link";

/** One status cell: "Order", "Shipment", or "Refund", its badge, and a date line. */
export type OrderSummaryStatus = {
  readonly label: string;
  readonly presentation: StatusPresentation;
  /** For example "Placed 2 Oct 2026"; absent when there is no date to show. */
  readonly detail?: ReactNode;
};

/** One historical carrier tracking step shown inside the order summary card. */
export type OrderTimelineEvent = {
  readonly key: string;
  readonly occurredAt: string;
  readonly statusText: string;
};

/** One line of the order. */
type OrderSummaryLine = {
  /** A stable key for the line (TS-24). */
  readonly key: string;
  readonly productName: string;
  readonly quantity: number;
  /** The path of the product page. */
  readonly href: string;
  /** Optional relative path of the local static product illustration. */
  readonly imagePath?: string;
  /** Optional unit price snapshotted on the order line. */
  readonly unitPrice?: Money;
};

/** Props of {@link OrderSummary}. */
type OrderSummaryProps = {
  readonly statuses: readonly OrderSummaryStatus[];
  readonly lines: readonly OrderSummaryLine[];
  readonly total: Money;
  readonly details?: readonly OrderFactItem[];
  readonly timelineEvents?: readonly OrderTimelineEvent[];
  readonly footerAction?: ReactNode;
};

/**
 * Render the order card.
 *
 * @param props - The statuses, lines, total, and optional details, timeline, and footer action.
 * @returns The card.
 */
export function OrderSummary({
  statuses,
  lines,
  total,
  details,
  timelineEvents,
  footerAction,
}: OrderSummaryProps) {
  return (
    <section
      aria-label="Order details"
      className="flex flex-col rounded-lg border border-border bg-surface shadow-sm"
    >
      <dl className="grid grid-cols-1 gap-3 px-4 py-4 sm:grid-cols-3 sm:gap-4 sm:px-6">
        {statuses.map((status) => (
          <div
            key={status.label}
            className="flex flex-wrap items-center gap-2 sm:flex-col sm:items-start sm:gap-1"
          >
            <dt className="min-w-16 text-sm text-text-muted">{status.label}</dt>
            <dd>
              <StatusBadge presentation={status.presentation} />
            </dd>
            {status.detail === undefined ? null : (
              <dd className="w-full text-sm text-text-muted sm:w-auto">{status.detail}</dd>
            )}
          </div>
        ))}
      </dl>
      <div className="flex flex-col gap-3 border-t border-border px-4 py-4 sm:px-6">
        <ul aria-label="Order lines" className="flex flex-col gap-3">
          {lines.map((line) => (
            <li key={line.key} className="flex items-center gap-4">
              <ProductImage size="thumbnail" src={line.imagePath} />
              <span className="flex min-w-0 flex-col">
                <TextLink to={line.href} emphasis="strong">
                  {line.productName}
                </TextLink>
                <span className="flex flex-wrap items-center gap-2 text-sm text-text-muted">
                  <span>Quantity {formatCount(line.quantity)}</span>
                  {line.unitPrice === undefined ? null : (
                    <span>
                      · <MoneyText money={line.unitPrice} /> each
                    </span>
                  )}
                </span>
              </span>
            </li>
          ))}
        </ul>
        <p className="flex justify-end gap-4 border-t border-border pt-3 text-lg font-semibold text-text">
          <span>Total</span>
          <MoneyText money={total} />
        </p>
      </div>
      {details === undefined || details.length === 0 ? null : (
        <div className="border-t border-border px-4 py-4 sm:px-6">
          <OrderFacts facts={details} />
        </div>
      )}
      {timelineEvents === undefined || timelineEvents.length === 0 ? null : (
        <div className="flex flex-col gap-2 border-t border-border px-4 py-4 sm:px-6">
          <h2 className="text-sm font-medium text-text-muted">Shipment updates</h2>
          <ol aria-label="Shipment updates" className="flex flex-col gap-2 text-sm">
            {timelineEvents.map((event) => (
              <li key={event.key} className="flex flex-wrap items-baseline gap-2">
                <span className="text-text-muted">
                  <DateText timestamp={event.occurredAt} />
                </span>
                <span className="text-text">{event.statusText}</span>
              </li>
            ))}
          </ol>
        </div>
      )}
      {footerAction === undefined ? null : (
        <div className="border-t border-border px-4 py-4 sm:px-6">{footerAction}</div>
      )}
    </section>
  );
}
