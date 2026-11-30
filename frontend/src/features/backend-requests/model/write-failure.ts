/**
 * What a failed write means for a form, the same way for every form: `backend` refused it, a
 * category that the form shows in its own way, a write that may have happened (ERR-15), or a
 * technical failure.
 */
import {
  categorizeFailure,
  type FailureCategory,
} from "@/features/backend-requests/model/describe-failure";
import {
  isWriteOutcomeUnknown,
  type RequestFailure,
} from "@/features/backend-requests/model/request-failure";

/**
 * Classify a failed write: `refused` for any `422`, a handled category as itself,
 * `outcome_unknown` when the write may have happened, and `technical` for anything else.
 */
export function classifyWriteFailure<Handled extends Exclude<FailureCategory, "invalid_request">>(
  failure: RequestFailure,
  handledCategories: readonly Handled[],
): "refused" | Handled | "outcome_unknown" | "technical" {
  const category = categorizeFailure(failure);
  if (category === "invalid_request") {
    return "refused";
  }
  const handled = handledCategories.find((handledCategory) => handledCategory === category);
  if (handled !== undefined) {
    return handled;
  }
  return isWriteOutcomeUnknown(failure) ? "outcome_unknown" : "technical";
}
