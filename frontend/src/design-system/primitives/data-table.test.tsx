import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildRowHeaderId, DataTable } from "@/design-system/primitives/data-table";
import { renderUi } from "@/test/render-app";

describe("DataTable", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("marks the cell that names its row as a row header", () => {
    renderUi(
      <DataTable
        caption="Internal accounts"
        columns={[
          { key: "account", label: "Account", isRowHeader: true },
          { key: "role", label: "Role" },
        ]}
        rows={[{ id: "1", cells: { account: "Hoa Pham", role: "Manager" } }]}
      />,
    );

    expect(screen.getByRole("rowheader", { name: "Hoa Pham" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Manager" })).toBeInTheDocument();
  });

  it("lets a screen move the focus to a row header, outside the tab order (UI-30)", () => {
    renderUi(
      <DataTable
        caption="Internal accounts"
        columns={[{ key: "account", label: "Account", isRowHeader: true }]}
        rows={[{ id: "1", cells: { account: "Hoa Pham" } }]}
      />,
    );

    document.getElementById(buildRowHeaderId("1"))?.focus();

    const header = screen.getByRole("rowheader", { name: "Hoa Pham" });
    expect(header).toHaveFocus();
    expect(header).toHaveAttribute("tabindex", "-1");
  });

  it("names the table and its columns, and puts each cell in its column", () => {
    renderUi(
      <DataTable
        caption="Internal accounts"
        columns={[
          { key: "account", label: "Account" },
          { key: "actions", label: "Actions", align: "end" },
        ]}
        rows={[{ id: "1", cells: { account: "Hoa Pham", actions: "Make staff" } }]}
      />,
    );

    const table = screen.getByRole("table", { name: "Internal accounts" });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["Account", "Actions"]);
    expect(within(table).getByRole("cell", { name: "Hoa Pham" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "Make staff" })).toBeInTheDocument();
  });

  it("scrolls a wide table inside a box that keyboard users can focus (UI-32)", async () => {
    showEveryTableWiderThanItsBox();
    const { user } = renderUi(
      <DataTable
        caption="Internal accounts"
        columns={[{ key: "account", label: "Account", isRowHeader: true }]}
        rows={[{ id: "1", cells: { account: "Hoa Pham" } }]}
      />,
    );

    await user.tab();

    const scrollBox = screen.getByRole("region", { name: "Internal accounts" });
    expect(scrollBox).toHaveFocus();
    expect(scrollBox).toHaveClass("overflow-x-auto");
    expect(within(scrollBox).getByRole("table", { name: "Internal accounts" })).toBeInTheDocument();
  });

  it("adds no Tab stop and no region for a table that fits its box", async () => {
    const { user } = renderUi(
      <>
        <DataTable
          caption="Internal accounts"
          columns={[{ key: "account", label: "Account" }]}
          rows={[{ id: "1", cells: { account: "Hoa Pham" } }]}
        />
        <button type="button">After the table</button>
      </>,
    );

    await user.tab();

    expect(screen.getByRole("button", { name: "After the table" })).toHaveFocus();
    expect(screen.queryByRole("region", { name: "Internal accounts" })).toBeNull();
  });

  it("renders the header without rows when the list is empty", () => {
    renderUi(
      <DataTable
        caption="Internal accounts"
        columns={[{ key: "account", label: "Account" }]}
        rows={[]}
      />,
    );

    expect(screen.queryAllByRole("cell")).toHaveLength(0);
    expect(screen.getByRole("columnheader", { name: "Account" })).toBeInTheDocument();
  });
});

describe("DataTable, compact", () => {
  it("names the table, its columns, and the row header of each row", () => {
    renderCompactTable("Speed");

    const table = screen.getByRole("table", { name: "Speed" });
    expect(
      within(table)
        .getAllByRole("columnheader")
        .map((header) => header.textContent),
    ).toEqual(["Figure", "Value"]);
    const row = within(table).getByRole("row", { name: /End-to-end latency p50/ });
    expect(within(row).getByRole("rowheader")).toHaveTextContent("End-to-end latency p50");
    expect(within(row).getByRole("cell")).toHaveTextContent("3.6 s");
  });

  it("has no panel of its own, only its scroll box, so it fits inside a panel", () => {
    const { container } = renderCompactTable("Speed");

    const scrollBox = container.firstElementChild;
    expect(scrollBox).toHaveClass("overflow-x-auto");
    expect(scrollBox?.firstElementChild).toBe(screen.getByRole("table", { name: "Speed" }));
  });

  it("keeps its row headers out of the focus targets, so tables can share row IDs", () => {
    renderUi(
      <>
        {buildCompactTable("Speed")}
        {buildCompactTable("Speed, last period")}
      </>,
    );

    for (const header of screen.getAllByRole("rowheader")) {
      expect(header).not.toHaveAttribute("id");
      expect(header).not.toHaveAttribute("tabindex");
    }
  });
});

/**
 * Build a compact table with one figure, whose row ID is always "latency-p50".
 *
 * @param caption - The name of the table.
 * @returns The table element.
 */
function buildCompactTable(caption: string) {
  return (
    <DataTable
      density="compact"
      caption={caption}
      columns={[
        { key: "figure", label: "Figure", isRowHeader: true },
        { key: "value", label: "Value", align: "end" },
      ]}
      rows={[{ id: "latency-p50", cells: { figure: "End-to-end latency p50", value: "3.6 s" } }]}
    />
  );
}

/**
 * Render a compact table with one figure.
 *
 * @param caption - The name of the table.
 * @returns What {@link renderUi} returns.
 */
function renderCompactTable(caption: string) {
  return renderUi(buildCompactTable(caption));
}

/**
 * Make every table wider than its box: jsdom lays nothing out, so the test reports the sizes that
 * a browser would, and a size observer that reports each element when it starts to observe it.
 */
function showEveryTableWiderThanItsBox(): void {
  vi.spyOn(HTMLElement.prototype, "scrollWidth", "get").mockReturnValue(900);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
  vi.stubGlobal(
    "ResizeObserver",
    class {
      readonly #callback: ResizeObserverCallback;

      constructor(callback: ResizeObserverCallback) {
        this.#callback = callback;
      }

      readonly observe = () => {
        this.#callback([], this);
      };

      readonly unobserve = () => undefined;
      readonly disconnect = () => undefined;
    },
  );
}
