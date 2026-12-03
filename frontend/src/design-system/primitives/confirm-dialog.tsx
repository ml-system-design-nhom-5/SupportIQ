/**
 * A confirmation dialog on Radix AlertDialog (UI-31). Radix moves focus into the dialog, keeps it
 * there, and closes on Escape. The dialog opens from a row of a list and has no Radix Trigger, so
 * Radix cannot return the focus; the caller says where it goes (UI-30). A dialog that asks for input
 * is a {@link FormDialog}.
 */
import * as AlertDialogPrimitive from "@radix-ui/react-alert-dialog";
import { cva } from "class-variance-authority";
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/design-system/primitives/button";
import {
  type DialogReturnFocus,
  returnFocusAfterDialog,
} from "@/design-system/primitives/dialog-return-focus";

const descriptionVariants = cva("text-sm", {
  variants: { tone: { default: "text-text", muted: "text-text-muted" } },
});

/** `danger` marks a confirmation whose effect is hard to undo, such as Deactivate. */
export type ConfirmDialogTone = "default" | "danger";

/** The texts of a {@link ConfirmDialog}. */
export type ConfirmDialogText = {
  /** Names the account and the change (UI-45). */
  readonly title: string;
  readonly description: ReactNode;
  /**
   * `muted` gives the description the muted text role, as in the console dialogs
   * (dialog-confirm-send.png); `default` is the text role, as in the admin dialogs.
   */
  readonly descriptionTone?: "default" | "muted";
  /** A verb that names the result (UI-27). */
  readonly confirmLabel: string;
  /** The icon before the confirm label, such as the send icon of Send reply. */
  readonly confirmIcon?: LucideIcon;
  /** Shown on the confirm button while the change is sent. */
  readonly pendingLabel: string;
  /** The button that closes without the change, such as "Keep editing"; "Cancel" by default. */
  readonly cancelLabel?: string;
};

/** Props of {@link ConfirmDialog}. */
export type ConfirmDialogProps = {
  readonly isOpen: boolean;
  readonly text: ConfirmDialogText;
  readonly returnFocus: DialogReturnFocus;
  readonly tone?: ConfirmDialogTone;
  /** True while the change is sent: neither button acts, so it is sent once. */
  readonly isPending: boolean;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
};

/**
 * Render a modal confirmation.
 *
 * @param props - The open state, the texts, the focus target, the tone, and the handlers.
 * @returns The dialog, or nothing while it is closed.
 */
export function ConfirmDialog({
  isOpen,
  text,
  returnFocus,
  tone = "default",
  isPending,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  return (
    <AlertDialogPrimitive.Root
      open={isOpen}
      onOpenChange={(isNowOpen) => {
        if (!isNowOpen && !isPending) {
          onCancel();
        }
      }}
    >
      <AlertDialogPrimitive.Portal>
        <AlertDialogPrimitive.Overlay className="fixed inset-0 z-20 bg-text/40" />
        <AlertDialogPrimitive.Content
          className="fixed top-1/2 left-1/2 z-20 flex w-full max-w-dialog -translate-1/2 flex-col gap-3 rounded-lg border border-border bg-surface-raised p-6 shadow-lg"
          onCloseAutoFocus={(event) => {
            returnFocusAfterDialog(event, returnFocus);
          }}
        >
          <AlertDialogPrimitive.Title className="text-lg font-semibold text-text">
            {text.title}
          </AlertDialogPrimitive.Title>
          <AlertDialogPrimitive.Description
            className={descriptionVariants({ tone: text.descriptionTone ?? "default" })}
          >
            {text.description}
          </AlertDialogPrimitive.Description>
          <div className="flex justify-end gap-2">
            <AlertDialogPrimitive.Cancel asChild>
              <Button variant="secondary" disabled={isPending}>
                {text.cancelLabel ?? "Cancel"}
              </Button>
            </AlertDialogPrimitive.Cancel>
            <Button
              variant={tone === "danger" ? "danger" : "primary"}
              // TODO(#69): inline, because design-system cannot import optionalField (TS-06).
              {...(text.confirmIcon === undefined ? {} : { leadingIcon: text.confirmIcon })}
              isPending={isPending}
              onClick={onConfirm}
            >
              {isPending ? text.pendingLabel : text.confirmLabel}
            </Button>
          </div>
        </AlertDialogPrimitive.Content>
      </AlertDialogPrimitive.Portal>
    </AlertDialogPrimitive.Root>
  );
}
