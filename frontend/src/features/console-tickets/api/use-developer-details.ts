/**
 * Read per-suggestion developer details (`getSuggestionDeveloperDetails`):
 * unified pipeline trace, runtime adaptive masking execution, and LLM-as-a-Judge evaluation.
 */
import { useQuery, type UseQueryResult } from "@tanstack/react-query";

import { useBackendClient } from "@/api/client";
import { requestData } from "@/features/backend-requests";
import type { SuggestionDeveloperDetailsContract } from "@/features/console-tickets/api/contract-types";

export type DeveloperDetailsRequest = {
  readonly ticketId: string;
  readonly suggestionId: string;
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
    queryKey: ["console", "developer-details", request.ticketId, request.suggestionId] as const,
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
