import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { INBOX_POLLING_INTERVAL_MS } from "@/features/console/model/polling";
import { listConsoleTicketsRoute } from "@/test/backend-routes";
import { openConsole } from "@/test/console-screen";
import { exampleAnswer, type FakeBackend } from "@/test/fake-backend";

/**
 * Find the inbox, once the session is known.
 *
 * @returns The inbox landmark.
 */
function findInbox(): Promise<HTMLElement> {
  return screen.findByRole("navigation", { name: "Inbox" });
}

describe("The inbox", () => {
  it("lists the open queue oldest first, each ticket with its facts (console UI design, Inbox)", async () => {
    openConsole("/console");

    const list = await screen.findByRole("list", { name: "Open tickets" });
    const links = within(list).getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "/console/tickets/TCK-1038",
      "/console/tickets/TCK-1042",
    ]);
    expect(links[0]).toHaveTextContent("No analysisAI unavailableOpened");
    expect(links[1]).toHaveTextContent("Refund statusConfidence High · 88%Draft ready");
    expect(within(await findInbox()).getByText("Oldest first")).toBeVisible();
  });

  it("moves the focus between tickets with the arrow keys, Home, and End, and opens one with Enter (console UI design, Inbox)", async () => {
    const { user, router } = openConsole("/console");

    const list = await screen.findByRole("list", { name: "Open tickets" });
    const [first, second] = within(list).getAllByRole("link");
    first?.focus();

    await user.keyboard("{ArrowDown}");
    expect(second).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(second).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(first).toHaveFocus();
    await user.keyboard("{End}");
    expect(second).toHaveFocus();
    await user.keyboard("{Home}");
    expect(first).toHaveFocus();
    expect(router.state.location.pathname).toBe("/console");

    await user.keyboard("{ArrowDown}{Enter}");
    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/console/tickets/TCK-1042");
    });
  });

  it("loads the queue again with Check for new tickets, for staff", async () => {
    const { user, backend } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "empty"),
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
      ],
    });
    expect(await within(await findInbox()).findByText("No open tickets")).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Check for new tickets" }));

    expect(await screen.findByRole("list", { name: "Open tickets" })).toBeVisible();
    expect(backend.requestsTo(listConsoleTicketsRoute)).toHaveLength(2);
  });

  it("says that the check failed and keeps the tickets, for a manager", async () => {
    const { user } = openConsole("/console", {
      session: "manager",
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(503, "problems", "not-ready"),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "Check for new tickets" }));

    expect(await within(await findInbox()).findByRole("alert")).toHaveTextContent(
      "The inbox could not be updated.",
    );
    expect(screen.getByRole("list", { name: "Open tickets" })).toBeVisible();
  });

  it("marks the open ticket in the inbox", async () => {
    openConsole("/console/tickets/TCK-1042");

    expect(await within(await findInbox()).findByRole("link", { current: "page" })).toHaveAttribute(
      "href",
      "/console/tickets/TCK-1042",
    );
  });

  it("offers staff the Open queue only", async () => {
    const { user } = openConsole("/console");

    await user.click(await screen.findByRole("button", { name: "Ticket status: Open" }));

    expect((await screen.findAllByRole("menuitemradio")).map((item) => item.textContent)).toEqual([
      "Open",
    ]);
  });

  it("lets a manager choose another queue, which the address keeps", async () => {
    const { user, backend, router } = openConsole("/console", {
      session: "manager",
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "closed"),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "Ticket status: Open" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "Closed" }));

    expect(await screen.findByRole("list", { name: "Closed tickets" })).toBeVisible();
    expect(router.state.location.search).toBe("?status=closed");
    expect(backend.requestsTo(listConsoleTicketsRoute).at(-1)?.searchParams.get("status")).toBe(
      "closed",
    );
    expect(within(await findInbox()).getByText("Newest first")).toBeVisible();
    expect(screen.getByRole("link", { name: /TCK-1017/ })).toHaveAttribute(
      "href",
      "/console/tickets/TCK-1017?status=closed",
    );
  });

  it("shows the empty queue in the inbox and next to it", async () => {
    openConsole("/console", { queue: [exampleAnswer(200, "listConsoleTickets", "empty")] });

    expect(await within(await findInbox()).findByText("No open tickets")).toBeVisible();
    expect(screen.getByRole("heading", { level: 1, name: "No open tickets" })).toBeVisible();
  });

  it("asks to select a ticket while the queue has tickets", async () => {
    openConsole("/console");

    expect(await screen.findByRole("heading", { level: 1, name: "Select a ticket" })).toBeVisible();
    expect(screen.getByText("Tickets wait in the inbox, oldest first.")).toBeVisible();
  });

  it("shows skeletons while the queue loads (UI-24)", async () => {
    openConsole("/console", { queue: [{ kind: "no_answer" }] });

    expect(await within(await findInbox()).findByRole("status")).toHaveTextContent(
      "Loading the tickets…",
    );
  });

  it("says that the queue could not load, with the trace ID, and tries again", async () => {
    const { user } = openConsole("/console", {
      queue: [
        exampleAnswer(500, "problems", "internal-error"),
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
      ],
    });

    expect(
      await screen.findByRole("heading", { name: "The inbox could not be loaded" }),
    ).toBeVisible();
    const inbox = await findInbox();
    expect(within(inbox).getByText(/Details: trace/)).toBeVisible();
    await user.click(within(inbox).getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("list", { name: "Open tickets" })).toBeVisible();
  });

  it("loads the next page of the queue with its cursor (CON-14)", async () => {
    const { user, backend } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "empty"),
      ],
    });

    await user.click(await screen.findByRole("button", { name: "Show more tickets" }));

    await waitFor(() => {
      expect(backend.requestsTo(listConsoleTicketsRoute).at(-1)?.searchParams.get("cursor")).toBe(
        "eyJ0IjoiMTA0MiJ9",
      );
    });
  });

  it("shows the permission-denied state to an account without the console (UI-40)", async () => {
    openConsole("/console", {
      session: "customer",
      queue: [exampleAnswer(403, "problems", "forbidden-role")],
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: "The console is for support accounts" }),
    ).toBeVisible();
    expect(screen.queryByRole("navigation", { name: "Inbox" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeVisible();
  });
});

