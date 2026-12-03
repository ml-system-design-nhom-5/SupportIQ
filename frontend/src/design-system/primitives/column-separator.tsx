/**
 * The splitter between two console columns (console UI design, Column controls): the window
 * splitter of WAI-ARIA, which `react-resizable-panels` renders with the role `separator`,
 * `aria-valuenow`, `aria-valuemin`, `aria-valuemax`, and `aria-controls`. It takes the focus, and
 * the left and right arrow keys move it (UI-30).
 */
import { GripVertical } from "lucide-react";
import type { KeyboardEvent } from "react";
import { Separator } from "react-resizable-panels";

import { cn } from "@/design-system/primitives/class-names";
import { FOCUS_RING_CLASSES } from "@/design-system/primitives/focus-ring";
import { Icon } from "@/design-system/primitives/icon";

/** Props of {@link ColumnSeparator}. */
type ColumnSeparatorProps = {
  /** The name, such as "Resize inbox". */
  readonly label: string;
  /** Handles a key that the library leaves alone, such as Enter for the column after it. */
  readonly onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void;
};

/**
 * Render the splitter.
 *
 * @param props - The name and the key handler.
 * @returns The splitter.
 */
export function ColumnSeparator({ label, onKeyDown }: ColumnSeparatorProps) {
  return (
    <Separator
      aria-label={label}
      className={cn(
        "group relative flex w-4 shrink-0 cursor-col-resize items-center justify-center before:pointer-events-none before:absolute before:inset-y-2 before:left-1/2 before:w-px before:-translate-x-1/2 before:bg-border before:transition-colors before:duration-100 hover:before:bg-border-strong",
        FOCUS_RING_CLASSES,
      )}
      // TODO(#69): inline, because design-system cannot import optionalField (TS-06).
      {...(onKeyDown === undefined ? {} : { onKeyDown })}
    >
      <span className="relative z-10 flex rounded-sm border border-border bg-surface py-1 text-text-muted transition-colors duration-100 group-hover:border-border-strong group-hover:text-text">
        <Icon icon={GripVertical} size="sm" />
      </span>
    </Separator>
  );
}
