/**
 * Read a console queue page by page (`listConsoleTickets`, CON-14), narrowed by the search and the
 * filters of the inbox (inbox search and filters design). Once it loaded, the queue loads again at
 * the inbox polling interval while the inbox is open, with the same search and filters (console UI
 * design, Inbox).
 */
import {
  type InfiniteData,
  useInfiniteQuery,
  type UseInfiniteQueryResult,
} from "@tanstack/react-query";

import { type BackendClient, useBackendClient } from "@/api/client";
import { optionalField, requestData } from "@/features/backend-requests";
import { consoleQueryKeys } from "@/features/console/api/console-query-keys";
import { getInboxPollingIntervalMs } from "@/features/console/model/polling";
import type { QueueStatus } from "@/features/console/model/queue";
import { noQueueFilter, type QueueFilter } from "@/features/console/model/queue-filter";
import {
  type TicketSummaryPage,
  toTicketSummaryPage,
} from "@/features/console/model/ticket-summary";

/** The infinite query of a queue. */
export type TicketQueueQuery = UseInfiniteQueryResult<
  InfiniteData<TicketSummaryPage, string | undefined>
>;

/** What one page request needs. */
type QueuePageRequest = {
  readonly client: BackendClient;
  readonly status: QueueStatus;
  readonly view: QueueView;
  readonly cursor: string | undefined;
  readonly signal: AbortSignal;
};

/** What narrows a queue: the filters of the address and the search of the page. */
export type QueueView = {
  readonly filter: QueueFilter;
  /** The trimmed search text, absent without a search. Confidential. */
  readonly search?: string;
};

/** The view of a queue without search or filters. */
const wholeQueue: QueueView = { filter: noQueueFilter };

/**
 * Read the tickets of one status.
 *
 * @param status - The queue status.
 * @param view - The filters and the search; the whole queue when absent.
 * @returns The infinite query; `fetchNextPage` follows `next_cursor` while there is one.
 */
export function useTicketQueue(
  status: QueueStatus,
  view: QueueView = wholeQueue,
): TicketQueueQuery {
  const client = useBackendClient();
  return useInfiniteQuery({
    queryKey: consoleQueryKeys.queue(status, view.filter, view.search),
    initialPageParam: undefined,
    queryFn: ({ pageParam, signal }: { pageParam: string | undefined; signal: AbortSignal }) =>
      fetchQueuePage({ client, status, view, cursor: pageParam, signal }),
    getNextPageParam: (lastPage) => lastPage.nextCursor,
    refetchInterval: (query) => getInboxPollingIntervalMs(query.state.data !== undefined),
  });
}

/**
 * Fetch one page of a queue. An empty cursor or an empty search is never sent, because `backend`
 * refuses both, and an empty filter is not sent at all.
 *
 * @param request - The client, the status, the search and filters, the cursor, and the abort
 *   signal.
 * @returns The page.
 */
function fetchQueuePage(request: QueuePageRequest): Promise<TicketSummaryPage> {
  const query = {
    status: request.status,
    ...optionalField("q", request.view.search),
    ...(request.view.filter.intents.length === 0
      ? {}
      : { intent: [...request.view.filter.intents] }),
    ...(request.view.filter.escalationReasons.length === 0
      ? {}
      : { escalation_reason: [...request.view.filter.escalationReasons] }),
    ...optionalField("cursor", request.cursor),
  };
  return requestData(
    () => request.client.GET("/v1/console/tickets", { params: { query }, signal: request.signal }),
    toTicketSummaryPage,
  );
}
