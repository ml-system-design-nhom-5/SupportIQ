/**
 * What a sent reply or a proposal says of the deferred judgment of its draft (ADR-0043; deferred
 * runtime judge design, Data and contracts): that staff sent or submitted it before the verdict of
 * the AI judge, and, when that verdict was not `pass`, that it needs review, with the verdict. The
 * tags carry an icon and a label, so color is not the only signal (UI-11).
 */
import { Clock, TriangleAlert } from "lucide-react";

import { Cluster, presentationByDraftJudgmentStatus, StatusBadge, Tag } from "@/design-system";
import type { SentDraftJudgment } from "@/features/console/model/draft-judgment";

/** What staff did with the draft: sent it as a reply, or submitted it for approval. */
type SentDraftAction = "sent" | "submitted";

/** The tag of a draft that left the console before the verdict, by what staff did with it. */
const beforeVerdictLabels: Readonly<Record<SentDraftAction, string>> = {
  sent: "Sent before the AI judge's verdict",
  submitted: "Submitted before the AI judge's verdict",
};

/** Props of {@link SentDraftJudgmentTags}. */
type SentDraftJudgmentTagsProps = {
  readonly judgment: SentDraftJudgment;
  readonly action: SentDraftAction;
};

/**
 * Render the tags of the judgment.
 *
 * @param props - The judgment, and what staff did with the draft.
 * @returns The tags in a row; nothing when the draft did not leave before its verdict.
 */
export function SentDraftJudgmentTags({ judgment, action }: SentDraftJudgmentTagsProps) {
  if (!judgment.isSentBeforeVerdict && !judgment.isReviewNeeded) {
    return null;
  }
  return (
    <Cluster>
      {judgment.isSentBeforeVerdict ? (
        <Tag tone="info" icon={Clock}>
          {beforeVerdictLabels[action]}
        </Tag>
      ) : null}
      {judgment.isReviewNeeded ? (
        <>
          <Tag tone="warning" icon={TriangleAlert}>
            Needs review
          </Tag>
          <StatusBadge presentation={presentationByDraftJudgmentStatus[judgment.status]} />
        </>
      ) : null}
    </Cluster>
  );
}
