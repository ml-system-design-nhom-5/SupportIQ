/**
 * A product in the catalog grid (shop UI design, Products): the neutral image, the name, the
 * category, and the price. The whole card is the link to the product page, named by the product
 * name, and its border darkens on hover (visual refresh design, Smaller details of round 1).
 */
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
};

/**
 * Render a product card as a list item of the catalog grid.
 *
 * @param props - The name, the category, the price, and the product's path.
 * @returns The list item.
 */
export function ProductCard({ name, category, price, href }: ProductCardProps) {
  return (
    <li className="relative flex flex-col overflow-hidden rounded-lg border border-border bg-surface transition-colors duration-100 hover:border-border-strong">
      <div className="border-b border-border">
        <ProductImage size="card" />
      </div>
      <div className="flex flex-col gap-1 px-4 py-3">
        <h2 className="text-base">
          <TextLink to={href} emphasis="card">
            {name}
          </TextLink>
        </h2>
        <p className="text-sm text-text-muted">{category}</p>
        <p className="pt-1 text-lg font-semibold text-text tabular-nums">
          <MoneyText money={price} />
        </p>
      </div>
    </li>
  );
}
