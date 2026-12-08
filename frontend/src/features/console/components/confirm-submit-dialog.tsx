/**
 * The confirmation of Submit for approval while the AI judge has not checked the draft (ADR-0045;
 * deferred runtime judge design, Components and responsibilities): it says that the judge has not
 * checked the draft, and only its Submit for approval submits the reply, with that warning
 * acknowledged. Without a pending judgment, Submit for approval needs no confirmation (UI-17).
 */
import { Clock } from "lucide-react";

import { ConfirmDialog, type DialogReturnFocus, DialogWarning } from "@/design-system";
import { PENDING_JUDGMENT_TEXT } from "@/features/console/model/reason-codes";

/** Props of {@link ConfirmSubmitDialog}. */
type ConfirmSubmitDialogProps = {
  readonly returnFocus: DialogReturnFocus;
  readonly isSubmitting: boolean;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
};

/**
 * Render the confirmation.
 *
 * @param props - The focus target, the submission state, and the handlers.
 * @returns The open dialog.
 */
export function ConfirmSubmitDialog({
  returnFocus,
  isSubmitting,
  onConfirm,
  onCancel,
}: ConfirmSubmitDialogProps) {
  return (
    <ConfirmDialog
      isOpen
      text={{
        title: "Submit this reply for approval?",
        description: (
          <>
            <DialogWarning>{PENDING_JUDGMENT_TEXT}</DialogWarning>A manager checks it and sends it
            to the customer.
          </>
        ),
        descriptionTone: "muted",
        confirmLabel: "Submit for approval",
        confirmIcon: Clock,
        pendingLabel: "Submitting…",
        cancelLabel: "Keep editing",
      }}
      returnFocus={returnFocus}
      isPending={isSubmitting}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  );
}
