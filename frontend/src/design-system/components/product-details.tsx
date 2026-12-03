/**
 * The product page panel (shop UI design, Product): the product illustration, the name, the
 * category, the price, the description, and optional cart actions.
 */
import type { ReactNode } from "react";

import { MoneyText } from "@/design-system/components/money-text";
import { ProductImage } from "@/design-system/components/product-image";
import type { Money } from "@/design-system/format/money";

/** Props of {@link ProductDetails}. */
type ProductDetailsProps = {
  readonly name: string;
  readonly category: string;
  readonly price: Money;
  /** Plain text, rendered as text (SEC-22). */
  readonly description: string;
  /** Optional relative path of the local static product illustration. */
  readonly imagePath?: string;
  /** Optional cart actions rendered under the description. */
  readonly actions?: ReactNode;
};

/**
 * Render the product details.
 *
 * @param props - The name, category, price, description, optional image, and optional actions.
 * @returns The panel, with the name as the `h1` of the page.
 */
export function ProductDetails({
  name,
  category,
  price,
  description,
  imagePath,
  actions,
}: ProductDetailsProps) {
  return (
    <article className="grid grid-cols-1 gap-6 rounded-lg border border-border bg-surface p-4 shadow-sm sm:grid-cols-2 sm:p-6">
      <ProductImage size="detail" src={imagePath} alt={name} />
      <div className="flex flex-col gap-4">
        <h1 className="text-xl font-semibold text-text sm:text-2xl">{name}</h1>
        <p className="text-base text-text-muted">{category}</p>
        <p className="text-xl font-semibold text-text">
          <MoneyText money={price} />
        </p>
        <p className="text-base whitespace-pre-wrap text-text">{description}</p>
        {actions ?? null}
      </div>
    </article>
  );
}
