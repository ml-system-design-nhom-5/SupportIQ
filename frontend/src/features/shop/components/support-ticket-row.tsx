/**
 * One ticket on the Support screen: an excerpt of the message, the ticket ID, the order ID or
 * "General question", the time, and the status. Order-attached rows open their order page at that
 * ticket; general questions open `/shop/support/{ticket_id}` (ADR-0041).
 */
import {
  Identifier,
  presentationByShopTicketStatus,
  RelativeTimeText,
  RowListItem,
  StatusBadge,
  Text,
} from "@/design-system";
import { buildOrderPath } from "@/features/shop/model/order-paths";
import { buildSupportTicketPath } from "@/features/shop/model/support-paths";
import { buildTicketAnchorId, type ShopTicket } from "@/features/shop/model/ticket";

/** Props of {@link SupportTicketRow}. */
type SupportTicketRowProps = {
  readonly ticket: ShopTicket;
};

/**
 * Render a ticket as a row of the Support list.
 *
 * @param props - The ticket.
 * @returns The list item.
 */
export function SupportTicketRow({ ticket }: SupportTicketRowProps) {
  const destination =
    ticket.orderId === undefined
      ? buildSupportTicketPath(ticket.ticketId)
      : buildOrderPath(ticket.orderId, buildTicketAnchorId(ticket.ticketId));
  return (
    <RowListItem
      to={destination}
      trailing={<StatusBadge presentation={presentationByShopTicketStatus[ticket.status]} />}
      trailingOnPhone="below"
    >
      <Text size="base" overflow="truncate">
        {ticket.message}
      </Text>
      <Text tone="muted">
        <Identifier size="xs">{ticket.ticketId}</Identifier> ·{" "}
        {ticket.orderId === undefined ? (
          "General question"
        ) : (
          <>
            Order <Identifier size="xs">{ticket.orderId}</Identifier>
          </>
        )}{" "}
        · <RelativeTimeText timestamp={ticket.createdAt} />
      </Text>
    </RowListItem>
  );
}
