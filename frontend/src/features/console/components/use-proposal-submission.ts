/**
 * Submit for approval of the reply area (console UI design, Actions; FR-06; UI-16): one click
 * submits what staff composed for a manager, with no confirmation, because nothing reaches the
 * customer (UI-17 asks it only of Send reply). While the AI judge has not checked the draft, the
 * click opens a confirmation that says so instead, and only its Submit for approval submits, with
 * the warning of the pending judgment acknowledged (ADR-0043). The body is built from the reply
 * area as it is, and the button is disabled while the AI runs or a new suggestion starts, so the
 * proposal is always based on the current suggestion. The confirmation closes without a
 * submission when the suggestion or the pending judgment changes, or Submit for approval becomes
 * disabled, while it is open.
 */
import { useState } from "react";

import { useCreateIdempotencyKey } from "@/features/backend-requests";
import { chooseIdempotencyKey } from "@/features/console/api/keyed-writes";
import { useCreateReplyProposal } from "@/features/console/api/use-create-reply-proposal";
import {
  acknowledgePendingJudgment,
  type ComposerTicket,
  isSamePendingJudgment,
  type PendingJudgment,
} from "@/features/console/model/composer-ticket";
import { findReplyBlock } from "@/features/console/model/reply-block";
import type { ComposerState } from "@/features/console/model/reply-composer";
import { type DatedFailure, readDatedFailure } from "@/features/console/model/reply-failure";
import { buildReplyProposalRequest } from "@/features/console/model/reply-request";

/** The open confirmation of a submission while the judgment of the draft is pending. */
export type OpenSubmitConfirmation = {
  /** The button that opened it, where the focus returns. */
  readonly opener: HTMLElement;
};

/** Submit for approval and its state. */
export type ProposalSubmission = {
  /**
   * Submits the reply for approval, or opens the confirmation while the judgment of the draft is
   * pending; does nothing while it is disabled or sending.
   */
  readonly submit: (opener: HTMLElement) => void;
  /** The confirmation while it is open. */
  readonly submitConfirmation: OpenSubmitConfirmation | undefined;
  /** Submits the reply with the warning of the pending judgment acknowledged. */
  readonly confirmSubmit: () => void;
  /** Closes the confirmation without a submission. */
  readonly cancelSubmit: () => void;
  /** True while the proposal is sending, with its automatic retries. */
  readonly isSubmitting: boolean;
  /** The last failed submission, with when it was sent; undefined after a success. */
  readonly submitFailure: DatedFailure | undefined;
};

/** What the submission reads of the reply area now. */
type ComposedProposal = {
  readonly ticket: ComposerTicket;
  readonly state: ComposerState;
};

/** A confirmation as the hook keeps it. */
type SubmitConfirmation = OpenSubmitConfirmation & {
  /** The suggestion that the proposal is based on. */
  readonly suggestionId: string | undefined;
  /** The pending judgment that the confirmation names. */
  readonly pendingJudgment: PendingJudgment | undefined;
};

/**
 * Keep Submit for approval of a ticket.
 *
 * @param ticketId - The ticket of the address.
 * @param composed - The ticket and what staff composed, as rendered now.
 * @param onSubmitted - Called once the proposal was stored.
 * @returns The handlers, the open confirmation, whether it is sending, and its last failure.
 */
export function useProposalSubmission(
  ticketId: string,
  composed: ComposedProposal,
  onSubmitted: () => void,
): ProposalSubmission {
  const [stored, setConfirmation] = useState<SubmitConfirmation | undefined>(undefined);
  const createProposal = useCreateReplyProposal(ticketId);
  const createIdempotencyKey = useCreateIdempotencyKey();
  const isStale = stored !== undefined && !createProposal.isPending && isOutdated(stored, composed);
  if (isStale) {
    setConfirmation(undefined);
  }
  const confirmation = isStale ? undefined : stored;
  const close = () => {
    setConfirmation(undefined);
  };
  const isBlocked = () => createProposal.isPending || findSubmitBlock(composed) !== undefined;
  const send = (state: ComposerState) => {
    const request = buildReplyProposalRequest(composed.ticket, state);
    const idempotencyKey = chooseIdempotencyKey(request, createProposal, createIdempotencyKey);
    createProposal.mutate(
      { request, idempotencyKey },
      { onSuccess: onSubmitted, onSettled: close },
    );
  };
  return {
    submit: (opener) => {
      if (isBlocked()) {
        return;
      }
      const { ticket, state } = composed;
      if (ticket.pendingJudgment === undefined) {
        send(state);
        return;
      }
      setConfirmation({
        opener,
        suggestionId: ticket.suggestionId,
        pendingJudgment: ticket.pendingJudgment,
      });
    },
    submitConfirmation: confirmation === undefined ? undefined : { opener: confirmation.opener },
    confirmSubmit: () => {
      if (confirmation !== undefined && !isBlocked()) {
        send(acknowledgePendingJudgment(composed.ticket, composed.state));
      }
    },
    cancelSubmit: close,
    isSubmitting: createProposal.isPending,
    submitFailure: readDatedFailure(createProposal, "submit_reply_proposal"),
  };
}

/**
 * Say why Submit for approval is disabled now.
 *
 * @param composed - The reply area as rendered now.
 * @returns The reason, or undefined while it is enabled.
 */
function findSubmitBlock(composed: ComposedProposal): string | undefined {
  return findReplyBlock(composed.ticket, composed.state, "submit_reply_proposal");
}

/**
 * Tell whether an open confirmation no longer names what Submit for approval would submit: a new
 * suggestion replaced the one of the draft, the judgment of the draft changed, or Submit for
 * approval became disabled.
 *
 * @param confirmation - The open confirmation.
 * @param composed - The reply area as rendered now.
 * @returns True when the confirmation must close without a submission.
 */
function isOutdated(confirmation: SubmitConfirmation, composed: ComposedProposal): boolean {
  return (
    confirmation.suggestionId !== composed.ticket.suggestionId ||
    !isSamePendingJudgment(confirmation.pendingJudgment, composed.ticket.pendingJudgment) ||
    findSubmitBlock(composed) !== undefined
  );
}
