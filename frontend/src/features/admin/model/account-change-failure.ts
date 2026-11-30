/**
 * What a failed account change means for the page (admin UI design, Flow and States). The list is
 * paginated, so frontend cannot know the last active manager; `backend` refuses that change and
 * names the reason in `violated_rule`.
 */
import {
  categorizeFailure,
  classifyWriteFailure,
  isWriteOutcomeUnknown,
  type RequestFailure,
} from "@/features/backend-requests";

/** The `violated_rule` that has its own banner. */
const LAST_ACTIVE_MANAGER = "last_active_manager";

/**
 * How the page answers a failed change.
 * `last_active_manager`: the banner that says to make another account a manager first.
 * `refused`: any other `422`, an unknown or absent rule included (CON-22): a banner that asks the
 * admin to reload the list.
 * `not_found`: the account is gone; the list loads again.
 * `permission_denied`: the caller is no longer an admin; the permission-denied state.
 * `outcome_unknown`: the change may have happened; the list loads again.
 * `technical`: a plain-language error with the trace ID when there is one.
 */
export type AccountChangeFailureKind =
  | "last_active_manager"
  | "refused"
  | "not_found"
  | "permission_denied"
  | "outcome_unknown"
  | "technical";

/**
 * Classify a failed change.
 *
 * @param failure - The failure of `changeAccountRole` or `changeAccountStatus`.
 * @returns How the page answers it.
 */
export function classifyChangeFailure(failure: RequestFailure): AccountChangeFailureKind {
  if (failure.kind === "problem" && failure.violatedRule === LAST_ACTIVE_MANAGER) {
    return "last_active_manager";
  }
  // Unlike the dialogs, a change that may have happened wins over `422` and `404`, not over `403`.
  if (categorizeFailure(failure) !== "permission_denied" && isWriteOutcomeUnknown(failure)) {
    return "outcome_unknown";
  }
  return classifyWriteFailure(failure, ["not_found", "permission_denied"]);
}
