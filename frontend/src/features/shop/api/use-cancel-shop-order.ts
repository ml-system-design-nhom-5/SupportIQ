/**
 * Cancel an eligible `processing` order (`cancelShopOrder`), carrying an `Idempotency-Key`
 * (TS-29, ERR-15, ADR-0038).
 */
import { useMutation, type UseMutationResult, useQueryClient } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import {
  buildIdempotentWriteKey,
  requestData,
  useWriteAttemptSender,
} from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type Order, toOrder } from "@/features/shop/model/order";

/** The key for cancelling the order. */
type CancelShopOrderInput = {
  readonly idempotencyKey: string;
};

/**
 * Cancel an order belonging to the signed-in customer.
 *
 * @param orderId - The order ID.
 * @returns The mutation, using the idempotent write retry policy.
 */
export function useCancelShopOrder(
  orderId: string,
): UseMutationResult<Order, Error, CancelShopOrderInput> {
  const client = useBackendClient();
  const queryClient = useQueryClient();
  const sendAttempt = useWriteAttemptSender();
  return useMutation({
    mutationKey: buildIdempotentWriteKey("cancelShopOrder"),
    mutationFn: (input: CancelShopOrderInput) =>
      sendAttempt(input.idempotencyKey, () =>
        requestData(
          () =>
            client.POST("/v1/shop/orders/{order_id}/cancellations", {
              params: {
                header: { "Idempotency-Key": input.idempotencyKey },
                path: { order_id: orderId },
              },
            }),
          toOrder,
        ),
      ),
    onSuccess: (order) => {
      queryClient.setQueryData(shopQueryKeys.order(orderId), order);
      void queryClient.invalidateQueries({ queryKey: shopQueryKeys.orders() });
    },
  });
}
