/**
 * A small button that shows only an icon, such as Collapse inbox (console UI design, Column
 * controls). Its name comes from `label`, so assistive technology reads it; the icon is decorative.
 */
import type { LucideIcon } from "lucide-react";
import type { Ref } from "react";

import { cn } from "@/design-system/primitives/class-names";
import { FOCUS_RING_CLASSES } from "@/design-system/primitives/focus-ring";
import { Icon } from "@/design-system/primitives/icon";

/** Props of {@link IconButton}. */
type IconButtonProps = {
  readonly label: string;
  readonly icon: LucideIcon;
  /** Whether the column that the button controls is open; absent for other buttons. */
  readonly isExpanded?: boolean;
  readonly onClick: () => void;
  /**
   * True while the action of the button waits for `backend`. It reads as disabled and ignores
   * activation, but it keeps the keyboard focus, which a disabled button drops (UI-30).
   */
  readonly isPending?: boolean;
  /** The button element, for a script that moves the focus to it (UI-30). */
  readonly ref?: Ref<HTMLButtonElement> | undefined;
};

/**
 * Render the button.
 *
 * @param props - The name, the icon, whether it is expanded, and the click handler.
 * @returns The button.
 */
export function IconButton({
  label,
  icon,
  isExpanded,
  onClick,
  isPending = false,
  ref,
}: IconButtonProps) {
  return (
    <button
      ref={ref}
      type="button"
      aria-label={label}
      aria-expanded={isExpanded}
      aria-disabled={isPending}
      aria-busy={isPending}
      className={cn(
        "inline-flex size-8 items-center justify-center rounded-sm text-text-muted hover:bg-background hover:text-text aria-disabled:cursor-wait aria-disabled:opacity-60",
        FOCUS_RING_CLASSES,
      )}
      onClick={() => {
        if (!isPending) {
          onClick();
        }
      }}
    >
      <Icon icon={icon} size="sm" />
    </button>
  );
}
