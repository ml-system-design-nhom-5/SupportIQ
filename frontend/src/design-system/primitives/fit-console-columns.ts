/**
 * Which console columns show as rails at a console width (console UI design, Narrow windows). When
 * the columns no longer fit at their lower limits, the inbox collapses to its rail first and the
 * AI sidebar next, so staff keep the ticket and its AI evidence for as long as possible. Staff can
 * open a rail while the window is narrow: that column then stays open whatever the width, the other
 * one gives way, and when the two still do not fit, the console gets wider than the window and the
 * page scrolls sideways ({@link minimumConsoleWidthOf}). Nothing here is saved; the preference of
 * the account stays as staff chose it (UI-15).
 */
import { consoleColumnSizes } from "@/design-system/tokens/column-sizes";

const { inbox, aiDetails, middleMinWidth, railWidth, separatorWidth, workspacePadding } =
  consoleColumnSizes;

/** A side column of the console. */
export type SideColumn = "inbox" | "aiDetails";

/** What a side column shows. */
export type FittedColumn = {
  /** True when the column shows its rail, by the choice of staff or because it does not fit. */
  readonly isCollapsed: boolean;
  /** True when the column shows its rail only because the window is too narrow. */
  readonly isCollapsedForWidth: boolean;
};

/** The side columns as the console shows them. */
export type FittedColumns = Readonly<Record<SideColumn, FittedColumn>>;

/** What decides the fit. */
export type ColumnFitInput = {
  /** The width of the console in px; undefined before it is measured, which counts as wide. */
  readonly consoleWidth: number | undefined;
  /** Whether staff collapsed each column, as the account keeps it. */
  readonly isCollapsedByChoice: Readonly<Record<SideColumn, boolean>>;
  /** The column that staff opened from its rail while the window was narrow, if any. */
  readonly openedWhileNarrow?: SideColumn | undefined;
};

/** The order in which the side columns give way, by default. */
const defaultCollapseOrder: readonly SideColumn[] = ["inbox", "aiDetails"];

/**
 * The least width of the console: both rails and the middle column at its lower limit, 680 px.
 * Below it, the console keeps this width and the page scrolls sideways.
 */
export const NARROWEST_CONSOLE_WIDTH =
  railWidth + separatorWidth + middleMinWidth + separatorWidth + railWidth + workspacePadding;

/**
 * Decide which side columns show as rails.
 *
 * @param input - The width of the console, the choices of staff, and a column opened while narrow.
 * @returns Each side column, collapsed or open, and whether only the width collapsed it.
 */
export function fitConsoleColumns(input: ColumnFitInput): FittedColumns {
  const isRail: Record<SideColumn, boolean> = { ...input.isCollapsedByChoice };
  const { consoleWidth, openedWhileNarrow } = input;
  if (consoleWidth !== undefined) {
    // A column that staff opened while narrow never gives way, so its Open button always opens it.
    const order = defaultCollapseOrder.filter((column) => column !== openedWhileNarrow);
    for (const column of order) {
      if (measureNeededWidth(isRail) <= consoleWidth) {
        break;
      }
      isRail[column] = true;
    }
  }
  return {
    inbox: toFittedColumn(isRail.inbox, input.isCollapsedByChoice.inbox),
    aiDetails: toFittedColumn(isRail.aiDetails, input.isCollapsedByChoice.aiDetails),
  };
}

/** The least width that the console keeps, which names a width token. */
export type MinimumConsoleWidth = "both-rails" | "inbox-open" | "ai-details-open";

/** The width with the inbox open at its lower limit and the AI sidebar as a rail: 832 px. */
export const CONSOLE_WIDTH_WITH_INBOX =
  inbox.minWidth + separatorWidth + middleMinWidth + separatorWidth + railWidth + workspacePadding;

/** The width with the AI sidebar open at its lower limit and the inbox as a rail: 912 px. */
export const CONSOLE_WIDTH_WITH_AI_DETAILS =
  railWidth +
  separatorWidth +
  middleMinWidth +
  separatorWidth +
  aiDetails.minWidth +
  workspacePadding;

/**
 * Tell the least width that the console keeps: room for both rails, or for the side column that
 * staff opened from its rail while the window is narrow. Below it, the page scrolls sideways. A
 * column that the fit leaves open by itself never widens the console, so the window can still
 * collapse it.
 *
 * @param openedWhileNarrow - The column that staff opened while the window is narrow, if any.
 * @returns The width, as the name of its token.
 */
export function minimumConsoleWidthOf(
  openedWhileNarrow: SideColumn | undefined,
): MinimumConsoleWidth {
  switch (openedWhileNarrow) {
    case "inbox": {
      return "inbox-open";
    }
    case "aiDetails": {
      return "ai-details-open";
    }
    case undefined: {
      return "both-rails";
    }
  }
}

/**
 * Tell whether the window is too narrow for every column that staff keep open.
 *
 * @param consoleWidth - The width of the console in px, or undefined before it is measured.
 * @param isCollapsedByChoice - Whether staff collapsed each column.
 * @returns True when at least one open column must give way.
 */
export function isConsoleNarrow(
  consoleWidth: number | undefined,
  isCollapsedByChoice: Readonly<Record<SideColumn, boolean>>,
): boolean {
  return consoleWidth !== undefined && measureNeededWidth(isCollapsedByChoice) > consoleWidth;
}

/**
 * Add up the width that the columns need at their lower limits.
 *
 * @param isRail - Whether each side column shows its rail.
 * @returns The width in px.
 */
function measureNeededWidth(isRail: Readonly<Record<SideColumn, boolean>>): number {
  const inboxWidth = isRail.inbox ? railWidth : inbox.minWidth;
  const aiDetailsWidth = isRail.aiDetails ? railWidth : aiDetails.minWidth;
  return (
    inboxWidth +
    separatorWidth +
    middleMinWidth +
    separatorWidth +
    aiDetailsWidth +
    workspacePadding
  );
}

/**
 * Build what a side column shows.
 *
 * @param isRail - Whether the column shows its rail.
 * @param isCollapsedByChoice - Whether staff collapsed it.
 * @returns The fitted column.
 */
function toFittedColumn(isRail: boolean, isCollapsedByChoice: boolean): FittedColumn {
  return { isCollapsed: isRail, isCollapsedForWidth: isRail && !isCollapsedByChoice };
}
