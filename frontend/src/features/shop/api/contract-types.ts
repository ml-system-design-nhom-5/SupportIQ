/**
 * The contract types of the shop operations, for the mappings in model/ (TS-09).
 */
import type { components } from "@/api/generated/backend";

/** `ShopProductView`: a product of the read-only catalog. */
export type ShopProductContract = components["schemas"]["ShopProductView"];

/** `ShopProductPage`: one page of `listShopProducts`. */
export type ShopProductPageContract = components["schemas"]["ShopProductPage"];

/** `ShopOrderView`: one of the customer's simulated orders. */
export type ShopOrderContract = components["schemas"]["ShopOrderView"];

/** `ShopOrderPage`: one page of `listShopOrders`. */
export type ShopOrderPageContract = components["schemas"]["ShopOrderPage"];

/** `ShopTicketView`: a customer's ticket as the shop shows it. */
export type ShopTicketContract = components["schemas"]["ShopTicketView"];

/** `ShopTicketPage`: one page of `listShopTickets`. */
export type ShopTicketPageContract = components["schemas"]["ShopTicketPage"];
