import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { SearchField } from "@/design-system/primitives/search-field";

const meta = {
  title: "Design system/Primitives/SearchField",
  component: SearchField,
  args: {
    label: "Search tickets",
    help: "Ticket ID, order ID, or customer name",
    value: "",
    maxLength: 100,
    onChange: fn(),
    onSubmit: fn(),
    onClear: fn(),
  },
} satisfies Meta<typeof SearchField>;

export default meta;

type Story = StoryObj<typeof meta>;

/** The field is empty: the placeholder shows what it finds. */
export const Empty: Story = {};

/** The field holds text: Clear search shows. */
export const WithText: Story = { args: { value: "ORD-20931" } };
