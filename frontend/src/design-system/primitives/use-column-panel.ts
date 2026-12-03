/**
 * Keep a resizable console column and its preference in step (console UI design, Column
 * controls): the preference opens or collapses the panel, and a resize or collapse that the
 * person makes with the splitter goes back into the preference, in px.
 */
import { useEffect, useRef } from "react";
import { type Layout, type LayoutChangedMeta, usePanelRef } from "react-resizable-panels";

/** A resizable column as the screen keeps it: its width in px and whether it is collapsed. */
export type ColumnState = {
  readonly width: number;
  readonly isCollapsed: boolean;
};

/** A resizable column and the handler of its changes. */
export type ResizableColumn = ColumnState & {
  readonly onChange: (column: ColumnState) => void;
};

/**
 * Connect a column to its panel.
 *
 * @param column - The width, whether it is collapsed, and the change handler.
 * @returns The ref of the panel, and the handler of a finished layout change of its group.
 */
export function useColumnPanel(column: ResizableColumn) {
  const panelRef = usePanelRef();
  const { width, isCollapsed } = column;
  // The state that the panel should show, for the callbacks of the library, which can run after a
  // later render than the one that created them.
  const wantedRef = useRef<ColumnState>({ width, isCollapsed });
  // True from a change that the person makes until the console wants its result, so the resync
  // below never undoes it in the frames before the preference is written.
  const isUserChangePendingRef = useRef(false);
  useEffect(() => {
    wantedRef.current = { width, isCollapsed };
    isUserChangePendingRef.current = false;
    syncPanel(panelRef.current, wantedRef.current);
  }, [panelRef, width, isCollapsed]);
  const reportLayout = (_layout: Layout, { isUserInteraction }: LayoutChangedMeta) => {
    // Only a change that the person makes with the splitter goes into the preference. The library
    // also reports its own changes, such as on mount or when the group resizes, and their size in
    // px is not reliable: on the next frame the group can have resized again before the library
    // sizes the panels, because its ResizeObserver runs after the frame callbacks. Such a width
    // would also move `defaultSize`, and the library registers the group again with its earlier
    // percentages at the new size (react-resizable-panels.js:1434), which loses the px.
    if (!isUserInteraction) {
      // The library can also collapse or open a collapsible panel by itself, such as when its
      // group is briefly too narrow for every lower limit; the panel then gets the state that the
      // console wants again (console UI design, Narrow windows).
      requestAnimationFrame(() => {
        if (!isUserChangePendingRef.current) {
          syncPanel(panelRef.current, wantedRef.current);
        }
      });
      return;
    }
    isUserChangePendingRef.current = true;
    // The library reports a finished change before React draws it, and the size in px comes from
    // the element (react-resizable-panels.js:1759), so the panel is read on the next frame.
    requestAnimationFrame(() => {
      const panel = panelRef.current;
      if (panel === null) {
        isUserChangePendingRef.current = false;
        return;
      }
      const isNowCollapsed = panel.isCollapsed();
      // A collapsed panel keeps the width that it opens to again.
      const nowWidth = isNowCollapsed ? width : Math.round(panel.getSize().inPixels);
      if (isNowCollapsed !== isCollapsed || nowWidth !== width) {
        column.onChange({ width: nowWidth, isCollapsed: isNowCollapsed });
      } else {
        isUserChangePendingRef.current = false;
      }
    });
  };
  return { panelRef, reportLayout };
}

/**
 * Give a panel the collapsed state that the console wants, with its width when it opens.
 *
 * @param panel - The panel, or null before it mounts.
 * @param wanted - The width and the collapsed state.
 */
function syncPanel(panel: ReturnType<typeof usePanelRef>["current"], wanted: ColumnState): void {
  if (panel === null || panel.isCollapsed() === wanted.isCollapsed) {
    return;
  }
  if (wanted.isCollapsed) {
    panel.collapse();
    return;
  }
  panel.expand();
  panel.resize(wanted.width);
}