/**
 * Find the requests for the queue that carry a parameter.
 *
 * @param backend - The fake backend.
 * @param name - The parameter.
 * @returns The values that the requests sent, in order.
 */
function sentValues(backend: FakeBackend, name: string): readonly string[][] {
  return backend
    .requestsTo(listConsoleTicketsRoute)
    .map((request) => request.searchParams.getAll(name))
    .filter((values) => values.length > 0);
}

describe("The search and filters of the inbox (inbox search and filters design)", () => {
  it("shows the order ID of each ticket that has one", async () => {
    openConsole("/console");

    const list = await screen.findByRole("list", { name: "Open tickets" });
    expect(within(list).getByRole("link", { name: /TCK-1038/ })).toHaveTextContent("ORD-20990");
  });

  it("searches with Enter, trims the text, and keeps it out of the address", async () => {
    const { user, backend, router } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "search-by-order"),
      ],
    });
    await screen.findByRole("list", { name: "Open tickets" });

    await user.type(
      screen.getByRole("searchbox", { name: "Search tickets" }),
      "  ORD-20931 {Enter}",
    );

    const inbox = await findInbox();
    expect(await within(inbox).findByText("Showing tickets that match")).toBeVisible();
    expect(within(inbox).getAllByRole("link", { name: /TCK-/ })).toHaveLength(1);
    expect(sentValues(backend, "q")).toContainEqual(["ORD-20931"]);
    expect(router.state.location.search).toBe("");
    expect(window.location.href).not.toContain("ORD-20931");
  });

  it("searches once typing pauses, and never sends an empty search", async () => {
    const { user, backend } = openConsole("/console");
    await screen.findByRole("list", { name: "Open tickets" });
    const field = screen.getByRole("searchbox", { name: "Search tickets" });

    await user.type(field, "   {Enter}");
    await user.clear(field);
    await user.type(field, "Lan");

    await waitFor(() => {
      expect(sentValues(backend, "q")).toEqual([["Lan"]]);
    });
  });

  it("clears the search and shows the whole queue again", async () => {
    const { user } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "search-by-order"),
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
      ],
    });
    await screen.findByRole("list", { name: "Open tickets" });
    const field = screen.getByRole("searchbox", { name: "Search tickets" });
    await user.type(field, "ORD-20931{Enter}");
    const inbox = await findInbox();
    await within(inbox).findByText("Showing tickets that match");

    const [clearInField] = within(inbox).getAllByRole("button", { name: "Clear search" });
    await user.click(clearInField ?? field);

    expect(field).toHaveValue("");
    expect(within(inbox).queryByText("Showing tickets that match")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(within(inbox).getAllByRole("link", { name: /TCK-/ })).toHaveLength(2);
    });
  });

  it("says that no ticket matches, with Clear search", async () => {
    const { user } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "empty"),
      ],
    });
    await screen.findByRole("list", { name: "Open tickets" });

    await user.type(screen.getByRole("searchbox", { name: "Search tickets" }), "Nobody{Enter}");

    const inbox = await findInbox();
    expect(await within(inbox).findByText("No tickets match this search.")).toBeVisible();
    expect(within(inbox).getAllByRole("button", { name: "Clear search" })).toHaveLength(2);
  });

  it("says that a search was refused with 422, and keeps its text", async () => {
    const { user } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(422, "problems", "invalid-search"),
      ],
    });
    await screen.findByRole("list", { name: "Open tickets" });
    const field = screen.getByRole("searchbox", { name: "Search tickets" });

    await user.type(field, "ORD{Enter}");

    expect(await within(await findInbox()).findByRole("alert")).toHaveTextContent(
      "This search could not be run.",
    );
    expect(field).toHaveValue("ORD");
  });

  it("sends the search again with Check for new tickets", async () => {
    const { user, backend } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "search-by-order"),
      ],
    });
    await screen.findByRole("list", { name: "Open tickets" });
    await user.type(screen.getByRole("searchbox", { name: "Search tickets" }), "ORD-20931{Enter}");
    await within(await findInbox()).findByText("Showing tickets that match");

    await user.click(screen.getByRole("button", { name: "Check for new tickets" }));

    await waitFor(() => {
      expect(sentValues(backend, "q")).toHaveLength(2);
    });
  });

  it("offers staff the intents only, and keeps a chosen intent in the address and the links", async () => {
    const { user, backend, router } = openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(200, "listConsoleTickets", "filtered-by-intent"),
      ],
    });
    await screen.findByRole("list", { name: "Open tickets" });

    await user.click(screen.getByRole("button", { name: "Filters" }));
    expect(screen.queryByRole("group", { name: "Escalation reason" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("menuitemcheckbox", { name: "Refund status" }));
    await user.keyboard("{Escape}");

    expect(await screen.findByRole("button", { name: "Filters, 1 on" })).toBeVisible();
    expect(router.state.location.search).toBe("?intent=refund_status");
    await waitFor(() => {
      expect(sentValues(backend, "intent")).toContainEqual(["refund_status"]);
    });
    expect(await screen.findByRole("link", { name: /TCK-1042/ })).toHaveAttribute(
      "href",
      "/console/tickets/TCK-1042?intent=refund_status",
    );
  });

  it("filters an escalated queue by reason code and drops the code in the Open queue", async () => {
    const { user, backend, router } = openConsole("/console?status=escalated", {
      session: "manager",
      queue: [exampleAnswer(200, "listConsoleTickets", "escalated")],
    });
    await screen.findByRole("list", { name: "Escalated tickets" });

    await user.click(screen.getByRole("button", { name: "Filters" }));
    await user.click(await screen.findByRole("menuitemcheckbox", { name: "KB gap" }));
    await user.click(screen.getByRole("menuitemcheckbox", { name: "Human agent" }));
    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(sentValues(backend, "escalation_reason")).toContainEqual(["kb_gap"]);
    });
    expect(screen.getByRole("button", { name: "Filters, 2 on" })).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Ticket status: Escalated" }));
    await user.click(await screen.findByRole("menuitemradio", { name: "Open" }));

    await waitFor(() => {
      expect(router.state.location.search).toBe("?intent=human_agent");
    });
    expect(screen.getByRole("button", { name: "Filters, 1 on" })).toBeVisible();
  });
});

