import { describe, expect, it } from "vitest";

import {
  acknowledgePendingJudgment,
  getWarningIdsToAcknowledge,
  isSamePendingJudgment,
} from "@/features/console/model/composer-ticket";
import {
  getVerdictWarnings,
  isJudgmentPending,
  toDraftJudgment,
  toDraftJudgmentStatus,
  toSentDraftJudgment,
} from "@/features/console/model/draft-judgment";
import { findReplyBlock } from "@/features/console/model/reply-block";
import { acknowledgeWarning, createComposerState } from "@/features/console/model/reply-composer";
import {
  buildReplyProposalRequest,
  buildSendReplyRequest,
} from "@/features/console/model/reply-request";
import { DRAFT_READY_SUGGESTION_ID, readComposerTicket } from "@/test/console-screen";
import { readBackendSchema, readEnumValues } from "@/test/contract-schemas";

/** The `warning_id` of the judgment of the judgment-pending example. */
const PENDING_WARNING_ID = "judgment-pending";

/** The `warning_id` of the judgment of the judgment-failed example. */
const FAILED_WARNING_ID = "judgment-fail";

/** The staff note of the judgment-failed example. */
const FAILED_STAFF_NOTE =
  "Judge flagged this draft for staff review before sending. Issues: The second sentence is not supported by the cited source.";

const pendingTicket = readComposerTicket("judgment-pending");
const failedTicket = readComposerTicket("judgment-failed");
const opened = createComposerState(DRAFT_READY_SUGGESTION_ID);

describe("toDraftJudgmentStatus", () => {
  it.each(readEnumValues(readBackendSchema("DraftJudgmentStatus")))(
    "keeps the status %s of the contract",
    (status) => {
      expect(toDraftJudgmentStatus(status)).toBe(status);
    },
  );

  it("maps an unknown status to pending, as the contract asks (CON-22)", () => {
    expect(toDraftJudgmentStatus("rechecking")).toBe("pending");
  });
});

describe("toDraftJudgment", () => {
  it("maps a verdict with its warning, the text that staff read, and the staff note", () => {
    expect(
      toDraftJudgment({
        status: "fail",
        warning: { warning_id: FAILED_WARNING_ID, reason_code: "judge_rejected" },
        staff_note: FAILED_STAFF_NOTE,
        completed_at: "2026-11-05T08:12:47Z",
      }),
    ).toEqual({
      status: "fail",
      warning: {
        warningId: FAILED_WARNING_ID,
        reasonCode: "judge_rejected",
        text: "The AI judge rejected this draft. Read the note for staff, then check every claim and its source.",
      },
      staffNote: FAILED_STAFF_NOTE,
    });
  });

  it("maps a pass without a warning", () => {
    expect(toDraftJudgment({ status: "pass" })).toEqual({ status: "pass" });
  });
});

describe("toSentDraftJudgment", () => {
  it("maps whether a reply was sent before the verdict and needs review", () => {
    expect(
      toSentDraftJudgment({ status: "fail", is_sent_before_verdict: true, is_review_needed: true }),
    ).toEqual({ status: "fail", isSentBeforeVerdict: true, isReviewNeeded: true });
  });
});

describe("isJudgmentPending and getVerdictWarnings", () => {
  const warning = { warning_id: "judgment-flag", reason_code: "judge_flagged" } as const;

  it.each([
    ["no judgment", undefined, false],
    ["a pending judgment", toDraftJudgment({ status: "pending" }), true],
    ["a pass", toDraftJudgment({ status: "pass" }), false],
  ])("tells whether %s is pending", (_case, judgment, isPending) => {
    expect(isJudgmentPending(judgment)).toBe(isPending);
  });

  it("lists the warning of a verdict, to acknowledge with a checkbox", () => {
    expect(getVerdictWarnings(toDraftJudgment({ status: "flag", warning }))).toEqual([
      expect.objectContaining({ warningId: "judgment-flag", reasonCode: "judge_flagged" }),
    ]);
  });

  it("lists no warning while the judgment is pending, because the confirmation acknowledges it", () => {
    const pending = toDraftJudgment({
      status: "pending",
      warning: { warning_id: PENDING_WARNING_ID, reason_code: "judge_pending" },
    });

    expect(getVerdictWarnings(pending)).toEqual([]);
  });

  it("lists no warning without a judgment or for a pass", () => {
    expect(getVerdictWarnings(undefined)).toEqual([]);
    expect(getVerdictWarnings(toDraftJudgment({ status: "pass" }))).toEqual([]);
  });
});

