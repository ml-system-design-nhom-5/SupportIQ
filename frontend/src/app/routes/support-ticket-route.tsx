/**
 * The route element of one support ticket (`/shop/support/:ticketId`): reads the ticket ID from
 * the address and passes it to {@link SupportTicketPage} with a matching `key`.
 */
import { useRouteParam } from "@/app/routes/route-params";
import { SupportTicketPage } from "@/features/shop";

/**
 * Render the Support ticket screen for the ticket in the address.
 *
 * @returns The screen.
 */
export function SupportTicketRoute() {
  const ticketId = useRouteParam("ticketId");
  return <SupportTicketPage key={ticketId} ticketId={ticketId} />;
}
