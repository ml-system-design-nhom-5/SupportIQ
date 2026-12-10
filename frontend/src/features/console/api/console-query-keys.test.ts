import { describe, expect, it } from "vitest";

import { consoleQueryKeys } from "@/features/console/api/console-query-keys";

describe("consoleQueryKeys", () => {
  it("puts every queue under one prefix, so one invalidation reloads them all (TS-19)", () => {
    expect(consoleQueryKeys.queues()).toEqual(["console", "queues"]);
    const filter = { intents: ["refund_status"], escalationReasons: [] } as const;
    expect(consoleQueryKeys.queue("open", filter, undefined)).toEqual([
      "console",
      "queues",
      "open",
      filter,
      null,
    ]);
    expect(consoleQueryKeys.queue("closed", filter, "Lan")).toEqual([
      "console",
      "queues",
      "closed",
      filter,
      "Lan",
    ]);
  });
});

describe("consoleQueryKeys.sendReply", () => {
  it("is a mutation key outside the idempotent writes, so Send reply never retries (TS-29)", () => {
    expect(consoleQueryKeys.sendReply("TCK-1042")).toEqual(["console", "send-reply", "TCK-1042"]);
  });
});
