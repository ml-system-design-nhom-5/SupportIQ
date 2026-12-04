/**
 * The deferred judgment of a ready draft (ADR-0043; deferred runtime judge design), mapped from
 * `DraftJudgmentView` and `SentDraftJudgment` (TS-09). While the AI judge has not checked the
 * draft, its warning `judge_pending` is acknowledged through the confirmation of Send reply or
 * Submit for approval, never with a checkbox. A verdict other than `pass` carries a warning that
 * staff acknowledge in the warning list, like the warnings of the analysis (UI-18). Each status
 * has its own `warning_id`, so an acknowledgement never covers a verdict that arrived since. A
 * status that this version does not know is `pending` (CON-22). The staff note is Confidential:
 * shown, never logged.
 */
import type { DraftJudgmentStatusName } from "@/design-system";
import { optionalField, requireMembers } from "@/features/backend-requests";
import type {
  DraftJudgmentContract,
  DraftJudgmentStatusContract,
  SentDraftJudgmentContract,
} from "@/features/console/api/contract-types";
import { type SuggestionWarning, toSuggestionWarning } from "@/features/console/model/reason-codes";

/** The statuses of the contract. */
const draftJudgmentStatuses = [
  "pending",
  "pass",
  "flag",
  "fail",
  "insufficient",
  "unavailable",
] as const satisfies readonly DraftJudgmentStatusContract[];

/** The deferred judgment of a ready draft. */
export type DraftJudgment = {
  readonly status: DraftJudgmentStatusName;
  /** The warning to acknowledge; absent for `pass`. */
  readonly warning?: SuggestionWarning;
  /** AI text for staff only about the issues that the judge found; absent when it wrote none. */
  readonly staffNote?: string;
};

/** The deferred judgment of the draft that a reply or a proposal is based on. */
export type SentDraftJudgment = {
  readonly status: DraftJudgmentStatusName;
  /** True when staff sent or submitted the draft before the verdict. */
  readonly isSentBeforeVerdict: boolean;
  /** True when it was sent before the verdict and the verdict was not `pass`. */
  readonly isReviewNeeded: boolean;
};

/**
 * Map the status of a deferred judgment.
 *
 * @param value - A `DraftJudgmentStatus`.
 * @returns The status, or `pending` for a value that this version does not know (CON-22).
 */
export function toDraftJudgmentStatus(value: string): DraftJudgmentStatusName {
  return draftJudgmentStatuses.find((status) => status === value) ?? "pending";
}

/**
 * Map the deferred judgment of a ready draft.
 *
 * @param judgment - A `DraftJudgmentView`.
 * @returns The status, the warning with the text that staff read, and the staff note.
 */
export function toDraftJudgment(judgment: DraftJudgmentContract): DraftJudgment {
  requireMembers(judgment, ["status"]);
  return {
    status: toDraftJudgmentStatus(judgment.status),
    ...optionalField(
      "warning",
      judgment.warning === undefined ? undefined : toSuggestionWarning(judgment.warning),
    ),
    ...optionalField("staffNote", judgment.staff_note),
  };
}

/**
 * Map the deferred judgment of the draft of a reply or a proposal.
 *
 * @param judgment - A `SentDraftJudgment`.
 * @returns The status and whether the reply or the proposal needs review.
 */
export function toSentDraftJudgment(judgment: SentDraftJudgmentContract): SentDraftJudgment {
  requireMembers(judgment, ["status", "is_sent_before_verdict", "is_review_needed"]);
  return {
    status: toDraftJudgmentStatus(judgment.status),
    isSentBeforeVerdict: judgment.is_sent_before_verdict,
    isReviewNeeded: judgment.is_review_needed,
  };
}

/**
 * Tell whether the AI judge has not checked a draft yet.
 *
 * @param judgment - The judgment of a ready draft; undefined when the draft was judged in time.
 * @returns True while the judgment is `pending`.
 */
export function isJudgmentPending(judgment: DraftJudgment | undefined): boolean {
  return judgment?.status === "pending";
}

/**
 * Read the warning of a verdict, which staff acknowledge in the warning list (UI-18).
 *
 * @param judgment - The judgment of a ready draft; undefined when the draft was judged in time.
 * @returns The warning of a verdict other than `pass`; nothing while the judgment is pending,
 *   because the confirmation of the send acknowledges that warning.
 */
export function getVerdictWarnings(
  judgment: DraftJudgment | undefined,
): readonly SuggestionWarning[] {
  if (judgment?.warning === undefined || isJudgmentPending(judgment)) {
    return [];
  }
  return [judgment.warning];
}
