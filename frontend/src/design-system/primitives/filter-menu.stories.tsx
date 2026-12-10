import type { Meta, StoryObj } from "@storybook/react-vite";
import { expect, fn, screen, userEvent, within } from "storybook/test";

import { FilterMenu } from "@/design-system/primitives/filter-menu";

const meta = {
  title: "Design system/Primitives/FilterMenu",
  component: FilterMenu,
  args: {
    sections: [
      {
        name: "Orders",
        options: [
          { value: "track_order", label: "Track order", isChecked: false },
          { value: "cancel_order", label: "Cancel order", isChecked: false },
        ],
      },
      {
        name: "Escalation reason",
        options: [
          { value: "kb_gap", label: "KB gap", isChecked: false },
          { value: "other", label: "Other", isChecked: false },
        ],
      },
    ],
    onToggle: fn(),
    onClear: fn(),
  },
} satisfies Meta<typeof FilterMenu<string>>;

export default meta;

type Story = StoryObj<typeof meta>;

/** No filter is on. */
export const NoneOn: Story = {};

/** Two filters are on: the button counts them, and the list ends with Clear filters. */
export const TwoOn: Story = {
  args: {
    sections: [
      {
        name: "Orders",
        options: [
          { value: "track_order", label: "Track order", isChecked: true },
          { value: "cancel_order", label: "Cancel order", isChecked: false },
        ],
      },
      {
        name: "Escalation reason",
        options: [
          { value: "kb_gap", label: "KB gap", isChecked: true },
          { value: "other", label: "Other", isChecked: false },
        ],
      },
    ],
  },
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "Filters, 2 on" }));

    await expect(
      await screen.findByRole("menuitemcheckbox", { name: "Track order" }),
    ).toBeChecked();
    await expect(screen.getByRole("menuitem", { name: "Clear filters" })).toBeVisible();
  },
};
