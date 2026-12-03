/**
 * The 48 px rail of a collapsed console column (console UI design, Column controls): the button
 * that opens the column, a mark of something that the column hides, and the icon of the column,
 * which is decorative. A mark has a name, so it never relies on color alone (UI-11). The layout
 * names the column with the landmark around the rail, which stays the same open or collapsed.
 */
import type { LucideIcon } from "lucide-react";
import { type Ref, type RefObject, useLayoutEffect, useRef } from "react";

import { Icon } from "@/design-system/primitives/icon";
import { IconButton } from "@/design-system/primitives/icon-button";

/** A mark on the rail, such as the staff note of a collapsed AI sidebar. */
export type ColumnRailMark = {
  readonly label: string;
  readonly icon: LucideIcon;
};

/** Props of {@link ColumnRail}. */
type ColumnRailProps = {
  /** The name of the open button, such as "Open inbox". */
  readonly openLabel: string;
  readonly openIcon: LucideIcon;
  /** The icon of the column. */
  readonly icon: LucideIcon;
  /** Absent, or undefined, for a rail without a mark. */
  readonly mark?: ColumnRailMark | undefined;
  readonly onOpen: () => void;
  /** The open button, for a script that moves the focus to it (UI-30). */
  readonly openButtonRef?: Ref<HTMLButtonElement>;
};

/**
 * Render the rail.
 *
 * @param props - The name of the open button, the icons, the mark, and the open handler.
 * @returns The rail.
 */
export function ColumnRail({
  openLabel,
  openIcon,
  icon,
  mark,
  onOpen,
  openButtonRef,
}: ColumnRailProps) {
  return (
    <div className="flex h-full flex-col items-center gap-3 py-3">
      <IconButton
        ref={openButtonRef}
        label={openLabel}
        icon={openIcon}
        isExpanded={false}
        onClick={onOpen}
      />
      {mark === undefined ? null : (
        <span
          role="img"
          aria-label={mark.label}
          title={mark.label}
          className="flex rounded-full border border-ai/35 bg-ai-subtle p-1 text-ai"
        >
          <Icon icon={mark.icon} size="sm" />
        </span>
      )}
      <Icon icon={icon} tone="muted" />
    </div>
  );
}

/** The refs that {@link useRailFocus} needs. */
type RailFocus = {
  /** The element that holds the open column. */
  readonly columnRef: RefObject<HTMLElement | null>;
  /** The open button of the rail. */
  readonly openButtonRef: RefObject<HTMLButtonElement | null>;
};

/**
 * Give the focus to the open button of a rail when an open column that held the focus collapses
 * (console UI design, Narrow windows; UI-30). The content of the column is gone then, so the focus
 * would fall back to the page. The focus stays where it is when it was not in the column.
 *
 * @param isCollapsed - Whether the column shows its rail.
 * @returns The refs of the element that holds the column and of the open button of the rail.
 */
export function useRailFocus(isCollapsed: boolean): RailFocus {
  const columnRef = useRef<HTMLElement>(null);
  const openButtonRef = useRef<HTMLButtonElement>(null);
  const wasOpenRef = useRef(!isCollapsed);
  const hadFocusRef = useRef(false);
  useLayoutEffect(() => {
    // The content of a column that collapses leaves without a focus event, so the last element
    // that took the focus tells whether the column held it.
    const recordFocus = (event: FocusEvent) => {
      hadFocusRef.current =
        event.target instanceof Node && (columnRef.current?.contains(event.target) ?? false);
    };
    document.addEventListener("focusin", recordFocus);
    return () => {
      document.removeEventListener("focusin", recordFocus);
    };
  }, []);
  useLayoutEffect(() => {
    if (
      isCollapsed &&
      wasOpenRef.current &&
      hadFocusRef.current &&
      document.activeElement === document.body
    ) {
      openButtonRef.current?.focus();
    }
    wasOpenRef.current = !isCollapsed;
  }, [isCollapsed]);
  return { columnRef, openButtonRef };
}
