/**
 * The paths of the Support screens (shop UI design, Screens): `/shop/support` and
 * `/shop/support/{ticket_id}`.
 */
import { rootPathByArea } from "@/features/session";

/** The route of Support, relative to the shop root. */
export const SUPPORT_ROUTE = "support";

/** The route of a single ticket on Support, relative to the shop root. */
export const SUPPORT_TICKET_ROUTE = `${SUPPORT_ROUTE}/:ticketId`;

/** The path of Support. */
export const SUPPORT_PATH = `${rootPathByArea.shop}/${SUPPORT_ROUTE}`;

/**
 * Build the path of a ticket page under Support (for general questions without an order). Ticket
 * IDs are opaque (CON-15), so they are encoded.
 *
 * @param ticketId - The `ticket_id`.
 * @returns For example `/shop/support/TCK-1045`.
 */
export function buildSupportTicketPath(ticketId: string): string {
  return `${SUPPORT_PATH}/${encodeURIComponent(ticketId)}`;
}
