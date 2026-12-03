import type { Meta, StoryObj } from "@storybook/react-vite";

import { SupportTicketPage } from "@/features/shop/components/support-ticket-page";
import { getShopTicketRoute } from "@/test/backend-routes";
import { readOperationExample, withoutMembers } from "@/test/contract-examples";
import { exampleAnswer } from "@/test/fake-backend";
import { withFakeBackend } from "@/test/story-backend";

const meta = {
  title: "Shop/SupportTicket",
  component: SupportTicketPage,
  args: { ticketId: "TCK-1045" },
} satisfies Meta<typeof SupportTicketPage>;

export default meta;

type Story = StoryObj<typeof meta>;

const repliedGeneralBody = withoutMembers(readOperationExample("getShopTicket", 200, "replied"), [
  "order_id",
]);

export const GeneralReceived: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopTicketRoute, exampleAnswer(200, "getShopTicket", "general-received"));
    }),
  ],
};

export const GeneralReplied: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopTicketRoute, { kind: "body", status: 200, body: repliedGeneralBody });
    }),
  ],
};

export const Loading: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopTicketRoute, { kind: "no_answer" });
    }),
  ],
};

export const NotFound: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopTicketRoute, exampleAnswer(404, "problems", "not-found"));
    }),
  ],
};

export const PermissionDenied: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopTicketRoute, exampleAnswer(403, "problems", "forbidden-role"));
    }),
  ],
};

export const LoadError: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopTicketRoute, { kind: "network_error" });
    }),
  ],
};
