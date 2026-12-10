import { describe, expect, it } from "vitest";

import {
  countQueueFilter,
  keepQueueFilterFor,
  listQueueFilterSections,
  noQueueFilter,
  type QueueFilter,
  readQueueFilter,
  toggleQueueFilter,
} from "@/features/console/model/queue-filter";

const filter: QueueFilter = { intents: ["refund_status"], escalationReasons: ["kb_gap", "other"] };

describe("readQueueFilter", () => {
  it("reads the values in the order of the menu, once each, and ignores unknown values", () => {
    const searchParams = new URLSearchParams(
      "intent=refund_status&intent=track_order&intent=refund_status&intent=greeting&escalation_reason=other&escalation_reason=kb_gap&escalation_reason=nope",
    );

    expect(readQueueFilter(searchParams, "closed")).toEqual({
      intents: ["track_order", "refund_status"],
      escalationReasons: ["kb_gap", "other"],
    });
  });

  it.each(["open", "awaiting_approval"] as const)(
    "ignores reason codes in the %s queue, which does not offer them",
    (status) => {
      const searchParams = new URLSearchParams("escalation_reason=kb_gap");

      expect(readQueueFilter(searchParams, status)).toEqual(noQueueFilter);
    },
  );
});

describe("keepQueueFilterFor", () => {
  it("keeps every value in a queue that offers reason codes", () => {
    expect(keepQueueFilterFor(filter, "escalated")).toEqual(filter);
  });

  it("keeps the intents only in a queue without reason codes", () => {
    expect(keepQueueFilterFor(filter, "open")).toEqual({
      intents: ["refund_status"],
      escalationReasons: [],
    });
  });
});

describe("toggleQueueFilter", () => {
  it("turns an intent on in the order of the menu, and off again", () => {
    const withTrack = toggleQueueFilter(filter, "intent:track_order");

    expect(withTrack.intents).toEqual(["track_order", "refund_status"]);
    expect(toggleQueueFilter(withTrack, "intent:track_order")).toEqual(filter);
  });

  it("turns a reason code off", () => {
    expect(toggleQueueFilter(filter, "reason:kb_gap").escalationReasons).toEqual(["other"]);
  });
});

describe("listQueueFilterSections", () => {
  it("lists the business areas, then the reason codes in the Closed queue", () => {
    const sections = listQueueFilterSections(filter, "closed");

    expect(sections.map((section) => section.name)).toEqual([
      "Orders",
      "Delivery",
      "Returns and refunds",
      "Payment",
      "Human support",
      "Escalation reason",
    ]);
    expect(sections.flatMap((section) => section.options)).toHaveLength(20);
    expect(
      sections.flatMap((section) => section.options.filter((option) => option.isChecked)),
    ).toEqual([
      { value: "intent:refund_status", label: "Refund status", isChecked: true },
      { value: "reason:kb_gap", label: "KB gap", isChecked: true },
      { value: "reason:other", label: "Other", isChecked: true },
    ]);
  });

  it("lists the business areas only in the Open queue", () => {
    expect(listQueueFilterSections(noQueueFilter, "open").at(-1)?.name).toBe("Human support");
  });
});

describe("countQueueFilter", () => {
  it("counts the intents and the reason codes", () => {
    expect(countQueueFilter(filter)).toBe(3);
  });
});
