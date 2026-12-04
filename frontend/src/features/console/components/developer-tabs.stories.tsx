import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect } from "storybook/test";

import { Stack } from "@/design-system";
import { LlmJudgeTab } from "@/features/console/components/llm-judge-tab";
import { PipelineTraceTab } from "@/features/console/components/pipeline-trace-tab";
import { readOperationExample } from "@/test/contract-examples";

/** The developer details of a draft that the judge rejected after its regeneration. */
const regenerated = readOperationExample("getSuggestionDeveloperDetails", 200, "regenerated");

/**
 * Show both tabs of the Developer details modal one after the other.
 *
 * @param props - The details.
 * @param props.hasDetails - Whether the details hold a trace and an evaluation.
 * @param props.isJudgmentPending - Whether the deferred judgment of the draft is pending.
 * @returns The two tabs.
 */
function DeveloperTabs({
  hasDetails,
  isJudgmentPending,
}: {
  readonly hasDetails: boolean;
  readonly isJudgmentPending: boolean;
}) {
  return (
    <Stack gap="6">
      <PipelineTraceTab
        trace={hasDetails ? regenerated.pipeline_trace : undefined}
        trigger="ticket_opened"
      />
      <LlmJudgeTab
        judge={hasDetails ? regenerated.evaluation : undefined}
        isJudgmentPending={isJudgmentPending}
      />
    </Stack>
  );
}

const meta = {
  title: "Console/TicketWorkspace/DeveloperDetailsTabs",
  component: DeveloperTabs,
  args: { hasDetails: true, isJudgmentPending: false },
} satisfies Meta<typeof DeveloperTabs>;

export default meta;

type Story = StoryObj<typeof meta>;

/** A rejected regeneration: the ten stages, the scores, and the lengths of both drafts. */
export const Regenerated: Story = {
  play: async ({ canvas }) => {
    await expect(canvas.getByText("1. Text normalization")).toBeVisible();
    await expect(canvas.getByText("10. Final decision")).toBeVisible();
    await expect(canvas.getByText("Attempt 1: fail")).toBeVisible();
    await expect(canvas.getByText("212 characters")).toBeVisible();
  },
};

/** No trace and no evaluation: every stage is not recorded, and the judge did not evaluate. */
export const NothingRecorded: Story = {
  args: { hasDetails: false },
  play: async ({ canvas }) => {
    await expect(canvas.getByText("This suggestion has no recorded pipeline trace.")).toBeVisible();
    await expect(canvas.getByText("Not evaluated")).toBeVisible();
  },
};
