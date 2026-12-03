/**
 * The product image frame: renders the local static product illustration and falls back to a
 * neutral icon if the image fails to load or no path is provided (UI-38, ADR-0040).
 */
import { cva } from "class-variance-authority";
import { Box } from "lucide-react";
import { useState } from "react";

import { Icon } from "@/design-system/primitives/icon";

const productImageVariants = cva(
  "flex items-center justify-center overflow-hidden bg-background text-text-muted",
  {
    variants: {
      size: {
        card: "h-product-card w-full",
        detail: "h-product-detail w-full rounded-md",
        thumbnail: "size-12 shrink-0 rounded-md border border-border",
      },
    },
  },
);

/** `card` in the catalog grid, `detail` on the product page, `thumbnail` in an order or cart line. */
type ProductImageSize = "card" | "detail" | "thumbnail";

/** Props of {@link ProductImage}. */
type ProductImageProps = {
  readonly size: ProductImageSize;
  /** Relative path to the local static image asset, e.g. `/images/products/desktop-fan.svg`. */
  readonly src?: string | undefined;
  /** Accessible alt text; leave omitted or empty for decorative thumbnails. */
  readonly alt?: string | undefined;
};

/**
 * Render the product image or fall back to the neutral box icon when unavailable.
 *
 * @param props - The size, optional asset path, and optional alt text.
 * @returns The image area.
 */
export function ProductImage({ size, src, alt }: ProductImageProps) {
  const [failedSrc, setFailedSrc] = useState<string | undefined>(undefined);
  const hasLoadedImage = src !== undefined && failedSrc !== src;
  if (hasLoadedImage) {
    const resolvedAlt = alt ?? "";
    return (
      <div
        aria-hidden={resolvedAlt === "" ? true : undefined}
        className={productImageVariants({ size })}
      >
        <img
          src={src}
          alt={resolvedAlt}
          className="size-full object-contain"
          onError={() => {
            setFailedSrc(src);
          }}
        />
      </div>
    );
  }
  return (
    <div aria-hidden="true" className={productImageVariants({ size })}>
      <Icon icon={Box} size={size === "thumbnail" ? "sm" : "lg"} />
    </div>
  );
}
