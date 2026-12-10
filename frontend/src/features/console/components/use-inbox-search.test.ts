import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  SEARCH_PAUSE_MS,
  toSearch,
  useInboxSearch,
} from "@/features/console/components/use-inbox-search";

describe("toSearch", () => {
  it.each([
    ["  Lan Tran ", "Lan Tran"],
    ["   ", undefined],
    ["", undefined],
  ])("turns %j into %j", (text, search) => {
    expect(toSearch(text)).toBe(search);
  });
});

describe("useInboxSearch", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("runs the search once typing pauses for 400 ms", () => {
    const { result } = renderHook(() => useInboxSearch());

    act(() => {
      result.current.changeText("ORD");
    });
    act(() => {
      vi.advanceTimersByTime(SEARCH_PAUSE_MS - 1);
    });
    expect(result.current.search).toBeUndefined();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(result.current.search).toBe("ORD");
  });

  it("runs the search at once on submit, and clears the text and the search", () => {
    const { result } = renderHook(() => useInboxSearch());

    act(() => {
      result.current.changeText(" TCK-1042 ");
    });
    act(() => {
      result.current.submit();
    });
    expect(result.current.search).toBe("TCK-1042");

    act(() => {
      result.current.clear();
    });
    expect(result.current).toMatchObject({ text: "", search: undefined });
  });
});
