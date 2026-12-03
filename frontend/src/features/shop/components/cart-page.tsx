/**
 * The shopping cart and simulated demo checkout screen (`/shop/cart`, ADR-0040).
 */
import { ShoppingCart } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import {
  ButtonLink,
  CartCheckoutPanel,
  CartItemList,
  CartItemRow,
  PageHeader,
  Panel,
  PanelHeader,
  PanelSection,
  Skeleton,
  Stack,
  StateMessage,
  VisuallyHidden,
} from "@/design-system";
import {
  FailureBanner,
  getRequestFailure,
  useFormIdempotencyKey,
} from "@/features/backend-requests";
import { AreaLoadFailure } from "@/features/session";
import { useCart } from "@/features/shop/api/use-cart";
import { useCreateShopOrder } from "@/features/shop/api/use-create-shop-order";
import { useDeleteCartItem } from "@/features/shop/api/use-delete-cart-item";
import { useUpsertCartItem } from "@/features/shop/api/use-upsert-cart-item";
import {
  type Cart,
  type DemoPaymentMethod,
  demoPaymentMethods,
} from "@/features/shop/model/cart";
import { buildProductPath, PRODUCTS_PATH } from "@/features/shop/model/catalog-paths";
import { buildOrderPath } from "@/features/shop/model/order-paths";
import { buildShopTitle } from "@/features/shop/model/shop-title";

const paymentMethodOptions = demoPaymentMethods.map((method) => ({
  value: method,
  label: method,
}));

const DEFAULT_PAYMENT_METHOD: DemoPaymentMethod = "COD (Cash on Delivery)";

/**
 * Render the Shopping cart screen.
 *
 * @returns The cart items, simulated checkout panel, empty state, or error state.
 */
export function CartPage() {
  const cartQuery = useCart();
  const loadFailure = getRequestFailure(cartQuery.error);

  if (cartQuery.data === undefined && loadFailure !== undefined) {
    return (
      <AreaLoadFailure
        area="shop"
        title="Your cart could not be loaded"
        failure={loadFailure}
        headingLevel={1}
        isRetrying={cartQuery.isFetching}
        onRetry={() => {
          void cartQuery.refetch();
        }}
      />
    );
  }

  return (
    <Stack gap="6">
      <title>{buildShopTitle("Cart")}</title>
      <PageHeader
        title="Shopping cart"
        meta="Saved in PostgreSQL — simulated checkout creates a demo order only"
      />
      {cartQuery.data === undefined ? <CartLoading /> : <CartLoadedContent cart={cartQuery.data} />}
    </Stack>
  );
}

/**
 * Render the loaded cart body (either empty call-to-action or persistent items and checkout).
 *
 * @param props - The loaded cart view model.
 * @returns Empty state or items panel with simulated checkout.
 */
function CartLoadedContent({ cart }: { readonly cart: Cart }) {
  const upsertMutation = useUpsertCartItem();
  const deleteMutation = useDeleteCartItem();
  const createOrderMutation = useCreateShopOrder();
  const idempotencyKey = useFormIdempotencyKey();
  const navigate = useNavigate();
  const [selectedPaymentMethod, setSelectedPaymentMethod] =
    useState<DemoPaymentMethod>(DEFAULT_PAYMENT_METHOD);

  if (cart.items.length === 0) {
    return (
      <StateMessage
        icon={ShoppingCart}
        headingLevel={2}
        title="Your cart is empty."
        description="Browse the catalog to add items to your demo cart."
        actions={
          <ButtonLink to={PRODUCTS_PATH} size="lg">
            Browse products
          </ButtonLink>
        }
      />
    );
  }

  const itemMutationFailure = getRequestFailure(upsertMutation.error ?? deleteMutation.error);
  const orderMutationFailure = getRequestFailure(createOrderMutation.error);
  const isUpdatingItems =
    upsertMutation.isPending || deleteMutation.isPending || createOrderMutation.isPending;

  return (
    <Stack gap="6">
      {itemMutationFailure === undefined ? null : (
        <FailureBanner lead="Your cart could not be updated." failure={itemMutationFailure} />
      )}
      <Panel as="section" label="Cart items">
        <PanelHeader icon={ShoppingCart} level={2} title="Items in your cart" />
        <PanelSection>
          <CartItemList>
            {cart.items.map((item) => (
              <CartItemRow
                key={item.productId}
                name={item.name}
                href={buildProductPath(item.productId)}
                imagePath={item.imagePath}
                unitPrice={item.unitPrice}
                quantity={item.quantity}
                lineTotal={item.lineTotal}
                isDisabled={isUpdatingItems}
                onQuantityChange={(nextQuantity) => {
                  upsertMutation.mutate({ productId: item.productId, quantity: nextQuantity });
                }}
                onRemove={() => {
                  deleteMutation.mutate(item.productId);
                }}
              />
            ))}
          </CartItemList>
        </PanelSection>
      </Panel>
      <CartCheckoutPanel
        itemCount={cart.itemCount}
        subtotal={cart.subtotal}
        paymentMethodOptions={paymentMethodOptions}
        selectedPaymentMethod={selectedPaymentMethod}
        onSelectPaymentMethod={(nextValue) => {
          const matched = demoPaymentMethods.find((method) => method === nextValue);
          if (matched !== undefined) {
            setSelectedPaymentMethod(matched);
            idempotencyKey.forgetKey();
          }
        }}
        isPending={createOrderMutation.isPending}
        errorBanner={
          orderMutationFailure === undefined ? undefined : (
            <FailureBanner
              lead="Your demo order could not be placed."
              failure={orderMutationFailure}
            />
          )
        }
        onPlaceOrder={() => {
          createOrderMutation.mutate(
            {
              paymentMethod: selectedPaymentMethod,
              idempotencyKey: idempotencyKey.getOrCreateKey(),
            },
            {
              onSuccess: (order) => {
                idempotencyKey.forgetKey();
                void navigate(buildOrderPath(order.orderId));
              },
            },
          );
        }}
      />
    </Stack>
  );
}

/**
 * Render skeletons while the initial cart query loads (UI-24).
 *
 * @returns Skeleton placeholders.
 */
function CartLoading() {
  return (
    <Stack gap="4">
      <p role="status">
        <VisuallyHidden>Loading your cart…</VisuallyHidden>
      </p>
      <Skeleton width="full" height="block" />
      <Skeleton width="half" />
    </Stack>
  );
}
