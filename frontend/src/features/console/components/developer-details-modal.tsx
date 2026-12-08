/**
 * The large Developer details modal of a suggestion (UI-35; developer observability design): the
 * Pipeline Trace and LLM Judge tabs, read from `getSuggestionDeveloperDetails` while the modal is
 * open. A failed read shows a fixed message, never the error text (UI content rules), and a
 * stored result that no longer matches the contract shows only that it has a defect.
 */
import { AlertCircle, Code, Info } from "lucide-react";

import { Button, DeveloperModal, Identifier, InlineMessage, TraceId } from "@/design-system";
import { optionalField } from "@/features/backend-requests";
import type { SuggestionDeveloperDetailsContract } from "@/features/console/api/contract-types";
import { LlmJudgeTab } from "@/features/console/components/llm-judge-tab";
import { PipelineTraceTab } from "@/features/console/components/pipeline-trace-tab";
import type { DeveloperDetails } from "@/features/console/model/developer-details";

/** The message of a read that failed; the error itself goes to no screen. */
export const DEVELOPER_DETAILS_LOAD_FAILED =
  "Developer details could not be loaded. Close this window and try again.";

/** Props of {@link DeveloperDetailsModal}. */
export type DeveloperDetailsModalProps = {
  readonly isOpen: boolean;
  readonly onOpenChange: (isOpen: boolean) => void;
  readonly details: DeveloperDetails;
  readonly ticketId: string;
  readonly traceHref?: string;
  /** The details read from `backend`; undefined while they load or when the read failed. */
  readonly remoteDetails?: SuggestionDeveloperDetailsContract;
  readonly isLoading: boolean;
  readonly hasFailed: boolean;
};

/**
 * Render the banners of the modal: loading, a failed read, or a stored defect.
 *
 * @param props - The read state.
 * @param props.isLoading - Whether the read is running.
 * @param props.hasFailed - Whether the read failed.
 * @param props.hasDefect - Whether the stored result no longer matches the contract.
 * @returns The banners, or nothing.
 */
function ModalBanners({
  isLoading,
  hasFailed,
  hasDefect,
}: {
  readonly isLoading: boolean;
  readonly hasFailed: boolean;
  readonly hasDefect: boolean;
}) {
  return (
    <>
      {isLoading && (
        <InlineMessage tone="muted" icon={Info}>
          Loading the pipeline trace and the judge evaluation…
        </InlineMessage>
      )}
      {hasFailed && (
        <InlineMessage tone="danger" icon={AlertCircle}>
          {DEVELOPER_DETAILS_LOAD_FAILED}
        </InlineMessage>
      )}
      {hasDefect && (
        <InlineMessage tone="danger" icon={AlertCircle}>
          The stored result of this suggestion no longer matches the contract, so its trace and
          evaluation are not shown.
        </InlineMessage>
      )}
    </>
  );
}

/**
 * Render the button that opens the modal, and the modal.
 *
 * @param props - The open state, the suggestion, and the details read from `backend`.
 * @returns The trigger and the modal.
 */
export function DeveloperDetailsModal({
  isOpen,
  onOpenChange,
  details,
  ticketId,
  traceHref,
  remoteDetails,
  isLoading,
  hasFailed,
}: DeveloperDetailsModalProps) {
  const headerMeta = (
    <>
      <span>
        Ticket <Identifier>{ticketId}</Identifier>
      </span>
      <span>
        Suggestion <Identifier>{details.suggestionId}</Identifier>
      </span>
      <TraceId traceId={details.traceId} {...optionalField("traceHref", traceHref)} />
    </>
  );
  return (
    <DeveloperModal
      trigger={
        <Button variant="secondary" leadingIcon={Code}>
          Developer details
        </Button>
      }
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      title="Developer details"
      headerMeta={headerMeta}
      banner={
        <ModalBanners
          isLoading={isLoading}
          hasFailed={hasFailed}
          hasDefect={remoteDetails?.has_defect === true}
        />
      }
      tabs={[
        {
          id: "trace",
          label: "Pipeline Trace",
          content: (
            <PipelineTraceTab trace={remoteDetails?.pipeline_trace} trigger={details.trigger} />
          ),
        },
        {
          id: "judge",
          label: "LLM Judge",
          content: (
            <LlmJudgeTab
              judge={remoteDetails?.evaluation}
              isJudgmentPending={details.judgmentStatus === "pending"}
            />
          ),
        },
      ]}
    />
  );
}
