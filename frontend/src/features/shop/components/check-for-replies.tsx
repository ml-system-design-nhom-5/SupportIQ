/**
 * Check for replies (shop UI design, Check for replies): the customer loads a ticket list again on
 * demand, so a reply that staff sent while the page was open appears without polling. The list and
 * the message box stay as they are while it loads. When the check fails, a banner says so until a
 * later load of the list succeeds.
 */
import { RefreshCw } from "lucide-react";
import { type ReactNode, useState } from "react";

import { Button } from "@/design-system";
import { FailureBanner, getRequestFailure } from "@/features/backend-requests";
import type { TicketListQuery } from "@/features/shop/api/use-ticket-lists";

/** What a screen needs to offer Check for replies. */
type CheckForReplies = {
  /** The button, absent until the list has loaded once. */
  readonly button: ReactNode | undefined;
  /** The banner of a failed check, absent otherwise. */
  readonly failureBanner: ReactNode | undefined;
};

/**
 * Offer Check for replies for a ticket list.
 *
 * @param query - The infinite query of the list.
 * @returns The button and the banner of a failed check, which the screen places.
 */
export function useCheckForReplies(query: TicketListQuery): CheckForReplies {
  const [hasChecked, setHasChecked] = useState(false);
  if (query.data === undefined) {
    return { button: undefined, failureBanner: undefined };
  }
  const failure = query.isRefetchError ? getRequestFailure(query.error) : undefined;
  return {
    button: (
      <Button
        size="lg"
        leadingIcon={RefreshCw}
        isPending={query.isRefetching}
        onClick={() => {
          setHasChecked(true);
          void query.refetch();
        }}
      >
        Check for replies
      </Button>
    ),
    failureBanner:
      hasChecked && !query.isRefetching && failure !== undefined ? (
        <FailureBanner lead="We could not check for replies." failure={failure} />
      ) : undefined,
  };
}
