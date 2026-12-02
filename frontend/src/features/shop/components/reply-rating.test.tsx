import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { createShopTicketRatingRoute, listShopTicketsRoute } from "@/test/backend-routes";
import { exampleAnswer } from "@/test/fake-backend";
import { openOrderSupport } from "@/test/order-support-screen";

/** The question that names the stars. */
const QUESTION = "How helpful was this reply?";

/** The `Idempotency-Key` format of `frontend`, a random UUID. */
const uuidPattern = /^[0-9a-f-]{36}$/;

/**
 * Open the order page and find the replied ticket TCK-1017 of the example.
 *
 * @returns The rendered app and the ticket's list item.
 */
async function openRepliedTicket() {
  const rendered = openOrderSupport();
  const list = await screen.findByRole("list", { name: "Tickets about this order" });
  const [replied] = within(list).getAllByRole("listitem");
  if (replied === undefined) {
    throw new Error("The example lists no ticket.");
  }
  return { ...rendered, replied };
}

describe("The rating of a reply (ADR-0041)", () => {
  it("offers the stars under a reply only, with Send rating disabled until a choice", async () => {
    const { replied } = await openRepliedTicket();
    const list = screen.getByRole("list", { name: "Tickets about this order" });
    const [, received] = within(list).getAllByRole("listitem");

    const stars = within(replied).getByRole("group", { name: QUESTION });
    expect(
      within(stars)
        .getAllByRole("radio")
        .map((star) => star.getAttribute("value")),
    ).toEqual(["1", "2", "3", "4", "5"]);
    expect(within(stars).getByRole("radio", { name: "1 star" })).toBeInTheDocument();
    expect(within(replied).getByRole("button", { name: "Send rating" })).toBeDisabled();
    expect(within(replied).getByText("You can rate each reply once.")).toBeVisible();
    expect(within(received ?? replied).queryByRole("group", { name: QUESTION })).toBeNull();
  });

  it("sends the chosen stars once with an Idempotency-Key and shows the rating with the focus", async () => {
    const { user, backend, replied } = await openRepliedTicket();
    backend.answer(
      createShopTicketRatingRoute,
      exampleAnswer(201, "createShopTicketRating", "rated"),
    );

    await user.click(within(replied).getByRole("radio", { name: "4 stars" }));
    expect(replied).toHaveTextContent("4 out of 5");
    await user.click(within(replied).getByRole("button", { name: "Send rating" }));

    const rated = await within(replied).findByText("You rated this reply 4 out of 5.");
    await waitFor(() => {
      expect(rated.closest("p")).toHaveFocus();
    });
    expect(within(replied).queryByRole("group", { name: QUESTION })).toBeNull();
    const [request] = backend.requestsTo(createShopTicketRatingRoute);
    expect(request?.path).toBe("/v1/shop/tickets/TCK-1017/rating");
    expect(request?.body).toEqual({ stars: 4 });
    expect(request?.headers.get("Idempotency-Key")).toMatch(uuidPattern);
  });

  it("keeps the choice after a failure and sends it again with the same key", async () => {
    const { user, backend, replied } = await openRepliedTicket();
    backend.answer(
      createShopTicketRatingRoute,
      exampleAnswer(500, "problems", "internal-error"),
      exampleAnswer(201, "createShopTicketRating", "rated"),
    );

    await user.click(within(replied).getByRole("radio", { name: "4 stars" }));
    await user.click(within(replied).getByRole("button", { name: "Send rating" }));
    expect(await within(replied).findByText(/Your rating was not sent/)).toBeVisible();
    expect(within(replied).getByRole("radio", { name: "4 stars" })).toBeChecked();
    await user.click(within(replied).getByRole("button", { name: "Send rating" }));

    await within(replied).findByText("You rated this reply 4 out of 5.");
    const keys = backend
      .requestsTo(createShopTicketRatingRoute)
      .map((request) => request.headers.get("Idempotency-Key"));
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("loads the tickets again when the ticket was rated already, such as in another tab", async () => {
    const { user, backend, replied } = await openRepliedTicket();
    backend.answer(
      createShopTicketRatingRoute,
      exampleAnswer(409, "problems", "ticket-not-ratable"),
    );
    const listsBefore = backend.requestsTo(listShopTicketsRoute).length;

    await user.click(within(replied).getByRole("radio", { name: "2 stars" }));
    await user.click(within(replied).getByRole("button", { name: "Send rating" }));

    await waitFor(() => {
      expect(backend.requestsTo(listShopTicketsRoute).length).toBeGreaterThan(listsBefore);
    });
  });
});
