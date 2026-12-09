import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ActionBar } from "@/design-system/components/action-bar";
import { Button } from "@/design-system/primitives/button";

const ACKNOWLEDGE_REASON = "Acknowledge 1 warning to send the reply.";
const WRITE_REASON = "Write a reply to send it.";

/**
 * Render the bar with Send reply as its main action.
 *
 * @param reason - The reason line, if any.
 * @returns The bar.
 */
function bar(reason?: string) {
  return (
    <ActionBar
      {...(reason === undefined ? {} : { reason })}
      actions={<Button>Edit draft</Button>}
      primaryAction={<Button variant="primary">Send reply</Button>}
    />
  );
}

describe("ActionBar", () => {
  it("says the reason in a status region", () => {
    render(bar(ACKNOWLEDGE_REASON));

    expect(screen.getByRole("status")).toHaveTextContent(ACKNOWLEDGE_REASON);
  });

  it("keeps the same status region when the reason changes, so the new reason is read", () => {
    const { rerender } = render(bar(ACKNOWLEDGE_REASON));
    const status = screen.getByRole("status");

    rerender(bar(WRITE_REASON));

    expect(screen.getByRole("status")).toBe(status);
    expect(status).toHaveTextContent(WRITE_REASON);
  });

  it("keeps an empty status region without a reason", () => {
    render(bar());

    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});
