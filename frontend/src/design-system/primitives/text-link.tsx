/**
 * A link to another page of the app, in the `primary` role. {@link textLinkVariants} also styles
 * {@link ExternalLink}.
 */
import { cva } from "class-variance-authority";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { cn } from "@/design-system/primitives/class-names";
import { FOCUS_RING_CLASSES } from "@/design-system/primitives/focus-ring";

/** The classes of a link in text, with the focus ring, shared with the link that leaves the app. */
export const textLinkVariants = cva(
  cn("rounded-sm text-primary", FOCUS_RING_CLASSES),
  // `primary` is close to `text`, so a link in text is underlined: color alone does not mark it
  // (UI-30, WCAG 1.4.1; visual refresh design, Palette).
  {
    variants: {
      emphasis: {
        default: "underline",
        strong: "font-medium hover:underline",
        card: "font-medium text-text after:absolute after:inset-0",
      },
    },
  },
);

/**
 * `default` for links in text, always underlined; `strong` for the name of an item in a list or a
 * card, which its place marks as a link; `card` for the name of a card that the whole card opens:
 * the link covers its nearest positioned ancestor.
 */
export type TextLinkEmphasis = "default" | "strong" | "card";

/** Props of {@link TextLink}. */
type TextLinkProps = {
  /** The app path to open. */
  readonly to: string;
  readonly emphasis?: TextLinkEmphasis;
  readonly children: ReactNode;
};

/**
 * Render an in-app link.
 *
 * @param props - The target path, the emphasis, and the label.
 * @returns The link.
 */
export function TextLink({ to, emphasis = "default", children }: TextLinkProps) {
  return (
    <Link to={to} className={textLinkVariants({ emphasis })}>
      {children}
    </Link>
  );
}
