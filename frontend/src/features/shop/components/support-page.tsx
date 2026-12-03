/**
 * The Support screen (`/shop/support`, shop UI design): Ask a question button and every ticket
 * of the customer, newest first, with Show more messages while there is a next page (CON-14).
 * Order-attached rows open their order page at that ticket; general questions open
 * `/shop/support/{ticket_id}` (ADR-0043).
 */
import { Info, MessageSquarePlus } from "lucide-react";
import { useState } from "react";

import {
  Button,
  ButtonLink,
  InlineMessage,
  LoadMoreButton,
  PageHeader,
  RowList,
  Skeleton,
  Stack,
  StateMessage,
  StatusBanner,
  VisuallyHidden,
} from "@/design-system";
import { collectPageItems, FailureBanner, getRequestFailure } from "@/features/backend-requests";
import { AreaLoadFailure } from "@/features/session";
import { useAllTickets } from "@/features/shop/api/use-ticket-lists";
import { AskQuestionDialog } from "@/features/shop/components/ask-question-dialog";
import { SupportTicketRow } from "@/features/shop/components/support-ticket-row";
import { buildShopTitle } from "@/features/shop/model/shop-title";
import { buildSupportTicketPath } from "@/features/shop/model/support-paths";
import type { ShopTicket } from "@/features/shop/model/ticket";

const ASK_QUESTION_BUTTON_ID = "ask-question-button";

/**
 * Render the Support screen.
 *
 * @returns The screen in the state of its data.
 */
export function SupportPage() {
  const ticketsQuery = useAllTickets();
  const [dialogOpener, setDialogOpener] = useState<HTMLElement | undefined>(undefined);
  const [createdTicket, setCreatedTicket] = useState<ShopTicket | undefined>(undefined);
  const failure = getRequestFailure(ticketsQuery.error);

  if (ticketsQuery.data === undefined && failure !== undefined) {
    return (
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
      <PageHeader
        title="Support"
        action={
          <Button
            id={ASK_QUESTION_BUTTON_ID}
            variant="primary"
            size="lg"
            width="full-on-phone"
            leadingIcon={MessageSquarePlus}
            onClick={(event) => {
              setCreatedTicket(undefined);
              setDialogOpener(event.currentTarget);
            }}
          >
            Ask a question
          </Button>
        }
      />
      {createdTicket === undefined ? null : (
        <StatusBanner
          tone="success"
          lead="Message sent."
          action={
            <ButtonLink to={buildSupportTicketPath(createdTicket.ticketId)} variant="secondary">
              View question
            </ButtonLink>
          }
        >
          A person from our support team replies here.
        </StatusBanner>
      )}
      <InlineMessage tone="muted" icon={Info}>
        Your messages to support, newest first. Order questions open on their order page; general
        questions open here.
      </InlineMessage>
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
      {dialogOpener === undefined ? null : (
        <AskQuestionDialog
          returnFocus={{ opener: dialogOpener, fallbackId: ASK_QUESTION_BUTTON_ID }}
          onCreated={(ticket) => {
            setCreatedTicket(ticket);
            setDialogOpener(undefined);
          }}
          onCancel={() => {
            setDialogOpener(undefined);
          }}
        />
      )}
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
