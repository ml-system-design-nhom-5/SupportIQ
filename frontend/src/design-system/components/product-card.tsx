/**
 * A product in the catalog grid (shop UI design, Products): the product illustration, the name as a
 * link to the product page, the category, the price, and an optional footer action.
 */
import type { ReactNode } from "react";

import { MoneyText } from "@/design-system/components/money-text";
import { ProductImage } from "@/design-system/components/product-image";
import type { Money } from "@/design-system/format/money";
import { TextLink } from "@/design-system/primitives/text-link";

/** Props of {@link ProductCard}. */
type ProductCardProps = {
  readonly name: string;
  readonly category: string;
  readonly price: Money;
  /** The path of the product's page. */
  readonly href: string;
  /** Optional relative path of the local static product illustration. */
  readonly imagePath?: string;
  /** Optional action slot, such as an add-to-cart control. */
  readonly footer?: ReactNode;
};

/**
 * Render a product card as a list item of the catalog grid.
 *
 * @param props - The name, the category, the price, the product's path, optional image, and
 *   optional footer.
 * @returns The list item.
 */
export function ProductCard({ name, category, price, href, imagePath, footer }: ProductCardProps) {
  return (
    <li className="flex flex-col overflow-hidden rounded-lg border border-border bg-surface shadow-sm">
      <ProductImage size="card" src={imagePath} alt={name} />
      <div className="flex grow flex-col justify-between gap-3 px-4 py-3">
        <div className="flex flex-col gap-1">
          <h2 className="text-base">
            <TextLink to={href} emphasis="strong">
              {name}
            </TextLink>
          </h2>
          <p className="text-sm text-text-muted">{category}</p>
          <p className="text-lg font-semibold text-text">
            <MoneyText money={price} />
          </p>
        </div>
        {footer === undefined ? null : <div className="pt-1">{footer}</div>}
      </div>
    </li>
  );
}
