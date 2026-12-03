/**
 * Choose an intent in the open Other intent menu, as a test step. jsdom has no layout, so a pointer
 * that leaves a group for its submenu never reaches it and Radix closes the submenu: the step opens
 * the group with a click and chooses the intent with Enter, as a keyboard user does (UI-30).
 */
import { screen } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";

/**
 * Open a group of the open Other intent menu and choose one of its intents.
 *
 * @param user - The user-event instance.
 * @param groupName - The name of the group, such as "Orders".
 * @param intentName - The name of the intent, such as "Track order".
 * @returns The menu item of the intent, after the choice.
 */
export async function chooseOtherIntent(
  user: UserEvent,
  groupName: string,
  intentName: string,
): Promise<HTMLElement> {
  await user.click(await screen.findByRole("menuitem", { name: groupName }));
  const item = await screen.findByRole("menuitem", { name: intentName });
  item.focus();
  await user.keyboard("{Enter}");
  return item;
}
