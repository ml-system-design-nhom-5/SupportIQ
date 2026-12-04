import { screen, within } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { openAccountMenu, switchDevMode } from "@/test/account-menu";
import { openConsole, TICKET_PATH, workspaceExample } from "@/test/console-screen";
import { exampleAnswer } from "@/test/fake-backend";
import { createMemoryStorage, type MemoryStorage } from "@/test/memory-storage";
import { testSettings } from "@/test/render-app";

/** The key of the dev mode switch of the staff account of the session example. */
const STAFF_KEY = "supportiq.dev-mode.9a7d3e21-6c4b-4f8e-b1a2-3c5d7e9f0a12";

/** The key of the dev mode switch of the manager account of the session example. */
const MANAGER_KEY = "supportiq.dev-mode.c3e5a7b9-1d2f-4a6c-8e0b-2d4f6a8c0e14";

/** The trace ID of the draft-ready example. */
const TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736";

/** Settings where dev mode is available. */
const devModeSettings = { ...testSettings, isDevModeAvailable: true };

/**
 * Wait until the workspace shows its draft, so its sidebar is complete.
 *
 * @returns The region of the AI draft.
 */
async function waitForWorkspace(): Promise<HTMLElement> {
  return screen.findByRole("region", { name: "AI draft" });
}

/**
 * Open the draft-ready workspace as staff where dev mode is available.
 *
 * @param memory - The browser storage, with what it already holds.
 * @returns The rendered app.
 */
function openWithDevMode(memory: MemoryStorage) {
  return openConsole(TICKET_PATH, { settings: devModeSettings, preferenceStorage: memory.storage });
}

/**
 * Open the developer details, once they are on the page.
 *
 * @param user - The user-event instance.
 */
async function openDeveloperDetails(user: UserEvent): Promise<void> {
  await user.click(await screen.findByRole("button", { name: "Developer details" }));
}

describe("Dev mode where it is not available (UI-35)", () => {
  it("shows no details, even when the browser kept the switch on", async () => {
    openConsole(TICKET_PATH, {
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
    });
    await waitForWorkspace();

    expect(screen.queryByRole("button", { name: "Developer details" })).not.toBeInTheDocument();
  });

  it("offers no switch in the account menu", async () => {
    const { user } = openConsole(TICKET_PATH);
    await waitForWorkspace();

    const menu = await openAccountMenu(user);

    expect(within(menu).queryByRole("menuitemcheckbox")).not.toBeInTheDocument();
  });
});

