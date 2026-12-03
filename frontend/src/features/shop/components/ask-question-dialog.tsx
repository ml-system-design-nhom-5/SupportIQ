/**
 * The modal dialog of "Ask a question" on Support (ADR-0041; general support questions design):
 * one message field (`Your question`, 1 to 2,000 characters) without attaching an order or item.
 * Keeps its `Idempotency-Key` across failures until the text changes (TS-29, ERR-15).
 */
import { Send } from "lucide-react";
import { useState } from "react";

import {
  type DialogReturnFocus,
  formatCount,
  FormDialog,
  FormField,
  getFieldDescriptionId,
  TextArea,
} from "@/design-system";
import {
  countContractCharacters,
  getRequestFailure,
  MESSAGE_MAX_LENGTH,
  useFormIdempotencyKey,
} from "@/features/backend-requests";
import { useCreateShopTicket } from "@/features/shop/api/use-create-shop-ticket";
import { ShopSendFailureBanner } from "@/features/shop/components/shop-send-failure-banner";
import type { ShopTicket } from "@/features/shop/model/ticket";

const MESSAGE_INPUT_ID = "ask-question-message";

/** Props of {@link AskQuestionDialog}. */
type AskQuestionDialogProps = {
  readonly returnFocus: DialogReturnFocus;
  readonly onCreated: (ticket: ShopTicket) => void;
  readonly onCancel: () => void;
};

/**
 * Render the Ask a question dialog.
 *
 * @param props - The focus target, the creation handler, and the cancel handler.
 * @returns The modal dialog.
 */
export function AskQuestionDialog({ returnFocus, onCreated, onCancel }: AskQuestionDialogProps) {
  const createTicket = useCreateShopTicket();
  const formKey = useFormIdempotencyKey();
  const [message, setMessage] = useState("");
  const failure = getRequestFailure(createTicket.error);
  const characterCount = countContractCharacters(message);
  const counterText = `${formatCount(characterCount)} / ${formatCount(MESSAGE_MAX_LENGTH)} characters`;
  const isTooLong = characterCount > MESSAGE_MAX_LENGTH;
  const limitError = isTooLong ? `${counterText}. Shorten your message to send it.` : undefined;
  const isSubmitDisabled = message.trim() === "" || isTooLong;

  const handleSubmit = () => {
    if (isSubmitDisabled) {
      return;
    }
    createTicket.mutate(
      { message, idempotencyKey: formKey.getOrCreateKey() },
      {
        onSuccess: (ticket) => {
          formKey.forgetKey();
          onCreated(ticket);
        },
      },
    );
  };

  return (
    <FormDialog
      text={{
        title: "Ask a question",
        description:
          "Each message gets one reply from a person on our support team. No order needs to be attached.",
        descriptionTone: "muted",
        submitLabel: "Send question",
        pendingLabel: "Sending…",
        submitIcon: Send,
      }}
      returnFocus={returnFocus}
      isPending={createTicket.isPending}
      isSubmitDisabled={isSubmitDisabled}
      onSubmit={handleSubmit}
      onCancel={onCancel}
    >
      {failure === undefined ? null : <ShopSendFailureBanner failure={failure} />}
      <FormField
        inputId={MESSAGE_INPUT_ID}
        label="Your question"
        hint={counterText}
        error={limitError}
      >
        <TextArea
          id={MESSAGE_INPUT_ID}
          name="message"
          placeholder="Describe your question."
          value={message}
          readOnly={createTicket.isPending}
          aria-invalid={isTooLong}
          aria-describedby={getFieldDescriptionId({
            inputId: MESSAGE_INPUT_ID,
            hint: counterText,
            error: limitError,
          })}
          onChange={(event) => {
            formKey.forgetKey();
            setMessage(event.target.value);
          }}
        />
      </FormField>
    </FormDialog>
  );
}
