/**
 * A large modal with tabs for developer views (UI-35), on Radix Dialog (UI-31). Radix moves the
 * focus into the dialog, keeps it there, closes it on Escape or a click outside, and returns the
 * focus to its trigger (UI-30). The tabs are Radix Tabs: one tab stop, and the arrow keys, Home,
 * and End move between the tabs and select them.
 */
import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { X } from "lucide-react";
import { type ReactElement, type ReactNode, useState } from "react";

import { Button } from "@/design-system/primitives/button";
import { Stack } from "@/design-system/primitives/stack";

/** One tab of a {@link DeveloperModal}, with the content of its panel. */
export type DeveloperModalTab = {
  readonly id: string;
  readonly label: string;
  readonly content: ReactNode;
};

/** Props of {@link DeveloperModal}. */
export type DeveloperModalProps = {
  /** The button that opens the modal; the focus returns to it when the modal closes. */
  readonly trigger: ReactElement;
  readonly isOpen: boolean;
  readonly onOpenChange: (isOpen: boolean) => void;
  readonly title: string;
  /** Identifiers under the title, such as the ticket and the trace. */
  readonly headerMeta?: ReactNode;
  /** Messages above the content of every tab, such as a loading or an error banner. */
  readonly banner?: ReactNode;
  /** The tabs, at least one; the first is selected when the modal opens. */
  readonly tabs: readonly [DeveloperModalTab, ...DeveloperModalTab[]];
};

/** Classes of a tab; Radix marks the selected one with `data-state="active"`. */
const tabClass =
  "cursor-pointer border-b-2 border-transparent px-4 py-3 text-sm font-medium text-text-muted hover:text-text data-[state=active]:border-primary data-[state=active]:font-semibold data-[state=active]:text-primary";

/**
 * Render the trigger and, while open, the modal with its tabs.
 *
 * @param props - The trigger, the open state, the title, the header, the banner, and the tabs.
 * @returns The trigger and the modal.
 */
export function DeveloperModal({
  trigger,
  isOpen,
  onOpenChange,
  title,
  headerMeta,
  banner,
  tabs,
}: DeveloperModalProps) {
  const [selectedId, setSelectedId] = useState(tabs[0].id);

  return (
    <DialogPrimitive.Root
      open={isOpen}
      onOpenChange={(isNowOpen) => {
        if (isNowOpen) {
          setSelectedId(tabs[0].id);
        }
        onOpenChange(isNowOpen);
      }}
    >
      <DialogPrimitive.Trigger asChild>{trigger}</DialogPrimitive.Trigger>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-text/55" />
        <DialogPrimitive.Content
          className="fixed inset-6 z-50 flex flex-col overflow-hidden rounded-md border border-border bg-surface text-text shadow-md"
          aria-describedby={undefined}
        >
          <header className="flex shrink-0 items-center justify-between gap-4 border-b border-border bg-surface px-6 py-4">
            <Stack gap="1">
              <DialogPrimitive.Title className="text-lg font-semibold text-text">
                {title}
              </DialogPrimitive.Title>
              {headerMeta === undefined ? null : (
                <div className="flex flex-wrap items-center gap-3 text-xs text-text-muted">
                  {headerMeta}
                </div>
              )}
            </Stack>
            <DialogPrimitive.Close asChild>
              <Button variant="secondary" leadingIcon={X}>
                Close
              </Button>
            </DialogPrimitive.Close>
          </header>

          <TabsPrimitive.Root
            className="flex min-h-0 flex-1 flex-col"
            value={selectedId}
            onValueChange={setSelectedId}
          >
            <TabsPrimitive.List
              className="flex shrink-0 gap-1 border-b border-border bg-background px-6"
              aria-label={`${title} sections`}
            >
              {tabs.map((tab) => (
                <TabsPrimitive.Trigger key={tab.id} value={tab.id} className={tabClass}>
                  {tab.label}
                </TabsPrimitive.Trigger>
              ))}
            </TabsPrimitive.List>
            {tabs.map((tab) => (
              // Radix gives the panel `tabIndex={0}`, so a panel that scrolls takes the focus.
              <TabsPrimitive.Content
                key={tab.id}
                value={tab.id}
                className="flex-1 overflow-y-auto p-6"
              >
                <Stack gap="4">
                  {banner}
                  {tab.content}
                </Stack>
              </TabsPrimitive.Content>
            ))}
          </TabsPrimitive.Root>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
