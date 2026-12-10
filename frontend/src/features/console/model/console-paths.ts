/**
 * The paths of the ticket screens of the console (console UI design, Screens): `/console` with
 * the inbox and no ticket selected, and `/console/tickets/{ticket_id}` for the workspace. The
 * queue that the inbox shows is the `status` search parameter, absent for Open, and its filters are
 * the `intent` and `escalation_reason` parameters, so both stay when a ticket opens and after a
 * reload. The search text is never in a path.
 */
import type { QueueStatus } from "@/features/console/model/queue";
import {
  noQueueFilter,
  type QueueFilter,
  toQueueFilterParameters,
} from "@/features/console/model/queue-filter";
import { rootPathByArea } from "@/features/session";

/** The search parameter that holds the queue status. */
export const QUEUE_STATUS_PARAMETER = "status";

/** The path segment of the ticket workspaces under the console root. */
const TICKETS_SEGMENT = "tickets";

/** The route parameter of the ticket ID. */
export const TICKET_ID_PARAMETER = "ticketId";

/** The route of the ticket workspace, relative to the console root. */
export const TICKET_ROUTE = `${TICKETS_SEGMENT}/:${TICKET_ID_PARAMETER}`;

/**
 * Build the search parameters of a queue and its filters.
 *
 * @param status - The queue status.
 * @param filter - The filters of the inbox.
 * @returns No `status` for Open, then one parameter per filter value.
 */
export function buildQueueSearchParams(
  status: QueueStatus,
  filter: QueueFilter = noQueueFilter,
): URLSearchParams {
  return new URLSearchParams([
    ...(status === "open" ? [] : [[QUEUE_STATUS_PARAMETER, status]]),
    ...toQueueFilterParameters(filter).map(([name, value]) => [name, value]),
  ]);
}

/**
 * Build the search of a queue.
 *
 * @param status - The queue status.
 * @param filter - The filters of the inbox.
 * @returns An empty string for Open without filters, otherwise for example `?status=closed`.
 */
export function buildQueueSearch(status: QueueStatus, filter: QueueFilter = noQueueFilter): string {
  const search = buildQueueSearchParams(status, filter).toString();
  return search === "" ? "" : `?${search}`;
}

/**
 * Build the path of a ticket workspace.
 *
 * @param ticketId - The `ticket_id`.
 * @param status - The queue that the inbox shows, which the path keeps.
 * @param filter - The filters of the inbox, which the path keeps.
 * @returns For example `/console/tickets/TCK-1042`.
 */
export function buildTicketPath(
  ticketId: string,
  status: QueueStatus,
  filter: QueueFilter = noQueueFilter,
): string {
  return `${rootPathByArea.console}/${TICKETS_SEGMENT}/${encodeURIComponent(ticketId)}${buildQueueSearch(status, filter)}`;
}
