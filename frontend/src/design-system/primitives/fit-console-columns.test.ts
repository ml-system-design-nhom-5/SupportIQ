import { describe, expect, it } from "vitest";

import {
  CONSOLE_WIDTH_WITH_AI_DETAILS,
  CONSOLE_WIDTH_WITH_INBOX,
  fitConsoleColumns,
  isConsoleNarrow,
  minimumConsoleWidthOf,
  NARROWEST_CONSOLE_WIDTH,
} from "@/design-system/primitives/fit-console-columns";

/** Both columns open, as staff keep them. */
const bothOpen = { inbox: false, aiDetails: false } as const;

/** The width that both open columns need at their lower limits: 200 + 16 + 520 + 16 + 280 + 32. */
const WIDTH_FOR_BOTH = 1064;

/** The width that the AI sidebar and the inbox rail need: 48 + 16 + 520 + 16 + 280 + 32. */
const WIDTH_FOR_AI_DETAILS = 912;

/** An open column. */
const open = { isCollapsed: false, isCollapsedForWidth: false } as const;

/** A column that shows its rail only because the window is too narrow. */
const railForWidth = { isCollapsed: true, isCollapsedForWidth: true } as const;

/** A column that staff collapsed. */
const railByChoice = { isCollapsed: true, isCollapsedForWidth: false } as const;

describe("fitConsoleColumns (console UI design, Narrow windows)", () => {
  it("keeps both columns open when they fit, and before the console is measured", () => {
    expect(fitConsoleColumns({ consoleWidth: 1280, isCollapsedByChoice: bothOpen })).toEqual({
      inbox: open,
      aiDetails: open,
    });
    expect(
      fitConsoleColumns({ consoleWidth: WIDTH_FOR_BOTH, isCollapsedByChoice: bothOpen }),
    ).toEqual({ inbox: open, aiDetails: open });
    expect(fitConsoleColumns({ consoleWidth: undefined, isCollapsedByChoice: bothOpen })).toEqual({
      inbox: open,
      aiDetails: open,
    });
  });

  it("collapses the inbox first, so the AI evidence stays on screen", () => {
    expect(
      fitConsoleColumns({ consoleWidth: WIDTH_FOR_BOTH - 1, isCollapsedByChoice: bothOpen }),
    ).toEqual({ inbox: railForWidth, aiDetails: open });
    expect(
      fitConsoleColumns({ consoleWidth: WIDTH_FOR_AI_DETAILS, isCollapsedByChoice: bothOpen }),
    ).toEqual({ inbox: railForWidth, aiDetails: open });
  });

  it("collapses the AI sidebar next, and keeps both rails at any smaller width", () => {
    expect(
      fitConsoleColumns({ consoleWidth: WIDTH_FOR_AI_DETAILS - 1, isCollapsedByChoice: bothOpen }),
    ).toEqual({ inbox: railForWidth, aiDetails: railForWidth });
    expect(fitConsoleColumns({ consoleWidth: 360, isCollapsedByChoice: bothOpen })).toEqual({
      inbox: railForWidth,
      aiDetails: railForWidth,
    });
  });

  it("tells a rail that staff chose from one that the width forced", () => {
    expect(
      fitConsoleColumns({
        consoleWidth: 800,
        isCollapsedByChoice: { inbox: true, aiDetails: false },
      }),
    ).toEqual({ inbox: railByChoice, aiDetails: railForWidth });
  });

  it("keeps the AI sidebar open when the inbox that staff collapsed leaves room for it", () => {
    expect(
      fitConsoleColumns({
        consoleWidth: WIDTH_FOR_AI_DETAILS,
        isCollapsedByChoice: { inbox: true, aiDetails: false },
      }),
    ).toEqual({ inbox: railByChoice, aiDetails: open });
  });

  it("keeps a column that staff opened while narrow, and collapses the other one instead", () => {
    expect(
      fitConsoleColumns({
        consoleWidth: 1000,
        isCollapsedByChoice: bothOpen,
        openedWhileNarrow: "inbox",
      }),
    ).toEqual({ inbox: open, aiDetails: railForWidth });
  });

  it.each([700, 800, 680] as const)(
    "keeps the inbox opened while narrow open at %s px, so its Open button always opens it",
    (consoleWidth) => {
      expect(
        fitConsoleColumns({
          consoleWidth,
          isCollapsedByChoice: bothOpen,
          openedWhileNarrow: "inbox",
        }),
      ).toEqual({ inbox: open, aiDetails: railForWidth });
    },
  );

  it("keeps AI details opened while narrow open at 800 px, so staff can read the sources", () => {
    expect(
      fitConsoleColumns({
        consoleWidth: 800,
        isCollapsedByChoice: bothOpen,
        openedWhileNarrow: "aiDetails",
      }),
    ).toEqual({ inbox: railForWidth, aiDetails: open });
  });
});

describe("minimumConsoleWidthOf", () => {
  it("widens the console only for the column that staff opened while narrow", () => {
    expect(minimumConsoleWidthOf(undefined)).toBe("both-rails");
    expect(minimumConsoleWidthOf("inbox")).toBe("inbox-open");
    expect(minimumConsoleWidthOf("aiDetails")).toBe("ai-details-open");
  });

  it("matches the widths of the console tokens: 832 px and 912 px", () => {
    expect(CONSOLE_WIDTH_WITH_INBOX).toBe(832);
    expect(CONSOLE_WIDTH_WITH_AI_DETAILS).toBe(912);
  });
});

describe("isConsoleNarrow", () => {
  it("is true only when an open column cannot fit at its lower limit", () => {
    expect(isConsoleNarrow(WIDTH_FOR_BOTH, bothOpen)).toBe(false);
    expect(isConsoleNarrow(WIDTH_FOR_BOTH - 1, bothOpen)).toBe(true);
    expect(isConsoleNarrow(undefined, bothOpen)).toBe(false);
    expect(isConsoleNarrow(NARROWEST_CONSOLE_WIDTH, { inbox: true, aiDetails: true })).toBe(false);
  });
});

describe("NARROWEST_CONSOLE_WIDTH", () => {
  it("is both rails and the middle column at its lower limit", () => {
    expect(NARROWEST_CONSOLE_WIDTH).toBe(680);
  });
});
