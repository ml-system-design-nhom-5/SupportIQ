import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";
import { expect, userEvent, within } from "storybook/test";

import {
  DeveloperModal,
  type DeveloperModalProps,
} from "@/design-system/components/developer-modal";
import { Button } from "@/design-system/primitives/button";
import { Text } from "@/design-system/primitives/text";

/**
 * Hold the open state of the modal, as its caller does.
 *
 * @param props - The props of the modal without its open state.
 * @returns The trigger and the modal.
 */
function ControlledModal(props: Omit<DeveloperModalProps, "isOpen" | "onOpenChange">) {
  const [isOpen, setIsOpen] = useState(false);
  return <DeveloperModal {...props} isOpen={isOpen} onOpenChange={setIsOpen} />;
}

const meta = {
  title: "Design system/Components/DeveloperModal",
  component: ControlledModal,
  args: {
    trigger: <Button variant="secondary">Open details</Button>,
    title: "Developer details",
    headerMeta: <Text tone="muted">Ticket TCK-1042</Text>,
    tabs: [
      { id: "first", label: "First", content: <Text>Content of the first tab.</Text> },
      { id: "second", label: "Second", content: <Text>Content of the second tab.</Text> },
    ],
  },
} satisfies Meta<typeof ControlledModal>;

export default meta;

type Story = StoryObj<typeof meta>;

/** The trigger only, while the modal is closed. */
export const Closed: Story = {
  play: async ({ canvas }) => {
    await expect(canvas.getByRole("button", { name: "Open details" })).toBeVisible();
    await expect(canvas.queryByRole("dialog")).toBeNull();
  },
};

/** Open on the first tab; the arrow keys move to the next tab, and Escape closes it. */
export const KeyboardUse: Story = {
  play: async ({ canvasElement }) => {
    const canvas = within(canvasElement);
    const page = within(canvasElement.ownerDocument.body);
    const trigger = canvas.getByRole("button", { name: "Open details" });

    await userEvent.click(trigger);
    const dialog = await page.findByRole("dialog", { name: "Developer details" });
    await expect(within(dialog).getByRole("tabpanel")).toHaveTextContent("first tab");

    within(dialog).getByRole("tab", { name: "First" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    await expect(within(dialog).getByRole("tab", { name: "Second" })).toHaveFocus();
    await expect(within(dialog).getByRole("tabpanel")).toHaveTextContent("second tab");

    await userEvent.keyboard("{Escape}");
    await expect(page.queryByRole("dialog")).toBeNull();
    await expect(trigger).toHaveFocus();
  },
};

/** With a banner above the content of every tab. */
export const WithBanner: Story = {
  args: { banner: <Text tone="muted">Loading…</Text> },
  play: async ({ canvasElement }) => {
    const page = within(canvasElement.ownerDocument.body);

    await userEvent.click(within(canvasElement).getByRole("button", { name: "Open details" }));

    await expect(await page.findByText("Loading…")).toBeVisible();
  },
};
