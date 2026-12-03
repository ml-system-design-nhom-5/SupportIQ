/**
 * The paths of the Cart screen (`/shop/cart`, ADR-0040).
 */
import { rootPathByArea } from "@/features/session";

/** The route of the Cart screen, relative to the shop root. */
export const CART_ROUTE = "cart";

/** The path of the Cart screen. */
export const CART_PATH = `${rootPathByArea.shop}/${CART_ROUTE}`;
