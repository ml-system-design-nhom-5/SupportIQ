/**
 * The public API of the shop feature (ADR-0013, shop UI design): the Products, Product, My orders,
 * Order, and Support screens, the tickets of an order with the message box, the shop name, and
 * the shop paths.
 */
export type { OrderPageProps } from "@/features/shop/components/order-page";
export { OrderPage } from "@/features/shop/components/order-page";
export type { OrderSupportSectionProps } from "@/features/shop/components/order-support-section";
export { OrderSupportSection } from "@/features/shop/components/order-support-section";
export { OrdersPage } from "@/features/shop/components/orders-page";
export type { ProductPageProps } from "@/features/shop/components/product-page";
export { ProductPage } from "@/features/shop/components/product-page";
export { ProductsPage } from "@/features/shop/components/products-page";
export { SupportPage } from "@/features/shop/components/support-page";
export { PRODUCT_ROUTE, PRODUCTS_PATH } from "@/features/shop/model/catalog-paths";
export { ORDER_ROUTE, ORDERS_PATH, ORDERS_ROUTE } from "@/features/shop/model/order-paths";
export { SHOP_NAME } from "@/features/shop/model/shop-title";
export { SUPPORT_PATH, SUPPORT_ROUTE } from "@/features/shop/model/support-paths";
