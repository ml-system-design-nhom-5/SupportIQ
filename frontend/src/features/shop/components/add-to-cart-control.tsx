/**
 * Shared add-to-cart control used on product cards and product detail pages (ADR-0038).
 */
import { AlertCircle, Check, ShoppingCart } from "lucide-react";

import {
  Button,
  type ButtonSize,
  type ButtonVariant,
  formatCount,
  InlineMessage,
  Stack,
  TextLink,
} from "@/design-system";
import { describeFailure, getRequestFailure } from "@/features/backend-requests";
import { useCart } from "@/features/shop/api/use-cart";
import { useUpsertCartItem } from "@/features/shop/api/use-upsert-cart-item";
import type { Cart } from "@/features/shop/model/cart";
import { CART_PATH } from "@/features/shop/model/cart-paths";

const MAX_CART_ITEM_QUANTITY = 99;

/** Props of {@link AddToCartControl}. */
type AddToCartControlProps = {
  readonly productId: string;
  readonly productName: string;
  /** Units to add on each click; defaults to `1`. */
  readonly quantityToAdd?: number;
  readonly variant?: ButtonVariant;
  readonly size?: ButtonSize;
  /** Whether to show an inline cart status with a direct link to `/shop/cart`. */
  readonly shouldShowCartLink?: boolean;
};

/**
 * Render an add-to-cart action that increments the item's quantity in PostgreSQL up to 99.
 *
 * @param props - Product ID, display name, desired increment, and button styling props.
 * @returns The button and optional status/error feedback.
 */
export function AddToCartControl({
  productId,
  productName,
  quantityToAdd = 1,
  variant = "secondary",
  size = "md",
  shouldShowCartLink = false,
}: AddToCartControlProps) {
  const cartQuery = useCart();
  const upsertMutation = useUpsertCartItem();
  const currentQuantity = getCartItemQuantity(cartQuery.data, productId);
  const isAtMaxQuantity = currentQuantity >= MAX_CART_ITEM_QUANTITY;
  const nextQuantity = Math.min(MAX_CART_ITEM_QUANTITY, currentQuantity + quantityToAdd);
  const failure = getRequestFailure(upsertMutation.error);

  const buttonLabel = getButtonLabel(upsertMutation.isPending, currentQuantity, shouldShowCartLink);
  const ariaLabel = shouldShowCartLink ? undefined : `Add to cart: ${productName}`;

  return (
    <Stack gap="2">
      <Button
        variant={variant}
        size={size}
        leadingIcon={ShoppingCart}
        aria-label={ariaLabel}
        isPending={upsertMutation.isPending}
        disabled={isAtMaxQuantity}
        onClick={() => {
          upsertMutation.mutate({ productId, quantity: nextQuantity });
        }}
      >
        {buttonLabel}
      </Button>
      <CartItemFeedback
        currentQuantity={currentQuantity}
        shouldShowCartLink={shouldShowCartLink}
        failure={failure}
      />
    </Stack>
  );
}

/**
 * Render inline cart-quantity status and mutation errors under the button.
 *
 * @param props - Current cart quantity, link toggle, and optional request failure.
 * @returns Status and alert messages.
 */
function CartItemFeedback({
  currentQuantity,
  shouldShowCartLink,
  failure,
}: {
  readonly currentQuantity: number;
  readonly shouldShowCartLink: boolean;
  readonly failure: ReturnType<typeof getRequestFailure>;
}) {
  return (
    <>
      {shouldShowCartLink && currentQuantity > 0 ? (
        <InlineMessage tone="success" icon={Check} role="status">
          In cart ({formatCount(currentQuantity)}).{" "}
          <TextLink to={CART_PATH}>View cart</TextLink>
        </InlineMessage>
      ) : null}
      {failure === undefined ? null : (
        <InlineMessage tone="danger" icon={AlertCircle} role="alert">
          {describeFailure(failure).message}
        </InlineMessage>
      )}
    </>
  );
}

function getCartItemQuantity(cart: Cart | undefined, productId: string): number {
  if (cart === undefined) {
    return 0;
  }
  return cart.items.find((item) => item.productId === productId)?.quantity ?? 0;
}

/**
 * Format the visible action label from mutation and current-cart state.
 *
 * @param isPending - Whether an update is in flight.
 * @param currentQuantity - Current quantity of this item in the cart.
 * @param shouldShowCartLink - Whether detailed inline status is rendered separately.
 * @returns Button label.
 */
function getButtonLabel(
  isPending: boolean,
  currentQuantity: number,
  shouldShowCartLink: boolean,
): string {
  if (isPending) {
    return "Adding…";
  }
  if (currentQuantity >= MAX_CART_ITEM_QUANTITY) {
    return "Maximum in cart";
  }
  if (!shouldShowCartLink && currentQuantity > 0) {
    return `Add to cart (${formatCount(currentQuantity)} in cart)`;
  }
  return "Add to cart";
}
