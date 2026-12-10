/**
 * A grid of equal columns: two at phone width and three from the `sm` breakpoint, as the product
 * catalog of the shop design shows. Cells stretch to the height of their row, or keep their own
 * height with `align="start"`. With `align="flow"`, the cells flow down three columns and keep their
 * own height, so cells of different heights leave no holes, as the panels of the Reports page do
 * (visual refresh design, Smaller details of round 1).
 */
import { cva } from "class-variance-authority";
import type { ReactNode } from "react";

const gridVariants = cva("", {
  variants: {
    align: {
      stretch: "grid grid-cols-2 items-stretch gap-3 sm:grid-cols-3 sm:gap-4",
      start: "grid grid-cols-2 items-start gap-3 sm:grid-cols-3 sm:gap-4",
      flow: "columns-2 gap-3 *:mb-3 *:break-inside-avoid sm:columns-3 sm:gap-4 sm:*:mb-4",
    },
  },
});

/** Props of {@link Grid}. */
type GridProps = {
  /** `ul` keeps list semantics for a list of cards. */
  readonly as?: "div" | "ul";
  readonly label?: string;
  /** `stretch` by default: every cell of a row gets the height of the tallest. */
  readonly align?: "stretch" | "start" | "flow";
  readonly children: ReactNode;
};

/**
 * Render a responsive grid.
 *
 * @param props - The element, its label, the alignment, and the cells.
 * @returns The grid.
 */
export function Grid({ as: Element = "div", label, align = "stretch", children }: GridProps) {
  return (
    <Element aria-label={label} className={gridVariants({ align })}>
      {children}
    </Element>
  );
}
