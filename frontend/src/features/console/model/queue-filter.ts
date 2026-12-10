/**
 * The filters of the inbox (inbox search and filters design): the intents and the staff reason
 * codes of the escalation that narrow the queue. They are Internal values, so the address keeps
 * them as the search parameters `intent` and `escalation_reason`, like `status`. The search text is
 * Confidential and never part of a filter or the address.
 */
import {
  type ChoosableIntentLabel,
  listInScopeIntentGroups,
} from "@/features/console/model/intent-area";
import type { QueueStatus } from "@/features/console/model/queue";
import {
  type StaffReasonCode,
  staffReasonCodeLabels,
  staffReasonCodes,
} from "@/features/console/model/staff-reason-codes";

/** The search parameter that holds the intents of the filter, once per intent. */
export const INTENT_FILTER_PARAMETER = "intent";

/** The search parameter that holds the staff reason codes of the filter, once per code. */
export const ESCALATION_REASON_FILTER_PARAMETER = "escalation_reason";

/** The filters of the inbox; empty lists keep every ticket. */
export type QueueFilter = {
  /** The in-scope intents to keep, in the order of the Filters menu. */
  readonly intents: readonly ChoosableIntentLabel[];
  /** The staff reason codes of the escalation to keep, in the order of the contract. */
  readonly escalationReasons: readonly StaffReasonCode[];
};

/** The filter that keeps every ticket. */
export const noQueueFilter: QueueFilter = { intents: [], escalationReasons: [] };

/** The in-scope intents in the order of the Filters menu. */
const filterIntents: readonly ChoosableIntentLabel[] = listInScopeIntentGroups().flatMap((group) =>
  group.intents.map((intent) => intent.label),
);

/**
 * Tell whether a queue offers the filter by staff reason code: only a queue that can hold an
 * escalated ticket, Escalated and Closed.
 *
 * @param status - The queue.
 * @returns True for Escalated and Closed.
 */
export function hasEscalationReasonFilter(status: QueueStatus): boolean {
  return status === "escalated" || status === "closed";
}

/**
 * Read the filter of the address. Values that the Filters menu does not offer are ignored, so an
 * edited address never sends an invalid filter, and the reason codes count only in a queue that
 * offers them.
 *
 * @param searchParams - The search parameters of the address.
 * @param status - The queue of the address.
 * @returns The filter, each list without repeats and in the order of the menu.
 */
export function readQueueFilter(searchParams: URLSearchParams, status: QueueStatus): QueueFilter {
  const intents = new Set(searchParams.getAll(INTENT_FILTER_PARAMETER));
  const reasons = new Set(searchParams.getAll(ESCALATION_REASON_FILTER_PARAMETER));
  return {
    intents: filterIntents.filter((label) => intents.has(label)),
    escalationReasons: hasEscalationReasonFilter(status)
      ? staffReasonCodes.filter((code) => reasons.has(code))
      : [],
  };
}

/**
 * Write a filter as search parameters, one per value.
 *
 * @param filter - The filter.
 * @returns The pairs, empty for a filter that keeps every ticket.
 */
export function toQueueFilterParameters(
  filter: QueueFilter,
): readonly (readonly [string, string])[] {
  return [
    ...filter.intents.map((label) => [INTENT_FILTER_PARAMETER, label] as const),
    ...filter.escalationReasons.map((code) => [ESCALATION_REASON_FILTER_PARAMETER, code] as const),
  ];
}

/**
 * Keep the filter for another queue: the intents stay, and the reason codes stay only in a queue
 * that offers them (inbox search and filters design).
 *
 * @param filter - The filter of the queue that staff leave.
 * @param status - The queue that staff choose.
 * @returns The filter of the new queue.
 */
export function keepQueueFilterFor(filter: QueueFilter, status: QueueStatus): QueueFilter {
  return hasEscalationReasonFilter(status) ? filter : { ...filter, escalationReasons: [] };
}

/**
 * Count the values of a filter, for the Filters button.
 *
 * @param filter - The filter.
 * @returns The number of chosen intents and reason codes.
 */
export function countQueueFilter(filter: QueueFilter): number {
  return filter.intents.length + filter.escalationReasons.length;
}

/** A value of the Filters menu: an intent or a staff reason code, marked by its kind. */
export type QueueFilterValue = `intent:${ChoosableIntentLabel}` | `reason:${StaffReasonCode}`;

/** A section of the Filters menu, before the design system renders it. */
export type QueueFilterSection = {
  readonly name: string;
  readonly options: readonly {
    readonly value: QueueFilterValue;
    readonly label: string;
    readonly isChecked: boolean;
  }[];
};

/**
 * List the sections of the Filters menu: the in-scope intents by business area, then the staff
 * reason codes in a queue that offers them (inbox search and filters design).
 *
 * @param filter - The filter of the address, which checks the items.
 * @param status - The queue.
 * @returns The sections, in the order of the menu.
 */
export function listQueueFilterSections(
  filter: QueueFilter,
  status: QueueStatus,
): readonly QueueFilterSection[] {
  const intentSections = listInScopeIntentGroups().map((group) => ({
    name: group.name,
    options: group.intents.map((intent) => ({
      value: `intent:${intent.label}` as const,
      label: intent.name,
      isChecked: filter.intents.includes(intent.label),
    })),
  }));
  if (!hasEscalationReasonFilter(status)) {
    return intentSections;
  }
  return [
    ...intentSections,
    {
      name: "Escalation reason",
      options: staffReasonCodes.map((code) => ({
        value: `reason:${code}` as const,
        label: staffReasonCodeLabels[code],
        isChecked: filter.escalationReasons.includes(code),
      })),
    },
  ];
}

/**
 * Turn one value of the Filters menu on or off.
 *
 * @param filter - The current filter.
 * @param value - The value that staff chose.
 * @returns The new filter, each list in the order of the menu.
 */
export function toggleQueueFilter(filter: QueueFilter, value: QueueFilterValue): QueueFilter {
  if (value.startsWith("intent:")) {
    const label = value.slice("intent:".length);
    const chosen = filter.intents.some((intent) => intent === label)
      ? filter.intents.filter((intent) => intent !== label)
      : [...filter.intents, label];
    return { ...filter, intents: filterIntents.filter((intent) => chosen.includes(intent)) };
  }
  const code = value.slice("reason:".length);
  const chosen = filter.escalationReasons.some((reason) => reason === code)
    ? filter.escalationReasons.filter((reason) => reason !== code)
    : [...filter.escalationReasons, code];
  return {
    ...filter,
    escalationReasons: staffReasonCodes.filter((reason) => chosen.includes(reason)),
  };
}
