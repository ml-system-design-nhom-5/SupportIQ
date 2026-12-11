/**
 * The content of the inbox column (console UI design, Inbox and Column controls): a header with
 * Collapse inbox in the place of the inbox icon, the status dropdown, the order of the queue, and
 * Check for new tickets once the queue has loaded, and the tickets below it, which scroll on their
 * own.
 */
import { PanelLeftClose, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";

import { IconButton } from "@/design-system/primitives/icon-button";

/** Props of {@link InboxPanel}. */
type InboxPanelProps = {
  /** The dropdown that selects the queue. */
  readonly statusSelect: ReactNode;
  /** The order of the queue, for example "Oldest first". */
  readonly orderLabel: string;
  readonly onCollapse: () => void;
  /** The second row of the header: the search and the filters of the queue. */
  readonly searchRow?: ReactNode;
  /** Check for new tickets: absent until the queue has loaded once. */
  readonly check?: {
    readonly onCheck: () => void;
    /** True while the queue loads again after a check. */
    readonly isChecking: boolean;
  };
  /** The tickets, or the loading, empty, or error state of the queue. */
  readonly children: ReactNode;
};

/**
 * Render the inbox.
 *
 * @param props - The dropdown, the order, the collapse handler, the check, and the tickets.
 * @returns The header and the scrolling list.
 */
export function InboxPanel({
  statusSelect,
  orderLabel,
  onCollapse,
  searchRow,
  check,
  children,
}: InboxPanelProps) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-border px-3 py-3">
        <IconButton label="Collapse inbox" icon={PanelLeftClose} isExpanded onClick={onCollapse} />
        {statusSelect}
        <span className="ml-auto text-xs whitespace-nowrap text-text-muted">{orderLabel}</span>
        {check === undefined ? null : (
          <IconButton
            label="Check for new tickets"
            icon={RefreshCw}
            isPending={check.isChecking}
            onClick={check.onCheck}
          />
        )}
        {searchRow === undefined ? null : (
          <div className="flex w-full items-center gap-2">{searchRow}</div>
        )}
      </div>
      {/* `relative`: `sr-only` text of a ticket scrolls with the list, not the page (UI-33). */}
      <div className="relative flex min-h-0 flex-1 flex-col overflow-y-auto">{children}</div>
    </div>
  );
}