describe("The inbox while it is open", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("loads the queue again on its own, so new tickets appear without a click", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "empty"),
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
      ],
    });
    expect(await within(await findInbox()).findByText("No open tickets")).toBeVisible();

    await vi.advanceTimersByTimeAsync(INBOX_POLLING_INTERVAL_MS);

    const list = await screen.findByRole("list", { name: "Open tickets" });
    expect(within(list).getAllByRole("link")).toHaveLength(2);
  });

  it("keeps the tickets on screen when a reload fails, and says so", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    openConsole("/console", {
      queue: [
        exampleAnswer(200, "listConsoleTickets", "open-queue"),
        exampleAnswer(500, "problems", "internal-error"),
      ],
    });
    const inbox = await findInbox();
    await within(inbox).findByRole("list", { name: "Open tickets" });

    await vi.advanceTimersByTimeAsync(INBOX_POLLING_INTERVAL_MS);

    expect(await within(inbox).findByRole("alert")).toHaveTextContent(
      "The inbox could not be updated.",
    );
    expect(within(inbox).getAllByRole("link")).toHaveLength(2);
  });

  it("stops asking for a queue that could not load until staff try again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { backend } = openConsole("/console", {
      queue: [exampleAnswer(500, "problems", "internal-error")],
    });
    expect(
      await screen.findByRole("heading", { name: "The inbox could not be loaded" }),
    ).toBeVisible();

    await vi.advanceTimersByTimeAsync(INBOX_POLLING_INTERVAL_MS * 2);

    expect(backend.requestsTo(listConsoleTicketsRoute)).toHaveLength(1);
  });

  it("stops asking for the queue after a 403", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { backend } = openConsole("/console", {
      session: "customer",
      queue: [exampleAnswer(403, "problems", "forbidden-role")],
    });
    await screen.findByRole("heading", { level: 1, name: "The console is for support accounts" });

    await vi.advanceTimersByTimeAsync(INBOX_POLLING_INTERVAL_MS * 2);

    expect(backend.requestsTo(listConsoleTicketsRoute)).toHaveLength(1);
  });
});
