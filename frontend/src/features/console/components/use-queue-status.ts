/**
 * Read and change the queue that the inbox shows: the `status`, `intent`, and `escalation_reason`
 * search parameters of the address (console UI design, Inbox; inbox search and filters design).
 * The inbox and the screen next to it read the same values, so both show the same queue, and the
 * queue and its filters stay when a ticket opens and after a reload.
 */
import { useSearchParams } from "react-router";

import {
  buildQueueSearchParams,
  QUEUE_STATUS_PARAMETER,
} from "@/features/console/model/console-paths";
import {
  getQueueStatuses,
  parseQueueStatus,
  type QueueStatus,
} from "@/features/console/model/queue";
import {
  keepQueueFilterFor,
  type QueueFilter,
  readQueueFilter,
} from "@/features/console/model/queue-filter";
import { useSignedInRole } from "@/features/session";

/** The queue and the filters of the address, the queues of the role, and their changes. */
type QueueStatusState = {
  readonly status: QueueStatus;
  readonly statuses: readonly QueueStatus[];
  readonly filter: QueueFilter;
  readonly changeStatus: (status: QueueStatus) => void;
  readonly changeFilter: (filter: QueueFilter) => void;
};

/**
 * Read the queue status and its filters.
 *
 * @returns The status of the address when the role has its queue, otherwise Open; the queues of
 *   the role; the filters; and the functions that change them and keep the open ticket. Changing
 *   the status keeps the intents, and the reason codes only in a queue that offers them.
 */
export function useQueueStatus(): QueueStatusState {
  const [searchParams, setSearchParams] = useSearchParams();
  const statuses = getQueueStatuses(useSignedInRole() ?? "unknown");
  const status = parseQueueStatus(searchParams.get(QUEUE_STATUS_PARAMETER), statuses);
  const filter = readQueueFilter(searchParams, status);
  return {
    status,
    statuses,
    filter,
    changeStatus: (nextStatus) => {
      setSearchParams(buildQueueSearchParams(nextStatus, keepQueueFilterFor(filter, nextStatus)));
    },
    changeFilter: (nextFilter) => {
      setSearchParams(buildQueueSearchParams(status, nextFilter));
    },
  };
}
