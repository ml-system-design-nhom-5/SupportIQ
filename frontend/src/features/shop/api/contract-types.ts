/**
 * The contract types of the shop operations, for the mappings in model/ (TS-09).
 */
import type { components } from "@/api/generated/backend";

type Schemas = components["schemas"];

/** `ShopProductView`: a product of the shop catalog. */
export type ShopProductContract = Schemas["ShopProductView"];

/** `ShopProductPage`: one page of `listShopProducts`. */
export type ShopProductPageContract = Schemas["ShopProductPage"];

/** `ShopCartView`: the signed-in customer's persistent shopping cart. */
export type ShopCartContract = Schemas["ShopCartView"];

/** `ShopCartItemView`: one product line inside the customer's cart. */
export type ShopCartItemContract = Schemas["ShopCartItemView"];

/** `DemoPaymentMethod`: a simulated payment method label selectable at demo checkout. */
export type DemoPaymentMethodContract = Schemas["DemoPaymentMethod"];

/** `UpsertShopCartItemRequest`: body of `upsertShopCartItem`. */
export type UpsertShopCartItemRequestContract = Schemas["UpsertShopCartItemRequest"];

/** `CreateShopOrderRequest`: body of `createShopOrder`. */
export type CreateShopOrderRequestContract = Schemas["CreateShopOrderRequest"];

/** `ShipmentTimelineEvent`: one carrier tracking update on a shipment. */
export type ShipmentTimelineEventContract = Schemas["ShipmentTimelineEvent"];

/** `ShopOrderView`: one of the customer's simulated orders. */
export type ShopOrderContract = Schemas["ShopOrderView"];

/** `ShopOrderPage`: one page of `listShopOrders`. */
export type ShopOrderPageContract = Schemas["ShopOrderPage"];

/** `ShopTicketView`: a customer's ticket as the shop shows it. */
export type ShopTicketContract = Schemas["ShopTicketView"];

/** `ShopTicketPage`: one page of `listShopTickets`. */
export type ShopTicketPageContract = Schemas["ShopTicketPage"];
