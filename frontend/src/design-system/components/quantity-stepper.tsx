/**
 * Quantity stepper control for shopping cart lines and product detail actions (UI-31).
 */
import { Minus, Plus } from "lucide-react";

import { formatCount } from "@/design-system/format/number";
import { cn } from "@/design-system/primitives/class-names";
import { FOCUS_RING_CLASSES } from "@/design-system/primitives/focus-ring";
import { Icon } from "@/design-system/primitives/icon";

const DEFAULT_MIN_QUANTITY = 1;
const DEFAULT_MAX_QUANTITY = 99;

/** Props of {@link QuantityStepper}. */
type QuantityStepperProps = {
  readonly itemName: string;
  readonly quantity: number;
  readonly min?: number;
  readonly max?: number;
  readonly isDisabled?: boolean;
  readonly onChange: (nextQuantity: number) => void;
};

/**
 * Render an accessible decrement/count/increment stepper for an item quantity.
 *
 * @param props - The item label, current quantity, bounds, disabled flag, and change handler.
 * @returns The stepper group.
 */
export function QuantityStepper({
  itemName,
  quantity,
  min = DEFAULT_MIN_QUANTITY,
  max = DEFAULT_MAX_QUANTITY,
  isDisabled = false,
  onChange,
}: QuantityStepperProps) {
  const canDecrease = !isDisabled && quantity > min;
  const canIncrease = !isDisabled && quantity < max;
  return (
    <div
      role="group"
      aria-label={`Quantity of ${itemName}`}
      className="inline-flex items-center rounded-md border border-border-strong bg-surface"
    >
      <button
        type="button"
        aria-label={`Decrease quantity of ${itemName}`}
        disabled={!canDecrease}
        className={cn(
          "inline-flex size-8 items-center justify-center rounded-l-md text-text hover:bg-background disabled:cursor-not-allowed disabled:opacity-45",
          FOCUS_RING_CLASSES,
        )}
        onClick={() => {
          onChange(quantity - 1);
        }}
      >
        <Icon icon={Minus} size="sm" />
      </button>
      <span aria-live="polite" className="min-w-8 px-2 text-center text-sm font-medium text-text">
        {formatCount(quantity)}
      </span>
      <button
        type="button"
        aria-label={`Increase quantity of ${itemName}`}
        disabled={!canIncrease}
        className={cn(
          "inline-flex size-8 items-center justify-center rounded-r-md text-text hover:bg-background disabled:cursor-not-allowed disabled:opacity-45",
          FOCUS_RING_CLASSES,
        )}
        onClick={() => {
          onChange(quantity + 1);
        }}
      >
        <Icon icon={Plus} size="sm" />
      </button>
    </div>
  );
}
