/**
 * Persistent cart navigation entry in the customer's shop bar, showing the current item count.
 */
import { ShoppingCart } from "lucide-react";

import { formatCount, NavItem } from "@/design-system";
import { useCart } from "@/features/shop/api/use-cart";
import { CART_PATH } from "@/features/shop/model/cart-paths";

/**
 * Render the Cart link in the customer bar, displaying the item count once loaded.
 *
 * @returns The navigation link.
 */
export function ShopCartNavItem() {
  const cartQuery = useCart();
  const itemCount = cartQuery.data?.itemCount ?? 0;
  return (
    <NavItem to={CART_PATH} icon={ShoppingCart}>
      {itemCount > 0 ? `Cart (${formatCount(itemCount)})` : "Cart"}
    </NavItem>
  );
}
