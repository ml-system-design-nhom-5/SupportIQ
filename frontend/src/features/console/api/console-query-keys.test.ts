import { describe, expect, it } from "vitest";

import { consoleQueryKeys } from "@/features/console/api/console-query-keys";

describe("consoleQueryKeys", () => {
  it("puts every queue under one prefix, so one invalidation reloads them all (TS-19)", () => {
    expect(consoleQueryKeys.queues()).toEqual(["console", "queues"]);
    expect(consoleQueryKeys.queue("open")).toEqual(["console", "queues", "open"]);
    expect(consoleQueryKeys.queue("closed")).toEqual(["console", "queues", "closed"]);
  });

  it("builds the keys of a workspace and of a KB document version under the feature's root key", () => {
    expect(consoleQueryKeys.workspace("TCK-1042")).toEqual(["console", "workspaces", "TCK-1042"]);
    expect(consoleQueryKeys.kbDocumentVersion("SAMPLE-REFUND-001", "1.0")).toEqual([
      "console",
      "kb-document-versions",
      "SAMPLE-REFUND-001",
      "1.0",
    ]);
  });

  it("builds one key per period under the feature's root key (TS-19)", () => {
    const period = { startAt: "2026-10-30T00:00:00.000Z", endAt: "2026-11-06T00:00:00.000Z" };

    expect(consoleQueryKeys.report(period)).toEqual([
      "console",
      "reports",
      "2026-10-30T00:00:00.000Z",
      "2026-11-06T00:00:00.000Z",
    ]);
  });
});

describe("consoleQueryKeys.sendReply", () => {
  it("is a mutation key outside the idempotent writes, so Send reply never retries (TS-29)", () => {
    expect(consoleQueryKeys.sendReply("TCK-1042")).toEqual(["console", "send-reply", "TCK-1042"]);
  });
});
