/**
 * The rating of one reply on the order page (reply ratings design, Screens; ADR-0041). The
 * customer chooses 1 to 5 stars and sends them once. While the choice stays the same after a
 * failure, Try again reuses its `Idempotency-Key`, so `backend` records it at most once (TS-29).
 * When the ticket was rated already, such as from another tab, the tickets load again and show
 * that rating. After a success the focus moves to the sentence of the sent rating (UI-30).
 */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { RatedStars, StarRatingForm } from "@/design-system";
import {
  FailureBanner,
  getRequestFailure,
  type RequestFailure,
  useCreateIdempotencyKey,
} from "@/features/backend-requests";
import { shopQueryKeys } from "@/features/shop/api/shop-query-keys";
import { useRateShopTicket } from "@/features/shop/api/use-rate-shop-ticket";
import type { ShopTicket } from "@/features/shop/model/ticket";

/** Props of {@link ReplyRating}. */
type ReplyRatingProps = {
  /** A ticket with a reply. */
  readonly ticket: ShopTicket;
};

/**
 * Render the stars of a replied ticket, or its sent rating.
 *
 * @param props - The ticket.
 * @returns The form, or the read-only rating.
 */
export function ReplyRating({ ticket }: ReplyRatingProps) {
  const ratedRef = useRef<HTMLParagraphElement>(null);
  // The rating that this page just sent shows at once, before the tickets load again.
  const [sentStars, setSentStars] = useState<number | undefined>(undefined);
  useEffect(() => {
    if (sentStars !== undefined) {
      ratedRef.current?.focus();
    }
  }, [sentStars]);
  const stars = ticket.rating?.stars ?? sentStars;
  if (stars !== undefined) {
    return <RatedStars ref={ratedRef} stars={stars} />;
  }
  return <RatingForm ticket={ticket} onRated={setSentStars} />;
}

/** Props of {@link RatingForm}. */
type RatingFormProps = {
  readonly ticket: ShopTicket;
  /** Called with the recorded stars once the rating was recorded. */
  readonly onRated: (stars: number) => void;
};

/**
 * Render the stars to choose and send.
 *
 * @param props - The ticket and what happens after a success.
 * @returns The form, with the failure of the last send.
 */
function RatingForm({ ticket, onRated }: RatingFormProps) {
  const name = useId();
  const queryClient = useQueryClient();
  const rate = useRateShopTicket(ticket);
  const createIdempotencyKey = useCreateIdempotencyKey();
  const [stars, setStars] = useState<number | undefined>(undefined);
  const failure = getRequestFailure(rate.error);

  const handleSend = () => {
    if (stars === undefined) {
      return;
    }
    const failedSend = rate.isError ? rate.variables : undefined;
    rate.mutate(
      {
        stars,
        idempotencyKey:
          failedSend?.stars === stars ? failedSend.idempotencyKey : createIdempotencyKey(),
      },
      {
        onSuccess: (rated) => {
          onRated(rated.rating?.stars ?? stars);
        },
        onError: (error) => {
          if (isRatedOrNotRatable(getRequestFailure(error))) {
            void queryClient.invalidateQueries({
              queryKey: shopQueryKeys.ticketsOfOrder(ticket.orderId),
            });
          }
        },
      },
    );
  };

  return (
    <StarRatingForm
      name={name}
      value={stars}
      onValueChange={setStars}
      onSend={handleSend}
      isSending={rate.isPending}
      failure={
        failure === undefined ? null : (
          <FailureBanner lead="Your rating was not sent." failure={failure} />
        )
      }
    />
  );
}

/**
 * Tell whether `backend` refused the rating because of the ticket's state: rated already, or
 * without a reply.
 *
 * @param failure - The failure of the send, if any.
 * @returns True for `409 invalid-ticket-state`.
 */
function isRatedOrNotRatable(failure: RequestFailure | undefined): boolean {
  return failure?.kind === "problem" && failure.problemType === "invalid_ticket_state";
}
