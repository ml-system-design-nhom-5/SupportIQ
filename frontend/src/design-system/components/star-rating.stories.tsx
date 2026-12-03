import type { Meta, StoryObj } from "@storybook/react-vite";
import { CircleAlert } from "lucide-react";
import { useState } from "react";
import { expect, fn } from "storybook/test";

import { InlineMessage } from "@/design-system/components/inline-message";
import { RatedStars, StarRatingForm } from "@/design-system/components/star-rating";

const meta = {
  title: "Design system/Shop/StarRating",
  component: StarRatingForm,
  args: {
    name: "rating-TCK-1017",
    value: undefined,
    onValueChange: fn(),
    onSend: fn(),
    isSending: false,
  },
} satisfies Meta<typeof StarRatingForm>;

export default meta;

type Story = StoryObj<typeof meta>;

export const NoChoiceYet: Story = {};
export const Chosen: Story = { args: { value: 4 } };
export const Sending: Story = { args: { value: 4, isSending: true } };
export const Failed: Story = {
  args: {
    value: 4,
    failure: (
      <InlineMessage tone="danger" icon={CircleAlert} role="alert">
        Your rating was not sent. Try again.
      </InlineMessage>
    ),
  },
};
export const Rated: Story = { render: () => <RatedStars stars={4} /> };
export const RatedOneStar: Story = { render: () => <RatedStars stars={1} /> };

/**
 * Render the form with its own state, as the order page holds it.
 *
 * @returns The form.
 */
function ChoosingStars() {
  const [value, setValue] = useState<number | undefined>(undefined);
  return (
    <StarRatingForm
      name="rating-keyboard"
      value={value}
      onValueChange={setValue}
      onSend={fn()}
      isSending={false}
    />
  );
}

export const ChooseWithTheKeyboard: Story = {
  render: () => <ChoosingStars />,
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole("radio", { name: "3 stars" }));
    await userEvent.keyboard("{ArrowRight}");

    await expect(canvas.getByRole("radio", { name: "4 stars" })).toBeChecked();
    await expect(canvas.getByText("4 out of 5")).toBeVisible();
    await expect(canvas.getByRole("button", { name: "Send rating" })).toBeEnabled();
  },
};
