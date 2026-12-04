/**
 * The "Developer details" section at the bottom of the AI sidebar (console UI design, Workspace
 * regions; UI-35): the trace ID with its Grafana link when one is set up, the suggestion and its
 * trigger, and for each part the raw status, the reason codes, the versions, and the latencies.
 * Values are rendered as text, as `backend` sent them; IDs and versions are in monospace (UI-08).
 * A button opens the large modal with the pipeline trace and the judge evaluation.
 */
import { useState } from "react";

import { DescriptionList, Heading, Identifier, Stack, TraceId } from "@/design-system";
import { optionalField } from "@/features/backend-requests";
import { useDeveloperDetails } from "@/features/console/api/use-developer-details";
import { DeveloperDetailsModal } from "@/features/console/components/developer-details-modal";
import {
  buildDetailLines,
  buildJudgmentLines,
  type DetailLine,
  type DeveloperDetails,
} from "@/features/console/model/developer-details";

/** Props of {@link DeveloperDetailsView}. */
export type DeveloperDetailsViewProps = {
  readonly details: DeveloperDetails;
  /** The ticket of the suggestion, for the read of the modal. */
  readonly ticketId: string;
  /** The link to the trace in Grafana; absent when no Grafana is set up. */
  readonly traceHref?: string;
};

/**
 * Render the developer details of a suggestion and the button of its modal.
 *
 * @param props - The details, the ticket, and the trace link.
 * @returns The section.
 */
export function DeveloperDetailsView({ details, ticketId, traceHref }: DeveloperDetailsViewProps) {
  const [isOpen, setIsOpen] = useState(false);
  const query = useDeveloperDetails({
    ticketId,
    suggestionId: details.suggestionId,
    ...optionalField("judgmentStatus", details.judgmentStatus),
    isEnabled: isOpen,
  });
  const parts = [
    { title: "Analysis", lines: buildDetailLines(details.analysis, details.analysisWarningCodes) },
    {
      title: "Draft",
      lines: [...buildDetailLines(details.draft), ...buildJudgmentLines(details.judgmentStatus)],
    },
  ];
  return (
    <Stack as="section" label="Developer details" gap="3">
      <Heading level={3} size="item">
        Developer details
      </Heading>
      <TraceId traceId={details.traceId} {...optionalField("traceHref", traceHref)} />
      <DescriptionList
        items={[
          { term: "Suggestion", description: <Identifier>{details.suggestionId}</Identifier> },
          { term: "Trigger", description: details.trigger },
        ]}
      />
      {parts.map((part) => (
        <Stack key={part.title} as="section" label={part.title} gap="2">
          <Heading level={3} size="item">
            {part.title}
          </Heading>
          <DescriptionList items={part.lines.map(toDescriptionItem)} />
        </Stack>
      ))}
      <DeveloperDetailsModal
        isOpen={isOpen}
        onOpenChange={setIsOpen}
        details={details}
        ticketId={ticketId}
        {...optionalField("traceHref", traceHref)}
        {...optionalField("remoteDetails", query.data)}
        isLoading={query.isLoading}
        hasFailed={query.isError}
      />
    </Stack>
  );
}

/**
 * Turn a line into an item of the description list.
 *
 * @param line - The term and its value.
 * @returns The item, with an identifier in monospace.
 */
function toDescriptionItem(line: DetailLine) {
  return {
    term: line.term,
    description: line.isIdentifier ? <Identifier>{line.value}</Identifier> : line.value,
  };
}
