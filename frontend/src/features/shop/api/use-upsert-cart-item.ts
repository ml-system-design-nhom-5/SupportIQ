/**
 * Add or update one catalog product in the signed-in customer's persistent cart (`upsertShopCartItem`).
 */
import { useMutation, type UseMutationResult, useQueryClient } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import { requestData } from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type Cart, toCart } from "@/features/shop/model/cart";

/** The product ID and target quantity to store in the cart. */
type UpsertCartItemInput = {
  readonly productId: string;
  readonly quantity: number;
};

/**
 * Set the quantity of one product in the cart and update the cached cart on success.
 *
 * @returns The mutation.
 */
export function useUpsertCartItem(): UseMutationResult<Cart, Error, UpsertCartItemInput> {
  const client = useBackendClient();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: UpsertCartItemInput) =>
      requestData(
        () =>
          client.PUT("/v1/shop/cart/items/{product_id}", {
            params: { path: { product_id: input.productId } },
            body: { quantity: input.quantity },
          }),
        toCart,
      ),
    onSuccess: (cart) => {
      queryClient.setQueryData(shopQueryKeys.cart(), cart);
    },
  });
}
