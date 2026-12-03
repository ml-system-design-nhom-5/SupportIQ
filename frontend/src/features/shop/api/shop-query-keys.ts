/**
 * The query keys of the shop feature (TS-19).
 */

/** The one key factory of the shop feature. */
export const shopQueryKeys = {
  all: ["shop"] as const,
  products: () => [...shopQueryKeys.all, "products"] as const,
  product: (productId: string) => [...shopQueryKeys.all, "product", productId] as const,
  cart: () => [...shopQueryKeys.all, "cart"] as const,
  orders: () => [...shopQueryKeys.all, "orders"] as const,
  order: (orderId: string) => [...shopQueryKeys.all, "order", orderId] as const,
  /** Every ticket list: invalidating it reloads the lists of every order and of Support. */
  ticketLists: () => [...shopQueryKeys.all, "tickets"] as const,
  allTickets: () => [...shopQueryKeys.ticketLists(), { orderId: null }] as const,
  ticketsOfOrder: (orderId: string) => [...shopQueryKeys.ticketLists(), { orderId }] as const,
  ticket: (ticketId: string) => [...shopQueryKeys.all, "ticket", ticketId] as const,
};
