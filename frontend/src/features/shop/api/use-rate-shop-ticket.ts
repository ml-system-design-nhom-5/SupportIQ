/**
 * Rate the reply of a ticket (`createShopTicketRating`, ADR-0038). The `Idempotency-Key` belongs
 * to the choice of stars: automatic retries and Try again reuse it, so neither records a second
 * rating (TS-29, ERR-15, reply ratings design, Screens).
 */
import {
  type InfiniteData,
  type QueryClient,
  useMutation,
  type UseMutationResult,
  useQueryClient,
} from "@tanstack/react-query";

import { type BackendClient, useBackendClient } from "@/api/client";
import {
  buildIdempotentWriteKey,
  requestData,
  useWriteAttemptSender,
} from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type ShopTicket, type ShopTicketPage, toShopTicket } from "@/features/shop/model/ticket";

/** A rating to send. */
type NewRating = {
  /** From 1 to 5 stars. */
  readonly stars: number;
  /** Stays until the send succeeds or the stars change. */
  readonly idempotencyKey: string;
};

type TicketListData = InfiniteData<ShopTicketPage, string | undefined>;

/**
 * Send the rating of one ticket's reply.
 *
 * @param ticket - The ticket whose reply the customer rates.
 * @returns The mutation, whose data is the ticket with its rating.
 */
export function useRateShopTicket(
  ticket: Pick<ShopTicket, "ticketId" | "orderId">,
): UseMutationResult<ShopTicket, Error, NewRating> {
  const client = useBackendClient();
  const queryClient = useQueryClient();
  const sendAttempt = useWriteAttemptSender();
  return useMutation({
    mutationKey: buildIdempotentWriteKey("createShopTicketRating"),
    mutationFn: (rating: NewRating) =>
      sendAttempt(rating.idempotencyKey, () => rateShopTicket(client, ticket.ticketId, rating)),
    onSuccess: (rated) => {
      replaceTicketInOrderList(queryClient, rated);
      void queryClient.invalidateQueries({ queryKey: shopQueryKeys.ticketLists() });
    },
  });
}

/**
 * Send `createShopTicketRating`.
 *
 * @param client - The backend client.
 * @param ticketId - The ticket.
 * @param rating - The stars and the key.
 * @returns The ticket with its rating.
 */
function rateShopTicket(
  client: BackendClient,
  ticketId: string,
  rating: NewRating,
): Promise<ShopTicket> {
  return requestData(
    () =>
      client.POST("/v1/shop/tickets/{ticket_id}/rating", {
        params: {
          path: { ticket_id: ticketId },
          header: { "Idempotency-Key": rating.idempotencyKey },
        },
        body: { stars: rating.stars },
      }),
    toShopTicket,
  );
}

/**
 * Show the rated ticket in the cached tickets of its order at once.
 *
 * @param queryClient - The query client.
 * @param rated - The ticket with its rating.
 */
function replaceTicketInOrderList(queryClient: QueryClient, rated: ShopTicket): void {
  queryClient.setQueryData<TicketListData>(
    shopQueryKeys.ticketsOfOrder(rated.orderId),
    (cachedTickets) => {
      if (cachedTickets === undefined) {
        return cachedTickets;
      }
      return {
        ...cachedTickets,
        pages: cachedTickets.pages.map((page) => ({
          ...page,
          tickets: page.tickets.map((listed) =>
            listed.ticketId === rated.ticketId ? rated : listed,
          ),
        })),
      };
    },
  );
}
