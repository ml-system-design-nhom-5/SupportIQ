/**
 * The inbox (console UI design, Inbox): the status dropdown, the order of the queue, the search and
 * the filters (inbox search and filters design), and the tickets, with the loading, empty, and
 * error states (UI-23). The queue reloads on its own while the inbox is open; a reload that fails
 * keeps the tickets on screen and says so.
 */
import { CircleAlert, Info, RefreshCw, SearchX } from "lucide-react";

import {
  FilterMenu,
  InboxClearActions,
  type InboxClearActionsProps,
  InboxItemSkeleton,
  InboxMatchBar,
  InboxMessage,
  InboxPanel,
  InlineMessage,
  LoadMoreButton,
  MenuSelect,
  SearchField,
  Stack,
  VisuallyHidden,
} from "@/design-system";
import {
  categorizeFailure,
  collectPageItems,
  describeFailure,
  FailureState,
  getRequestFailure,
  optionalField,
  type RequestFailure,
} from "@/features/backend-requests";
import type { TicketQueueQuery } from "@/features/console/api/use-ticket-queue";
import { InboxTicket } from "@/features/console/components/inbox-ticket";
import {
  type InboxSearch,
  SEARCH_MAX_LENGTH,
} from "@/features/console/components/use-inbox-search";
import {
  getEmptyQueueText,
  getQueueLabel,
  getQueueOrderLabel,
  type QueueStatus,
} from "@/features/console/model/queue";
import {
  countQueueFilter,
  listQueueFilterSections,
  noQueueFilter,
  type QueueFilter,
  toggleQueueFilter,
} from "@/features/console/model/queue-filter";
import type { TicketSummary } from "@/features/console/model/ticket-summary";

/** What the search field finds, shown as its placeholder and read as its description. */
const SEARCH_HELP = "Ticket ID, order ID, or customer name";

/** The keys of the skeleton items that stand in for the first page. */
const skeletonItemKeys = ["first", "second", "third"] as const;

/** Props of {@link TicketInbox}. */
type TicketInboxProps = {
  readonly status: QueueStatus;
  readonly statuses: readonly QueueStatus[];
  readonly onStatusChange: (status: QueueStatus) => void;
  /** The filters of the address. */
  readonly filter: QueueFilter;
  readonly onFilterChange: (filter: QueueFilter) => void;
  /** The search of the page. */
  readonly search: InboxSearch;
  readonly queueQuery: TicketQueueQuery;
  readonly onCollapse: () => void;
};

/**
 * Render the inbox.
 *
 * @param props - The queue status, the queues of the role, the filters, the search, the change
 *   handlers, the query, and the collapse handler.
 * @returns The inbox panel.
 */
export function TicketInbox({
  status,
  statuses,
  onStatusChange,
  filter,
  onFilterChange,
  search,
  queueQuery,
  onCollapse,
}: TicketInboxProps) {
  return (
    <InboxPanel
      onCollapse={onCollapse}
      statusSelect={
        <MenuSelect
          label="Ticket status"
          options={statuses.map((option) => ({ value: option, label: getQueueLabel(option) }))}
          value={status}
          onChange={onStatusChange}
        />
      }
      orderLabel={getQueueOrderLabel(status)}
      searchRow={
        <>
          <SearchField
            label="Search tickets"
            help={SEARCH_HELP}
            value={search.text}
            maxLength={SEARCH_MAX_LENGTH}
            onChange={search.changeText}
            onSubmit={search.submit}
            onClear={search.clear}
          />
          <FilterMenu
            sections={listQueueFilterSections(filter, status)}
            onToggle={(value) => {
              onFilterChange(toggleQueueFilter(filter, value));
            }}
            onClear={() => {
              onFilterChange(noQueueFilter);
            }}
          />
        </>
      }
      {...optionalField(
        "check",
        queueQuery.data === undefined
          ? undefined
          : {
              onCheck: () => {
                void queueQuery.refetch();
              },
              isChecking: queueQuery.isRefetching,
            },
      )}
    >
      <QueueContent
        status={status}
        filter={filter}
        onFilterChange={onFilterChange}
        search={search}
        queueQuery={queueQuery}
      />
    </InboxPanel>
  );
}

/**
 * Render the tickets of the queue, or its state.
 *
 * @param props - The queue status, the filters, the search, and the query.
 * @returns The list, the skeleton, the error, or the empty message.
 */
