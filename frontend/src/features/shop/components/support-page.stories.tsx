import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, screen, within } from "storybook/test";

import { SupportPage } from "@/features/shop/components/support-page";
import { createShopTicketRoute, listShopTicketsRoute } from "@/test/backend-routes";
import { exampleAnswer } from "@/test/fake-backend";
import { withFakeBackend } from "@/test/story-backend";

const meta = {
  title: "Shop/Support",
  component: SupportPage,
} satisfies Meta<typeof SupportPage>;

export default meta;

type Story = StoryObj<typeof meta>;

export const WithTickets: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "last-page"));
    }),
  ],
};

export const WithGeneralAndOrderTickets: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "mixed-page"));
    }),
  ],
};

export const WithNextPage: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "first-page"));
    }),
  ],
};

export const Loading: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, { kind: "no_answer" });
    }),
  ],
};

export const NoTickets: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "empty"));
    }),
  ],
};

export const PermissionDenied: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(403, "problems", "forbidden-role"));
    }),
  ],
};

export const LoadError: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, { kind: "ingress", status: 502 });
    }),
  ],
};

export const LoadingMore: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "first-page"), {
        kind: "no_answer",
      });
    }),
  ],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "Show more messages" }));

    await expect(await canvas.findByRole("button", { name: "Loading…" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  },
};

export const LoadingMoreFailed: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "first-page"), {
        kind: "network_error",
      });
    }),
  ],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "Show more messages" }));

    await expect(await canvas.findByRole("alert")).toHaveTextContent(
      "More messages could not be loaded.",
    );
  },
};

export const AskQuestionOpen: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "mixed-page"));
    }),
  ],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "Ask a question" }));

    await expect(await screen.findByRole("dialog", { name: "Ask a question" })).toBeVisible();
  },
};

export const AskQuestionUnknownOutcome: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(listShopTicketsRoute, exampleAnswer(200, "listShopTickets", "mixed-page"));
      backend.answer(createShopTicketRoute, { kind: "network_error" });
    }),
  ],
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole("button", { name: "Ask a question" }));
    const dialog = await screen.findByRole("dialog", { name: "Ask a question" });
    await userEvent.type(
      within(dialog).getByRole("textbox", { name: "Your question" }),
      "Do you ship on weekends?",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Send question" }));

    await expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Your message may have arrived.",
    );
  },
};
