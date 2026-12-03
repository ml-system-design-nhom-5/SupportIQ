/**
 * The detail screen of a customer support ticket (`/shop/support/{ticket_id}`, ADR-0041;
 * general support questions design): shows the question, status, and staff reply when replied,
 * reloading on window focus without polling. Order-attached tickets also offer a link to their
 * order.
 */
import { Search } from "lucide-react";

import {
  Breadcrumbs,
  ButtonLink,
  PageHeader,
  presentationByShopTicketStatus,
  Skeleton,
  Stack,
  StateMessage,
  TicketItem,
  VisuallyHidden,
} from "@/design-system";
import {
  categorizeFailure,
  getRequestFailure,
  optionalField,
  type RequestFailure,
} from "@/features/backend-requests";
import { AreaLoadFailure } from "@/features/session";
import { useShopTicket } from "@/features/shop/api/use-shop-ticket";
import { buildOrderPath } from "@/features/shop/model/order-paths";
import { buildShopTitle } from "@/features/shop/model/shop-title";
import { SUPPORT_PATH } from "@/features/shop/model/support-paths";
import { buildTicketAnchorId, type ShopTicket } from "@/features/shop/model/ticket";

/** Props of {@link SupportTicketPage}. */
type SupportTicketPageProps = {
  /** The `ticket_id` from the address. */
  readonly ticketId: string;
};

/** Props of {@link SupportTicketLoadFailure}. */
type SupportTicketLoadFailureProps = {
  readonly failure: RequestFailure;
  readonly isRetrying: boolean;
  readonly onRetry: () => void;
};

/**
 * Render the Support ticket screen.
 *
 * @param props - The ticket ID from the URL.
 * @returns The screen in the state of its data.
 */
export function SupportTicketPage({ ticketId }: SupportTicketPageProps) {
  const ticketQuery = useShopTicket(ticketId);
  const failure = getRequestFailure(ticketQuery.error);
  const ticket = ticketQuery.data;

  if (ticket === undefined && failure !== undefined) {
    return (
      <SupportTicketLoadFailure
        failure={failure}
        isRetrying={ticketQuery.isFetching}
        onRetry={() => {
          void ticketQuery.refetch();
        }}
      />
    );
  }
  return (
    <Stack gap="6">
      <title>{buildShopTitle(`Question ${ticketId}`)}</title>
      <Breadcrumbs
        steps={[
          { label: "Support", to: SUPPORT_PATH },
          { label: ticketId, isIdentifier: true },
        ]}
      />
      {ticket === undefined ? <SupportTicketLoading /> : <SupportTicketContent ticket={ticket} />}
    </Stack>
  );
}

/**
 * Render the loading skeleton of a support question (UI-24).
 *
 * @returns Skeletons in the place of the title and the ticket bubbles.
 */
function SupportTicketLoading() {
  return (
    <Stack gap="4">
      <p role="status">
        <VisuallyHidden>Loading your question…</VisuallyHidden>
      </p>
      <Skeleton width="half" />
      <Skeleton width="full" height="block" />
    </Stack>
  );
}

/**
 * Render the failure state when the question could not load: not found on `404` (including
 * another customer's ticket, SEC-17), permission denied on `403`, or technical retry state.
 *
 * @param props - The failure and retry callback.
 * @returns The state message.
 */
function SupportTicketLoadFailure({ failure, isRetrying, onRetry }: SupportTicketLoadFailureProps) {
  if (categorizeFailure(failure) === "not_found") {
    return (
      <StateMessage
        icon={Search}
        headingLevel={1}
        title="This question was not found"
        description="It may not exist, or it belongs to another account."
        actions={
          <ButtonLink to={SUPPORT_PATH} size="lg">
            Back to Support
          </ButtonLink>
        }
      />
    );
  }
  return (
    <AreaLoadFailure
      area="shop"
      title="This question could not be loaded"
      failure={failure}
      headingLevel={1}
      isRetrying={isRetrying}
      onRetry={onRetry}
    />
  );
}

/**
 * Render the loaded ticket header and single-thread conversation (`TicketItem`).
 *
 * @param props - The loaded shop ticket.
 * @returns The header and message thread.
 */
function SupportTicketContent({ ticket }: { readonly ticket: ShopTicket }) {
  return (
    <>
      <PageHeader
        title={ticket.orderId === undefined ? "General question" : "Question about order"}
        {...(ticket.orderId === undefined
          ? {}
          : {
              action: (
                <ButtonLink
                  to={buildOrderPath(ticket.orderId, buildTicketAnchorId(ticket.ticketId))}
                  variant="secondary"
                  size="lg"
                  width="full-on-phone"
                >
                  View order
                </ButtonLink>
              ),
            })}
      />
      <Stack as="ul" gap="6" label="Your question">
        <TicketItem
          anchorId={buildTicketAnchorId(ticket.ticketId)}
          ticketId={ticket.ticketId}
          status={presentationByShopTicketStatus[ticket.status]}
          message={ticket.message}
          createdAt={ticket.createdAt}
          {...optionalField("reply", ticket.reply)}
        />
      </Stack>
    </>
  );
}
