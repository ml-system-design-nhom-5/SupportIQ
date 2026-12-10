import { describe, expect, it } from "vitest";

import { describeAiProgress } from "@/features/console/model/ai-progress";
import type { ReadyDraft } from "@/features/console/model/draft";
import type { ReplyAreaState } from "@/features/console/model/workspace-state";

/** A ready draft of one sentence without citations. */
const readyDraft: ReadyDraft = {
  status: "draft_ready",
  segments: [{ segmentId: "s1", paragraphIndex: 0, text: "Hello.", citationIds: [] }],
  citations: [],
  text: "Hello.",
  reasonCodes: [],
};

describe("describeAiProgress", () => {
  it.each<[string, ReplyAreaState, string]>([
    ["a draft", { kind: "draft", draft: readyDraft }, "Draft ready"],
    ["the choice of an intent", { kind: "choose_intent" }, "AI abstained"],
    [
      "an abstention",
      { kind: "no_draft", status: "abstained", reasonCodes: ["low_confidence"] },
      "AI abstained",
    ],
    [
      "an escalation recommendation",
      { kind: "no_draft", status: "escalation_recommended", reasonCodes: ["requires_authority"] },
      "Escalation recommended",
    ],
    [
      "an AI failure",
      { kind: "ai_unavailable", reasonCode: "ai_service_unavailable" },
      "AI unavailable",
    ],
  ])("announces the status label when a pending suggestion ends in %s", (_, current, label) => {
    expect(describeAiProgress("pending", current)).toBe(label);
  });

  it("announces nothing when the suggestion was not pending before", () => {
    expect(describeAiProgress("draft", { kind: "choose_intent" })).toBeUndefined();
  });

  it("announces nothing when a pending suggestion is still pending", () => {
    expect(describeAiProgress("pending", { kind: "pending" })).toBeUndefined();
  });
});
