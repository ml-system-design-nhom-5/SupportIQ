/**
 * The inbox on the left and the selected ticket on the right (console UI design, Layout and
 * Column controls). The `main` landmark holds both: the inbox is a navigation landmark of links
 * to tickets, and the splitter between the columns sits inside `main`, as axe requires of every
 * content (rule `region`); an `aside` would have to stand outside `main`, and the splitter with
 * it. The splitter resizes the inbox within its limits in px, and a collapsed inbox keeps a 48 px
 * rail. The inbox keeps its width when the window grows, so the ticket takes the rest. When the
 * window is too narrow for the open columns, the inbox and then the AI sidebar show their rails
 * without changing the preference, and the console never gets narrower than 680 px (console UI
 * design, Narrow windows).
 */
import { cva } from "class-variance-authority";
import { Inbox, PanelLeftOpen } from "lucide-react";
import { type ReactNode, type RefObject, useLayoutEffect, useRef, useState } from "react";
import { Group, Panel } from "react-resizable-panels";

import { ColumnRail, useRailFocus } from "@/design-system/components/column-rail";
import { ColumnSeparator } from "@/design-system/primitives/column-separator";
import { ConsoleColumnsContext } from "@/design-system/primitives/console-columns-context";
import {
  fitConsoleColumns,
  isConsoleNarrow,
  minimumConsoleWidthOf,
  type SideColumn,
} from "@/design-system/primitives/fit-console-columns";
import { type ResizableColumn, useColumnPanel } from "@/design-system/primitives/use-column-panel";
import { consoleColumnSizes } from "@/design-system/tokens/column-sizes";

const {
  inbox: inboxSizes,
  aiDetails,
  railWidth,
  separatorWidth,
  workspacePadding,
} = consoleColumnSizes;

/**
 * The least width of the ticket: the middle column at its least, the AI sidebar at its least,
 * the splitter between them, and the padding of the workspace. So the inbox splitter stops before
 * the middle column gets narrower than its least width.
 */
/** The console keeps the least width of its fitted columns; below it, the page scrolls sideways. */
const mainVariants = cva("flex min-h-0 flex-1", {
  variants: {
    minimumWidth: {
      "both-rails": "min-w-console",
      "inbox-open": "min-w-console-inbox-open",
      "ai-details-open": "min-w-console-ai-details-open",
    },
  },
});

/** The least width of the ticket: the middle column, a splitter, the padding, and the AI sidebar. */
const TICKET_BASE_MIN_WIDTH = consoleColumnSizes.middleMinWidth + separatorWidth + workspacePadding;

/** Props of {@link InboxLayout}. */
type InboxLayoutProps = {
  readonly inbox: ReactNode;
  /** The width of the inbox, whether it is collapsed, and the handler of their changes. */
  readonly inboxColumn: ResizableColumn;
  /**
   * The AI sidebar as the account keeps it, so that the inbox gives way before it when the window
   * is narrow (console UI design, Narrow windows).
   */
  readonly aiDetailsColumn: ResizableColumn;
  /** The workspace of the selected ticket, or the prompt to select one. */
  readonly children: ReactNode;
};

/**
 * Render the inbox next to the selected ticket.
 *
 * @param props - The inbox, its column, and the selected ticket.
 * @returns The two columns and the splitter.
 */
