import { describe, expect, it } from "vitest";

import {
  expectedTraceStages,
  NOT_RECORDED_TEXT,
  stageStatusView,
  traceDurationItems,
} from "@/features/console/model/developer-trace";
import { readOperationExample } from "@/test/contract-examples";

describe("stageStatusView (UI-35, CON-22)", () => {
  it.each([
    ["success", "success"],
    ["failed", "danger"],
    ["skipped", "warning"],
    ["not_executed", "neutral"],
  ] as const)("gives %s the tone %s and keeps the value as sent", (status, tone) => {
    expect(stageStatusView(status)).toEqual({ tone, label: status });
  });

  it("keeps a status that this version does not know, with a neutral tone", () => {
    expect(stageStatusView("paused")).toEqual({ tone: "neutral", label: "paused" });
  });

  it("says that a stage the trace lacks is not recorded", () => {
    expect(stageStatusView(undefined)).toEqual({ tone: "neutral", label: NOT_RECORDED_TEXT });
  });
});

describe("traceDurationItems", () => {
  it("formats the total and each part of a trace", () => {
    const details = readOperationExample("getSuggestionDeveloperDetails", 200, "regenerated");

    const items = traceDurationItems(details.pipeline_trace);

    expect(items.map((item) => item.label)).toEqual([
      "Total duration",
      "Classification duration",
      "Retrieval duration",
      "Writer duration",
      "Grounding validation",
      "Judge duration",
      "Regeneration duration",
    ]);
    expect(items.every((item) => item.value !== NOT_RECORDED_TEXT)).toBe(true);
  });

  it("says that the total is not recorded when there is no trace", () => {
    expect(traceDurationItems(undefined)).toEqual([
      { label: "Total duration", value: NOT_RECORDED_TEXT },
    ]);
  });
});

describe("expectedTraceStages", () => {
  it("lists the stages of the contract example in its order", () => {
    const details = readOperationExample("getSuggestionDeveloperDetails", 200, "regenerated");

    expect(details.pipeline_trace?.stages.map((stage) => stage.stage_id)).toEqual(
      expectedTraceStages.map((stage) => stage.id),
    );
  });
});
