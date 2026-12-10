/**
 * One ticket of the inbox, from its view model (console UI design, Inbox).
 */
import {
  authorityRequiredPresentation,
  Cluster,
  ConfidenceMeter,
  InboxItem,
  presentationByAiStatus,
  presentationByConsoleTicketStatus,
  Stack,
  StatusBadge,
  type StatusPresentation,
  Text,
} from "@/design-system";
import { optionalField } from "@/features/backend-requests";
import { buildTicketPath } from "@/features/console/model/console-paths";
import type { QueueStatus } from "@/features/console/model/queue";
import type { QueueFilter } from "@/features/console/model/queue-filter";
import type { SummaryBadge, TicketSummary } from "@/features/console/model/ticket-summary";

/** Props of {@link InboxTicket}. */
type InboxTicketProps = {
  readonly ticket: TicketSummary;
  /** The queue that the inbox shows, which the link keeps. */
  readonly queueStatus: QueueStatus;
  /** The filters of the inbox, which the link keeps. */
  readonly queueFilter: QueueFilter;
};

/**
 * Render a ticket of the inbox.
 *
 * @param props - The ticket, the queue, and its filters.
 * @returns The inbox item.
 */
export function InboxTicket({ ticket, queueStatus, queueFilter }: InboxTicketProps) {
  const intent = ticket.intent;
  return (
    <InboxItem
      to={buildTicketPath(ticket.ticketId, queueStatus, queueFilter)}
      ticketId={ticket.ticketId}
      createdAt={ticket.createdAt}
      customerName={ticket.customerName}
      excerpt={ticket.excerpt}
      {...optionalField("orderId", ticket.orderId)}
      {...optionalField("openedAt", ticket.openedAt)}
    >
      <Stack direction="row" gap="2" align="center">
        {intent.kind === "predicted" ? (
          <>
            {intent.name}
            <ConfidenceMeter band={intent.band} probability={intent.probability} />
          </>
        ) : (
          <Text tone="muted">{intent.text}</Text>
        )}
      </Stack>
      <Cluster>
        <StatusBadge presentation={getBadgePresentation(ticket.badge)} />
        {ticket.isAuthorityRequired ? (
          <StatusBadge presentation={authorityRequiredPresentation} />
        ) : null}
      </Cluster>
    </InboxItem>
  );
}

/**
 * Choose the presentation of the badge of a ticket (UI-12).
 *
 * @param badge - The AI status or the ticket status.
 * @returns The presentation.
 */
function getBadgePresentation(badge: SummaryBadge): StatusPresentation {
  return badge.kind === "ai"
    ? presentationByAiStatus[badge.status]
    : presentationByConsoleTicketStatus[badge.status];
}
