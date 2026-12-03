/**
 * Read the signed-in customer's persistent shopping cart (`getShopCart`).
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import { requestData } from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { type Cart, toCart } from "@/features/shop/model/cart";

/**
 * Fetch the signed-in customer's cart from PostgreSQL.
 *
 * @returns The cart query.
 */
export function useCart(): UseQueryResult<Cart> {
  const client = useBackendClient();
  return useQuery({
    queryKey: shopQueryKeys.cart(),
    queryFn: ({ signal }) =>
      requestData(() => client.GET("/v1/shop/cart", { signal }), toCart),
  });
}
