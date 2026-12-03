import type { Meta, StoryObj } from "@storybook/react-vite";

import { CartPage } from "@/features/shop/components/cart-page";
import { getShopCartRoute } from "@/test/backend-routes";
import { exampleAnswer } from "@/test/fake-backend";
import { withFakeBackend } from "@/test/story-backend";

const meta = {
  title: "Shop/Cart",
  component: CartPage,
} satisfies Meta<typeof CartPage>;

export default meta;

type Story = StoryObj<typeof meta>;

export const WithItems: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopCartRoute, exampleAnswer(200, "getShopCart", "with-items"));
    }),
  ],
};

export const Empty: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopCartRoute, exampleAnswer(200, "getShopCart", "empty"));
    }),
  ],
};

export const Loading: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopCartRoute, { kind: "no_answer" });
    }),
  ],
};

export const PermissionDenied: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopCartRoute, exampleAnswer(403, "problems", "forbidden-role"));
    }),
  ],
};

export const LoadError: Story = {
  decorators: [
    withFakeBackend((backend) => {
      backend.answer(getShopCartRoute, exampleAnswer(503, "problems", "not-ready"));
    }),
  ],
};
