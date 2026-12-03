/**
 * The reply area with a ready draft (console UI design, Actions, Draft editing and citations, and
 * States): the draft with its citation markers, the editor after Edit draft, or the reason codes,
 * the rejected draft, and an empty editor after Reject draft. When a new draft replaced the one
 * that staff worked on, their text stays in the editor and the new draft shows above it, read-only
 * (Errors and guardrails, "The draft was superseded"). Warnings sit at the top, next to the action
 * they block, and each needs an acknowledgement while staff may use the draft (UI-18). AI content
 * carries the `ai` marker (UI-13); text in the editor is staff text.
 */
import {
  Panel,
  PanelSection,
  presentationByAiReasonCode,
  Stack,
  StatusBanner,
  Tag,
  WarningList,
} from "@/design-system";
import { assertNever } from "@/features/backend-requests";
import type { SuggestionRequests } from "@/features/console/api/use-create-suggestion";
import { type CitationContext, CitedDraft } from "@/features/console/components/cited-draft";
import { DraftModeActions } from "@/features/console/components/draft-mode-actions";
import {
  DraftPanelHeader,
  getDraftPanelTitle,
} from "@/features/console/components/draft-panel-header";
import { FailureViewBanner } from "@/features/console/components/failure-view-banner";
import { RejectionReasons } from "@/features/console/components/rejection-reasons";
import { ReplyActionBar } from "@/features/console/components/reply-action-bar";
import { ReplyEditorSection } from "@/features/console/components/reply-editor-section";
import type { ReplyComposer } from "@/features/console/components/use-reply-composer";
import type { ReadyDraft } from "@/features/console/model/draft";
import type { SuggestionWarning } from "@/features/console/model/reason-codes";
import {
  acknowledgeWarning,
  discardEdits,
  EDITED_TEXT_HINT,
  rejectDraft,
  startEditing,
  toggleReasonCode,
} from "@/features/console/model/reply-composer";
import { describeSuggestionFailure } from "@/features/console/model/suggestion-failure";

/** What the ready draft panel needs for Retry draft. */
export type DraftAiRequests = Pick<
  SuggestionRequests,
  "retryDraft" | "isSending" | "retryDraftFailure"
> & {
  /** True when `backend` allows Retry draft (`retry_draft`). */
  readonly canRetryDraft: boolean;
};

/** What a draft needs: its warnings, its time, and its citations. */
export type DraftContext = {
  readonly warnings: readonly SuggestionWarning[];
  /** When the suggestion started, as an RFC 3339 timestamp. */
  readonly generatedAt: string;
  readonly citations: CitationContext;
};

/** Props of {@link DraftReplyPanel}. */
type DraftReplyPanelProps = {
  readonly composer: ReplyComposer;
  readonly draft: ReadyDraft;
  readonly context: DraftContext;
  readonly aiRequests?: DraftAiRequests;
};

/**
 * Render the reply area of a ready draft.
 *
 * @param props - The composer, the draft, what the draft needs, and Retry draft requests.
 * @returns The panel with its action bar.
 */
export function DraftReplyPanel({ composer, draft, context, aiRequests }: DraftReplyPanelProps) {
  const { state, change } = composer;
  const isRejected = state.draftMode === "rejecting";
  const retryDraftAction =
    aiRequests?.canRetryDraft === true
      ? {
          retryDraft: {
            isPending: aiRequests.isSending,
            onRetry: aiRequests.retryDraft,
          },
        }
      : {};
  return (
    <Panel
      density="compact"
      height="fill"
      as="section"
      label={getDraftPanelTitle(state)}
      {...(isRejected ? {} : { tone: "ai" as const })}
    >
      <DraftPanelHeader state={state} generatedAt={context.generatedAt} />
      {isRejected || context.warnings.length === 0 ? null : (
        <DraftWarnings composer={composer} warnings={context.warnings} />
      )}
      <DraftBody composer={composer} draft={draft} context={context} />
      {aiRequests?.retryDraftFailure === undefined ? null : (
        <PanelSection>
          <FailureViewBanner
            failure={describeSuggestionFailure(aiRequests.retryDraftFailure, "retry_draft")}
          />
        </PanelSection>
      )}
      <ReplyActionBar
        composer={composer}
        actions={
          <DraftModeActions
            mode={state.draftMode}
            canChange={composer.canChangeDraft}
            handlers={{
              onEdit: () => {
                change((current) => startEditing(current, draft.text));
              },
              onDiscard: () => {
                change(discardEdits);
              },
              onReject: () => {
                change(rejectDraft);
              },
            }}
            {...retryDraftAction}
          />
        }
      />
    </Panel>
  );
}

