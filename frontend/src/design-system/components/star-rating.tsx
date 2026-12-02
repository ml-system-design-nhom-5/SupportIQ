/**
 * The rating of a support reply in the shop (reply ratings design, Screens; ADR-0038): five stars
 * to choose and Send rating, then the read-only stars of the sent rating. The stars are a native
 * radio group, so Tab reaches the group and the arrow keys move the choice (UI-30). Each star has
 * the name "1 star" to "5 stars", and the chosen value shows as text, so the meaning does not
 * rely on the icons alone (UI-11).
 */
import { Star } from "lucide-react";
import type { ReactNode, Ref } from "react";

import { Button } from "@/design-system/primitives/button";
import { cn } from "@/design-system/primitives/class-names";
import { Text } from "@/design-system/primitives/text";

/** The star values, from the lowest to the highest. */
const starValues = [1, 2, 3, 4, 5] as const;

/** The highest rating. */
const HIGHEST_STARS = 5;

/** The question that names the group of stars. */
const QUESTION = "How helpful was this reply?";

/** Props of {@link StarRatingForm}. */
type StarRatingFormProps = {
  /** The `name` of the radio buttons, unique on the page. */
  readonly name: string;
  /** The chosen stars, or undefined before a choice. */
  readonly value: number | undefined;
  readonly onValueChange: (stars: number) => void;
  readonly onSend: () => void;
  /** True while the rating is sending: the stars and Send rating ignore input. */
  readonly isSending: boolean;
  /** A message about a failed send, with its action, under the button. */
  readonly failure?: ReactNode;
};

/**
 * Render the stars to choose and Send rating.
 *
 * @param props - The choice, its handlers, and the state of the send.
 * @returns The form.
 */
export function StarRatingForm({
  name,
  value,
  onValueChange,
  onSend,
  isSending,
  failure,
}: StarRatingFormProps) {
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (value !== undefined && !isSending) {
          onSend();
        }
      }}
    >
      <fieldset className="flex flex-col gap-1" disabled={isSending}>
        <legend className="mb-1 text-sm font-medium text-text">{QUESTION}</legend>
        <div className="flex flex-wrap items-center gap-1">
          {starValues.map((stars) => (
            <label key={stars} className="group cursor-pointer">
              <input
                type="radio"
                name={name}
                value={stars}
                checked={stars === value}
                className="peer sr-only"
                onChange={() => {
                  onValueChange(stars);
                }}
              />
              <span className="sr-only">{formatStars(stars)}</span>
              <StarIcon
                isFilled={value !== undefined && stars <= value}
                className="rounded-sm transition-colors duration-100 group-hover:text-primary peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-focus-ring"
              />
            </label>
          ))}
          <Text size="sm" tone="muted">
            {value === undefined ? "Choose 1 to 5 stars" : `${String(value)} out of 5`}
          </Text>
        </div>
      </fieldset>
      <Text size="sm" tone="muted">
        You can rate each reply once.
      </Text>
      <div>
        <Button
          type="submit"
          size="lg"
          width="full-on-phone"
          isPending={isSending}
          disabled={value === undefined}
        >
          Send rating
        </Button>
      </div>
      {failure}
    </form>
  );
}

/** Props of {@link RatedStars}. */
type RatedStarsProps = {
  /** From 1 to 5. */
  readonly stars: number;
  /** The text, for a script that moves the focus to it after the send (UI-30). */
  readonly ref?: Ref<HTMLParagraphElement>;
};

/**
 * Render a sent rating, read-only.
 *
 * @param props - The stars.
 * @returns The stars and the sentence that says them.
 */
export function RatedStars({ stars, ref }: RatedStarsProps) {
  return (
    <p ref={ref} tabIndex={-1} className="flex flex-wrap items-center gap-2 outline-none">
      <span aria-hidden="true" className="flex gap-1">
        {starValues.map((value) => (
          <StarIcon key={value} isFilled={value <= stars} />
        ))}
      </span>
      <Text size="sm" tone="muted">
        You rated this reply {String(stars)} out of {String(HIGHEST_STARS)}.
      </Text>
    </p>
  );
}

/**
 * Render one star, filled or outlined.
 *
 * @param props - Whether the star is filled, and extra classes such as its focus outline.
 * @returns The decorative icon.
 */
function StarIcon({
  isFilled,
  className,
}: {
  readonly isFilled: boolean;
  readonly className?: string;
}) {
  return (
    <Star
      aria-hidden="true"
      className={cn(
        "size-6",
        isFilled ? "fill-current text-primary" : "fill-none text-border-strong",
        className,
      )}
    />
  );
}

/**
 * Name a star value.
 *
 * @param stars - From 1 to 5.
 * @returns "1 star" or, for example, "4 stars".
 */
function formatStars(stars: number): string {
  return stars === 1 ? "1 star" : `${String(stars)} stars`;
}
