/**
 * The ticket workspace (console UI design, Layout, Column controls, and placement rules): the
 * ticket header and the banners span the full width; below them, the middle column holds the
 * customer message, the intent, and the reply area, and the right column holds the AI sidebar
 * under its header "AI details". A splitter resizes the AI sidebar within its limits in px, and
 * the middle column keeps its least width; a collapsed AI sidebar keeps a 48 px rail with the
 * marks of what it hides. The AI sidebar keeps its width when the window grows, so the middle
 * column takes the rest. Each column scrolls on its own.
 */
import { Lightbulb, PanelRightClose, PanelRightOpen } from "lucide-react";
import { type ReactNode, use } from "react";
import { Group, Panel } from "react-resizable-panels";

import {
  ColumnRail,
  type ColumnRailMark,
  useRailFocus,
} from "@/design-system/components/column-rail";
import { ColumnSeparator } from "@/design-system/primitives/column-separator";
import { ConsoleColumnsContext } from "@/design-system/primitives/console-columns-context";
import { IconButton } from "@/design-system/primitives/icon-button";
import { type ResizableColumn, useColumnPanel } from "@/design-system/primitives/use-column-panel";
import { consoleColumnSizes } from "@/design-system/tokens/column-sizes";

const { aiDetails, railWidth } = consoleColumnSizes;

/** Props of {@link WorkspaceLayout}. */
type WorkspaceLayoutProps = {
  readonly header: ReactNode;
  /** The banners, such as Authority required; absent when there are none. */
  readonly banners?: ReactNode;
  readonly main: ReactNode;
  readonly sidebar: ReactNode;
  /** The width of the AI sidebar, whether it is collapsed, and the handler of their changes. */
  readonly sidebarColumn: ResizableColumn;
  /** What the rail of the collapsed AI sidebar marks, such as a staff note; absent, or undefined,
   *  for none. */
  readonly sidebarMark?: ColumnRailMark | undefined;
};

/**
 * Render the workspace.
 *
 * @param props - The header, the banners, the middle column, the AI sidebar, its column, and the
 *   mark of its rail.
 * @returns The workspace, filling the space next to the inbox.
 */
export function WorkspaceLayout({
  header,
  banners,
  main,
  sidebar,
  sidebarColumn,
  sidebarMark,
}: WorkspaceLayoutProps) {
  // Inside the inbox layout, a narrow window can collapse the AI sidebar without changing the
  // preference (console UI design, Narrow windows).
  const columnsFit = use(ConsoleColumnsContext);
  const isCollapsedForWidth = columnsFit?.aiDetails.isCollapsedForWidth ?? false;
  const isCollapsed = columnsFit?.aiDetails.isCollapsed ?? sidebarColumn.isCollapsed;
  const setIsCollapsed = (shouldCollapse: boolean) => {
    if (isCollapsedForWidth && !shouldCollapse) {
      columnsFit?.openWhileNarrow("aiDetails");
    } else {
      sidebarColumn.onChange({ width: sidebarColumn.width, isCollapsed: shouldCollapse });
    }
  };
  // The panel shows the fitted state; only a change that staff make reaches the preference.
  const { panelRef, reportLayout, reportResize, isRail } = useColumnPanel(
    {
      width: sidebarColumn.width,
      isCollapsed,
      onChange: (column) => {
        if (isCollapsedForWidth && !column.isCollapsed) {
          columnsFit?.openWhileNarrow("aiDetails");
        } else {
          sidebarColumn.onChange(column);
        }
      },
    },
    aiDetails.minWidth,
  );
  const { columnRef, openButtonRef } = useRailFocus(isRail);
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {header}
      {banners === undefined ? null : (
        <div className="flex flex-col gap-2 px-4 pt-4">{banners}</div>
      )}
      <Group className="flex min-h-0 flex-1 p-4" onLayoutChanged={reportLayout}>
        <Panel
          id="middle"
          minSize={consoleColumnSizes.middleMinWidth}
          // `relative` on every column that scrolls: an absolutely positioned descendant, such as
          // `sr-only` text, then scrolls and clips with its column instead of making the page
          // taller (UI-33).
          className="relative flex min-w-0 flex-col gap-4 overflow-y-auto"
        >
          {main}
        </Panel>
        <ColumnSeparator
          label="Resize AI details"
          onKeyDown={(event) => {
            // The library collapses only the column before a splitter; Enter here is for the AI
            // sidebar after it (console UI design, Column controls).
            if (event.key === "Enter") {
              setIsCollapsed(!isRail);
            }
          }}
        />
        <Panel
          id="ai-details"
          panelRef={panelRef}
          defaultSize={isCollapsed ? railWidth : sidebarColumn.width}
          // A rail that the window forces has the one size of a rail, so the library never draws
          // it wider in a window without room for AI details; a rail that staff chose keeps the
          // limits of AI details, so the splitter can drag it open (console UI design, Narrow
          // windows, Column controls).
          minSize={isCollapsedForWidth ? railWidth : aiDetails.minWidth}
          maxSize={isCollapsedForWidth ? railWidth : aiDetails.maxWidth}
          onResize={reportResize}
          collapsible
          collapsedSize={railWidth}
          groupResizeBehavior="preserve-pixel-size"
          className="relative flex flex-col"
        >
          <section
            ref={columnRef}
            aria-label="AI details"
            className="relative flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto"
          >
            {isRail ? (
              <ColumnRail
                openLabel="Open AI details"
                openIcon={PanelRightOpen}
                icon={Lightbulb}
                mark={sidebarMark}
                onOpen={() => {
                  setIsCollapsed(false);
                }}
                openButtonRef={openButtonRef}
              />
            ) : (
              <>
                {/* A label, not a heading: the panels of the sidebar are level-2 headings, like
                    those of the middle column. PanelHeader draws a panel header, not this label. */}
                <div className="flex items-center gap-2 text-xs font-semibold text-text-muted">
                  AI details
                  <span className="ml-auto">
                    <IconButton
                      label="Collapse AI details"
                      icon={PanelRightClose}
                      isExpanded
                      onClick={() => {
                        setIsCollapsed(true);
                      }}
                    />
                  </span>
                </div>
                {sidebar}
              </>
            )}
          </section>
        </Panel>
      </Group>
    </div>
  );
}
