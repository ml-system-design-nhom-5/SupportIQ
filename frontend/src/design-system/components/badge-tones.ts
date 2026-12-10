/**
 * The classes of a badge in each tone (UI-06), shared by {@link StatusBadge} and {@link Tag}, so a
 * tone looks the same on both (CODE-48). A badge is a square tag without a border, on the subtle
 * fill of its tone; a fact that is not a status to act on keeps its icon and label without the
 * fill, in `text-muted` (visual refresh design, Tags instead of pills).
 */
import { cva } from "class-variance-authority";

/** The badge classes of each tone. */
export const badgeVariants = cva(
  "inline-flex h-6 items-center gap-1 rounded-md text-xs font-medium whitespace-nowrap",
  {
    variants: {
      tone: {
        neutral: "bg-background text-text-muted",
        info: "bg-info-subtle text-info",
        success: "bg-success-subtle text-success",
        warning: "bg-warning-subtle text-warning",
        danger: "bg-danger-subtle text-danger",
        ai: "bg-ai-subtle text-ai",
      },
      isFact: { false: "px-2", true: "bg-transparent px-0 text-text-muted" },
    },
    defaultVariants: { isFact: false },
  },
);
