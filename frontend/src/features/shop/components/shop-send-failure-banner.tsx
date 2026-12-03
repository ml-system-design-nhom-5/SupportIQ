/**
 * The shared error and unknown-outcome banner of sending a customer support message
 * (`createShopTicket`). After a timeout, a lost connection, `502`, or `504` nobody knows whether
 * it arrived, and sending the same text again reuses its key (ERR-15, ERR-16, TS-29).
 */
import { StatusBanner } from "@/design-system";
import {
  describeFailure,
  FailureBanner,
  getRequestFailure,
  isWriteOutcomeUnknown,
  optionalField,
  type RequestFailure,
} from "@/features/backend-requests";

/** Props of {@link ShopSendFailureBanner}. */
type ShopSendFailureBannerProps = {
  readonly failure: RequestFailure;
  /** Shown on `404` when an order was attached. */
  readonly notFoundMessage?: string;
};

/**
 * Read a typed failure from a `createShopTicket` mutation error, or render nothing when absent.
 *
 * @param props - The failure and optional `404` detail.
 * @returns The alert banner.
 */
export function ShopSendFailureBanner({ failure, notFoundMessage }: ShopSendFailureBannerProps) {
  if (!isWriteOutcomeUnknown(failure)) {
    return (
      <FailureBanner
        lead="Your message was not sent."
        failure={failure}
        {...optionalField("notFoundMessage", notFoundMessage)}
      />
    );
  }
  const { traceId } = describeFailure(failure);
  return (
    <StatusBanner
      tone="danger"
      lead="Your message may have arrived."
      {...optionalField("traceId", traceId)}
    >
      We could not confirm it. Sending the same text again is safe: support gets it once.
    </StatusBanner>
  );
}

/** Re-exported helper so message forms inspect mutation errors uniformly. */
export { getRequestFailure };
