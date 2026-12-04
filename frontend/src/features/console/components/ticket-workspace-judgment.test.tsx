import { screen, waitFor, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import {
  createReplyProposalRoute,
  getConsoleTicketRoute,
  sendReplyRoute,
} from "@/test/backend-routes";
import {
  DRAFT_READY_SUGGESTION_ID,
  openReplyArea,
  readDraftText,
  readSuggestionPart,
  workspaceExample,
  workspaceWith,
  workspaceWithSuggestion,
  writeReply,
} from "@/test/console-screen";
import { readExample } from "@/test/contract-examples";
import { exampleAnswer } from "@/test/fake-backend";
import type { FakeEventSources } from "@/test/fake-event-source";

/** The tag of a draft that the AI judge has not checked yet. */
const PENDING_TAG = "AI judge is checking this draft";

/** What the confirmations say while the judgment is pending (ADR-0045). */
const PENDING_TEXT =
  "The AI judge has not checked this draft yet. Read the claims and their sources before you send it.";

/** The workspace while the judgment of the ready draft is pending. */
const pendingWorkspace = workspaceExample("judgment-pending");

/** The workspace once the AI judge rejected the draft. */
const failedWorkspace = workspaceExample("judgment-failed");

/**
 * Acknowledge the warning of the analysis, the one checkbox of the pending example.
 *
 * @param user - The user of the test.
 * @param main - The `main` landmark.
 */
async function acknowledgeAnalysisWarning(user: UserEvent, main: HTMLElement): Promise<void> {
  await user.click(
    within(main).getByRole("checkbox", { name: /^I have checked this warning: Source review/ }),
  );
}

/**
 * Send the event of a verdict on the stream that the workspace opened last.
 *
 * @param eventSources - The streams of the test.
 * @param judgmentStatus - The `judgment_status` of the event.
 */
function emitJudgment(eventSources: FakeEventSources, judgmentStatus: string): void {
  const stream = eventSources.opened.at(-1);
  if (stream === undefined) {
    throw new Error("The workspace opened no stream.");
  }
  stream.emit(
    JSON.stringify({
      suggestion_id: DRAFT_READY_SUGGESTION_ID,
      analysis_status: "ready",
      draft_status: "draft_ready",
      judgment_status: judgmentStatus,
    }),
  );
}

/**
 * Answer with the pending example whose judgment has another value.
 *
 * @param judgment - The `judgment` of the draft.
 * @returns The answer.
 */
function workspaceWithJudgment(judgment: Readonly<Record<string, unknown>>) {
  return workspaceWithSuggestion("judgment-pending", {
    draft: { ...readSuggestionPart("judgment-pending", "draft"), judgment },
  });
}

/**
 * Answer with a workspace example whose reply or proposal carries the judgment of its draft.
 *
 * @param name - The example of `getConsoleTicket`.
 * @param member - `reply` or `proposal`.
 * @param draftJudgment - The `SentDraftJudgment`.
 * @returns The answer.
 * @throws Error when the example has no such member.
 */
function workspaceWithDraftJudgment(
  name: string,
  member: "reply" | "proposal",
  draftJudgment: Readonly<Record<string, unknown>>,
) {
  const example = readExample("getConsoleTicket", name);
  const value: unknown =
    typeof example === "object" && example !== null ? Reflect.get(example, member) : undefined;
  if (typeof value !== "object" || value === null) {
    throw new Error(`contracts/examples/getConsoleTicket/${name}.json has no ${member}.`);
  }
  return workspaceWith(name, { [member]: { ...value, draft_judgment: draftJudgment } });
}

describe("A draft that the AI judge has not checked yet (ADR-0045)", () => {
  it("shows the tag on the draft and keeps Send reply and Submit for approval enabled", async () => {
    const { user, main } = await openReplyArea({ workspace: [pendingWorkspace] });
    const draft = within(main).getByRole("region", { name: "AI draft" });

    await acknowledgeAnalysisWarning(user, main);

    expect(draft).toHaveTextContent(PENDING_TAG);
    expect(within(main).getAllByRole("checkbox")).toHaveLength(1);
    expect(within(main).getByRole("button", { name: "Send reply" })).toBeEnabled();
    expect(within(main).getByRole("button", { name: "More actions" })).toBeEnabled();
  });

  it("says in the confirmation of Send reply that the judge has not checked the draft", async () => {
    const { user, main, backend } = await openReplyArea({ workspace: [pendingWorkspace] });
    await acknowledgeAnalysisWarning(user, main);

    await user.click(within(main).getByRole("button", { name: "Send reply" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Send this reply to Lan Tran?" });
    await user.click(within(dialog).getByRole("button", { name: "Send reply" }));

    expect(dialog).toHaveTextContent(PENDING_TEXT);
    await waitFor(() => {
      expect(backend.requestsTo(sendReplyRoute)[0]?.body).toMatchObject({
        basis: "ai_draft",
        suggestion_id: DRAFT_READY_SUGGESTION_ID,
        acknowledged_warning_ids: ["w1", "judgment-pending"],
      });
    });
  });

  it("sends nothing and keeps the edited text when staff cancel the confirmation", async () => {
    const { user, main, backend } = await openReplyArea({ workspace: [pendingWorkspace] });
    await acknowledgeAnalysisWarning(user, main);
    await user.click(within(main).getByRole("button", { name: "Edit draft" }));
    await writeReply(user, main, " Thank you.");

    await user.click(within(main).getByRole("button", { name: "Send reply" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Send this reply to Lan Tran?" });
    await user.click(within(dialog).getByRole("button", { name: "Keep editing" }));

    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(backend.requestsTo(sendReplyRoute)).toEqual([]);
    expect(within(main).getByRole("textbox", { name: "Reply to the customer" })).toHaveValue(
      `${readDraftText("judgment-pending")} Thank you.`,
    );
  });

  it("asks before Submit for approval, and submits with the judgment warning acknowledged", async () => {
    const { user, main, backend } = await openReplyArea({ workspace: [pendingWorkspace] });
    await acknowledgeAnalysisWarning(user, main);

    await user.click(within(main).getByRole("button", { name: "More actions" }));
    await user.click(await screen.findByRole("menuitem", { name: /^Submit for approval/ }));
    const dialog = await screen.findByRole("alertdialog", {
      name: "Submit this reply for approval?",
    });
    expect(dialog).toHaveTextContent(PENDING_TEXT);
    expect(backend.requestsTo(createReplyProposalRoute)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Submit for approval" }));

    await waitFor(() => {
      expect(backend.requestsTo(createReplyProposalRoute)[0]?.body).toMatchObject({
        basis: "ai_draft",
        acknowledged_warning_ids: ["w1", "judgment-pending"],
      });
    });
  });

  it("submits nothing when staff cancel the confirmation of Submit for approval", async () => {
    const { user, main, backend } = await openReplyArea({ workspace: [pendingWorkspace] });
    await acknowledgeAnalysisWarning(user, main);
    await user.click(within(main).getByRole("button", { name: "More actions" }));
    await user.click(await screen.findByRole("menuitem", { name: /^Submit for approval/ }));
    const dialog = await screen.findByRole("alertdialog", {
      name: "Submit this reply for approval?",
    });

    await user.click(within(dialog).getByRole("button", { name: "Keep editing" }));

    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(backend.requestsTo(createReplyProposalRoute)).toEqual([]);
    expect(within(main).getByRole("button", { name: "More actions" })).toHaveFocus();
  });

  it("keeps the stream open after the event of the ready draft", async () => {
    const { eventSources } = await openReplyArea({ workspace: [pendingWorkspace] });

    emitJudgment(eventSources, "pending");

    expect(eventSources.opened.at(-1)?.isClosed).toBe(false);
  });
});

describe("The verdict of the AI judge (ADR-0045)", () => {
  it("removes the tag and asks to acknowledge the warning of a rejection", async () => {
    const { user, main, eventSources } = await openReplyArea({
      workspace: [pendingWorkspace, failedWorkspace],
    });
    await acknowledgeAnalysisWarning(user, main);

    emitJudgment(eventSources, "fail");

    const verdict = await within(main).findByRole("checkbox", {
      name: "I have checked this warning: Draft rejected by the quality check",
    });
    expect(main).not.toHaveTextContent(PENDING_TAG);
    expect(within(main).getByRole("button", { name: "Send reply" })).toBeDisabled();
    expect(main).toHaveTextContent("Acknowledge 1 warning to send the reply.");
    expect(eventSources.opened.at(-1)?.isClosed).toBe(true);
    await user.click(verdict);
    expect(within(main).getByRole("button", { name: "Send reply" })).toBeEnabled();
  });

  it("shows the note of the AI judge as text for staff only", async () => {
    await openReplyArea({ workspace: [failedWorkspace] });

    const note = screen.getByRole("region", { name: "For staff only" });

    expect(note).toHaveTextContent("From the AI judge");
    expect(note).toHaveTextContent(
      "Issues: The second sentence is not supported by the cited source.",
    );
  });

  it("sends the verdict warning, and no confirmation of a pending judgment, after a rejection", async () => {
    const { user, main, backend } = await openReplyArea({ workspace: [failedWorkspace] });
    await acknowledgeAnalysisWarning(user, main);
    await user.click(
      within(main).getByRole("checkbox", {
        name: "I have checked this warning: Draft rejected by the quality check",
      }),
    );

    await user.click(within(main).getByRole("button", { name: "Send reply" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Send this reply to Lan Tran?" });
    await user.click(within(dialog).getByRole("button", { name: "Send reply" }));

    expect(dialog).not.toHaveTextContent(PENDING_TEXT);
    await waitFor(() => {
      expect(backend.requestsTo(sendReplyRoute)[0]?.body).toMatchObject({
        acknowledged_warning_ids: ["w1", "judgment-fail"],
      });
    });
  });

  it("shows no tag and no extra warning after a pass", async () => {
    const { main } = await openReplyArea({
      workspace: [workspaceWithJudgment({ status: "pass" })],
    });

    expect(main).not.toHaveTextContent(PENDING_TAG);
    expect(within(main).getAllByRole("checkbox")).toHaveLength(1);
  });

  it("closes an open confirmation without a send when the verdict arrives", async () => {
    const { user, main, backend, eventSources } = await openReplyArea({
      workspace: [pendingWorkspace, workspaceWithJudgment({ status: "pass" })],
    });
    await acknowledgeAnalysisWarning(user, main);
    await user.click(within(main).getByRole("button", { name: "Send reply" }));
    await screen.findByRole("alertdialog", { name: "Send this reply to Lan Tran?" });

    emitJudgment(eventSources, "pass");

    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    });
    expect(backend.requestsTo(sendReplyRoute)).toEqual([]);
  });

  it("reloads after a 422 of a verdict that arrived meanwhile, and keeps the text", async () => {
    const { user, main, backend } = await openReplyArea({
      workspace: [pendingWorkspace, failedWorkspace],
      reply: [exampleAnswer(422, "problems", "warnings-not-acknowledged")],
    });
    await acknowledgeAnalysisWarning(user, main);
    await user.click(within(main).getByRole("button", { name: "Edit draft" }));
    await writeReply(user, main, " Thank you.");

    await user.click(within(main).getByRole("button", { name: "Send reply" }));
    const dialog = await screen.findByRole("alertdialog", { name: "Send this reply to Lan Tran?" });
    await user.click(within(dialog).getByRole("button", { name: "Send reply" }));

    expect(await within(main).findByRole("alert")).toHaveTextContent(
      "The draft may have a new warning, such as a verdict of the AI judge. Check every warning, then try again. Your text is kept.",
    );
    await waitFor(() => {
      expect(backend.requestsTo(getConsoleTicketRoute)).toHaveLength(2);
    });
    expect(
      await within(main).findByRole("checkbox", {
        name: "I have checked this warning: Draft rejected by the quality check",
      }),
    ).not.toBeChecked();
    expect(within(main).getByRole("textbox", { name: "Reply to the customer" })).toHaveValue(
      `${readDraftText("judgment-pending")} Thank you.`,
    );
  });
});

describe("A reply or a proposal sent before the verdict (ADR-0045)", () => {
  it("marks a sent reply whose verdict was not pass as needing review", async () => {
    const { main } = await openReplyArea({
      workspace: [
        workspaceWithDraftJudgment("closed", "reply", {
          status: "fail",
          is_sent_before_verdict: true,
          is_review_needed: true,
        }),
      ],
    });

    const sent = within(main).getByRole("region", { name: "Reply sent" });

    expect(sent).toHaveTextContent("Sent before the AI judge's verdict");
    expect(sent).toHaveTextContent("Needs review");
    expect(sent).toHaveTextContent("Rejected by the AI judge");
  });

  it("marks a proposal submitted before the verdict, without review after a pass", async () => {
    const { main } = await openReplyArea({
      session: "manager",
      workspace: [
        workspaceWithDraftJudgment("awaiting-approval", "proposal", {
          status: "pass",
          is_sent_before_verdict: true,
          is_review_needed: false,
        }),
      ],
    });

    const panel = within(main).getByRole("region", { name: "Reply for approval" });

    expect(panel).toHaveTextContent("Submitted before the AI judge's verdict");
    expect(panel).not.toHaveTextContent("Needs review");
  });
});
