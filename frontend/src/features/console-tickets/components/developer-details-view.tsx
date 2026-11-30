/**
 * The "Developer details" entry at the bottom of the AI sidebar (UI-35): shows the trace ID and
 * a button to open the full Developer Details modal (Pipeline Trace, Adaptive Masking, LLM Judge).
 */
import { Code } from "lucide-react";
import { useState } from "react";

import { Button, DescriptionList, Heading, Identifier, Stack, TraceId } from "@/design-system";
import type { SuggestionDeveloperDetailsContract } from "@/features/console-tickets/api/contract-types";
import { useDeveloperDetails } from "@/features/console-tickets/api/use-developer-details";
import { DeveloperDetailsModal } from "@/features/console-tickets/components/developer-details-modal";
import type { DeveloperDetails } from "@/features/console-tickets/model/developer-details";

/** Props of {@link DeveloperDetailsView}. */
export type DeveloperDetailsViewProps = {
  readonly details: DeveloperDetails;
  readonly ticketId?: string;
  readonly suggestionId?: string;
  /** The link to the trace in Grafana; absent when no Grafana is set up. */
  readonly traceHref?: string;
  /** Optional preloaded details for stories or tests. */
  readonly initialRemoteDetails?: SuggestionDeveloperDetailsContract;
  /** Whether the modal starts open (used in Storybook stories/tests). */
  readonly isDefaultOpen?: boolean;
};

function buildOptionalModalProps(
  traceHref: string | undefined,
  remoteDetails: SuggestionDeveloperDetailsContract | undefined,
  error: unknown,
) {
  return {
    ...(traceHref === undefined ? {} : { traceHref }),
    ...(remoteDetails === undefined ? {} : { remoteDetails }),
    ...(error ? { error } : {}),
  };
}

/**
 * Render the developer details trigger card and its large modal.
 */
export function DeveloperDetailsView({
  details,
  ticketId = "",
  suggestionId = details.suggestionId,
  traceHref,
  initialRemoteDetails,
  isDefaultOpen = false,
}: DeveloperDetailsViewProps) {
  const [isOpen, setIsOpen] = useState(isDefaultOpen);
  const isEnabled = isOpen && initialRemoteDetails === undefined && ticketId.length > 0;
  const query = useDeveloperDetails({ ticketId, suggestionId, isEnabled });
  const remoteDetails = initialRemoteDetails ?? query.data;
  const optionalProps = buildOptionalModalProps(traceHref, remoteDetails, query.error);

  return (
    <Stack as="section" label="Developer details" gap="3">
      <Heading level={3} size="item">
        Developer details
      </Heading>
      <TraceId traceId={details.traceId} {...(traceHref === undefined ? {} : { traceHref })} />
      <DescriptionList
        items={[
          { term: "Suggestion", description: <Identifier>{details.suggestionId}</Identifier> },
          { term: "Trigger", description: details.trigger },
        ]}
      />
      <Button
        type="button"
        variant="secondary"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        onClick={() => {
          setIsOpen(true);
        }}
      >
        <Code size={16} aria-hidden="true" />
        Developer details
      </Button>

      <DeveloperDetailsModal
        isOpen={isOpen}
        onClose={() => {
          setIsOpen(false);
        }}
        details={details}
        ticketId={ticketId}
        isLoading={query.isLoading}
        {...optionalProps}
      />
    </Stack>
  );
}