describe("Switching dev mode where it is available (UI-35)", () => {
  it("adds the developer details once staff switch it on", async () => {
    const { user } = openWithDevMode(createMemoryStorage());
    await waitForWorkspace();
    expect(screen.queryByRole("button", { name: "Developer details" })).not.toBeInTheDocument();

    await switchDevMode(user);

    expect(await screen.findByRole("button", { name: "Developer details" })).toBeVisible();
  });

  it("keeps the choice of the account in the browser", async () => {
    const memory = createMemoryStorage();
    const { user } = openWithDevMode(memory);
    await waitForWorkspace();

    await switchDevMode(user);

    expect(memory.stored.get(STAFF_KEY)).toBe("on");
  });

  it("removes the details from the page when staff switch it off", async () => {
    const memory = createMemoryStorage({ [STAFF_KEY]: "on" });
    const { user } = openWithDevMode(memory);
    await screen.findByRole("button", { name: "Developer details" });

    await switchDevMode(user);

    expect(screen.queryByRole("button", { name: "Developer details" })).not.toBeInTheDocument();
    expect(memory.stored.get(STAFF_KEY)).toBe("off");
  });

  it("never gives one account the choice of another", async () => {
    const { user } = openWithDevMode(createMemoryStorage({ [MANAGER_KEY]: "on" }));
    await waitForWorkspace();

    expect(screen.queryByRole("button", { name: "Developer details" })).not.toBeInTheDocument();
    const menu = await openAccountMenu(user);
    expect(within(menu).getByRole("menuitemcheckbox", { name: "Dev mode" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
  });
});

describe("The developer details of a suggestion (UI-35)", () => {
  it("opens the developer details modal with the trace and the two tabs", async () => {
    const { user } = openWithDevMode(createMemoryStorage({ [STAFF_KEY]: "on" }));

    await openDeveloperDetails(user);

    const dialog = await screen.findByRole("dialog", { name: "Developer details" });
    expect(within(dialog).getByText(TRACE_ID)).toBeVisible();
    expect(within(dialog).getByRole("tab", { name: "Pipeline Trace" })).toBeVisible();
    expect(within(dialog).getByRole("tab", { name: "LLM Judge" })).toBeVisible();
    expect(within(dialog).getByText("Execution sequence")).toBeVisible();
  });

  it("link the trace to Grafana when a link is set up", async () => {
    const { user } = openConsole(TICKET_PATH, {
      settings: { ...devModeSettings, grafanaTraceUrl: "https://grafana.example/t/{trace_id}" },
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
    });

    await openDeveloperDetails(user);

    const dialog = await screen.findByRole("dialog", { name: "Developer details" });
    expect(within(dialog).getByRole("link", { name: /^Open in Grafana/ })).toHaveAttribute(
      "href",
      `https://grafana.example/t/${TRACE_ID}`,
    );
  });

  it("have no Grafana link when none is set up", async () => {
    const { user } = openWithDevMode(createMemoryStorage({ [STAFF_KEY]: "on" }));

    await openDeveloperDetails(user);

    expect(screen.queryByRole("link", { name: /^Open in Grafana/ })).not.toBeInTheDocument();
  });

  it("shows the developer details modal for a pending suggestion", async () => {
    const { user } = openConsole(TICKET_PATH, {
      settings: devModeSettings,
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
      workspace: [workspaceExample("suggestion-pending")],
    });

    await openDeveloperDetails(user);

    const dialog = await screen.findByRole("dialog", { name: "Developer details" });
    expect(within(dialog).getByText("Execution sequence")).toBeVisible();
  });

  it("shows the status, the reason codes, and the versions of each part in the sidebar", async () => {
    openWithDevMode(createMemoryStorage({ [STAFF_KEY]: "on" }));

    const section = await screen.findByRole("region", { name: "Developer details" });

    expect(within(section).getByRole("region", { name: "Analysis" })).toBeVisible();
    expect(within(section).getByRole("region", { name: "Draft" })).toBeVisible();
    expect(within(section).getAllByText("release-2026-11-12-sample")).not.toHaveLength(0);
  });

  it("shows a fixed message when the read fails, never the error text", async () => {
    const { user } = openConsole(TICKET_PATH, {
      settings: devModeSettings,
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
      developerDetails: [exampleAnswer(500, "problems", "internal-error")],
    });

    await openDeveloperDetails(user);

    const dialog = await screen.findByRole("dialog", { name: "Developer details" });
    expect(
      await within(dialog).findByText(
        "Developer details could not be loaded. Close this window and try again.",
      ),
    ).toBeVisible();
    expect(within(dialog).queryByText(/internal/i)).not.toBeInTheDocument();
  });

  it("shows a regeneration by the lengths of its drafts, never their text", async () => {
    const { user } = openConsole(TICKET_PATH, {
      settings: devModeSettings,
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
      developerDetails: [exampleAnswer(200, "getSuggestionDeveloperDetails", "regenerated")],
    });
    await openDeveloperDetails(user);
    const dialog = await screen.findByRole("dialog", { name: "Developer details" });

    await user.click(within(dialog).getByRole("tab", { name: "LLM Judge" }));

    const panel = within(dialog).getByRole("tabpanel");
    expect(await within(panel).findByText("212 characters")).toBeVisible();
    expect(within(panel).getByText("198 characters")).toBeVisible();
    expect(within(panel).getByText("Attempt 1: fail")).toBeVisible();
  });

  it("says that a deferred judgment is pending instead of not evaluated (ADR-0043)", async () => {
    const { user } = openConsole(TICKET_PATH, {
      settings: devModeSettings,
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
      workspace: [workspaceExample("judgment-pending")],
      developerDetails: [exampleAnswer(200, "getSuggestionDeveloperDetails", "ready")],
    });
    await openDeveloperDetails(user);
    const dialog = await screen.findByRole("dialog", { name: "Developer details" });

    await user.click(within(dialog).getByRole("tab", { name: "LLM Judge" }));

    const panel = within(dialog).getByRole("tabpanel");
    expect(await within(panel).findByText("Judgment pending")).toBeVisible();
    expect(within(panel).queryByText("Not evaluated")).not.toBeInTheDocument();
  });

  it("shows the evaluation of a deferred judgment once its verdict is final", async () => {
    const { user } = openConsole(TICKET_PATH, {
      settings: devModeSettings,
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
      workspace: [workspaceExample("judgment-failed")],
      developerDetails: [exampleAnswer(200, "getSuggestionDeveloperDetails", "judged-later")],
    });
    await openDeveloperDetails(user);
    const dialog = await screen.findByRole("dialog", { name: "Developer details" });

    await user.click(within(dialog).getByRole("tab", { name: "LLM Judge" }));

    const panel = within(dialog).getByRole("tabpanel");
    expect(await within(panel).findByText("gemini-2.5-flash")).toBeVisible();
    expect(within(panel).queryByText("Judgment pending")).not.toBeInTheDocument();
  });

  it("shows the status of a deferred judgment in the draft details of the sidebar", async () => {
    openConsole(TICKET_PATH, {
      settings: devModeSettings,
      preferenceStorage: createMemoryStorage({ [STAFF_KEY]: "on" }).storage,
      workspace: [workspaceExample("judgment-pending")],
    });

    const draft = await screen.findByRole("region", { name: "Draft" });

    expect(within(draft).getByText("Judgment")).toBeVisible();
    expect(within(draft).getByText("pending")).toBeVisible();
  });

  it("moves between the tabs with the arrow keys", async () => {
    const { user } = openWithDevMode(createMemoryStorage({ [STAFF_KEY]: "on" }));
    await openDeveloperDetails(user);
    const dialog = await screen.findByRole("dialog", { name: "Developer details" });
    const traceTab = within(dialog).getByRole("tab", { name: "Pipeline Trace" });

    traceTab.focus();
    await user.keyboard("{ArrowRight}");

    const judgeTab = within(dialog).getByRole("tab", { name: "LLM Judge" });
    expect(judgeTab).toHaveFocus();
    expect(judgeTab).toHaveAttribute("aria-selected", "true");
    expect(traceTab).toHaveAttribute("tabindex", "-1");
  });

  it("closes on Escape and returns the focus to the button that opened it (UI-30)", async () => {
    const { user } = openWithDevMode(createMemoryStorage({ [STAFF_KEY]: "on" }));
    await openDeveloperDetails(user);
    await screen.findByRole("dialog", { name: "Developer details" });

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog", { name: "Developer details" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Developer details" })).toHaveFocus();
  });
});
