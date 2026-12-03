import type { Meta, StoryObj } from "@storybook/react-vite";

import { ProductImage } from "@/design-system/components/product-image";

const meta = {
  title: "Design system/Components/ProductImage",
  component: ProductImage,
  args: { size: "card" },
} satisfies Meta<typeof ProductImage>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Card: Story = {};
export const LoadedIllustration: Story = {
  args: {
    size: "card",
    src: "/images/products/sony-earbuds.svg",
    alt: "Sony WF-1000XM5 Wireless Earbuds",
  },
};
export const BrokenImageFallback: Story = {
  args: {
    size: "detail",
    src: "/images/products/missing-product-image.svg",
    alt: "Missing product illustration",
  },
};
export const Detail: Story = { args: { size: "detail" } };
export const Thumbnail: Story = { args: { size: "thumbnail" } };
