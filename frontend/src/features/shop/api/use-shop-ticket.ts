/**
 * Read one of the customer's support tickets (`getShopTicket`). The page loads it again in the
 * background when the window regains focus so a staff reply appears without polling (shop UI
 * design, Alternatives considered).
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import { requestData } from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type ShopTicket, toShopTicket } from "@/features/shop/model/ticket";

/**
 * Read one support ticket of the signed-in customer.
 *
 * @param ticketId - The `ticket_id` from the address.
 * @returns The query of the ticket; a `404` means that it does not exist or is another customer's
 *   (SEC-17).
 */
export function useShopTicket(ticketId: string): UseQueryResult<ShopTicket> {
  const client = useBackendClient();
  return useQuery({
    queryKey: shopQueryKeys.ticket(ticketId),
    queryFn: ({ signal }) =>
      requestData(
        () =>
          client.GET("/v1/shop/tickets/{ticket_id}", {
            params: { path: { ticket_id: ticketId } },
            signal,
          }),
        toShopTicket,
      ),
    refetchOnWindowFocus: true,
  });
}
