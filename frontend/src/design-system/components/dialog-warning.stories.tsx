import type { Meta, StoryObj } from "@storybook/react-vite";
import { Send } from "lucide-react";
import { expect, fn, screen } from "storybook/test";

import { DialogWarning } from "@/design-system/components/dialog-warning";
import { ReplyPreview } from "@/design-system/components/reply-preview";
import { ConfirmDialog } from "@/design-system/primitives/confirm-dialog";

const meta = {
  title: "Design system/Components/DialogWarning",
  component: DialogWarning,
  args: {
    children:
      "The AI judge has not checked this draft yet. Read the claims and their sources before you send it.",
  },
} satisfies Meta<typeof DialogWarning>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const InConfirmSendDialog: Story = {
  render: (args) => (
    <ConfirmDialog
      isOpen
      text={{
        title: "Send this reply to Linh Tran?",
        description: (
          <>
            <DialogWarning {...args} />
            The customer sees it in the shop right away. A sent reply cannot be changed.
            <ReplyPreview text="Thank you for your patience. Your parcel is on its way." />
          </>
        ),
        descriptionTone: "muted",
        confirmLabel: "Send reply",
        confirmIcon: Send,
        pendingLabel: "Sending…",
        cancelLabel: "Keep editing",
      }}
      returnFocus={{ opener: document.body, fallbackId: "send-reply" }}
      isPending={false}
      onConfirm={fn()}
      onCancel={fn()}
    />
  ),
  play: async ({ args }) => {
    const dialog = await screen.findByRole("alertdialog", {
      name: "Send this reply to Linh Tran?",
    });

    await expect(dialog).toHaveAccessibleDescription(expect.stringContaining(args.children));
  },
};
