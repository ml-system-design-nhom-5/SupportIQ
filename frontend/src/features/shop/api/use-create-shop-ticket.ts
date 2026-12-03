/**
 * Write to support (`createShopTicket`), either about an order or as a general question. The
 * `Idempotency-Key` belongs to the message: automatic retries reuse it, and so does sending the
 * same text again after a failure, so neither creates a second ticket (TS-29, ERR-15, shop UI
 * design, Flow).
 */
import {
  type InfiniteData,
  type QueryClient,
  type QueryKey,
  useMutation,
  type UseMutationResult,
  useQueryClient,
} from "@tanstack/react-query";

import { type BackendClient, useBackendClient } from "@/api/client";
import {
  buildIdempotentWriteKey,
  optionalField,
  requestData,
  useWriteAttemptSender,
} from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type ShopTicket, type ShopTicketPage, toShopTicket } from "@/features/shop/model/ticket";

/** One Send message / Send question: the text and its key. */
type NewShopMessage = {
  readonly message: string;
  /** Stays until the send succeeds or the text changes (shop UI design, Flow). */
  readonly idempotencyKey: string;
};

/** The data of a cached ticket list. */
type TicketListData = InfiniteData<ShopTicketPage, string | undefined>;

/**
 * Create a support ticket, optionally attached to an order. On success the ticket shows at once in
 * the cached lists, and every ticket list reloads.
 *
 * @param orderId - The order, or undefined for a general support question.
 * @returns The mutation; its key gives it the retry policy of idempotent writes.
 */
export function useCreateShopTicket(
  orderId?: string,
): UseMutationResult<ShopTicket, Error, NewShopMessage> {
  const client = useBackendClient();
  const queryClient = useQueryClient();
  const sendAttempt = useWriteAttemptSender();
  return useMutation({
    mutationKey: buildIdempotentWriteKey("createShopTicket"),
    mutationFn: (newMessage: NewShopMessage) =>
      sendAttempt(newMessage.idempotencyKey, () => createShopTicket(client, orderId, newMessage)),
    onSuccess: (ticket) => {
      prependTicketToListCache(queryClient, shopQueryKeys.allTickets(), ticket);
      if (ticket.orderId !== undefined) {
        prependTicketToListCache(queryClient, shopQueryKeys.ticketsOfOrder(ticket.orderId), ticket);
      }
      void queryClient.invalidateQueries({ queryKey: shopQueryKeys.ticketLists() });
    },
  });
}

/**
 * Send the message.
 *
 * @param client - The backend client.
 * @param orderId - The order that the message is about, or undefined for a general question.
 * @param newMessage - The text and the key.
 * @returns The created ticket, or the original one for a retry with the same key.
 */
function createShopTicket(
  client: BackendClient,
  orderId: string | undefined,
  newMessage: NewShopMessage,
): Promise<ShopTicket> {
  return requestData(
    () =>
      client.POST("/v1/shop/tickets", {
        params: { header: { "Idempotency-Key": newMessage.idempotencyKey } },
        body: { ...optionalField("order_id", orderId), message: newMessage.message },
      }),
    toShopTicket,
  );
}

/**
 * Show the new ticket at once at the top of a cached ticket list, before the list loads again.
 *
 * @param queryClient - The query client.
 * @param queryKey - The key of the cached ticket list.
 * @param ticket - The created ticket.
 */
function prependTicketToListCache(
  queryClient: QueryClient,
  queryKey: QueryKey,
  ticket: ShopTicket,
): void {
  queryClient.setQueryData<TicketListData>(queryKey, (cachedTickets) => {
    const [firstPage, ...laterPages] = cachedTickets?.pages ?? [];
    if (cachedTickets === undefined || firstPage === undefined) {
      return cachedTickets;
    }
    const isListed = cachedTickets.pages.some((page) =>
      page.tickets.some((listed) => listed.ticketId === ticket.ticketId),
    );
    if (isListed) {
      return cachedTickets;
    }
    return {
      ...cachedTickets,
      pages: [{ ...firstPage, tickets: [ticket, ...firstPage.tickets] }, ...laterPages],
    };
  });
}
