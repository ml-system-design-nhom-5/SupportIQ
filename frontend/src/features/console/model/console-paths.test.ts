import { describe, expect, it } from "vitest";

import { buildQueueSearch, buildTicketPath } from "@/features/console/model/console-paths";

describe("buildQueueSearch", () => {
  it.each([
    ["open", ""],
    ["closed", "?status=closed"],
    ["awaiting_approval", "?status=awaiting_approval"],
  ] as const)("builds the search of the %s queue", (status, search) => {
    expect(buildQueueSearch(status)).toBe(search);
  });

  it("adds each filter value as its own parameter (inbox search and filters design)", () => {
    expect(
      buildQueueSearch("escalated", {
        intents: ["track_order", "refund_status"],
        escalationReasons: ["kb_gap"],
      }),
    ).toBe("?status=escalated&intent=track_order&intent=refund_status&escalation_reason=kb_gap");
  });
});

describe("buildTicketPath", () => {
  it("keeps the queue of the inbox", () => {
    expect(buildTicketPath("TCK-1042", "escalated")).toBe(
      "/console/tickets/TCK-1042?status=escalated",
    );
  });

  it("keeps the filters of the inbox", () => {
    expect(
      buildTicketPath("TCK-1042", "open", { intents: ["refund_status"], escalationReasons: [] }),
    ).toBe("/console/tickets/TCK-1042?intent=refund_status");
  });

  it("encodes a ticket ID that is not safe in a path (CON-15)", () => {
    expect(buildTicketPath("TCK/1 2", "open")).toBe("/console/tickets/TCK%2F1%202");
  });
});