function QueueContent({
  status,
  filter,
  onFilterChange,
  search,
  queueQuery,
}: Omit<TicketInboxProps, "statuses" | "onStatusChange" | "onCollapse">) {
  const failure = getRequestFailure(queueQuery.error);
  const clearHandlers = getClearHandlers(search, filter, onFilterChange);
  const isNarrowed =
    clearHandlers.onClearSearch !== undefined || clearHandlers.onClearFilters !== undefined;
  if (queueQuery.data === undefined) {
    return failure === undefined ? (
      <QueueLoading />
    ) : (
      <QueueLoadFailure
        failure={failure}
        clearHandlers={clearHandlers}
        isRetrying={queueQuery.isFetching}
        onRetry={() => {
          void queueQuery.refetch();
        }}
      />
    );
  }
  const tickets = collectPageItems(
    queueQuery.data.pages.map((page) => page.tickets),
    (ticket: TicketSummary) => ticket.ticketId,
  );
  if (tickets.length === 0) {
    return <EmptyQueue status={status} clearHandlers={clearHandlers} />;
  }
  return (
    <>
      {failure === undefined ? null : (
        <InboxMessage>
          <InlineMessage tone="danger" icon={RefreshCw} role="alert">
            The inbox could not be updated. {describeFailure(failure).message}
          </InlineMessage>
        </InboxMessage>
      )}
      {isNarrowed ? <InboxMatchBar {...clearHandlers} /> : null}
      <Stack as="ul" label={`${getQueueLabel(status)} tickets`}>
        {tickets.map((ticket) => (
          <InboxTicket
            key={ticket.ticketId}
            ticket={ticket}
            queueStatus={status}
            queueFilter={filter}
          />
        ))}
      </Stack>
      {queueQuery.hasNextPage ? (
        <InboxMessage>
          <LoadMoreButton
            label="Show more tickets"
            size="md"
            isLoading={queueQuery.isFetchingNextPage}
            onLoadMore={() => {
              void queueQuery.fetchNextPage();
            }}
          />
        </InboxMessage>
      ) : null}
    </>
  );
}

/**
 * Choose the clear handlers that apply: Clear search with a search, Clear filters with a filter.
 *
 * @param search - The search of the page.
 * @param filter - The filters of the address.
 * @param onFilterChange - The change handler of the filters.
 * @returns The handlers; neither when the whole queue shows.
 */
function getClearHandlers(
  search: InboxSearch,
  filter: QueueFilter,
  onFilterChange: (filter: QueueFilter) => void,
): InboxClearActionsProps {
  return {
    ...optionalField("onClearSearch", search.search === undefined ? undefined : search.clear),
    ...optionalField(
      "onClearFilters",
      countQueueFilter(filter) === 0
        ? undefined
        : () => {
            onFilterChange(noQueueFilter);
          },
    ),
  };
}

/** Props of {@link QueueLoadFailure}. */
type QueueLoadFailureProps = {
  readonly failure: RequestFailure;
  readonly clearHandlers: InboxClearActionsProps;
  readonly isRetrying: boolean;
  readonly onRetry: () => void;
};

/**
 * Render a first load that failed: a search or filters that `backend` refused with `422`, or the
 * failure of the queue.
 *
 * @param props - The failure, the clear handlers, and the retry.
 * @returns The message.
 */
function QueueLoadFailure({ failure, clearHandlers, isRetrying, onRetry }: QueueLoadFailureProps) {
  const isNarrowed =
    clearHandlers.onClearSearch !== undefined || clearHandlers.onClearFilters !== undefined;
  if (isNarrowed && categorizeFailure(failure) === "invalid_request") {
    return (
      <InboxMessage>
        <InlineMessage tone="danger" icon={CircleAlert} role="alert">
          This search could not be run. Search by {SEARCH_HELP.toLowerCase()}.
        </InlineMessage>
        <InboxClearActions {...clearHandlers} />
      </InboxMessage>
    );
  }
  return (
    <InboxMessage>
      <FailureState
        title="The inbox could not be loaded"
        failure={failure}
        headingLevel={2}
        isRetrying={isRetrying}
        onRetry={onRetry}
      />
    </InboxMessage>
  );
}

/**
 * Render a queue without tickets: no match for the search or filters, or an empty queue.
 *
 * @param props - The queue status and the clear handlers.
 * @returns The message.
 */
function EmptyQueue({
  status,
  clearHandlers,
}: {
  readonly status: QueueStatus;
  readonly clearHandlers: InboxClearActionsProps;
}) {
  if (clearHandlers.onClearSearch === undefined && clearHandlers.onClearFilters === undefined) {
    return (
      <InboxMessage>
        <InlineMessage tone="muted" icon={Info}>
          {getEmptyQueueText(status)}
        </InlineMessage>
      </InboxMessage>
    );
  }
  return (
    <InboxMessage>
      <InlineMessage tone="muted" icon={SearchX}>
        No tickets match this search.
      </InlineMessage>
      <InboxClearActions {...clearHandlers} />
    </InboxMessage>
  );
}

/**
 * Render the loading state of the queue (UI-24).
 *
 * @returns Skeleton items.
 */
function QueueLoading() {
  return (
    <>
      <p role="status">
        <VisuallyHidden>Loading the tickets…</VisuallyHidden>
      </p>
      {skeletonItemKeys.map((key) => (
        <InboxItemSkeleton key={key} />
      ))}
    </>
  );
}
