/**
 * The public API of the shop feature (ADR-0013, shop UI design): the Products, Product, My orders,
 * Order, and Support screens, the tickets of an order with the message box, the shop name, and
 * the shop paths.
 */
export { CartPage } from "@/features/shop/components/cart-page";
export { OrderPage } from "@/features/shop/components/order-page";
export { OrderSupportSection } from "@/features/shop/components/order-support-section";
export { OrdersPage } from "@/features/shop/components/orders-page";
export { ProductPage } from "@/features/shop/components/product-page";
export { ProductsPage } from "@/features/shop/components/products-page";
export { ShopCartNavItem } from "@/features/shop/components/shop-cart-nav-item";
export { SupportPage } from "@/features/shop/components/support-page";
export { SupportTicketPage } from "@/features/shop/components/support-ticket-page";
export { CART_PATH, CART_ROUTE } from "@/features/shop/model/cart-paths";
export { PRODUCT_ROUTE, PRODUCTS_PATH } from "@/features/shop/model/catalog-paths";
export { ORDER_ROUTE, ORDERS_PATH, ORDERS_ROUTE } from "@/features/shop/model/order-paths";
export { SHOP_NAME } from "@/features/shop/model/shop-title";
export { SUPPORT_PATH, SUPPORT_ROUTE, SUPPORT_TICKET_ROUTE } from "@/features/shop/model/support-paths";
