import { act, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  getCurrentSessionRoute,
  getShopCartRoute,
  getShopTicketRoute,
} from "@/test/backend-routes";
import { readOperationExample, withoutMembers } from "@/test/contract-examples";
import { createFakeBackend, exampleAnswer, type FakeAnswer } from "@/test/fake-backend";
import { renderApp } from "@/test/render-app";

/**
 * Open `/shop/support/TCK-1045` as a signed-in customer.
 *
 * @param answers - Answers for `getShopTicket`, in order.
 * @returns The rendered app.
 */
function openSupportTicket(...answers: FakeAnswer[]) {
  const backend = createFakeBackend();
  backend.answer(getCurrentSessionRoute, exampleAnswer(200, "getCurrentSession", "customer"));
  backend.answer(getShopCartRoute, exampleAnswer(200, "getShopCart", "empty"));
  backend.answer(getShopTicketRoute, ...answers);
  return renderApp({ path: "/shop/support/TCK-1045", backend });
}

describe("SupportTicketPage", () => {
  it("shows a loading skeleton while the question loads (UI-24)", async () => {
    openSupportTicket({ kind: "no_answer" });

    expect(await screen.findByText("Loading your question…")).toBeInTheDocument();
  });

  it("shows a general question without View order when received", async () => {
    openSupportTicket(exampleAnswer(200, "getShopTicket", "general-received"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "General question" }),
    ).toBeVisible();
    expect(screen.getByText("What is your return window for unopened electronics?")).toBeVisible();
    expect(
      screen.getByText("No reply yet. A person from our support team replies here."),
    ).toBeVisible();
    expect(screen.queryByRole("link", { name: "View order" })).not.toBeInTheDocument();
    const breadcrumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(breadcrumb).getByRole("link", { name: "Support" })).toHaveAttribute(
      "href",
      "/shop/support",
    );
  });

  it("shows a replied general question and renders message text safely (SEC-22)", async () => {
    const repliedGeneral = {
      ...withoutMembers(readOperationExample("getShopTicket", 200, "replied"), ["order_id"]),
      message: "<img src=x onerror=alert(1)>",
    };
    openSupportTicket({ kind: "body", status: 200, body: repliedGeneral });

    expect(await screen.findByText("Reply from support")).toBeVisible();
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeVisible();
    expect(document.querySelector("img")).toBeNull();
  });

  it("links an order-attached ticket back to its order", async () => {
    openSupportTicket(exampleAnswer(200, "getShopTicket", "received"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Question about order" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "View order" })).toHaveAttribute(
      "href",
      "/shop/orders/ORD-20931#ticket-TCK-1042",
    );
  });

  it("reloads when window regains focus so a reply appears", async () => {
    const { backend } = openSupportTicket(
      exampleAnswer(200, "getShopTicket", "general-received"),
      exampleAnswer(200, "getShopTicket", "replied"),
    );
    await screen.findByRole("heading", { level: 1, name: "General question" });

    act(() => {
      window.dispatchEvent(new Event("focus"));
    });

    await waitFor(() => {
      expect(backend.requestsTo(getShopTicketRoute)).toHaveLength(2);
    });
    expect(await screen.findByText("Reply from support")).toBeVisible();
  });

  it("shows the 404 state with Back to Support (SEC-17)", async () => {
    openSupportTicket(exampleAnswer(404, "problems", "not-found"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "This question was not found" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Back to Support" })).toHaveAttribute(
      "href",
      "/shop/support",
    );
  });

  it("shows permission denied on 403", async () => {
    openSupportTicket(exampleAnswer(403, "problems", "forbidden-role"));

    expect(
      await screen.findByRole("heading", { level: 1, name: "The shop is for customer accounts" }),
    ).toBeVisible();
  });

  it("shows retry on 502 and loads after Try again", async () => {
    const { user } = openSupportTicket(
      { kind: "ingress", status: 502 },
      exampleAnswer(200, "getShopTicket", "general-received"),
    );
    expect(
      await screen.findByRole("heading", { level: 1, name: "This question could not be loaded" }),
    ).toBeVisible();

    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "General question" }),
    ).toBeVisible();
  });
});
