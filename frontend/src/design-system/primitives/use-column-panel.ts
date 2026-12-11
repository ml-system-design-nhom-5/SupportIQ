/**
 * Keep a resizable console column and its preference in step (console UI design, Column
 * controls): the preference opens or collapses the panel, and a resize or collapse that the
 * person makes with the splitter goes back into the preference, in px.
 */
import { useEffect, useRef, useState } from "react";
import {
  type Layout,
  type LayoutChangedMeta,
  type PanelSize,
  usePanelRef,
} from "react-resizable-panels";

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
 * The numbers of the changes that the person made with the splitter: the last one, the one that
 * the console was given (0 for none), and the last one that is settled.
 */
type UserChanges = {
  last: number;
  given: number;
  settled: number;
};

/**
 * Connect a column to its panel.
 *
 * @param column - The width, whether it is collapsed, and the change handler.
 * @param minWidth - The lower limit of the open column, in px.
 * @returns The ref of the panel, the handlers of a finished layout change of its group and of a
 *   new size of the panel, and whether the panel shows its rail.
 */
export function useColumnPanel(column: ResizableColumn, minWidth: number) {
  const panelRef = usePanelRef();
  const { width, isCollapsed } = column;
  // The state that the panel should show, for the callbacks of the library, which can run after a
  // later render than the one that created them.
  const wantedRef = useRef<ColumnState>({ width, isCollapsed });
  // The changes that the person makes with the splitter are numbered: the last one, the last one
  // that the console was given, and the last one that is settled. A sync waits until every change
  // is settled, so it never undoes one in the frames before the preference is written, nor a later
  // one, such as the next of repeated arrow keys.
  const changesRef = useRef<UserChanges>({ last: 0, given: 0, settled: 0 });
  useEffect(() => {
    const changes = changesRef.current;
    wantedRef.current = { width, isCollapsed };
    if (changes.given !== 0) {
      // The state is the result of a change that the panel already shows.
      if (changes.given === changes.last) {
        changes.settled = changes.given;
      }
      changes.given = 0;
      return;
    }
    changes.settled = changes.last;
    syncPanel(panelRef.current, wantedRef.current);
    // The library takes new limits of the panel, such as those of a rail that opens, after this
    // effect, and it ignores a size outside the limits that it still has; the panel is synced
    // again on the next frame, when it has them.
    const frame = requestAnimationFrame(() => {
      if (isEveryChangeSettled(changes)) {
        syncPanel(panelRef.current, wantedRef.current);
      }
    });
    return () => {
      cancelAnimationFrame(frame);
    };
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
        if (isEveryChangeSettled(changesRef.current)) {
          syncPanel(panelRef.current, wantedRef.current);
        }
      });
      return;
    }
    const changes = changesRef.current;
    changes.last += 1;
    const change = changes.last;
    // The library reports a finished change before React draws it, and the size in px comes from
    // the element (react-resizable-panels.js:1759), so the panel is read on the next frame.
    requestAnimationFrame(() => {
      if (change !== changes.last) {
        // A later change reads the panel on its own frame.
        return;
      }
      const changed = readChangedState(panelRef.current, wantedRef.current);
      if (changed === undefined) {
        changes.settled = change;
        return;
      }
      changes.given = change;
      column.onChange(changed);
      // The effect above settles the change when the console wants its result. The console can
      // keep its state instead, such as a column that the window keeps as a rail; nothing else
      // would settle the change then, and every later sync would wait, so it is settled two frames
      // later at the latest, and the panel gets the state that the console wants.
      afterTwoFrames(() => {
        if (change === changes.last && !isEveryChangeSettled(changes)) {
          changes.settled = change;
          changes.given = 0;
          syncPanel(panelRef.current, wantedRef.current);
        }
      });
    });
  };
  return { panelRef, reportLayout, ...useDrawnRail(minWidth, isCollapsed) };
}

/**
 * Tell whether a column shows its rail from the width that the library draws its panel at, also
 * while staff drag the splitter ("Never a squeezed column", console UI design, Narrow windows):
 * the rail while the panel is narrower than its lower limit, such as during a drag past that limit
 * or a collapse that the library makes on its own, and the full content while the panel is within
 * its limits, such as during a drag that opens a rail.
 *
 * @param minWidth - The lower limit of the open column, in px.
 * @param isCollapsed - Whether the console wants the column collapsed, used until the panel is
 *   measured.
 * @returns The handler of a new size of the panel, and whether the column shows its rail.
 */
function useDrawnRail(minWidth: number, isCollapsed: boolean) {
  const [isDrawnNarrow, setIsDrawnNarrow] = useState<boolean | undefined>(undefined);
  const reportResize = (size: PanelSize) => {
    // One px less than the limit, for the rounding of the library's percentages.
    setIsDrawnNarrow(size.inPixels < minWidth - 1);
  };
  return { reportResize, isRail: isDrawnNarrow ?? isCollapsed };
}

/**
 * Tell whether every change that the person made is settled, so that a sync may run.
 *
 * @param changes - The numbers of the changes.
 * @returns True when the last change is settled.
 */
function isEveryChangeSettled(changes: UserChanges): boolean {
  return changes.settled === changes.last;
}

/**
 * Run a callback two frames from now.
 *
 * @param callback - The callback.
 */
function afterTwoFrames(callback: () => void): void {
  requestAnimationFrame(() => {
    requestAnimationFrame(callback);
  });
}

/**
 * Read the state that a change that the person made left a panel in.
 *
 * @param panel - The panel, or null when it is gone.
 * @param wanted - The state that the console wants.
 * @returns The state of the panel, or undefined when the panel is gone or shows the wanted state.
 */
function readChangedState(
  panel: ReturnType<typeof usePanelRef>["current"],
  wanted: ColumnState,
): ColumnState | undefined {
  if (panel === null) {
    return undefined;
  }
  const isNowCollapsed = panel.isCollapsed();
  // A collapsed panel keeps the width that it opens to again.
  const nowWidth = isNowCollapsed ? wanted.width : Math.round(panel.getSize().inPixels);
  return isNowCollapsed === wanted.isCollapsed && nowWidth === wanted.width
    ? undefined
    : { width: nowWidth, isCollapsed: isNowCollapsed };
}

/**
 * Give a panel the collapsed state and the width that the console wants. The library keeps the
 * width within the limits of the moment, so a column that a narrower window squeezed gets its
 * width back when the window grows again (console UI design, Narrow windows).
 *
 * @param panel - The panel, or null before it mounts.
 * @param wanted - The width and the collapsed state.
 */
function syncPanel(panel: ReturnType<typeof usePanelRef>["current"], wanted: ColumnState): void {
  if (panel === null) {
    return;
  }
  if (wanted.isCollapsed) {
    if (!panel.isCollapsed()) {
      panel.collapse();
    }
    return;
  }
  if (panel.isCollapsed()) {
    panel.expand();
  }
  if (Math.abs(panel.getSize().inPixels - wanted.width) >= 1) {
    panel.resize(wanted.width);
  }
}
