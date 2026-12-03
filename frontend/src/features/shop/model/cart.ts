/**
 * The view models of the customer's PostgreSQL-backed shopping cart and simulated payment method
 * choices (ADR-0038), mapped from the contract (TS-09).
 */
import type { Money } from "@/design-system";
import { requireMembers, toMoney } from "@/features/backend-requests";
import type {
  DemoPaymentMethodContract,
  ShopCartContract,
  ShopCartItemContract,
} from "@/features/shop/api/contract-types";

/** The simulated payment method labels offered during demo checkout. */
export const demoPaymentMethods: readonly DemoPaymentMethodContract[] = [
  "COD (Cash on Delivery)",
  "MoMo E-Wallet",
  "ZaloPay E-Wallet",
  "VNPay-QR Gateway",
  "Napas ATM Card",
  "Visa Credit Card (*8892)",
  "Mastercard Credit Card (*1244)",
  "Tiki Coins",
  "Kredivo Buy Now Pay Later",
] as const;

/** A simulated payment method label accepted by `createShopOrder`. */
export type DemoPaymentMethod = DemoPaymentMethodContract;

/** One product line in the persistent shopping cart. */
export type CartItem = {
  readonly productId: string;
  readonly name: string;
  readonly imagePath: string;
  readonly unitPrice: Money;
  readonly quantity: number;
  readonly lineTotal: Money;
};

/** The signed-in customer's persistent shopping cart. */
export type Cart = {
  readonly items: readonly CartItem[];
  readonly itemCount: number;
  readonly subtotal: Money;
};

/**
 * Map a contract cart view.
 *
 * @param cart - A `ShopCartView`.
 * @returns The view model.
 */
export function toCart(cart: ShopCartContract): Cart {
  requireMembers(cart, ["items", "item_count", "subtotal"]);
  return {
    items: cart.items.map(toCartItem),
    itemCount: cart.item_count,
    subtotal: toMoney(cart.subtotal),
  };
}

/**
 * Map one line of a contract cart view.
 *
 * @param item - A `ShopCartItemView`.
 * @returns The line view model.
 */
function toCartItem(item: ShopCartItemContract): CartItem {
  requireMembers(item, [
    "product_id",
    "name",
    "image_path",
    "unit_price",
    "quantity",
    "line_total",
  ]);
  return {
    productId: item.product_id,
    name: item.name,
    imagePath: item.image_path,
    unitPrice: toMoney(item.unit_price),
    quantity: item.quantity,
    lineTotal: toMoney(item.line_total),
  };
}
