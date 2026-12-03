/**
 * The side columns as the console shows them at the current width (console UI design, Narrow
 * windows). The inbox layout measures the console and fits both side columns; the workspace layout
 * reads the fit of the AI sidebar from here. Outside the inbox layout, as in a story of the
 * workspace alone, there is no context, and the workspace follows the choice of staff.
 */
import { createContext } from "react";

import type { FittedColumn, SideColumn } from "@/design-system/primitives/fit-console-columns";

/** The fit of the side columns, and how staff open a rail while the window is narrow. */
export type ConsoleColumnsFit = {
  readonly aiDetails: FittedColumn;
  /** Open a column that the width collapsed, until the window is wide enough again. */
  readonly openWhileNarrow: (column: SideColumn) => void;
};

export const ConsoleColumnsContext = createContext<ConsoleColumnsFit | null>(null);
