/**
 * What the workspace announces when the AI finishes a suggestion that staff are watching (UI-30,
 * WCAG 4.1.3). The pending panel says "The AI is still working on this ticket." in its own status
 * line, but that panel leaves the page when the suggestion completes, so the end of the wait needs
 * a status line that stays. The announcement is the label of the new status, as every screen shows
 * it (UI-12).
 */
import { type AiStatusName, presentationByAiStatus } from "@/design-system";
import { assertNever } from "@/features/backend-requests";
import type { ReplyAreaState } from "@/features/console/model/workspace-state";

/**
 * Choose the announcement for a change of the reply area.
 *
 * @param previousKind - The kind of the reply area before the change.
 * @param current - The reply area after the change.
 * @returns The status label when a pending suggestion completed; undefined for any other change.
 */
export function describeAiProgress(
  previousKind: ReplyAreaState["kind"],
  current: ReplyAreaState,
): string | undefined {
  const status = previousKind === "pending" ? getCompletedAiStatus(current) : undefined;
  return status === undefined ? undefined : presentationByAiStatus[status].label;
}

/**
 * Read the AI status that a reply area shows once a suggestion completed.
 *
 * @param state - The reply area.
 * @returns The status of a completed suggestion; undefined while it is pending, or when the reply
 *   area does not follow the suggestion.
 */
function getCompletedAiStatus(state: ReplyAreaState): AiStatusName | undefined {
  switch (state.kind) {
    case "draft":
      return "draft_ready";
    case "choose_intent":
      return "abstained";
    case "no_draft":
      return state.status;
    case "ai_unavailable":
      return "unavailable";
    case "pending":
    case "manual_mode":
    case "sent":
    case "proposal":
    case "escalated":
      return undefined;
    default:
      assertNever(state);
  }
}
