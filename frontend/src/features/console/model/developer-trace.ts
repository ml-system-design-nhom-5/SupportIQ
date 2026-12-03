/**
 * The view model of the Pipeline Trace tab (developer observability design; UI-35): the ten
 * stages in the order of the pipeline, the tone of each status, and the timings. Values stay as
 * `backend` sent them, also a status that this version does not know, which gets a neutral tone
 * (CON-22). A value that the trace lacks is "Not recorded", never guessed.
 */
import { formatMilliseconds } from "@/design-system";
import type { PipelineTraceContract } from "@/features/console/api/contract-types";

/** The value of a stage or a timing that the trace does not hold. */
export const NOT_RECORDED_TEXT = "Not recorded";

/** The stages of `PipelineTrace`, in the order of the pipeline, with their names. */
export const expectedTraceStages: readonly { readonly id: string; readonly name: string }[] = [
  { id: "text_normalization", name: "Text normalization" },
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

/** The tone of a status badge. */
export type TraceTone = "success" | "danger" | "warning" | "neutral";

/** The tone of each status of `TraceStageStatus`. */
const toneByStageStatus: Readonly<Partial<Record<string, TraceTone>>> = {
  success: "success",
  failed: "danger",
  skipped: "warning",
  not_executed: "neutral",
};

/**
 * Get the tone and the label of the status of a stage.
 *
 * @param status - The status as sent, or undefined for a stage that the trace lacks.
 * @returns The tone, and the status as sent or "Not recorded".
 */
export function stageStatusView(status: string | undefined): {
  readonly tone: TraceTone;
  readonly label: string;
} {
  if (status === undefined) {
    return { tone: "neutral", label: NOT_RECORDED_TEXT };
  }
  return { tone: toneByStageStatus[status] ?? "neutral", label: status };
}

/** One timing of the trace, as the tab shows it. */
export type TraceDurationItem = { readonly label: string; readonly value: string };

/**
 * Get the timings of a trace: the total, then the time of each part of the pipeline.
 *
 * @param trace - The trace as sent, or undefined when there is none.
 * @returns The timings, each formatted or "Not recorded".
 */
export function traceDurationItems(
  trace: PipelineTraceContract | undefined,
): readonly TraceDurationItem[] {
  const total = {
    label: "Total duration",
    value: trace === undefined ? NOT_RECORDED_TEXT : formatMilliseconds(trace.total_duration_ms),
  };
  const durations = trace?.stage_durations;
  if (durations === undefined) {
    return [total];
  }
  const parts: readonly (readonly [string, number | undefined])[] = [
    ["Classification duration", durations.classification_ms],
    ["Retrieval duration", durations.retrieval_ms],
    ["Writer duration", durations.writer_ms],
    ["Grounding validation", durations.grounding_validation_ms],
    ["Judge duration", durations.judge_ms],
    ["Regeneration duration", durations.regeneration_ms],
  ];
  return [
    total,
    ...parts.map(([label, value]) => ({
      label,
      value: value === undefined ? NOT_RECORDED_TEXT : formatMilliseconds(value),
    })),
  ];
}
