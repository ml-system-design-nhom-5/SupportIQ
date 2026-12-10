import { act, renderHook } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { useCopyToClipboard } from "@/design-system/primitives/use-copy-to-clipboard";

const COPIED_PASSWORD = "maple-river-42";
const TYPED_PASSWORD = "harbor-stone-17";

/**
 * Give jsdom the clipboard of user-event, which jsdom lacks, and return its write function.
 *
 * @returns The spy on `navigator.clipboard.writeText`.
 */
function spyOnClipboard() {
  userEvent.setup();
  return vi.spyOn(navigator.clipboard, "writeText");
}

describe("useCopyToClipboard", () => {
  it("reports copied for the text it copied", async () => {
    spyOnClipboard().mockResolvedValue();
    const { result } = renderHook(({ text }) => useCopyToClipboard(text), {
      initialProps: { text: COPIED_PASSWORD },
    });

    await act(() => result.current.copy());

    expect(result.current.copyOutcome).toBe("copied");
  });

  it("goes back to idle once the text differs from the copied text", async () => {
    spyOnClipboard().mockResolvedValue();
    const { result, rerender } = renderHook(({ text }) => useCopyToClipboard(text), {
      initialProps: { text: COPIED_PASSWORD },
    });
    await act(() => result.current.copy());

    rerender({ text: TYPED_PASSWORD });

    expect(result.current.copyOutcome).toBe("idle");
  });

  it("reports failed for the text when the browser refuses the clipboard", async () => {
    spyOnClipboard().mockRejectedValue(new DOMException("Denied", "NotAllowedError"));
    const { result } = renderHook(({ text }) => useCopyToClipboard(text), {
      initialProps: { text: COPIED_PASSWORD },
    });

    await act(() => result.current.copy());

    expect(result.current.copyOutcome).toBe("failed");
  });
});
