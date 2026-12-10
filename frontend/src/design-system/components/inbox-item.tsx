/**
 * One ticket of the inbox (console UI design, Inbox): a link that opens the ticket with one click.
 * It shows the ticket ID, the time received, the customer with the order ID when the ticket has an
 * order, the message excerpt, its details, and
 * who opened it. The details are the intent line, a row, and the status badge with the authority
 * flag, a cluster. The open ticket is marked with
 * `aria-current="page"` and a bar in the `primary` role, so color is not the only signal (UI-11).
 * Text is rendered as text (SEC-22). On a ticket, the up and down arrow keys move the focus to the
 * previous or the next ticket of the list, and Home and End to the first or the last; Enter opens
 * the focused ticket, as on any link. Moving never opens a ticket, so staff cannot leave a draft by
 * accident, and no key acts on its own (UI-17, UI-30).
 */
import { User } from "lucide-react";
import type { KeyboardEvent, ReactNode } from "react";
import { NavLink } from "react-router";

import { RelativeTimeText } from "@/design-system/components/relative-time-text";
import { cn } from "@/design-system/primitives/class-names";
import { FOCUS_RING_CLASSES } from "@/design-system/primitives/focus-ring";
import { Icon } from "@/design-system/primitives/icon";

/** Props of {@link InboxItem}. */
type InboxItemProps = {
  /** The app path of the ticket workspace. */
  readonly to: string;
  readonly ticketId: string;
  /** When the customer sent the message, as an RFC 3339 timestamp. */
  readonly createdAt: string;
  readonly customerName: string;
  /** The order of the ticket, shown in monospace after the customer (UI-08). */
  readonly orderId?: string;
  readonly excerpt: string;
  /** When a person first opened the ticket; absent until then. */
  readonly openedAt?: string;
  /**
   * The details under the excerpt: the predicted intent with its confidence, or a line that says
   * why there is none, then the badges.
   */
  readonly children: ReactNode;
};

/**
 * Render the ticket as an item of the inbox.
 *
 * @param props - The path, the facts of the ticket, and its details.
 * @returns The list item with its link.
 */
export function InboxItem({
  to,
  ticketId,
  createdAt,
  customerName,
  orderId,
  excerpt,
  openedAt,
  children,
}: InboxItemProps) {
  return (
    <li className="flex flex-col">
      <NavLink
        to={to}
        onKeyDown={moveFocus}
        className={({ isActive }) =>
          cn(
            "flex flex-col gap-1 border-b border-l-4 border-b-border px-4 py-3 text-sm transition-colors duration-100",
            FOCUS_RING_CLASSES,
            "focus-visible:-outline-offset-2",
            isActive
              ? "border-l-primary bg-info-subtle"
              : "border-l-transparent hover:bg-background",
          )
        }
      >
        <span className="flex items-baseline justify-between gap-2">
          <span className="font-mono text-xs text-text-muted">{ticketId}</span>
          <span className="text-xs whitespace-nowrap text-text-muted">
            <RelativeTimeText timestamp={createdAt} />
          </span>
        </span>
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="font-semibold text-text">{customerName}</span>
          {orderId === undefined ? null : (
            <span className="font-mono text-xs text-text-muted">{orderId}</span>
          )}
        </span>
        <span className="truncate text-text-muted">{excerpt}</span>
        {children}
        {openedAt === undefined ? null : (
          <span className="flex items-center gap-1 pt-1 text-xs text-text-muted">
            <Icon icon={User} size="xs" />
            Opened <RelativeTimeText timestamp={openedAt} />
          </span>
        )}
      </NavLink>
    </li>
  );
}

/** The keys that move the focus, each with the index of the ticket it moves to. */
const targetIndexByKey: Readonly<Record<string, (current: number, last: number) => number>> = {
  ArrowDown: (current, last) => Math.min(current + 1, last),
  ArrowUp: (current) => Math.max(current - 1, 0),
  Home: () => 0,
  End: (_current, last) => last,
};

/**
 * Move the focus to another ticket of the list when staff press a key of
 * {@link targetIndexByKey} on a ticket.
 *
 * @param event - The key event of the ticket link.
 */
function moveFocus(event: KeyboardEvent<HTMLAnchorElement>): void {
  const targetIndex = targetIndexByKey[event.key];
  const list = event.currentTarget.closest("ul");
  if (
    targetIndex === undefined ||
    list === null ||
    event.altKey ||
    event.ctrlKey ||
    event.metaKey
  ) {
    return;
  }
  const links = [...list.querySelectorAll<HTMLAnchorElement>(":scope > li > a")];
  const current = links.indexOf(event.currentTarget);
  event.preventDefault();
  links[targetIndex(current, links.length - 1)]?.focus();
}
