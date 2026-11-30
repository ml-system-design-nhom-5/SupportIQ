/**
 * The query keys of the console feature (TS-19).
 */
import type { QueueStatus } from "@/features/console/model/queue";
import type { ReportPeriod } from "@/features/console/model/report-period";

/** The one key factory of the console feature. */
export const consoleQueryKeys = {
  all: ["console"] as const,
  /** Every queue: invalidating it reloads the queue of every status. */
  queues: () => [...consoleQueryKeys.all, "queues"] as const,
  queue: (status: QueueStatus) => [...consoleQueryKeys.queues(), status] as const,
  workspace: (ticketId: string) => [...consoleQueryKeys.all, "workspaces", ticketId] as const,
  kbDocumentVersion: (documentId: string, version: string) =>
    [...consoleQueryKeys.all, "kb-document-versions", documentId, version] as const,
  /**
   * The mutation of Send reply. It is not an idempotent write of the composition root, so it never
   * retries (TS-29).
   */
  sendReply: (ticketId: string) => [...consoleQueryKeys.all, "send-reply", ticketId] as const,
  /** The report of one period: each period is cached on its own. */
  report: (period: ReportPeriod) =>
    [...consoleQueryKeys.all, "reports", period.startAt, period.endAt] as const,
};