/**
 * Render the warnings of the draft at the top of the panel. Only a draft that staff may use asks
 * for acknowledgements (UI-18); on a read-only ticket the warnings show without checkboxes.
 *
 * @param props - The composer and the warnings.
 * @returns The section with the warnings.
 */
function DraftWarnings({
  composer,
  warnings,
}: {
  readonly composer: ReplyComposer;
  readonly warnings: readonly SuggestionWarning[];
}) {
  const acknowledgement: {
    readonly acknowledgedIds: ReadonlySet<string>;
    readonly onAcknowledgedChange: (warningId: string, isAcknowledged: boolean) => void;
  } = {
    acknowledgedIds: composer.state.acknowledgedWarningIds,
    onAcknowledgedChange: (warningId: string, isAcknowledged: boolean) => {
      composer.change((current) => acknowledgeWarning(current, { warningId, isAcknowledged }));
    },
  };
  const acknowledgementProps:
    | { readonly acknowledgedIds?: never; readonly onAcknowledgedChange?: never }
    | typeof acknowledgement = composer.canChangeDraft ? acknowledgement : {};
  return (
    <PanelSection>
      <WarningList
        warnings={warnings.map((warning) => ({
          warningId: warning.warningId,
          title: presentationByAiReasonCode[warning.reasonCode].label,
          description: warning.text,
        }))}
        {...acknowledgementProps}
      />
    </PanelSection>
  );
}

/**
 * Render what the panel holds in the mode of the draft.
 *
 * @param props - The composer, the draft, and what the draft needs.
 * @returns The draft; the editor; the new draft above the kept text; or the reasons with the
 *   rejected draft and the editor.
 */
function DraftBody({ composer, draft, context }: DraftReplyPanelProps) {
  const { state, change } = composer;
  const changeBody = (body: string) => {
    change((current) => ({ ...current, body }));
  };
  switch (state.draftMode) {
    case "viewing":
      return (
        <PanelSection>
          <CitedDraft draft={draft} {...context.citations} />
        </PanelSection>
      );
    case "editing":
      return (
        <ReplyEditorSection value={state.body} onChange={changeBody} hints={[EDITED_TEXT_HINT]} />
      );
    case "keeping":
      return (
        <>
          <PanelSection>
            <StatusBanner tone="info" lead="The AI made a new draft.">
              Your text is kept below it.
            </StatusBanner>
            <CitedDraft draft={draft} {...context.citations} />
          </PanelSection>
          <ReplyEditorSection value={state.body} onChange={changeBody} hints={[EDITED_TEXT_HINT]} />
        </>
      );
    case "rejecting":
      return (
        <>
          <RejectionReasons
            reasonCodes={state.reasonCodes}
            note={state.note}
            onToggle={(reasonCode) => {
              change((current) => toggleReasonCode(current, reasonCode));
            }}
            onNoteChange={(note) => {
              change((current) => ({ ...current, note }));
            }}
          />
          <PanelSection>
            <Stack gap="2" align="start">
              <Tag tone="neutral">Rejected</Tag>
              <CitedDraft draft={draft} tone="muted" {...context.citations} />
            </Stack>
          </PanelSection>
          <ReplyEditorSection value={state.body} onChange={changeBody} />
        </>
      );
    default:
      assertNever(state.draftMode);
  }
}
