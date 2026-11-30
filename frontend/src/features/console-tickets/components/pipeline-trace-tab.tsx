import { AlertCircle, CheckCircle2, Info, MinusCircle } from "lucide-react";

import {
  Cluster,
  CodeBlock,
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
} from "@/features/console-tickets/api/contract-types";
import type { DeveloperDetails } from "@/features/console-tickets/model/developer-details";

const expectedStages: readonly { readonly id: string; readonly name: string }[] = [
  { id: "text_normalization", name: "Text normalization" },
  { id: "adaptive_masking", name: "Adaptive masking" },
  { id: "distilbert_inference", name: "DistilBERT inference" },
  { id: "intent_classification", name: "Intent classification" },
  { id: "knowledge_retrieval", name: "Knowledge retrieval" },
  { id: "draft_generation", name: "Gemini writer" },
  { id: "grounding_validation", name: "Grounding validation" },
  { id: "llm_judge", name: "Gemini Judge" },
  { id: "critical_gates", name: "Critical gates" },
  { id: "regeneration", name: "Regeneration" },
  { id: "final_decision", name: "Final decision" },
];

function formatMs(value: number | undefined): string {
  return value === undefined ? "NOT AVAILABLE" : `${String(value)} ms`;
}

function presentationForStatus(status: string) {
  if (status === "SUCCESS") return { tone: "success" as const, icon: CheckCircle2, label: status };
  if (status === "FAILED") return { tone: "danger" as const, icon: AlertCircle, label: status };
  if (status === "SKIPPED") return { tone: "warning" as const, icon: Info, label: status };
  return { tone: "neutral" as const, icon: MinusCircle, label: status };
}

function StagePayloads({ stage }: { readonly stage: TraceStageContract | undefined }) {
  if (stage === undefined) {
    return null;
  }
  const hasInputs = stage.inputs !== undefined;
  const hasOutputs = stage.outputs !== undefined;
  if (!hasInputs && !hasOutputs) {
    return null;
  }
  return (
    <SplitGrid>
      {hasInputs && <CodeBlock label="Inputs" text={JSON.stringify(stage.inputs, null, 2)} />}
      {hasOutputs && <CodeBlock label="Outputs" text={JSON.stringify(stage.outputs, null, 2)} />}
    </SplitGrid>
  );
}

function StageNotes({ stage }: { readonly stage: TraceStageContract | undefined }) {
  if (stage === undefined) {
    return null;
  }
  return (
    <>
      {stage.reason !== undefined && <span>Reason: {stage.reason}</span>}
      {stage.error_details !== undefined && (
        <InlineMessage tone="danger" icon={AlertCircle}>
          {stage.error_details}
        </InlineMessage>
      )}
    </>
  );
}

function StageRow({
  index,
  fallbackName,
  stage,
  hasTrace,
}: {
  readonly index: number;
  readonly fallbackName: string;
  readonly stage: TraceStageContract | undefined;
  readonly hasTrace: boolean;
}) {
  const status = stage?.status ?? (hasTrace ? "NOT_EXECUTED" : "NOT AVAILABLE");
  const name = stage?.name ?? fallbackName;
  const durationLabel = stage === undefined ? "—" : `${String(stage.duration_ms)} ms`;

  return (
    <SurfaceCard>
      <Stack gap="2">
        <RowBetween>
          <strong>{`${String(index + 1)}. ${name}`}</strong>
          <Cluster>
            <StatusBadge presentation={presentationForStatus(status)} />
            <span>{durationLabel}</span>
          </Cluster>
        </RowBetween>
        <StageNotes stage={stage} />
        <StagePayloads stage={stage} />
      </Stack>
    </SurfaceCard>
  );
}

function durationItemsFromTrace(trace: PipelineTraceContract | undefined) {
  if (trace === undefined) {
    return [{ label: "Total duration", value: undefined }];
  }
  const d = trace.stage_durations;
  if (d === undefined) {
    return [{ label: "Total duration", value: trace.total_duration_ms }];
  }
  return [
    { label: "Total duration", value: trace.total_duration_ms },
    { label: "Masking duration", value: d.masking_ms },
    { label: "Classification duration", value: d.classification_ms },
    { label: "Retrieval duration", value: d.retrieval_ms },
    { label: "Writer duration", value: d.writer_ms },
    { label: "Grounding validation", value: d.grounding_validation_ms },
    { label: "Judge duration", value: d.judge_ms },
    { label: "Regeneration duration", value: d.regeneration_ms },
  ];
}

function TraceDurationsGrid({
  trace,
  trigger,
}: {
  readonly trace: PipelineTraceContract | undefined;
  readonly trigger: string;
}) {
  return (
    <MetricGrid>
      <MetricCard label="Trigger" value={trigger} />
      {durationItemsFromTrace(trace).map((item) => (
        <MetricCard key={item.label} label={item.label} value={formatMs(item.value)} />
      ))}
    </MetricGrid>
  );
}

/** Pipeline Trace tab showing all 11 execution stages and separated timings. */
export function PipelineTraceTab({
  trace,
  details,
}: {
  readonly trace: PipelineTraceContract | undefined;
  readonly details: DeveloperDetails;
}) {
  const stageById = new Map(trace?.stages.map((s) => [s.stage_id, s]) ?? []);

  return (
    <Stack gap="4">
      <TraceDurationsGrid trace={trace} trigger={details.trigger} />
      {trace === undefined && (
        <InlineMessage tone="muted" icon={Info}>
          Detailed pipeline trace is NOT AVAILABLE for this suggestion (predates unified trace
          persistence).
        </InlineMessage>
      )}
      <Stack gap="2">
        <Heading level={3} size="item">
          Execution sequence
        </Heading>
        {expectedStages.map((expected, idx) => (
          <StageRow
            key={expected.id}
            index={idx}
            fallbackName={expected.name}
            stage={stageById.get(expected.id)}
            hasTrace={trace !== undefined}
          />
        ))}
      </Stack>
    </Stack>
  );
}
