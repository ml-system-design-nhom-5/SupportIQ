/**
 * A button that opens a list of filters, each a checkbox item, in named sections, on Radix
 * DropdownMenu (UI-31; inbox search and filters design). The button shows how many filters are on,
 * and the list ends with Clear filters while any is on. Choosing an item keeps the list open, so
 * staff can choose several. Enter, Space, or the down arrow opens it, the arrow keys move between
 * the items, Escape closes it, and the focus returns to the button.
 */
import * as DropdownMenuPrimitive from "@radix-ui/react-dropdown-menu";
import { Check, ListFilter, X } from "lucide-react";
import { Fragment } from "react";

import { Button } from "@/design-system/primitives/button";
import { Icon } from "@/design-system/primitives/icon";
import { MENU_CONTENT_CLASSES, MENU_ITEM_CLASSES } from "@/design-system/primitives/menu-item";

/** One filter of a {@link FilterMenu}. */
export type FilterOption<Value extends string> = {
  readonly value: Value;
  readonly label: string;
  readonly isChecked: boolean;
};

/** A named section of a {@link FilterMenu}. */
export type FilterSection<Value extends string> = {
  readonly name: string;
  readonly options: readonly FilterOption<Value>[];
};

/** Props of {@link FilterMenu}. */
type FilterMenuProps<Value extends string> = {
  /** The sections, in the order of the list. */
  readonly sections: readonly FilterSection<Value>[];
  readonly onToggle: (value: Value) => void;
  readonly onClear: () => void;
};

/**
 * Render the Filters button and its list.
 *
 * @param props - The sections, the toggle handler, and the clear handler.
 * @returns The button; the list opens in a portal.
 */
export function FilterMenu<Value extends string>({
  sections,
  onToggle,
  onClear,
}: FilterMenuProps<Value>) {
  const count = sections.reduce(
    (total, section) => total + section.options.filter((option) => option.isChecked).length,
    0,
  );
  return (
    // Not modal, as in the WAI-ARIA menu button pattern (axe aria-hidden-focus, UI-32).
    <DropdownMenuPrimitive.Root modal={false}>
      <DropdownMenuPrimitive.Trigger asChild>
        <Button
          size="md"
          leadingIcon={ListFilter}
          aria-label={count === 0 ? "Filters" : `Filters, ${String(count)} on`}
        >
          {count === 0 ? "Filters" : `Filters (${String(count)})`}
        </Button>
      </DropdownMenuPrimitive.Trigger>
      <DropdownMenuPrimitive.Portal>
        <DropdownMenuPrimitive.Content
          align="start"
          sideOffset={4}
          className={`${MENU_CONTENT_CLASSES} max-h-screen overflow-y-auto`}
        >
          {sections.map((section, index) => (
            <Fragment key={section.name}>
              {index === 0 ? null : (
                <DropdownMenuPrimitive.Separator className="my-1 border-t border-border" />
              )}
              <DropdownMenuPrimitive.Group aria-label={section.name}>
                <DropdownMenuPrimitive.Label className="p-2 text-xs text-text-muted">
                  {section.name}
                </DropdownMenuPrimitive.Label>
                {section.options.map((option) => (
                  <DropdownMenuPrimitive.CheckboxItem
                    key={option.value}
                    checked={option.isChecked}
                    className={MENU_ITEM_CLASSES}
                    onSelect={(event) => {
                      event.preventDefault();
                      onToggle(option.value);
                    }}
                  >
                    <span className="flex size-4 items-center justify-center">
                      <DropdownMenuPrimitive.ItemIndicator>
                        <Icon icon={Check} />
                      </DropdownMenuPrimitive.ItemIndicator>
                    </span>
                    {option.label}
                  </DropdownMenuPrimitive.CheckboxItem>
                ))}
              </DropdownMenuPrimitive.Group>
            </Fragment>
          ))}
          {count === 0 ? null : (
            <>
              <DropdownMenuPrimitive.Separator className="my-1 border-t border-border" />
              <DropdownMenuPrimitive.Item className={MENU_ITEM_CLASSES} onSelect={onClear}>
                <Icon icon={X} />
                Clear filters
              </DropdownMenuPrimitive.Item>
            </>
          )}
        </DropdownMenuPrimitive.Content>
      </DropdownMenuPrimitive.Portal>
    </DropdownMenuPrimitive.Root>
  );
}