export function InboxLayout({ inbox, inboxColumn, aiDetailsColumn, children }: InboxLayoutProps) {
  const mainRef = useRef<HTMLElement>(null);
  const consoleWidth = useElementWidth(mainRef);
  const [openedWhileNarrow, setOpenedWhileNarrow] = useState<SideColumn | undefined>(undefined);
  const isCollapsedByChoice = {
    inbox: inboxColumn.isCollapsed,
    aiDetails: aiDetailsColumn.isCollapsed,
  };
  const isNarrow = isConsoleNarrow(consoleWidth, isCollapsedByChoice);
  if (!isNarrow && openedWhileNarrow !== undefined) {
    // A column opened while narrow stays open only until the window is wide enough again.
    setOpenedWhileNarrow(undefined);
  }
  const effectiveOpenedWhileNarrow = isNarrow ? openedWhileNarrow : undefined;
  const fitted = fitConsoleColumns({
    consoleWidth,
    isCollapsedByChoice,
    openedWhileNarrow: effectiveOpenedWhileNarrow,
  });
  const openInbox = () => {
    if (fitted.inbox.isCollapsedForWidth) {
      setOpenedWhileNarrow("inbox");
    } else {
      inboxColumn.onChange({ width: inboxColumn.width, isCollapsed: false });
    }
  };
  // The panel shows the fitted state; only a change that staff make reaches the preference.
  const { panelRef, reportLayout, reportResize, isRail } = useColumnPanel(
    {
      width: inboxColumn.width,
      isCollapsed: fitted.inbox.isCollapsed,
      onChange: (column) => {
        if (fitted.inbox.isCollapsedForWidth && !column.isCollapsed) {
          setOpenedWhileNarrow("inbox");
        } else {
          inboxColumn.onChange(column);
        }
      },
    },
    inboxSizes.minWidth,
  );
  const { columnRef, openButtonRef } = useRailFocus(isRail);
  // The library ignores a collapse that leaves its layout too narrow for every lower limit, which
  // a window that just got narrower has, so the ticket asks only for the room of the ticket with
  // both rails. The inbox splitter stops in time instead: the inbox may take only the room that
  // leaves the ticket the middle column and the AI sidebar as it fits.
  const ticketNeededWidth =
    TICKET_BASE_MIN_WIDTH + (fitted.aiDetails.isCollapsed ? railWidth : aiDetails.minWidth);
  const inboxMaxWidth =
    consoleWidth === undefined
      ? inboxSizes.maxWidth
      : Math.max(
          inboxSizes.minWidth,
          Math.min(inboxSizes.maxWidth, consoleWidth - separatorWidth - ticketNeededWidth),
        );
  const columnsFit = { aiDetails: fitted.aiDetails, openWhileNarrow: setOpenedWhileNarrow };
  return (
    <main
      ref={mainRef}
      className={mainVariants({ minimumWidth: minimumConsoleWidthOf(effectiveOpenedWhileNarrow) })}
    >
      <Group className="flex min-w-0 flex-1" onLayoutChanged={reportLayout}>
        <Panel
          id="inbox"
          panelRef={panelRef}
          defaultSize={inboxColumn.isCollapsed ? railWidth : inboxColumn.width}
          // A rail that the window forces has the one size of a rail, so the library never draws
          // it wider in a window without room for the open inbox; a rail that staff chose keeps
          // the limits of the open inbox, so the splitter can drag it open (console UI design,
          // Narrow windows, Column controls).
          minSize={fitted.inbox.isCollapsedForWidth ? railWidth : inboxSizes.minWidth}
          maxSize={fitted.inbox.isCollapsedForWidth ? railWidth : inboxMaxWidth}
          onResize={reportResize}
          collapsible
          collapsedSize={railWidth}
          groupResizeBehavior="preserve-pixel-size"
          // `relative`: the library gives each panel `overflow: auto`, and an absolutely
          // positioned descendant, such as `sr-only` text, stays inside a column only when the
          // column is its containing block. Otherwise it makes the page taller, and the whole
          // console scrolls away under the window (UI-33).
          className="relative flex flex-col border-r border-border bg-surface"
        >
          <nav ref={columnRef} aria-label="Inbox" className="flex min-h-0 flex-1 flex-col">
            {isRail ? (
              <ColumnRail
                openLabel="Open inbox"
                openIcon={PanelLeftOpen}
                icon={Inbox}
                onOpen={openInbox}
                openButtonRef={openButtonRef}
              />
            ) : (
              inbox
            )}
          </nav>
        </Panel>
        <ColumnSeparator
          label="Resize inbox"
          onKeyDown={(event) => {
            // The library opens a rail with Enter only when the window has room for the open
            // inbox; the console opens it in every window. Enter on an open inbox stays with the
            // library, which collapses it (console UI design, Column controls, Narrow windows).
            if (event.key === "Enter" && isRail) {
              openInbox();
            }
          }}
        />
        <Panel
          id="ticket"
          minSize={TICKET_BASE_MIN_WIDTH + railWidth}
          className="relative flex min-w-0 flex-col"
        >
          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            <ConsoleColumnsContext value={columnsFit}>{children}</ConsoleColumnsContext>
          </div>
        </Panel>
      </Group>
    </main>
  );
}

/**
 * Measure the width of an element, and again whenever it changes.
 *
 * @param ref - The element.
 * @returns The width in px, or undefined until the element is measured.
 */
function useElementWidth(ref: RefObject<HTMLElement | null>): number | undefined {
  const [width, setWidth] = useState<number | undefined>(undefined);
  useLayoutEffect(() => {
    const element = ref.current;
    if (element === null) {
      return;
    }
    const observer = new ResizeObserver(([entry]) => {
      if (entry !== undefined) {
        setWidth(Math.round(entry.contentRect.width));
      }
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [ref]);
  return width;
}
