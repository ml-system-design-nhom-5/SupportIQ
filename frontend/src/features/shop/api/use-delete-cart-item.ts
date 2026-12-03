/**
 * Remove one product from the signed-in customer's persistent cart (`deleteShopCartItem`).
 */
import { useMutation, type UseMutationResult, useQueryClient } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import { requestData } from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type Cart, toCart } from "@/features/shop/model/cart";

/**
 * Remove one item by `productId` and update the cached cart on success.
 *
 * @returns The mutation.
 */
export function useDeleteCartItem(): UseMutationResult<Cart, Error, string> {
  const client = useBackendClient();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (productId: string) =>
      requestData(
        () =>
          client.DELETE("/v1/shop/cart/items/{product_id}", {
            params: { path: { product_id: productId } },
          }),
        toCart,
      ),
    onSuccess: (cart) => {
      queryClient.setQueryData(shopQueryKeys.cart(), cart);
    },
  });
}
