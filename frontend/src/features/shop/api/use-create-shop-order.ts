/**
 * Convert the signed-in customer's cart into a simulated demo order (`createShopOrder`), carrying
 * an `Idempotency-Key` so retries never place a duplicate order (TS-29, ERR-15).
 */
import { useMutation, type UseMutationResult, useQueryClient } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import {
  buildIdempotentWriteKey,
  requestData,
  useWriteAttemptSender,
} from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import type { DemoPaymentMethod } from "@/features/shop/model/cart";
import { type Order, toOrder } from "@/features/shop/model/order";

/** The payment method and idempotency key for placing a demo order. */
type CreateShopOrderInput = {
  readonly paymentMethod: DemoPaymentMethod;
  readonly idempotencyKey: string;
};

/**
 * Place a simulated demo order from the current cart.
 *
 * @returns The mutation, using the idempotent write retry policy.
 */
export function useCreateShopOrder(): UseMutationResult<Order, Error, CreateShopOrderInput> {
  const client = useBackendClient();
  const queryClient = useQueryClient();
  const sendAttempt = useWriteAttemptSender();
  return useMutation({
    mutationKey: buildIdempotentWriteKey("createShopOrder"),
    mutationFn: (input: CreateShopOrderInput) =>
      sendAttempt(input.idempotencyKey, () =>
        requestData(
          () =>
            client.POST("/v1/shop/orders", {
              params: { header: { "Idempotency-Key": input.idempotencyKey } },
              body: { payment_method: input.paymentMethod },
            }),
          toOrder,
        ),
      ),
    onSuccess: (order) => {
      queryClient.setQueryData(shopQueryKeys.order(order.orderId), order);
      void queryClient.invalidateQueries({ queryKey: shopQueryKeys.cart() });
      void queryClient.invalidateQueries({ queryKey: shopQueryKeys.orders() });
    },
  });
}
