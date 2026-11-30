import { describe, expect, it } from "vitest";

import { consoleQueryKeys } from "@/features/console/api/console-query-keys";

describe("consoleQueryKeys", () => {
  it("puts every queue under one prefix, so one invalidation reloads them all (TS-19)", () => {
    expect(consoleQueryKeys.queues()).toEqual(["console", "queues"]);
    expect(consoleQueryKeys.queue("open")).toEqual(["console", "queues", "open"]);
    expect(consoleQueryKeys.queue("closed")).toEqual(["console", "queues", "closed"]);
  });
});

describe("consoleQueryKeys.sendReply", () => {
  it("is a mutation key outside the idempotent writes, so Send reply never retries (TS-29)", () => {
    expect(consoleQueryKeys.sendReply("TCK-1042")).toEqual(["console", "send-reply", "TCK-1042"]);
  });
});
