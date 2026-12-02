import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, userEvent, within } from "storybook/test";

import { Stack } from "@/design-system";
import { DeveloperDetailsView } from "@/features/console/components/developer-details-view";
import { toDeveloperDetails } from "@/features/console/model/developer-details";
import { getSuggestionDeveloperDetailsRoute } from "@/test/backend-routes";
import { readExampleSuggestion } from "@/test/console-screen";
import { exampleAnswer } from "@/test/fake-backend";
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
    withFakeBackend((backend) => {
      backend.answer(
        getSuggestionDeveloperDetailsRoute,
        exampleAnswer(200, "getSuggestionDeveloperDetails", "regenerated"),
      );
    }),
    (Story) => (
      <Stack as="section" label="AI details" gap="4">
        <Story />
      </Stack>
    ),
  ],
  args: {
    details: readDetails("draft-ready"),
    ticketId: "TCK-1042",
  },
} satisfies Meta<typeof DeveloperDetailsView>;

export default meta;

type Story = StoryObj<typeof meta>;

/** What the play functions of this file read of the story context. */
type PlayContext = { readonly canvasElement: HTMLElement };

/**
 * Open the developer details modal, as a developer does. The modal renders in a portal on the
 * page body, outside the story canvas.
 *
 * @param context - The story context.
 * @param context.canvasElement - The element that holds the story.
 * @returns The queries of the page and the open dialog.
 */
async function openModal({ canvasElement }: PlayContext) {
  const canvas = within(canvasElement);
  await userEvent.click(canvas.getByRole("button", { name: "Developer details" }));
  const page = within(canvasElement.ownerDocument.body);
  const dialog = await page.findByRole("dialog", { name: "Developer details" });
  return { page, dialog: within(dialog) };
}

/** At the bottom of the sidebar: the trace, the suggestion, and the versions of each part. */
export const Closed: Story = {
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("button", { name: "Developer details" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await expect(canvas.getByRole("region", { name: "Analysis" })).toBeVisible();
    await expect(canvas.getByRole("region", { name: "Draft" })).toBeVisible();
  },
};

/** Open on a ready draft: the trace with its Grafana link, and the two modal tabs. */
export const Open: Story = {
  args: { traceHref: TRACE_HREF },
  play: async (context) => {
    const { dialog } = await openModal(context);

    await expect(dialog.getByRole("link", { name: /^Open in Grafana/ })).toHaveAttribute(
      "href",
      TRACE_HREF,
    );
    await expect(dialog.getByRole("tab", { name: "Pipeline Trace" })).toBeInTheDocument();
    await expect(dialog.getByRole("tab", { name: "LLM Judge" })).toBeInTheDocument();
  },
};

/** Without Grafana set up: the trace ID with its copy button only. */
export const WithoutGrafanaLink: Story = {
  play: async (context) => {
    const { page } = await openModal(context);

    await expect(page.queryByRole("link", { name: /^Open in Grafana/ })).toBeNull();
  },
};

/** The LLM Judge tab of a draft that the judge rejected after its regeneration. */
export const LlmJudgeTab: Story = {
  play: async (context) => {
    const { dialog } = await openModal(context);

    await userEvent.click(dialog.getByRole("tab", { name: "LLM Judge" }));
    const panel = within(dialog.getByRole("tabpanel"));
    await expect(await panel.findByText("Attempt 1: fail")).toBeVisible();
    await expect(panel.getByText("212 characters")).toBeVisible();
  },
};

/** A suggestion whose details have no trace and no evaluation: every stage is not recorded. */
export const NoRemoteTrace: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(
        getSuggestionDeveloperDetailsRoute,
        exampleAnswer(200, "getSuggestionDeveloperDetails", "ready"),
      );
    }),
  ],
  play: async (context) => {
    const { dialog } = await openModal(context);

    await expect(
      await dialog.findByText("This suggestion has no recorded pipeline trace."),
    ).toBeVisible();
    await userEvent.click(dialog.getByRole("tab", { name: "LLM Judge" }));
    await expect(dialog.getByRole("tabpanel")).toHaveTextContent("Not evaluated");
  },
};

/** A read that failed: a fixed message, never the error text. */
export const ReadFailed: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(
        getSuggestionDeveloperDetailsRoute,
        exampleAnswer(500, "problems", "internal-error"),
      );
    }),
  ],
  play: async (context) => {
    const { dialog } = await openModal(context);

    await expect(
      await dialog.findByText(
        "Developer details could not be loaded. Close this window and try again.",
      ),
    ).toBeVisible();
  },
};