describe("toComposerTicket of a draft whose judgment is pending (ADR-0043)", () => {
  it("asks for the analysis warning with a checkbox and keeps the judgment warning apart", () => {
    expect(pendingTicket).toMatchObject({
      warningIds: ["w1"],
      pendingJudgment: { warningId: PENDING_WARNING_ID },
      isSuggestionRunning: false,
    });
  });

  it("acknowledges every warning, the pending judgment included, once staff confirm", () => {
    expect(getWarningIdsToAcknowledge(pendingTicket)).toEqual(["w1", PENDING_WARNING_ID]);
  });

  it("enables Send reply and Submit for approval once the analysis warning is acknowledged", () => {
    const state = acknowledgeWarning(opened, { warningId: "w1", isAcknowledged: true });

    expect(findReplyBlock(pendingTicket, state, "send_reply")).toBeUndefined();
    expect(findReplyBlock(pendingTicket, state, "submit_reply_proposal")).toBeUndefined();
  });

  it("sends the judgment warning only after the confirmation acknowledged it", () => {
    const state = acknowledgeWarning(opened, { warningId: "w1", isAcknowledged: true });

    expect(buildSendReplyRequest(pendingTicket, state)).toMatchObject({
      acknowledged_warning_ids: ["w1"],
    });
    expect(
      buildReplyProposalRequest(pendingTicket, acknowledgePendingJudgment(pendingTicket, state)),
    ).toMatchObject({ basis: "ai_draft", acknowledged_warning_ids: ["w1", PENDING_WARNING_ID] });
  });

  it("leaves the state that staff keep unchanged, so the next send asks again", () => {
    acknowledgePendingJudgment(pendingTicket, opened);

    expect(opened.acknowledgedWarningIds.size).toBe(0);
  });
});

describe("toComposerTicket of a draft with a verdict (ADR-0043)", () => {
  it("asks for the verdict warning with a checkbox, after the analysis warning", () => {
    expect(failedTicket.warningIds).toEqual(["w1", FAILED_WARNING_ID]);
    expect(failedTicket).not.toHaveProperty("pendingJudgment");
  });

  it("keeps Send reply disabled until the verdict warning is acknowledged too", () => {
    const state = acknowledgeWarning(opened, { warningId: "w1", isAcknowledged: true });

    expect(findReplyBlock(failedTicket, state, "send_reply")).toBe(
      "Acknowledge 1 warning to send the reply.",
    );
    expect(
      findReplyBlock(
        failedTicket,
        acknowledgeWarning(state, { warningId: FAILED_WARNING_ID, isAcknowledged: true }),
        "send_reply",
      ),
    ).toBeUndefined();
  });

  it("never counts an acknowledgement of the pending warning for the verdict", () => {
    const state = acknowledgeWarning(
      acknowledgeWarning(opened, { warningId: "w1", isAcknowledged: true }),
      { warningId: PENDING_WARNING_ID, isAcknowledged: true },
    );

    expect(findReplyBlock(failedTicket, state, "send_reply")).toBe(
      "Acknowledge 1 warning to send the reply.",
    );
    expect(acknowledgePendingJudgment(failedTicket, state)).toBe(state);
  });
});

describe("isSamePendingJudgment", () => {
  it.each([
    { name: "no judgment on either", first: undefined, second: undefined, isSame: true },
    {
      name: "the same warning",
      first: { warningId: "a" },
      second: { warningId: "a" },
      isSame: true,
    },
    {
      name: "another warning",
      first: { warningId: "a" },
      second: { warningId: "b" },
      isSame: false,
    },
    { name: "a judgment that ended", first: { warningId: "a" }, second: undefined, isSame: false },
    {
      name: "a judgment that started",
      first: undefined,
      second: { warningId: "a" },
      isSame: false,
    },
  ])("compares $name", ({ first, second, isSame }) => {
    expect(isSamePendingJudgment(first, second)).toBe(isSame);
  });
});
