/**
 * The Support screen (`/shop/support`, shop UI design): every ticket of the customer, newest
 * first, with Show more tickets while there is a next page (CON-14). Each row opens its order page
 * at that ticket.
 */
import { Info } from "lucide-react";

import {
  LoadMoreButton,
  PageHeader,
  RowList,
  Skeleton,
  Stack,
  StateMessage,
  VisuallyHidden,
} from "@/design-system";
import {
  collectPageItems,
  FailureBanner,
  getRequestFailure,
  optionalField,
} from "@/features/backend-requests";
import { AreaLoadFailure } from "@/features/session";
import { useAllTickets } from "@/features/shop/api/use-ticket-lists";
import { useCheckForReplies } from "@/features/shop/components/check-for-replies";
import { SupportTicketRow } from "@/features/shop/components/support-ticket-row";
import { buildShopTitle } from "@/features/shop/model/shop-title";
import type { ShopTicket } from "@/features/shop/model/ticket";

/**
 * Render the Support screen.
 *
 * @returns The screen in the state of its data.
 */
export function SupportPage() {
  const ticketsQuery = useAllTickets();
  const checkForReplies = useCheckForReplies(ticketsQuery);
  const failure = getRequestFailure(ticketsQuery.error);

  if (ticketsQuery.data === undefined && failure !== undefined) {
    return (
      <>
        <title>{buildShopTitle("Support")}</title>
        <AreaLoadFailure
          area="shop"
          title="Your messages could not be loaded"
          failure={failure}
          headingLevel={1}
          isRetrying={ticketsQuery.isFetching}
          onRetry={() => {
            void ticketsQuery.refetch();
          }}
        />
      </>
    );
  }
  const tickets =
    ticketsQuery.data === undefined
      ? undefined
      : collectPageItems(
          ticketsQuery.data.pages.map((page) => page.tickets),
          (ticket: ShopTicket) => ticket.ticketId,
        );
  const loadMoreFailure = ticketsQuery.isFetchNextPageError ? failure : undefined;

  return (
    <Stack gap="6">
      <title>{buildShopTitle("Support")}</title>
      <PageHeader title="Support" {...optionalField("action", checkForReplies.button)} />
      {checkForReplies.failureBanner}
      {tickets === undefined ? <SupportLoading /> : <SupportTicketList tickets={tickets} />}
      {loadMoreFailure === undefined ? null : (
        <FailureBanner lead="More messages could not be loaded." failure={loadMoreFailure} />
      )}
      {ticketsQuery.hasNextPage ? (
        <LoadMoreButton
          label="Show more messages"
          isLoading={ticketsQuery.isFetchingNextPage}
          onLoadMore={() => {
            void ticketsQuery.fetchNextPage();
          }}
        />
      ) : null}
    </Stack>
  );
}

/**
 * Render the loading state of the list (UI-24).
 *
 * @returns Skeleton rows.
 */
function SupportLoading() {
  return (
    <Stack gap="3">
      <p role="status">
        <VisuallyHidden>Loading your messages…</VisuallyHidden>
      </p>
      <Skeleton width="full" height="block" />
      <Skeleton width="full" height="block" />
    </Stack>
  );
}

/**
 * Render the tickets of the loaded pages.
 *
 * @param props - The tickets.
 * @returns The list, or the empty state.
 */
function SupportTicketList({ tickets }: { readonly tickets: readonly ShopTicket[] }) {
  if (tickets.length === 0) {
    return (
      <StateMessage icon={Info} headingLevel={2} title="You have not written to support yet." />
    );
  }
  return (
    <RowList label="Your messages to support">
      {tickets.map((ticket) => (
        <SupportTicketRow key={ticket.ticketId} ticket={ticket} />
      ))}
    </RowList>
  );
}
