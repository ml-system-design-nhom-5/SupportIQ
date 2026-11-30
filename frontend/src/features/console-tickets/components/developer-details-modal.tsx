import { AlertCircle, Info } from "lucide-react";
import { useState } from "react";

import { DeveloperModal, Identifier, InlineMessage, Stack, TraceId } from "@/design-system";
import type { SuggestionDeveloperDetailsContract } from "@/features/console-tickets/api/contract-types";
import { AdaptiveMaskingTab } from "@/features/console-tickets/components/adaptive-masking-tab";
import { LlmJudgeTab } from "@/features/console-tickets/components/llm-judge-tab";
import { PipelineTraceTab } from "@/features/console-tickets/components/pipeline-trace-tab";
import type { DeveloperDetails } from "@/features/console-tickets/model/developer-details";

const modalTabs = [
  { id: "trace", label: "Pipeline Trace" },
  { id: "masking", label: "Adaptive Masking" },
  { id: "judge", label: "LLM Judge" },
] as const;

export type DeveloperDetailsModalProps = {
  readonly isOpen: boolean;
  readonly onClose: () => void;
  readonly details: DeveloperDetails;
  readonly ticketId: string;
  readonly traceHref?: string;
  readonly remoteDetails?: SuggestionDeveloperDetailsContract;
  readonly isLoading?: boolean;
  readonly error?: unknown;
};

function ModalStatusBanners({
  isLoading,
  error,
  hasDefect,
}: {
  readonly isLoading: boolean;
  readonly error: unknown;
  readonly hasDefect: boolean;
}) {
  const errorText = error instanceof Error ? error.message : "Unknown error";
  return (
    <>
      {isLoading && (
        <InlineMessage tone="muted" icon={Info}>
          Loading persisted trace, adaptive masking, and LLM Judge records…
        </InlineMessage>
      )}
      {error !== undefined && (
        <InlineMessage tone="danger" icon={AlertCircle}>
          Failed to load developer details: {errorText}
        </InlineMessage>
      )}
      {hasDefect && (
        <InlineMessage tone="danger" icon={AlertCircle}>
          Stored suggestion payload has a contract defect; displaying available fields only.
        </InlineMessage>
      )}
    </>
  );
}

function ModalTabContent({
  activeTabId,
  remoteDetails,
  details,
}: {
  readonly activeTabId: string;
  readonly remoteDetails: SuggestionDeveloperDetailsContract | undefined;
  readonly details: DeveloperDetails;
}) {
  if (activeTabId === "masking") {
    return <AdaptiveMaskingTab masking={remoteDetails?.adaptive_masking} />;
  }
  if (activeTabId === "judge") {
    return <LlmJudgeTab judge={remoteDetails?.evaluation} />;
  }
  return <PipelineTraceTab trace={remoteDetails?.pipeline_trace} details={details} />;
}

/** Large Developer Details modal with Pipeline Trace, Adaptive Masking, and LLM Judge tabs. */
export function DeveloperDetailsModal({
  isOpen,
  onClose,
  details,
  ticketId,
  traceHref,
  remoteDetails,
  isLoading = false,
  error,
}: DeveloperDetailsModalProps) {
  const [activeTabId, setActiveTabId] = useState("trace");
  const headerMeta = (
    <>
      <span>
        Ticket <Identifier>{ticketId}</Identifier>
      </span>
      <span>
        Suggestion <Identifier>{details.suggestionId}</Identifier>
      </span>
      <TraceId traceId={details.traceId} {...(traceHref === undefined ? {} : { traceHref })} />
    </>
  );

  return (
    <DeveloperModal
      isOpen={isOpen}
      onClose={onClose}
      title="Developer details"
      headerMeta={headerMeta}
      tabs={modalTabs}
      activeTabId={activeTabId}
      onSelectTab={setActiveTabId}
    >
      <Stack gap="4">
        <ModalStatusBanners
          isLoading={isLoading}
          error={error}
          hasDefect={remoteDetails?.has_defect === true}
        />
        <ModalTabContent
          activeTabId={activeTabId}
          remoteDetails={remoteDetails}
          details={details}
        />
      </Stack>
    </DeveloperModal>
  );
}
