/**
 * The confirmation of Send reply (UI-17; console UI design, Dialogs, dialog-confirm-send.png): it
 * names the customer, shows the start of the reply, and says that a sent reply cannot be changed.
 * While the AI judge has not checked the draft, it says so first, and confirming it acknowledges
 * that warning (ADR-0045). Only its Send reply sends the reply (FR-04).
 */
import { Send } from "lucide-react";

import {
  ConfirmDialog,
  type DialogReturnFocus,
  DialogWarning,
  ReplyPreview,
} from "@/design-system";
import { PENDING_JUDGMENT_TEXT } from "@/features/console/model/reason-codes";

/** Props of {@link ConfirmSendDialog}. */
type ConfirmSendDialogProps = {
  readonly customerName: string;
  /** The text that the customer receives: the reply fixed when the confirmation opened. */
  readonly body: string;
  /** True when the AI judge has not checked the draft, which the dialog says first. */
  readonly isJudgmentPending: boolean;
  readonly returnFocus: DialogReturnFocus;
  readonly isSending: boolean;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
};

/**
 * Render the confirmation.
 *
 * @param props - The customer, the reply, whether the judgment is pending, the focus target, the
 *   send state, and the handlers.
 * @returns The open dialog.
 */
export function ConfirmSendDialog({
  customerName,
  body,
  isJudgmentPending,
  returnFocus,
  isSending,
  onConfirm,
  onCancel,
}: ConfirmSendDialogProps) {
  return (
    <ConfirmDialog
      isOpen
      text={{
        title: `Send this reply to ${customerName}?`,
        description: (
          <>
            {isJudgmentPending ? <DialogWarning>{PENDING_JUDGMENT_TEXT}</DialogWarning> : null}
            The customer sees it in the shop right away. A sent reply cannot be changed.
            <ReplyPreview text={body} />
          </>
        ),
        descriptionTone: "muted",
        confirmLabel: "Send reply",
        confirmIcon: Send,
        pendingLabel: "Sending…",
        cancelLabel: "Keep editing",
      }}
      returnFocus={returnFocus}
      isPending={isSending}
      onConfirm={onConfirm}
      onCancel={onCancel}
    />
  );
}
