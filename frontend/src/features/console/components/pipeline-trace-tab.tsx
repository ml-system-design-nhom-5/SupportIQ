/**
 * The Pipeline Trace tab of the Developer details modal (developer observability design): the
 * ten stages in the order of the pipeline, each with its status, time, recorded inputs and
 * outputs, and the reason code of a failure or the reason it did not run. Values are shown as
 * `backend` sent them, also one that this version does not know (UI-35); a stage that the trace
 * lacks is shown as not recorded, never guessed.
 */
import { AlertCircle, CheckCircle2, Info, MinusCircle } from "lucide-react";

import {
  Cluster,
  CodeBlock,
  formatMilliseconds,
  Heading,
  InlineMessage,
  MetricCard,
  MetricGrid,
  RowBetween,
  SplitGrid,
  Stack,
  StatusBadge,
  SurfaceCard,
} from "@/design-system";
import type {
  PipelineTraceContract,
  TraceStageContract,
} from "@/features/console/api/contract-types";
import {
  expectedTraceStages,
  NOT_RECORDED_TEXT,
  stageStatusView,
  traceDurationItems,
  type TraceTone,
} from "@/features/console/model/developer-trace";

/** The icon of each tone of a stage status. */
const iconByTone = {
  success: CheckCircle2,
  danger: AlertCircle,
  warning: Info,
  neutral: MinusCircle,
} as const satisfies Record<TraceTone, unknown>;

/**
 * Get the badge of the status of a stage.
 *
 * @param status - The status as sent, or undefined for a stage that the trace lacks.
 * @returns The presentation of the badge.
 */
function presentationOfStageStatus(status: string | undefined) {
  const view = stageStatusView(status);
  return { tone: view.tone, icon: iconByTone[view.tone], label: view.label };
}

/**
 * Render the recorded inputs and outputs of a stage.
 *
 * @param props - The stage.
 * @param props.stage - The stage as sent.
 * @returns The two code blocks, or nothing when the stage recorded neither.
 */
function StagePayloads({ stage }: { readonly stage: TraceStageContract }) {
  if (stage.inputs === undefined && stage.outputs === undefined) {
    return null;
  }
  return (
    <SplitGrid>
      {stage.inputs !== undefined && (
        <CodeBlock label="Inputs" text={JSON.stringify(stage.inputs, null, 2)} />
      )}
      {stage.outputs !== undefined && (
        <CodeBlock label="Outputs" text={JSON.stringify(stage.outputs, null, 2)} />
      )}
    </SplitGrid>
  );
}

/**
 * Render one stage of the trace, or the place of a stage that the trace lacks.
 *
 * @param props - The position, the expected name, and the stage.
 * @param props.position - The position of the stage, from 1.
 * @param props.name - The name of the stage.
 * @param props.stage - The stage as sent, or undefined when the trace lacks it.
 * @returns The card of the stage.
 */
function StageCard({
  position,
  name,
  stage,
}: {
  readonly position: number;
  readonly name: string;
  readonly stage: TraceStageContract | undefined;
}) {
  return (
    <SurfaceCard>
      <Stack gap="2">
        <RowBetween>
          <strong>{`${String(position)}. ${stage?.name ?? name}`}</strong>
          <Cluster>
            <StatusBadge presentation={presentationOfStageStatus(stage?.status)} />
            <span>
              {stage === undefined ? NOT_RECORDED_TEXT : formatMilliseconds(stage.duration_ms)}
            </span>
          </Cluster>
        </RowBetween>
        {stage?.skip_reason !== undefined && <span>Not run: {stage.skip_reason}</span>}
        {stage?.failure_reason_code !== undefined && (
          <InlineMessage tone="danger" icon={AlertCircle}>
            Failed: {stage.failure_reason_code}
          </InlineMessage>
        )}
        {stage !== undefined && <StagePayloads stage={stage} />}
      </Stack>
    </SurfaceCard>
  );
}

/** Props of {@link PipelineTraceTab}. */
export type PipelineTraceTabProps = {
  /** The trace as sent; undefined while it loads, when it failed, or when there is none. */
  readonly trace: PipelineTraceContract | undefined;
  /** Why `backend` started the suggestion, as sent. */
  readonly trigger: string;
};

/**
 * Render the timings and the ten stages of the trace.
 *
 * @param props - The trace and the trigger.
 * @returns The tab content.
 */
export function PipelineTraceTab({ trace, trigger }: PipelineTraceTabProps) {
  const stageById = new Map<string, TraceStageContract>(
    trace?.stages.map((stage) => [stage.stage_id, stage]) ?? [],
  );
  return (
    <Stack gap="4">
      <MetricGrid>
        <MetricCard label="Trigger" value={trigger} />
        {traceDurationItems(trace).map((item) => (
          <MetricCard key={item.label} label={item.label} value={item.value} />
        ))}
      </MetricGrid>
      {trace === undefined && (
        <InlineMessage tone="muted" icon={Info}>
          This suggestion has no recorded pipeline trace.
        </InlineMessage>
      )}
      <Stack gap="2">
        <Heading level={3} size="item">
          Execution sequence
        </Heading>
        {expectedTraceStages.map((expected, index) => (
          <StageCard
            key={expected.id}
            position={index + 1}
            name={expected.name}
            stage={stageById.get(expected.id)}
          />
        ))}
      </Stack>
    </Stack>
  );
}
