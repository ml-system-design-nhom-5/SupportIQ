import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";

import { Stack } from "@/design-system";
import { DeveloperDetailsView } from "@/features/console/components/developer-details-view";
import { toDeveloperDetails } from "@/features/console/model/developer-details";
import { readExampleSuggestion } from "@/test/console-screen";
import { withFakeBackend } from "@/test/story-backend";

/** A Grafana trace link, as a developer sets one up (UI-35). */
const TRACE_HREF = "https://grafana.example/t/4bf92f3577b34da6a3ce929d0e0e4736";

/**
 * Read the developer details of a workspace example.
 *
 * @param name - The example of `getConsoleTicket`.
 * @returns The details of its suggestion.
 */
function readDetails(name: string) {
  return toDeveloperDetails(readExampleSuggestion(name));
}

const meta = {
  title: "Console/TicketWorkspace/DeveloperDetails",
  component: DeveloperDetailsView,
  decorators: [
    withFakeBackend(() => undefined),
    (Story) => (
      <Stack as="section" label="AI details" gap="4">
        <Story />
      </Stack>
    ),
  ],
  args: {
    details: readDetails("draft-ready"),
    ticketId: "",
  },
} satisfies Meta<typeof DeveloperDetailsView>;

export default meta;

type Story = StoryObj<typeof meta>;

/** What the play functions of this file read of the story context. */
type PlayContext = { readonly canvasElement: HTMLElement };

/**
 * Open the developer details modal, as a developer does.
 *
 * @param context - The story context.
 * @param context.canvasElement - The element that holds the story.
 * @returns The queries of the story.
 */
async function openModal({ canvasElement }: PlayContext) {
  const canvas = within(canvasElement);
  await userEvent.click(canvas.getByRole("button", { name: "Developer details" }));
  return canvas;
}

/** Collapsed at the bottom of the sidebar, as in the mockups. */
export const Closed: Story = {
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("button", { name: "Developer details" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  },
};

/** Open on a ready draft: the trace with its Grafana link, and the three modal tabs. */
export const Open: Story = {
  args: { traceHref: TRACE_HREF },
  play: async (context) => {
    const canvas = await openModal(context);
    const dialog = canvas.getByRole("dialog", { name: "Developer details" });

    await expect(dialog).toBeInTheDocument();
    await expect(within(dialog).getByRole("link", { name: /^Open in Grafana/ })).toHaveAttribute(
      "href",
      TRACE_HREF,
    );
    await expect(within(dialog).getByRole("tab", { name: "Pipeline Trace" })).toBeInTheDocument();
    await expect(within(dialog).getByRole("tab", { name: "Adaptive Masking" })).toBeInTheDocument();
    await expect(within(dialog).getByRole("tab", { name: "LLM Judge" })).toBeInTheDocument();
  },
};

/** Without Grafana set up: the trace ID with its copy button only. */
export const WithoutGrafanaLink: Story = {
  play: async (context) => {
    const canvas = await openModal(context);

    await expect(canvas.queryByRole("link", { name: /^Open in Grafana/ })).toBeNull();
  },
};

/** Switching to the Adaptive Masking tab when no masking trace was recorded. */
export const AdaptiveMaskingTab: Story = {
  args: {
    details: readDetails("suggestion-pending"),
  },
  play: async (context) => {
    const canvas = await openModal(context);
    const dialog = canvas.getByRole("dialog", { name: "Developer details" });

    await userEvent.click(within(dialog).getByRole("tab", { name: "Adaptive Masking" }));
    await expect(within(dialog).getByRole("tabpanel")).toHaveTextContent("NOT EXECUTED");
  },
};

/** Switching to the LLM Judge tab when no judge evaluation was recorded. */
export const LlmJudgeTab: Story = {
  args: {
    details: readDetails("ai-service-unavailable"),
  },
  play: async (context) => {
    const canvas = await openModal(context);
    const dialog = canvas.getByRole("dialog", { name: "Developer details" });

    await userEvent.click(within(dialog).getByRole("tab", { name: "LLM Judge" }));
    await expect(within(dialog).getByRole("tabpanel")).toHaveTextContent("NOT EXECUTED");
  },
};

/** When no remote pipeline trace is available, the Pipeline Trace tab reports NOT AVAILABLE. */
export const NoRemoteTrace: Story = {
  args: {
    details: readDetails("escalated"),
  },
  play: async (context) => {
    const canvas = await openModal(context);
    const dialog = canvas.getByRole("dialog", { name: "Developer details" });

    await expect(within(dialog).getByRole("tabpanel")).toHaveTextContent("NOT AVAILABLE");
  },
};
