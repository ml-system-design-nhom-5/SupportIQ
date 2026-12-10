/**
 * What the inbox shows while a search or filters narrow the queue (inbox search and filters
 * design): Clear search and Clear filters, each while it has something to clear, and the line
 * "Showing tickets that match" above the list.
 */
import { Button } from "@/design-system/primitives/button";

/** Props of {@link InboxClearActions} and {@link InboxMatchBar}. */
export type InboxClearActionsProps = {
  /** Clear search: absent without a search. */
  readonly onClearSearch?: () => void;
  /** Clear filters: absent without a filter. */
  readonly onClearFilters?: () => void;
};

/**
 * Render Clear search and Clear filters.
 *
 * @param props - The clear handlers that apply.
 * @returns The buttons, or nothing when neither applies.
 */
export function InboxClearActions({ onClearSearch, onClearFilters }: InboxClearActionsProps) {
  if (onClearSearch === undefined && onClearFilters === undefined) {
    return null;
  }
  return (
    <div className="flex flex-wrap gap-2">
      {onClearSearch === undefined ? null : (
        <Button size="sm" variant="ghost" onClick={onClearSearch}>
          Clear search
        </Button>
      )}
      {onClearFilters === undefined ? null : (
        <Button size="sm" variant="ghost" onClick={onClearFilters}>
          Clear filters
        </Button>
      )}
    </div>
  );
}

/**
 * Render the line above a narrowed list.
 *
 * @param props - The clear handlers that apply.
 * @returns "Showing tickets that match" with the buttons.
 */
export function InboxMatchBar(props: InboxClearActionsProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2">
      <p className="text-sm text-text-muted">Showing tickets that match</p>
      <InboxClearActions {...props} />
    </div>
  );
}
