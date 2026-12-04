/**
 * Read per-suggestion developer details (`getSuggestionDeveloperDetails`):
 * unified pipeline trace and LLM-as-a-Judge evaluation. The status of a deferred judgment is part
 * of the query key, so the details load again when its verdict arrives (ADR-0043).
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import { requestData } from "@/features/backend-requests";
import type { SuggestionDeveloperDetailsContract } from "@/features/console/api/contract-types";

export type DeveloperDetailsRequest = {
  readonly ticketId: string;
  readonly suggestionId: string;
  /** The status of the deferred judgment of the draft; absent without one. */
  readonly judgmentStatus?: string;
  readonly isEnabled: boolean;
};

/**
 * Fetch developer observability details for one suggestion when the modal is open.
 */
export function useDeveloperDetails(
  request: DeveloperDetailsRequest,
): UseQueryResult<SuggestionDeveloperDetailsContract> {
  const client = useBackendClient();
  return useQuery({
    queryKey: [
      "console",
      "developer-details",
      request.ticketId,
      request.suggestionId,
      request.judgmentStatus,
    ] as const,
    enabled: request.isEnabled && request.ticketId.length > 0 && request.suggestionId.length > 0,
    queryFn: ({ signal }) =>
      requestData(
        () =>
          client.GET(
            "/v1/console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details",
            {
              params: {
                path: {
                  ticket_id: request.ticketId,
                  suggestion_id: request.suggestionId,
                },
              },
              signal,
            },
          ),
        (data) => data,
      ),
  });
}
