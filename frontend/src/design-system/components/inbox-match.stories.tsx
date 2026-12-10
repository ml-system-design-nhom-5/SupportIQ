import type { Meta, StoryObj } from "@storybook/react-vite";
import { fn } from "storybook/test";

import { InboxClearActions, InboxMatchBar } from "@/design-system/components/inbox-match";

const meta = {
  title: "Design system/Components/InboxMatchBar",
  component: InboxMatchBar,
} satisfies Meta<typeof InboxMatchBar>;

export default meta;

type Story = StoryObj<typeof meta>;

/** A search and filters are active. */
export const SearchAndFilters: Story = { args: { onClearSearch: fn(), onClearFilters: fn() } };

/** Only filters are active. */
export const FiltersOnly: Story = { args: { onClearFilters: fn() } };

/** The buttons alone, as under "No tickets match this search.". */
export const ClearActionsOnly: Story = {
  args: { onClearSearch: fn(), onClearFilters: fn() },
  render: (args) => <InboxClearActions {...args} />,
};
