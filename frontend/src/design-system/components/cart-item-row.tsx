/**
 * Cart list container and row component rendered on `/shop/cart` (ADR-0040).
 */
import { Trash2 } from "lucide-react";
import type { ReactNode } from "react";

import { MoneyText } from "@/design-system/components/money-text";
import { ProductImage } from "@/design-system/components/product-image";
import { QuantityStepper } from "@/design-system/components/quantity-stepper";
import type { Money } from "@/design-system/format/money";
import { Button } from "@/design-system/primitives/button";
import { TextLink } from "@/design-system/primitives/text-link";

/** Props of {@link CartItemList}. */
type CartItemListProps = {
  readonly children: ReactNode;
};

/** Props of {@link CartItemRow}. */
type CartItemRowProps = {
  readonly name: string;
  readonly href: string;
  readonly imagePath: string;
  readonly unitPrice: Money;
  readonly quantity: number;
  readonly lineTotal: Money;
  readonly isDisabled?: boolean;
  readonly onQuantityChange: (nextQuantity: number) => void;
  readonly onRemove: () => void;
};

/**
 * Render the semantic list of cart items.
 *
 * @param props - The {@link CartItemRow} elements.
 * @returns The list.
 */
export function CartItemList({ children }: CartItemListProps) {
  return (
    <ul aria-label="Cart items" className="flex flex-col">
      {children}
    </ul>
  );
}

/**
 * Render one persistent item row inside the customer's cart.
 *
 * @param props - Item presentation, quantity stepper handler, and remove action.
 * @returns The list item.
 */
export function CartItemRow({
  name,
  href,
  imagePath,
  unitPrice,
  quantity,
  lineTotal,
  isDisabled = false,
  onQuantityChange,
  onRemove,
}: CartItemRowProps) {
  return (
    <li className="flex flex-col gap-3 border-b border-border py-4 last:border-b-0 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 items-center gap-4">
        <ProductImage size="thumbnail" src={imagePath} />
        <div className="flex min-w-0 flex-col gap-1">
          <TextLink to={href} emphasis="strong">
            {name}
          </TextLink>
          <span className="text-sm text-text-muted">
            <MoneyText money={unitPrice} /> each
          </span>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-4 sm:justify-end">
        <QuantityStepper
          itemName={name}
          quantity={quantity}
          isDisabled={isDisabled}
          onChange={onQuantityChange}
        />
        <p className="text-right text-base font-semibold text-text">
          <MoneyText money={lineTotal} />
        </p>
        <Button
          variant="ghost"
          size="sm"
          leadingIcon={Trash2}
          aria-label={`Remove ${name}`}
          disabled={isDisabled}
          onClick={onRemove}
        >
          Remove
        </Button>
      </div>
    </li>
  );
}
