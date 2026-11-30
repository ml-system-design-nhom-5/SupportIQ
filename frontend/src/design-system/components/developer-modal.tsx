import { X } from "lucide-react";
import { type ReactNode, useEffect } from "react";

import { Button } from "@/design-system/primitives/button";
import { Heading } from "@/design-system/primitives/heading";
import { Stack } from "@/design-system/primitives/stack";

export type DeveloperModalTab = {
  readonly id: string;
  readonly label: string;
};

export type DeveloperModalProps = {
  readonly isOpen: boolean;
  readonly onClose: () => void;
  readonly title: string;
  readonly headerMeta?: ReactNode;
  readonly tabs: readonly DeveloperModalTab[];
  readonly activeTabId: string;
  readonly onSelectTab: (tabId: string) => void;
  readonly children: ReactNode;
};

/**
 * Large (90vw x 90vh) centered modal with dimmed backdrop, fixed header, tabs, and scrollable body.
 */
export function DeveloperModal({
  isOpen,
  onClose,
  title,
  headerMeta,
  tabs,
  activeTabId,
  onSelectTab,
  children,
}: DeveloperModalProps) {
  useEffect(() => {
    if (!isOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen, onClose]);

  if (!isOpen) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-text/55 p-6"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="flex size-full flex-col overflow-hidden rounded-md border border-border bg-surface text-text shadow-md"
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <header className="flex shrink-0 items-center justify-between gap-4 border-b border-border bg-surface px-6 py-4">
          <Stack gap="1">
            <Heading level={2} size="section">
              {title}
            </Heading>
            {headerMeta !== undefined && (
              <div className="flex flex-wrap items-center gap-3 text-xs text-text-muted">
                {headerMeta}
              </div>
            )}
          </Stack>
          <Button
            type="button"
            variant="secondary"
            aria-label={`Close ${title.toLowerCase()}`}
            onClick={onClose}
          >
            <X size={16} aria-hidden="true" />
            Close
          </Button>
        </header>

        <div
          className="flex shrink-0 gap-1 border-b border-border bg-background px-6"
          role="tablist"
          aria-label="Developer detail sections"
        >
          {tabs.map((tab) => {
            const isSelected = tab.id === activeTabId;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isSelected}
                className={
                  isSelected
                    ? "cursor-pointer border-b-2 border-primary px-4 py-3 text-sm font-semibold text-primary"
                    : "cursor-pointer border-b-2 border-transparent px-4 py-3 text-sm font-medium text-text-muted hover:text-text"
                }
                onClick={() => {
                  onSelectTab(tab.id);
                }}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- scrollable tabpanel needs keyboard focus (axe scrollable-region-focusable) */}
        <div className="flex-1 overflow-y-auto p-6" role="tabpanel" tabIndex={0}>
          {children}
        </div>
      </div>
    </div>
  );
}
